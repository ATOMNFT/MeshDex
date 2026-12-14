import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor, QPalette, QIcon
from pathlib import Path
from themes import THEMES, theme_key, apply_theme, stylesheet
from gallery import CardDelegate, PreviewCache
from thumbnail_engine import parent_alive

class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_theme_keys(self):
        self.assertEqual(set(THEMES),{'blue','dark','light'})
        self.assertEqual(theme_key('invalid'),'blue')
        self.assertEqual(theme_key(None),'blue')
    def test_apply_all_themes(self):
        for key,colors in THEMES.items():
            self.assertEqual(apply_theme(self.app,key),colors)
            self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window),QColor(colors['bg']))
            self.assertIn(colors['panel'],stylesheet(key))
        apply_theme(self.app,'blue')
    def test_gallery_theme_default(self):
        delegate=CardDelegate(PreviewCache(None))
        self.assertEqual(delegate.colors,THEMES['blue'])
    def test_icon_is_loadable(self):
        path=Path(__file__).resolve().parents[1]/'assets'/'meshdex.ico'
        self.assertTrue(path.is_file())
        self.assertFalse(QIcon(str(path)).isNull())
    def test_parent_alive(self):
        self.assertTrue(parent_alive(os.getpid()))
        self.assertTrue(parent_alive(None))

if __name__=='__main__':
    unittest.main()
