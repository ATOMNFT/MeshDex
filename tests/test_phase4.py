import sqlite3
import unittest
import organization as org
import thumbnail_engine as thumbs
import diagnostics

class Phase4Tests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE models(path TEXT PRIMARY KEY,root TEXT,size INTEGER,mtime REAL)')
        self.db.execute('CREATE TABLE locations(path TEXT PRIMARY KEY)')
        self.db.execute("INSERT INTO locations VALUES ('a')")
        self.db.executemany('INSERT INTO models VALUES(?,?,?,?)',[
            ('a/z.stl','a',100,3),('b/A.stl','b',1048576,1),('a/m.stl','a',10485760,2)])
        org.migrate(self.db)
        thumbs.migrate(self.db)
        diagnostics.migrate(self.db)
    def tearDown(self):
        self.db.close()
    def paths(self,**kw):
        return [p for p,s in org.query_models(self.db,**kw)]
    def test_sort(self):
        self.assertEqual(self.paths(sort='name'),['b/A.stl','a/m.stl','a/z.stl'])
        self.assertEqual(self.paths(sort='size',descending=True),['a/m.stl','b/A.stl','a/z.stl'])
        self.assertEqual(self.paths(sort='modified'),['b/A.stl','a/m.stl','a/z.stl'])
    def test_recent_sort(self):
        org.record_view(self.db,'a/z.stl',2)
        org.record_view(self.db,'a/m.stl',1)
        self.assertEqual(self.paths(sort='recent',descending=True),['a/z.stl','a/m.stl','b/A.stl'])
    def test_size_boundaries(self):
        self.assertEqual(self.paths(size_range='small'),['a/z.stl'])
        self.assertEqual(self.paths(size_range='medium'),['b/A.stl'])
        self.assertEqual(self.paths(size_range='large'),['a/m.stl'])
    def test_search_tags_and_filter(self):
        tag=org.create_tag(self.db,'Electronics')
        org.set_tags(self.db,'a/z.stl',[tag])
        self.assertEqual(self.paths(search='ELECTRON',search_tags=True,root='a'),['a/z.stl'])
        self.assertEqual(self.paths(search='ELECTRON',search_tags=False),[])
        self.assertEqual(self.paths(search='ELECTRON',search_tags=True,size_range='large'),[])
    def test_statistics(self):
        self.assertEqual(org.library_statistics(self.db)['size'],11534436)
        self.assertEqual(org.library_statistics(self.db)['locations'],1)
    def test_cache_actions(self):
        thumbs.save(self.db,('a/z.stl',100,3),'ready',b'abc')
        thumbs.save(self.db,('b/A.stl',1048576,1),'error',error='bad')
        org.toggle_favorite(self.db,'a/z.stl')
        self.assertEqual(thumbs.cache_bytes(self.db),3)
        self.assertEqual(thumbs.manage_cache(self.db,'retry'),1)
        self.assertEqual(thumbs.cache_bytes(self.db),3)
        self.assertEqual(thumbs.manage_cache(self.db,'clear'),1)
        self.assertEqual(thumbs.cache_bytes(self.db),0)
        self.assertEqual(org.counts(self.db),(3,1,0))
    def test_diagnostics_distinguish_failures(self):
        diagnostics.replace_scan_issues(self.db,'a',[('a/missing','Access denied')])
        thumbs.save(self.db,('a/z.stl',100,3),'error',error='Malformed STL')
        rows=diagnostics.list_issues(self.db,thumbs.RENDER_VERSION)
        self.assertEqual([x[0] for x in rows],['Scan access','Thumbnail rejected'])
        self.assertEqual(rows[1][3],'Malformed STL')
        self.assertEqual(org.counts(self.db)[0],3)
    def test_scan_issue_lifecycle(self):
        diagnostics.replace_scan_issues(self.db,'a',[('a/x','denied')])
        diagnostics.replace_scan_issues(self.db,'a',[('a/y','missing')],complete=False)
        self.assertEqual(len(diagnostics.list_issues(self.db,1)),2)
        diagnostics.replace_scan_issues(self.db,'a',[])
        self.assertEqual(diagnostics.list_issues(self.db,1),[])
        diagnostics.replace_scan_issues(self.db,'a',[('a/x','denied')])
        self.db.execute("DELETE FROM locations WHERE path='a'")
        self.assertEqual(diagnostics.list_issues(self.db,1),[])
    def test_stale_thumbnail_not_reported(self):
        thumbs.save(self.db,('a/z.stl',100,3),'error',error='bad')
        self.db.execute("UPDATE models SET mtime=4 WHERE path='a/z.stl'")
        self.assertEqual(diagnostics.list_issues(self.db,1),[])

if __name__=='__main__':
    unittest.main()
