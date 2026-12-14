"""Exercise the real application connect() against disposable on-disk databases."""
import os
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import thumbnail_engine as thumbs
import organization as org
import diagnostics


class DatabaseCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.database=self.root/'library.sqlite3'
        self.model=self.root/'sample.stl'
        self.model.write_bytes(b' '*80+struct.pack('<I12fH',1,0,0,1,0,0,0,1,0,0,0,1,0,0))
        self.original=self.model.read_bytes()
        stat=self.model.stat()
        self.job=(str(self.model),stat.st_size,stat.st_mtime)
        self.row=(self.job[0],str(self.root),*self.job[1:])
        self.patch=patch.object(app,'DB',self.database)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def connect(self):
        db=app.connect()
        self.addCleanup(db.close)
        return db

    def legacy_database(self):
        # Exact table definitions from the released v0.1.0 connect().
        with sqlite3.connect(self.database) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS locations(path TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS models(path TEXT PRIMARY KEY, root TEXT NOT NULL, size INTEGER, mtime REAL)')
            db.execute('INSERT INTO locations VALUES(?)',(str(self.root),))
            db.execute('INSERT INTO models VALUES(?,?,?,?)',self.row)
        db.close()

    def check_schema(self,db):
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({'locations','models','thumbnails','thumbnail_requests','favorites','tags',
                         'model_tags','recent_models','scan_issues'}.issubset(tables))
        self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(),('ok',))

    def test_fresh_database(self):
        db=self.connect()
        self.check_schema(db)
        self.assertEqual(org.counts(db),(0,0,0))
        self.assertEqual(thumbs.counts(db),(0,0,0,0,0))
        db.execute('INSERT INTO locations VALUES(?)',(str(self.root),))
        db.execute('INSERT INTO models VALUES(?,?,?,?)',self.row)
        db.commit()
        thumbs.process_one(db,self.job)
        self.assertEqual(thumbs.cached(db,self.job[0])[0],'ready')
        self.assertEqual(self.model.read_bytes(),self.original)

    def test_direct_legacy_migration(self):
        self.legacy_database()
        db=self.connect()
        self.check_schema(db)
        self.assertEqual(db.execute('SELECT * FROM models').fetchall(),[self.row])
        self.assertEqual(db.execute('SELECT * FROM locations').fetchall(),[(str(self.root),)])
        self.assertEqual(thumbs.pending(db),self.job)
        thumbs.process_one(db,self.job)
        self.assertEqual(thumbs.cached(db,self.job[0])[0],'ready')
        self.assertEqual(self.model.read_bytes(),self.original)

    def test_reopen_preserves_metadata_and_thumbnails(self):
        self.legacy_database()
        db=self.connect()
        path=self.job[0]
        org.toggle_favorite(db,path)
        tag=org.create_tag(db,'Migration test')
        org.set_tags(db,path,[tag])
        org.record_view(db,path)
        thumbs.process_one(db,self.job)
        diagnostics.replace_scan_issues(db,str(self.root),[(str(self.root/'missing'),'Test issue')])
        db.commit()
        cached=thumbs.cached(db,path)
        db.close()
        reopened=self.connect()
        self.check_schema(reopened)
        self.assertEqual(reopened.execute('SELECT * FROM models').fetchall(),[self.row])
        self.assertEqual(org.favorite_paths(reopened),{path})
        self.assertEqual(org.assigned_tags(reopened,path),{tag})
        self.assertEqual(org.query_models(reopened,scope='recent'),[(path,self.job[1])])
        self.assertEqual(thumbs.cached(reopened,path),cached)
        self.assertEqual(len(diagnostics.list_issues(reopened,thumbs.RENDER_VERSION)),1)

    def test_legacy_style_rescan_after_upgrade(self):
        self.legacy_database()
        db=self.connect()
        path=self.job[0]
        org.toggle_favorite(db,path)
        tag=org.create_tag(db,'Keep')
        org.set_tags(db,path,[tag])
        thumbs.process_one(db,self.job)
        db.execute('INSERT INTO models VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime=excluded.mtime',self.row)
        db.commit()
        self.assertEqual(thumbs.cached(db,path)[0],'ready')
        db.execute('UPDATE models SET mtime=mtime+1 WHERE path=?',(path,))
        db.commit()
        self.assertIsNone(thumbs.cached(db,path))
        self.assertEqual(org.assigned_tags(db,path),{tag})
        self.assertEqual(org.favorite_paths(db),{path})
        self.assertEqual(self.model.read_bytes(),self.original)

if __name__=='__main__':
    unittest.main()
