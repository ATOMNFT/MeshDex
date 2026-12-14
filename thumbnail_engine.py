"""MeshDex thumbnail cache and isolated software rendering worker."""
import io
import os
import sqlite3
import struct
import time
import traceback
from contextlib import closing
from pathlib import Path

RENDER_VERSION = 1
MAX_TRIANGLES = 500_000
MAX_BYTES = 100 * 1024 * 1024
RESOLUTION = 256


def migrate(db):
    """Add tables/triggers without modifying the v0.1.0 model schema."""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS thumbnails(
            path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime REAL NOT NULL,
            render_version INTEGER NOT NULL, status TEXT NOT NULL,
            image BLOB, error TEXT, retry_at REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS thumbnail_requests(
            path TEXT PRIMARY KEY, requested_at REAL NOT NULL
        );
        CREATE TRIGGER IF NOT EXISTS thumb_model_deleted AFTER DELETE ON models
        BEGIN
            DELETE FROM thumbnails WHERE path=OLD.path;
            DELETE FROM thumbnail_requests WHERE path=OLD.path;
        END;
        CREATE TRIGGER IF NOT EXISTS thumb_model_changed AFTER UPDATE OF size,mtime ON models
        WHEN OLD.size IS NOT NEW.size OR OLD.mtime IS NOT NEW.mtime
        BEGIN
            DELETE FROM thumbnails WHERE path=OLD.path;
        END;
    """)


def request(db, path):
    db.execute("""INSERT INTO thumbnail_requests SELECT path,? FROM models WHERE path=?
        ON CONFLICT(path) DO UPDATE SET requested_at=excluded.requested_at""", (time.time(), path))
    db.commit()


def pending(db):
    return db.execute("""
        SELECT m.path,m.size,m.mtime FROM models m
        LEFT JOIN thumbnails t ON t.path=m.path AND t.size=m.size
          AND t.mtime=m.mtime AND t.render_version=?
        LEFT JOIN thumbnail_requests r ON r.path=m.path
        WHERE t.path IS NULL OR (t.status='retry' AND t.retry_at<=?)
        ORDER BY r.requested_at DESC, m.path LIMIT 1
    """, (RENDER_VERSION, time.time())).fetchone()


def save(db, job, status, image=None, error=None, retry_at=0):
    path, size, mtime = job
    # Do not resurrect removed models or publish stale work after a rescan.
    db.execute("""INSERT OR REPLACE INTO thumbnails
        (path,size,mtime,render_version,status,image,error,retry_at)
        SELECT path,size,mtime,?,?,?,?,? FROM models
        WHERE path=? AND size=? AND mtime=?""",
        (RENDER_VERSION,status,image,error,retry_at,path,size,mtime))
    db.commit()


def counts(db):
    total, ready, failed, retry = db.execute("""
        SELECT COUNT(*),
          COALESCE(SUM(t.status='ready'),0),
          COALESCE(SUM(t.status='error'),0),
          COALESCE(SUM(t.status='retry'),0)
        FROM models m LEFT JOIN thumbnails t ON t.path=m.path
          AND t.size=m.size AND t.mtime=m.mtime AND t.render_version=?
    """, (RENDER_VERSION,)).fetchone()
    return total, ready, failed, retry, total-ready-failed-retry


def cached(db, path):
    return db.execute("""
        SELECT t.status,t.image,t.error,t.size,t.mtime,t.render_version
        FROM thumbnails t JOIN models m ON m.path=t.path
          AND m.size=t.size AND m.mtime=t.mtime
        WHERE t.path=? AND t.render_version=?
    """, (path,RENDER_VERSION)).fetchone()


def read_triangles(path):
    import numpy as np
    size = os.path.getsize(path)
    if size > MAX_BYTES:
        raise ValueError('Thumbnail size limit exceeded (100 MiB).')
    with open(path, 'rb') as f:
        header = f.read(84)
        if len(header) == 84:
            n = struct.unpack_from('<I', header, 80)[0]
            if size == 84 + 50*n:
                if not 0 < n <= MAX_TRIANGLES:
                    raise ValueError('Empty STL or thumbnail triangle limit exceeded (500,000).')
                dtype = np.dtype([('normal','<f4',(3,)),('vertices','<f4',(3,3)),('attr','<u2')])
                records = np.frombuffer(f.read(50*n), dtype=dtype)
                if len(records) != n:
                    raise ValueError('Truncated binary STL.')
                result = records['vertices'].astype(np.float64)
                if not np.isfinite(result).all():
                    raise ValueError('Non-finite STL coordinates.')
                return result
        f.seek(0)
        first = f.readline(4096).strip().lower()
        if not first.startswith(b'solid'):
            raise ValueError('Invalid binary STL length or ASCII header.')
        vertices = []
        state = 'facet'
        triangle_count = 0
        for raw in f:
            parts = raw.split()
            if not parts:
                continue
            words = [p.lower() for p in parts]
            word = words[0]
            if state == 'facet' and word == b'endsolid':
                state = 'between'
            elif state == 'between' and word == b'solid':
                state = 'facet'
            elif state == 'facet' and len(parts) == 5 and word == b'facet' and words[1] == b'normal':
                state = 'outer'
            elif state == 'outer' and words == [b'outer', b'loop']:
                state = 'vertex'
                count = 0
            elif state == 'vertex' and word == b'vertex' and len(parts) == 4:
                vertices.append(tuple(float(x) for x in parts[1:]))
                count += 1
                if count == 3:
                    state = 'endloop'
            elif state == 'endloop' and words == [b'endloop']:
                state = 'endfacet'
            elif state == 'endfacet' and words == [b'endfacet']:
                triangle_count += 1
                if triangle_count > MAX_TRIANGLES:
                    raise ValueError('Thumbnail triangle limit exceeded (500,000).')
                state = 'facet'
            else:
                raise ValueError('Malformed ASCII STL facet.')
        if state != 'between' or not triangle_count:
            raise ValueError('Incomplete or empty ASCII STL.')
        result = np.asarray(vertices, dtype=np.float64).reshape(-1,3,3)
        if not np.isfinite(result).all():
            raise ValueError('Non-finite STL coordinates.')
        return result


def render(path):
    """Orthographic shaded CPU preview; no VTK or OpenGL context."""
    import numpy as np
    from PIL import Image, ImageDraw
    tris = read_triangles(path)
    lo = tris.min(axis=(0,1))
    hi = tris.max(axis=(0,1))
    span = float((hi-lo).max())
    if not np.isfinite(span) or span <= 0:
        raise ValueError('Degenerate mesh.')
    tris = (tris - (lo + (hi-lo)/2)) / span
    right = np.array([1.,1.,0.]) / np.sqrt(2)
    view = np.array([1.,-1.,1.]) / np.sqrt(3)
    up = np.cross(view,right)
    xy = np.stack((tris @ right, -(tris @ up)),axis=-1)
    low, high = xy.min(axis=(0,1)), xy.max(axis=(0,1))
    extent = float((high-low).max())
    if extent <= 0:
        raise ValueError('Degenerate projection.')
    dim = RESOLUTION*2
    pixels = np.rint((xy-(low+high)/2) * (dim*.82/extent) + dim/2).astype(np.int32)
    depth = (tris @ view).mean(axis=1)
    normals = np.cross(tris[:,1]-tris[:,0], tris[:,2]-tris[:,0])
    lengths = np.linalg.norm(normals,axis=1)
    valid = lengths > 1e-15
    if not valid.any():
        raise ValueError('No nondegenerate triangles.')
    normals /= np.maximum(lengths[:,None],1e-15)
    light = np.array([.3,-.5,1.])
    light /= np.linalg.norm(light)
    shade = .42 + .58*np.abs(normals @ light)
    rgb = np.rint(shade[:,None] * np.array([128,184,235])).astype(np.uint8)
    img = Image.new('RGB',(dim,dim),(19,24,33))
    draw = ImageDraw.Draw(img)
    # Painter ordering is approximate for intersecting/concave faces.
    for i in np.argsort(depth):
        if valid[i]:
            draw.polygon([(int(p[0]),int(p[1])) for p in pixels[i]],
                         fill=tuple(int(v) for v in rgb[i]))
    img = img.resize((RESOLUTION,RESOLUTION),Image.Resampling.LANCZOS)
    output = io.BytesIO()
    img.save(output,format='WEBP',quality=85,method=3)
    return output.getvalue()


def process_one(db, job, renderer=render):
    path, size, mtime = job
    try:
        def check():
            stat = os.stat(path)
            if (stat.st_size, stat.st_mtime) != (size,mtime):
                raise OSError('File changed; rescan the library.')
        check()
        data = renderer(path)
        check()
    except OSError as exc:
        save(db,job,'retry',error=str(exc)[:300],retry_at=time.time()+60)
    except (ValueError, OverflowError, MemoryError) as exc:
        save(db,job,'error',error=str(exc)[:300])
    else:
        save(db,job,'ready',image=data)


def parent_alive(pid):
    """Check parent liveness on Windows, with an ordinary POSIX fallback."""
    if pid is None:
        return True
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
        kernel.WaitForSingleObject.restype=wintypes.DWORD
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        kernel.CloseHandle.restype=wintypes.BOOL
        handle=kernel.OpenProcess(0x00100000,False,pid)
        if not handle:
            return ctypes.get_last_error()==5
        try:
            return kernel.WaitForSingleObject(handle,0)==258
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid,0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def worker_loop(database,parent_pid=None):
    # A dependency failure is a worker failure, not a malformed model.
    try:
        import numpy
        from PIL import features
        if not features.check('webp'):
            raise RuntimeError('Pillow has no WebP support.')
        with closing(sqlite3.connect(database,timeout=3)) as db:
            while parent_alive(parent_pid):
                try:
                    job = pending(db)
                    if job:
                        process_one(db,job)
                    else:
                        time.sleep(1)
                except sqlite3.OperationalError:
                    db.rollback()
                    time.sleep(2)
    except Exception:
        with open(Path(database).parent/'thumbnail-worker.log','a',encoding='utf-8') as log:
            traceback.print_exc(file=log)
        raise


def cache_bytes(db):
    return db.execute('SELECT COALESCE(SUM(length(image)),0) FROM thumbnails').fetchone()[0]


def manage_cache(db,action):
    """Caller stops local renderer before changing cache entries."""
    with db:
        if action=='clear':
            n=db.execute('DELETE FROM thumbnails').rowcount
            db.execute('DELETE FROM thumbnail_requests')
            return n
        if action=='retry':
            return db.execute("DELETE FROM thumbnails WHERE status IN ('error','retry')").rowcount
        raise ValueError('Unknown cache action.')
