"""Persistent, local library organization. Never modifies model files."""
import time
import unicodedata

def migrate(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS favorites(path TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS tags(id INTEGER PRIMARY KEY, name TEXT NOT NULL,
            name_key TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS model_tags(path TEXT NOT NULL, tag_id INTEGER NOT NULL,
            PRIMARY KEY(path,tag_id));
        CREATE INDEX IF NOT EXISTS model_tags_by_tag ON model_tags(tag_id,path);
        CREATE TABLE IF NOT EXISTS recent_models(path TEXT PRIMARY KEY, viewed_at REAL NOT NULL);
        CREATE TRIGGER IF NOT EXISTS organization_model_deleted AFTER DELETE ON models
        BEGIN
            DELETE FROM favorites WHERE path=OLD.path;
            DELETE FROM model_tags WHERE path=OLD.path;
            DELETE FROM recent_models WHERE path=OLD.path;
        END;
        CREATE TRIGGER IF NOT EXISTS organization_tag_deleted AFTER DELETE ON tags
        BEGIN
            DELETE FROM model_tags WHERE tag_id=OLD.id;
        END;
    """)

def favorite_paths(db):
    return {p for (p,) in db.execute('SELECT f.path FROM favorites f JOIN models m ON m.path=f.path')}

def toggle_favorite(db,path):
    with db:
        if db.execute('DELETE FROM favorites WHERE path=?',(path,)).rowcount:
            return False
        return bool(db.execute('INSERT OR IGNORE INTO favorites SELECT path FROM models WHERE path=?',(path,)).rowcount)

def clean_tag(name):
    name = unicodedata.normalize('NFKC',name).strip()
    if not name or len(name)>48 or any(unicodedata.category(c).startswith('C') for c in name):
        raise ValueError('Use a tag name of 1–48 printable characters.')
    return name,name.casefold()

def create_tag(db,name):
    name,key=clean_tag(name)
    with db:
        db.execute('INSERT OR IGNORE INTO tags(name,name_key) VALUES (?,?)',(name,key))
        return db.execute('SELECT id FROM tags WHERE name_key=?',(key,)).fetchone()[0]

def rename_tag(db,tag_id,name):
    name,key=clean_tag(name)
    with db:
        db.execute('UPDATE tags SET name=?,name_key=? WHERE id=?',(name,key,tag_id))

def delete_tag(db,tag_id):
    with db:
        db.execute('DELETE FROM tags WHERE id=?',(tag_id,))

def tags(db):
    return db.execute("""SELECT t.id,t.name,COUNT(m.path) FROM tags t
        LEFT JOIN model_tags mt ON mt.tag_id=t.id LEFT JOIN models m ON m.path=mt.path
        GROUP BY t.id ORDER BY t.name_key""").fetchall()

def assigned_tags(db,path):
    return {i for (i,) in db.execute('SELECT tag_id FROM model_tags WHERE path=?',(path,))}

def set_tags(db,path,ids):
    with db:
        db.execute('DELETE FROM model_tags WHERE path=?',(path,))
        db.executemany("""INSERT OR IGNORE INTO model_tags
            SELECT m.path,t.id FROM models m CROSS JOIN tags t WHERE m.path=? AND t.id=?""",
            ((path,i) for i in ids))

def record_view(db,path,now=None):
    with db:
        db.execute("""INSERT INTO recent_models SELECT path,? FROM models WHERE path=?
            ON CONFLICT(path) DO UPDATE SET viewed_at=excluded.viewed_at""",
            (time.time() if now is None else now,path))
        db.execute("""DELETE FROM recent_models WHERE path IN
            (SELECT path FROM recent_models ORDER BY viewed_at DESC,path LIMIT -1 OFFSET 100)""")

def clear_history(db):
    with db:
        db.execute('DELETE FROM recent_models')

SIZE_RANGES={'any':(None,None),'small':(None,1048576),
             'medium':(1048576,10485760),'large':(10485760,None)}

def query_models(db,search='',scope='all',value=None,root=None,
                 sort=None,descending=False,size_range='any',search_tags=False):
    import os
    db.create_function('mesh_name',1,lambda p: os.path.basename(p.replace('\\','/')).casefold(),deterministic=True)
    db.create_function('mesh_fold',1,lambda s: unicodedata.normalize('NFKC',s or '').casefold(),deterministic=True)
    q=unicodedata.normalize('NFKC',search.strip()).casefold()
    sql='SELECT m.path,m.size FROM models m LEFT JOIN recent_models r ON r.path=m.path'
    if search_tags:
        clauses=['(instr(mesh_fold(m.path),?)>0 OR EXISTS (SELECT 1 FROM model_tags mt JOIN tags t ON t.id=mt.tag_id WHERE mt.path=m.path AND instr(t.name_key,?)>0))']
        params=[q,q]
    else:
        clauses=['instr(mesh_fold(m.path),?)>0']
        params=[q]
    if scope=='favorites':
        clauses.append('EXISTS (SELECT 1 FROM favorites f WHERE f.path=m.path)')
    elif scope=='recent':
        clauses.append('r.path IS NOT NULL')
    elif scope=='tag':
        clauses.append('EXISTS (SELECT 1 FROM model_tags t WHERE t.path=m.path AND t.tag_id=?)')
        params.append(value)
    if root is not None:
        clauses.append('m.root=?')
        params.append(root)
    low,high=SIZE_RANGES.get(size_range,SIZE_RANGES['any'])
    if low is not None:
        clauses.append('m.size>=?')
        params.append(low)
    if high is not None:
        clauses.append('m.size<?')
        params.append(high)
    direction=' DESC' if descending else ' ASC'
    if sort=='recent':
        order='r.viewed_at IS NULL ASC,r.viewed_at'+direction+',m.path ASC'
    elif sort in ('name','size','modified'):
        column={'name':'mesh_name(m.path)','size':'m.size','modified':'m.mtime'}[sort]
        order=column+direction+',m.path ASC'
    else:
        order='r.viewed_at DESC,m.path' if scope=='recent' else 'm.path'
    return db.execute(sql+' WHERE '+' AND '.join(clauses)+' ORDER BY '+order,params).fetchall()

def library_statistics(db):
    total,size=db.execute('SELECT COUNT(*),COALESCE(SUM(size),0) FROM models').fetchone()
    _,favorites,recent=counts(db)
    return dict(total=total,size=size,favorites=favorites,recent=recent,
                tags=db.execute('SELECT COUNT(*) FROM tags').fetchone()[0],
                locations=db.execute('SELECT COUNT(*) FROM locations').fetchone()[0])

def counts(db):
    return db.execute("""SELECT COUNT(*),
        COALESCE(SUM(EXISTS(SELECT 1 FROM favorites f WHERE f.path=m.path)),0),
        COALESCE(SUM(EXISTS(SELECT 1 FROM recent_models r WHERE r.path=m.path)),0)
        FROM models m""").fetchone()
