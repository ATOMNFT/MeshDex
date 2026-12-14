import io
import os
import sqlite3
import unittest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication, QListView
from PySide6.QtCore import Qt
from PIL import Image
from gallery import (GalleryModel, PreviewCache, CardDelegate, configure_view,
                     PATH_ROLE, SIZE_ROLE, thumbnail_size, view_mode)

class GalleryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_model_roles_and_lookup(self):
        model = GalleryModel()
        model.replace([('folder/a.stl',1024),('folder/b.stl',2048)])
        idx = model.index_for('folder/b.stl')
        self.assertEqual(idx.row(),1)
        self.assertEqual(idx.data(PATH_ROLE),'folder/b.stl')
        self.assertEqual(idx.data(SIZE_ROLE),2048)
        self.assertEqual(idx.data(Qt.ItemDataRole.DisplayRole),'b.stl')
        self.assertEqual(model.rowCount(),2)
        model.replace([])
        self.assertFalse(model.index_for('folder/b.stl').isValid())
        self.assertEqual(model.rowCount(),0)

    def test_settings_validation(self):
        self.assertEqual(thumbnail_size('oops'),144)
        self.assertEqual(thumbnail_size(999),224)
        self.assertEqual(thumbnail_size(0),96)
        self.assertEqual(view_mode('list'),'list')
        self.assertEqual(view_mode('invalid'),'grid')

    def test_cache_limit_and_lru(self):
        clock = lambda: 0
        cache = PreviewCache(None,limit=2,clock=clock,loader=lambda db,path:None)
        cache.get('a')
        cache.get('b')
        cache.get('a')
        cache.get('c')
        self.assertEqual(list(cache.entries),['a','c'])
        cache.clear()
        self.assertEqual(len(cache.entries),0)

    def test_pending_refresh_and_ready_reuse(self):
        now = [0.]
        calls = []
        buffer = io.BytesIO()
        Image.new('RGB',(256,256),'blue').save(buffer,format='WEBP')
        image = buffer.getvalue()
        def loader(db,path):
            calls.append(path)
            return None if len(calls)==1 else ('ready',image,None)
        cache = PreviewCache(None,clock=lambda:now[0],loader=loader)
        self.assertEqual(cache.get('a'),('queued',None))
        cache.get('a')
        self.assertEqual(len(calls),1)
        now[0]=3
        status,pix=cache.get('a')
        self.assertEqual(status,'ready')
        self.assertFalse(pix.isNull())
        now[0]=100
        cache.get('a')
        self.assertEqual(len(calls),2)

    def test_error_and_busy_placeholders(self):
        def loader(db,path):
            if path=='busy':
                raise sqlite3.OperationalError('busy')
            return ('error',None,'bad STL')
        cache=PreviewCache(None,loader=loader)
        self.assertEqual(cache.get('busy'),('queued',None))
        self.assertEqual(cache.get('bad'),('error',None))
        self.assertNotIn('busy',cache.entries)

    def test_view_geometry(self):
        view=QListView()
        delegate=CardDelegate(PreviewCache(None),144,view)
        configure_view(view,delegate)
        self.assertEqual(view.gridSize().width(),168)
        self.assertEqual(view.gridSize().height(),208)
        self.assertTrue(view.uniformItemSizes())
        view.close()

if __name__=='__main__':
    unittest.main()
