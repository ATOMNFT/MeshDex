import io
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from thumbnail_engine import migrate, pending, save, request, render, process_one, counts, cached

class ThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE models(path TEXT PRIMARY KEY,root TEXT,size INTEGER,mtime REAL)')
        self.db.execute('CREATE TABLE locations(path TEXT PRIMARY KEY)')
        self.db.execute("INSERT INTO locations VALUES ('old')")
        self.path = Path(self.tmp.name)/'sample.stl'
        self.path.write_bytes(b' '*80 + struct.pack('<I12fH',1,0,0,1,0,0,0,1,0,0,0,1,0,0))
        self.job = (str(self.path),self.path.stat().st_size,self.path.stat().st_mtime)
        self.db.execute('INSERT INTO models VALUES (?, ?, ?, ?)',(self.job[0],'old',*self.job[1:]))
        migrate(self.db)
    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()
    def test_migration_preserves_data_and_is_repeatable(self):
        migrate(self.db)
        self.assertEqual(self.db.execute('SELECT path FROM locations').fetchone(),('old',))
        self.assertEqual(pending(self.db),self.job)
        self.assertEqual(counts(self.db),(1,0,0,0,1))
    def test_render_binary_and_cache(self):
        process_one(self.db,self.job)
        status,data = cached(self.db,self.job[0])[:2]
        self.assertEqual(status,'ready')
        with Image.open(io.BytesIO(data)) as img:
            self.assertEqual((img.format,img.size),('WEBP',(256,256)))
            self.assertGreater(len(img.getcolors(65536)),1)
        self.assertIsNone(pending(self.db))
        self.assertEqual(counts(self.db),(1,1,0,0,0))
    def test_ascii(self):
        self.path.write_text('solid test\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid test\n')
        with Image.open(io.BytesIO(render(self.path))) as img:
            self.assertEqual(img.size,(256,256))
    def test_invalidation(self):
        save(self.db,self.job,'ready',b'x')
        self.db.execute('UPDATE models SET mtime=mtime+1')
        self.assertIsNotNone(pending(self.db))
        save(self.db,self.job,'ready',b'stale')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM thumbnails').fetchone()[0],0)
    def test_delete_cleans_cache_and_requests(self):
        request(self.db,self.job[0])
        save(self.db,self.job,'ready',b'x')
        self.db.execute('DELETE FROM models')
        for table in ('thumbnails','thumbnail_requests'):
            self.assertEqual(self.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
    def test_invalid_is_cached(self):
        self.path.write_bytes(b'bad')
        job=(str(self.path),self.path.stat().st_size,self.path.stat().st_mtime)
        self.db.execute('UPDATE models SET size=?,mtime=?',job[1:])
        process_one(self.db,job)
        self.assertEqual(cached(self.db,job[0])[0],'error')
        self.assertIsNone(pending(self.db))
    def test_missing_is_retryable(self):
        self.path.unlink()
        process_one(self.db,self.job)
        self.assertEqual(cached(self.db,self.job[0])[0],'retry')
        self.assertIsNone(pending(self.db))
        self.db.execute('UPDATE thumbnails SET retry_at=0')
        self.assertEqual(pending(self.db),self.job)
    def test_selected_priority(self):
        self.db.execute("INSERT INTO models VALUES ('aaa','old',1,1)")
        request(self.db,self.job[0])
        self.assertEqual(pending(self.db),self.job)
    def test_unchanged_rescan_keeps_cache(self):
        save(self.db,self.job,'ready',b'x')
        self.db.execute('UPDATE models SET size=size,mtime=mtime')
        self.assertIsNone(pending(self.db))
    def test_file_changed_during_render(self):
        def changing_renderer(path):
            Path(path).write_bytes(b'new data')
            return b'stale'
        process_one(self.db,self.job,changing_renderer)
        self.assertEqual(cached(self.db,self.job[0])[0],'retry')
        self.assertIsNone(cached(self.db,self.job[0])[1])

if __name__ == '__main__':
    unittest.main()
