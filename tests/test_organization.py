import sqlite3
import unittest
import organization as org

class OrganizationTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE models(path TEXT PRIMARY KEY,root TEXT,size INTEGER,mtime REAL)')
        self.db.executemany('INSERT INTO models VALUES(?,?,?,?)',[
            ('a/gear.stl','a',100,1),('b/gear.stl','b',200,1),('a/case.stl','a',300,1)])
        org.migrate(self.db)
    def tearDown(self):
        self.db.close()
    def test_migration(self):
        org.migrate(self.db)
        self.assertEqual(org.counts(self.db),(3,0,0))
    def test_favorites(self):
        self.assertTrue(org.toggle_favorite(self.db,'a/gear.stl'))
        self.assertEqual(org.query_models(self.db,scope='favorites'),[('a/gear.stl',100)])
        self.assertFalse(org.toggle_favorite(self.db,'a/gear.stl'))
        self.assertFalse(org.toggle_favorite(self.db,'missing'))
    def test_tags_case_and_multiple(self):
        a=org.create_tag(self.db,' ESP32 ')
        self.assertEqual(a,org.create_tag(self.db,'esp32'))
        b=org.create_tag(self.db,'Print')
        org.set_tags(self.db,'a/gear.stl',[a,b,999])
        self.assertEqual(org.assigned_tags(self.db,'a/gear.stl'),{a,b})
        self.assertEqual(org.query_models(self.db,scope='tag',value=b),[('a/gear.stl',100)])
        org.set_tags(self.db,'a/gear.stl',[b])
        self.assertEqual(org.assigned_tags(self.db,'a/gear.stl'),{b})
    def test_rename_delete(self):
        a=org.create_tag(self.db,'Old')
        org.set_tags(self.db,'a/gear.stl',[a])
        org.rename_tag(self.db,a,'New')
        self.assertEqual(org.tags(self.db),[(a,'New',1)])
        org.delete_tag(self.db,a)
        self.assertEqual(org.assigned_tags(self.db,'a/gear.stl'),set())
    def test_invalid_names(self):
        for name in ('','  ','x'*49,'a\nb'):
            with self.assertRaises(ValueError): org.create_tag(self.db,name)
    def test_recent(self):
        org.record_view(self.db,'a/gear.stl',1)
        org.record_view(self.db,'b/gear.stl',2)
        org.record_view(self.db,'a/gear.stl',3)
        self.assertEqual(org.query_models(self.db,scope='recent'),[('a/gear.stl',100),('b/gear.stl',200)])
        org.clear_history(self.db)
        self.assertEqual(org.query_models(self.db,scope='recent'),[])
    def test_recent_cap(self):
        for i in range(105):
            path=f'p{i}'
            self.db.execute('INSERT INTO models VALUES(?,?,?,?)',(path,'a',1,1))
            org.record_view(self.db,path,i)
        self.assertEqual(len(org.query_models(self.db,scope='recent')),100)
    def test_combined_filters(self):
        org.toggle_favorite(self.db,'a/gear.stl')
        org.toggle_favorite(self.db,'b/gear.stl')
        self.assertEqual(org.query_models(self.db,'gear','favorites',root='b'),[('b/gear.stl',200)])
        self.assertEqual(org.query_models(self.db,"' OR 1=1 --"),[])
    def test_delete_cleanup_and_rescan(self):
        p='a/gear.stl'
        org.toggle_favorite(self.db,p)
        tag=org.create_tag(self.db,'Keep')
        org.set_tags(self.db,p,[tag])
        org.record_view(self.db,p)
        self.db.execute('UPDATE models SET mtime=2 WHERE path=?',(p,))
        self.assertIn(p,org.favorite_paths(self.db))
        self.db.execute('DELETE FROM models WHERE path=?',(p,))
        self.assertNotIn(p,org.favorite_paths(self.db))
        self.assertEqual(org.assigned_tags(self.db,p),set())
        self.assertEqual(org.counts(self.db),(2,0,0))
        self.assertEqual(org.tags(self.db),[(tag,'Keep',0)])

if __name__=='__main__':
    unittest.main()
