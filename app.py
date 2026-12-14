"""MeshDex v0.2.0 — local, read-only STL library."""
import os
import sys
import sqlite3
import subprocess
import threading
import struct
from pathlib import Path
import thumbnail_engine as thumbs
import organization as org
import diagnostics

# Worker dispatch precedes Qt/VTK imports, including in frozen builds.
if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--thumbnail-worker":
    thumbs.worker_loop(sys.argv[2],int(sys.argv[3]))
    sys.exit(0)
from PySide6.QtCore import Qt, QThread, Signal, QSettings, QTimer, QProcess, QItemSelectionModel
from PySide6.QtGui import QPixmap, QIcon
from themes import THEMES, theme_key, apply_theme
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QFileDialog, QListWidget, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter, QMessageBox,
    QAbstractItemView, QProgressBar, QListView, QStackedWidget, QSlider, QButtonGroup, QComboBox, QInputDialog, QMenu, QDialog, QDialogButtonBox, QListWidgetItem, QCheckBox, QFormLayout, QPlainTextEdit)
from gallery import (GalleryModel, PreviewCache, CardDelegate, configure_view,
                     PATH_ROLE, thumbnail_size, view_mode, MIN_SIZE, MAX_SIZE)
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkRenderingCore import vtkRenderer, vtkActor, vtkPolyDataMapper
from vtkmodules.vtkIOGeometry import vtkSTLReader
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
import vtkmodules.vtkRenderingOpenGL2

VERSION = '0.2.0'
DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'STLVault'
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'library.sqlite3'
ICON = Path(__file__).resolve().parent / 'assets' / 'meshdex.ico'


def connect():
    db = sqlite3.connect(DB, timeout=15)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS locations(path TEXT PRIMARY KEY)')
    db.execute('CREATE TABLE IF NOT EXISTS models(path TEXT PRIMARY KEY, root TEXT NOT NULL, size INTEGER, mtime REAL)')
    thumbs.migrate(db)
    org.migrate(db)
    diagnostics.migrate(db)
    db.commit()
    return db


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def validate_stl(path):
    """Check binary length; defer ambiguous ASCII files to VTK."""
    with open(path, 'rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        header = stream.read(512)
    if not header or not header.strip():
        raise ValueError('Empty STL file.')
    if size >= 84:
        count = struct.unpack_from('<I', header, 80)[0]
        expected = 84 + 50 * count
        if size == expected:
            if not count: raise ValueError('STL contains no triangles.')
            return
    # ASCII STL normally starts with solid; binary headers can too.
    ascii_candidate = header.lstrip().lower().startswith(b'solid') and all(
        c in (9, 10, 13) or 32 <= c <= 126 or c >= 128 for c in header)
    if ascii_candidate:
        return
    if size < 84:
        raise ValueError('STL is too short or has an invalid header.')
    raise ValueError(f'Binary STL length mismatch: expected {expected:,} bytes, found {size:,}. The file may be truncated or incorrectly exported.')


class Scanner(QThread):
    progress = Signal(str, int)
    completed = Signal(str)
    def __init__(self, roots):
        super().__init__(); self.roots = roots; self.stop = threading.Event()
    def run(self):
        count = errors = 0
        try:
            with connect() as db:
                for root in self.roots:
                    if self.stop.is_set(): break
                    if not os.path.isdir(root):
                        diagnostics.replace_scan_issues(db,root,[(root,'Location unavailable or not a directory')]); db.commit()
                        errors += 1; continue
                    seen = set(); failed = []
                    for folder, dirs, files in os.walk(root, followlinks=False, onerror=failed.append):
                        if self.stop.is_set(): break
                        # Avoid junction loops and other redirected directories.
                        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(folder,d)) and not (getattr(os.path, 'isjunction', lambda _: False)(os.path.join(folder,d)))]
                        for name in files:
                            if self.stop.is_set(): break
                            if not name.lower().endswith('.stl'): continue
                            path = norm(os.path.join(folder, name))
                            try:
                                stat = os.stat(path); seen.add(path)
                                db.execute('INSERT INTO models VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime=excluded.mtime', (path,root,stat.st_size,stat.st_mtime))
                                count += 1
                                if count % 100 == 0:
                                    db.commit(); self.progress.emit(folder,count)
                            except OSError as e:
                                if not e.filename: e.filename=path
                                failed.append(e)
                    # Never remove entries after an incomplete or inaccessible scan.
                    if not failed and not self.stop.is_set():
                        old = db.execute('SELECT path FROM models WHERE root=?',(root,)).fetchall()
                        db.executemany('DELETE FROM models WHERE path=?', ((p,) for (p,) in old if p not in seen))
                    diagnostics.replace_scan_issues(db,root,[(getattr(e,'filename',None) or root,str(e)) for e in failed],complete=not self.stop.is_set())
                    errors += len(failed); db.commit()
            self.completed.emit(f"{'Canceled' if self.stop.is_set() else 'Scan complete'} · {count:,} STL files found · {errors} access issues")
        except Exception as e: self.completed.emit(f'Scan failed: {e}')


class Window(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('MeshDex · v'+VERSION); self.resize(1360,800)
        self.db = connect(); self.settings = QSettings('ATOMNFT','STLVault'); self.worker = None; self.path = None; self.actor = None
        root = QWidget(); self.setCentralWidget(root); layout = QVBoxLayout(root)
        self.setWindowIcon(QIcon(str(ICON)))
        self.theme_name=theme_key(self.settings.value('appearance/theme','blue'))
        top = QHBoxLayout()
        self.brand_icon=QLabel()
        self.brand_icon.setPixmap(QIcon(str(ICON)).pixmap(30,30))
        top.addWidget(self.brand_icon)
        self.brand=QLabel()
        self.brand.setStyleSheet('font-size:25px;font-weight:700')
        top.addWidget(self.brand)
        top.addStretch()
        top.addWidget(QLabel('Theme'))
        self.theme_box=QComboBox()
        for key,colors in THEMES.items():
            self.theme_box.addItem(colors['label'],key)
        self.theme_box.setCurrentIndex(self.theme_box.findData(self.theme_name))
        self.theme_box.currentIndexChanged.connect(self.change_theme)
        top.addWidget(self.theme_box)
        self.configure = QPushButton('Slicer settings'); self.configure.clicked.connect(self.choose_slicer); top.addWidget(self.configure); layout.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal); layout.addWidget(split,1)
        left = QWidget(); l = QVBoxLayout(left); self.setup_organization(l); l.addWidget(QLabel('SCAN LOCATIONS')); self.locations = QListWidget(); l.addWidget(self.locations)
        self.add = QPushButton('+ Add folder'); self.add.clicked.connect(self.add_location); l.addWidget(self.add)
        self.remove = QPushButton('Remove selected'); self.remove.clicked.connect(self.remove_location); l.addWidget(self.remove)
        self.scan = QPushButton('Scan all locations'); self.scan.clicked.connect(self.start_scan); l.addWidget(self.scan)
        self.cancel = QPushButton('Cancel scan'); self.cancel.setEnabled(False); self.cancel.clicked.connect(self.cancel_scan); l.addWidget(self.cancel); split.addWidget(left)
        middle = QWidget(); m = QVBoxLayout(middle); self.search = QLineEdit(); self.search.setPlaceholderText('Search file names or paths…'); m.addWidget(self.search)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(180); self.timer.timeout.connect(self.refresh); self.search.textChanged.connect(lambda _: self.timer.start())
        self.table = QTableWidget(0,3); self.table.setHorizontalHeaderLabels(['Model','Size','Location']); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.verticalHeader().hide(); self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch); self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch); self.table.itemSelectionChanged.connect(self.select_model); self.setup_gallery(m); self.setup_context_menus(); split.addWidget(middle)
        right = QWidget(); r = QVBoxLayout(right); self.model = QLabel('Select a model'); self.model.setWordWrap(True); r.addWidget(self.model)
        self.vtk = QVTKRenderWindowInteractor(right); r.addWidget(self.vtk,1); self.renderer = vtkRenderer(); self.renderer.SetBackground(0.075,0.095,0.13); self.vtk.GetRenderWindow().AddRenderer(self.renderer); self.vtk.SetInteractorStyle(vtkInteractorStyleTrackballCamera()); self.vtk.Initialize()
        controls = QHBoxLayout(); reset = QPushButton('Reset view'); reset.clicked.connect(self.reset_view); controls.addWidget(reset); self.wire = QPushButton('Wireframe'); self.wire.setCheckable(True); self.wire.toggled.connect(self.wireframe); controls.addWidget(self.wire); r.addLayout(controls)
        self.favorite_button=QPushButton('☆ Favorite'); self.favorite_button.setEnabled(False); self.favorite_button.clicked.connect(lambda: self.toggle_favorite(self.path)); r.addWidget(self.favorite_button)
        self.tags_button=QPushButton('Edit model tags'); self.tags_button.setEnabled(False); self.tags_button.clicked.connect(lambda: self.edit_model_tags(self.path)); r.addWidget(self.tags_button)
        self.details = QLabel(''); self.details.setWordWrap(True); r.addWidget(self.details)
        self.open = QPushButton('Open in Slicer'); self.open.setObjectName('primary'); self.open.setEnabled(False); self.open.clicked.connect(self.open_slicer); r.addWidget(self.open)
        self.reveal = QPushButton('Show in Explorer'); self.reveal.setEnabled(False); self.reveal.clicked.connect(self.show_file); r.addWidget(self.reveal); split.addWidget(right); split.setSizes([230,540,570])
        self.status = QLabel('Ready'); layout.addWidget(self.status); self.busy = QProgressBar(); self.busy.setRange(0,0); self.busy.hide(); layout.addWidget(self.busy)
        self.setup_thumbnail_engine(m)
        self.change_theme()
        self.load_locations(); self.restore_library_filters(); self.refresh()
        QTimer.singleShot(0,self.start_thumbnail_worker)
    def change_theme(self,*_):
        self.theme_name=theme_key(self.theme_box.currentData())
        colors=apply_theme(QApplication.instance(),self.theme_name)
        self.settings.setValue('appearance/theme',self.theme_name)
        self.brand.setText(f'Mesh<span style="color:{colors["accent"]}">Dex</span>')
        self.gallery_delegate.colors=colors
        self.thumb_image.setStyleSheet(f'background:{colors["preview"]};color:#c1ccda;border:1px solid {colors["border"]};border-radius:5px')
        self.renderer.SetBackground(*colors['viewer'])
        self.gallery.viewport().update()
        self.vtk.GetRenderWindow().Render()

    def setup_organization(self, layout):
        self.scope = 'all'
        self.scope_value = None
        layout.addWidget(QLabel('LIBRARY'))
        self.nav = QListWidget()
        self.nav.setMaximumHeight(108)
        for label,scope in [('All Models','all'),('Favorites','favorites'),('Recently Viewed','recent')]:
            item=QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole,scope)
            self.nav.addItem(item)
        self.nav.setCurrentRow(0)
        self.nav.currentItemChanged.connect(self.navigate_library)
        layout.addWidget(self.nav)
        clear=QPushButton('Clear recent history')
        clear.clicked.connect(self.clear_recent)
        layout.addWidget(clear)
        layout.addWidget(QLabel('TAGS'))
        self.tag_list=QListWidget()
        self.tag_list.setMaximumHeight(150)
        self.tag_list.itemClicked.connect(self.navigate_tag)
        self.tag_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tag_list.customContextMenuRequested.connect(self.tag_menu)
        layout.addWidget(self.tag_list)
        new=QPushButton('+ New tag')
        new.clicked.connect(self.new_tag)
        layout.addWidget(new)
        layout.addWidget(QLabel('FILTER LOCATION'))
        self.root_filter=QComboBox()
        self.root_filter.addItem('All locations',None)
        self.root_filter.currentIndexChanged.connect(self.filters_changed)
        layout.addWidget(self.root_filter)

    def navigate_library(self,item,previous):
        if item is None:
            return
        self.scope=item.data(Qt.ItemDataRole.UserRole)
        self.scope_value=None
        self.tag_list.clearSelection()
        self.refresh()

    def navigate_tag(self,item):
        self.scope='tag'
        self.scope_value=item.data(Qt.ItemDataRole.UserRole)
        self.nav.blockSignals(True)
        self.nav.clearSelection()
        self.nav.setCurrentRow(-1)
        self.nav.blockSignals(False)
        self.refresh()

    def update_organization(self):
        total,favorites,recent=org.counts(self.db)
        for i,(label,n) in enumerate(zip(('All Models','Favorites','Recently Viewed'),(total,favorites,recent))):
            self.nav.item(i).setText(f'{label} ({n:,})')
        self.favorite_paths=org.favorite_paths(self.db)
        self.gallery_model.set_favorites(self.favorite_paths)
        self.tag_list.blockSignals(True)
        self.tag_list.clear()
        for tag_id,name,n in org.tags(self.db):
            item=QListWidgetItem(f'{name} ({n:,})')
            item.setData(Qt.ItemDataRole.UserRole,tag_id)
            item.setToolTip(name)
            self.tag_list.addItem(item)
            if self.scope=='tag' and self.scope_value==tag_id:
                self.tag_list.setCurrentItem(item)
        self.tag_list.blockSignals(False)
        if self.scope=='tag' and self.tag_list.currentItem() is None:
            self.scope='all'
            self.scope_value=None
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(0)
            self.nav.blockSignals(False)
        self.update_model_actions()

    def update_model_actions(self):
        path=self.path
        enabled=bool(path and self.db.execute('SELECT 1 FROM models WHERE path=?',(path,)).fetchone())
        self.favorite_button.setEnabled(enabled)
        self.tags_button.setEnabled(enabled)
        self.favorite_button.setText('★ Remove favorite' if path in getattr(self,'favorite_paths',set()) else '☆ Add favorite')
        if enabled:
            names=[name for i,name,_ in org.tags(self.db) if i in org.assigned_tags(self.db,path)]
            self.tags_button.setText('Tags: '+', '.join(names) if names else 'Edit model tags')
            self.tags_button.setToolTip(', '.join(names) if names else 'Assign custom tags')
        else:
            self.tags_button.setText('Edit model tags')
            self.tags_button.setToolTip('')

    def organization_write(self, operation):
        try:
            self.db.execute('PRAGMA busy_timeout=150')
            operation()
            return True
        except (sqlite3.Error,ValueError) as exc:
            self.db.rollback()
            QMessageBox.warning(self,'Library organization',str(exc))
            return False
        finally:
            self.db.execute('PRAGMA busy_timeout=15000')

    def new_tag(self):
        name,ok=QInputDialog.getText(self,'New tag','Tag name:')
        if ok and self.organization_write(lambda: org.create_tag(self.db,name)):
            self.update_organization()

    def tag_menu(self,pos):
        item=self.tag_list.itemAt(pos)
        if not item:
            return
        tag_id=item.data(Qt.ItemDataRole.UserRole)
        name=item.toolTip()
        menu=QMenu(self)
        rename=menu.addAction('Rename tag')
        remove=menu.addAction('Delete tag')
        chosen=menu.exec(self.tag_list.viewport().mapToGlobal(pos))
        if chosen==rename:
            value,ok=QInputDialog.getText(self,'Rename tag','Tag name:',text=name)
            if ok and self.organization_write(lambda: org.rename_tag(self.db,tag_id,value)):
                self.update_organization()
        elif chosen==remove:
            if QMessageBox.question(self,'Delete tag',f'Delete "{name}" from all models? STL files are unchanged.')==QMessageBox.StandardButton.Yes:
                if self.organization_write(lambda: org.delete_tag(self.db,tag_id)):
                    self.refresh()

    def edit_model_tags(self,path):
        if not path:
            return
        dialog=QDialog(self)
        dialog.setWindowTitle('Model tags')
        layout=QVBoxLayout(dialog)
        layout.addWidget(QLabel(os.path.basename(path)))
        items=QListWidget()
        layout.addWidget(items)
        checked=org.assigned_tags(self.db,path)
        def append_tags(selected):
            items.clear()
            for tag_id,name,_ in org.tags(self.db):
                item=QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole,tag_id)
                item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if tag_id in selected else Qt.CheckState.Unchecked)
                items.addItem(item)
        def selected_ids():
            return {items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count())
                    if items.item(i).checkState()==Qt.CheckState.Checked}
        def add_tag():
            name,ok=QInputDialog.getText(dialog,'New tag','Tag name:')
            if ok:
                selected=selected_ids()
                try:
                    selected.add(org.create_tag(self.db,name))
                    append_tags(selected)
                except (ValueError,sqlite3.Error) as exc:
                    QMessageBox.warning(dialog,'New tag',str(exc))
        append_tags(checked)
        new=QPushButton('+ New tag')
        new.clicked.connect(add_tag)
        layout.addWidget(new)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(360,360)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            if self.organization_write(lambda: org.set_tags(self.db,path,selected_ids())):
                self.refresh(reload_selection=False)
        else:
            self.update_organization()

    def toggle_favorite(self,path):
        if path and self.organization_write(lambda: org.toggle_favorite(self.db,path)):
            if self.scope=='favorites':
                self.refresh(reload_selection=False)
            else:
                self.update_organization()
                self.update_list_stars()
                self.gallery.viewport().update()

    def clear_recent(self):
        if QMessageBox.question(self,'Clear history','Clear recently viewed models? Favorites and tags are unchanged.')==QMessageBox.StandardButton.Yes:
            if self.organization_write(lambda: org.clear_history(self.db)):
                self.refresh(reload_selection=False)

    def update_list_stars(self):
        for path,row in self.table_positions.items():
            item=self.table.item(row,0)
            if item:
                item.setText(('★ ' if path in self.favorite_paths else '')+os.path.basename(path))

    def setup_context_menus(self):
        for view in (self.gallery,self.table):
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(lambda pos,v=view: self.model_menu(v,pos))
        self.gallery_delegate.favoriteRequested.connect(self.toggle_favorite)

    def model_menu(self,view,pos):
        idx=view.indexAt(pos)
        if not idx.isValid():
            return
        path=idx.data(PATH_ROLE if view is self.gallery else Qt.ItemDataRole.UserRole)
        if not path:
            return
        menu=QMenu(self)
        favorite=menu.addAction('Remove favorite' if path in self.favorite_paths else 'Add favorite')
        tags=menu.addAction('Edit tags…')
        preview=menu.addAction('Preview model')
        explorer=menu.addAction('Show in Explorer')
        slicer=menu.addAction('Open in Slicer')
        explorer.setEnabled(os.path.isfile(path))
        slicer.setEnabled(os.path.isfile(path))
        chosen=menu.exec(view.viewport().mapToGlobal(pos))
        if chosen==favorite:
            self.toggle_favorite(path)
        elif chosen==tags:
            self.edit_model_tags(path)
        elif chosen in (preview,explorer,slicer):
            self.sync_library_selection(path)
            if path!=self.path:
                self.load_model(path)
            if chosen==explorer and self.reveal.isEnabled():
                self.show_file()
            elif chosen==slicer and self.open.isEnabled():
                self.open_slicer()

    def setup_gallery(self, layout):
        self.syncing_selection = False
        self.table_positions = {}
        self.gallery_mode = view_mode(self.settings.value('library/view','grid'))
        size = thumbnail_size(self.settings.value('library/thumb_size',144))
        toolbar = QHBoxLayout()
        self.grid_button = QPushButton('Grid')
        self.list_button = QPushButton('List')
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        for button, mode in ((self.grid_button,'grid'),(self.list_button,'list')):
            button.setCheckable(True)
            self.view_group.addButton(button)
            button.clicked.connect(lambda checked, selected=mode: self.set_library_view(selected))
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        self.size_label = QLabel(f'{size} px')
        self.size_label.setToolTip('Gallery thumbnail size')
        toolbar.addWidget(self.size_label)
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(MIN_SIZE,MAX_SIZE)
        self.size_slider.setSingleStep(16)
        self.size_slider.setPageStep(32)
        self.size_slider.setFixedWidth(110)
        self.size_slider.setValue(size)
        self.size_slider.setToolTip('Adjust thumbnail size')
        self.size_slider.setAccessibleName('Thumbnail size')
        toolbar.addWidget(self.size_slider)
        layout.addLayout(toolbar)
        filters=QHBoxLayout()
        self.sort_box=QComboBox()
        for label,key in [('Default','default'),('Name','name'),('File size','size'),('Modified','modified'),('Last viewed','recent')]:
            self.sort_box.addItem(label,key)
        self.sort_box.setToolTip('Sort models')
        filters.addWidget(self.sort_box,1)
        self.sort_direction=QPushButton('Ascending')
        self.sort_direction.setCheckable(True)
        filters.addWidget(self.sort_direction)
        self.size_filter=QComboBox()
        for label,key in [('Any size','any'),('Under 1 MiB','small'),('1–<10 MiB','medium'),('10 MiB and up','large')]:
            self.size_filter.addItem(label,key)
        filters.addWidget(self.size_filter,1)
        layout.addLayout(filters)
        extra=QHBoxLayout()
        self.search_tags=QCheckBox('Search tags too')
        self.search_tags.setChecked(True)
        extra.addWidget(self.search_tags)
        extra.addStretch()
        reset=QPushButton('Reset filters')
        reset.clicked.connect(self.reset_filters)
        extra.addWidget(reset)
        stats=QPushButton('Statistics')
        stats.clicked.connect(self.show_statistics)
        extra.addWidget(stats)
        layout.addLayout(extra)
        for widget in (self.sort_box,self.size_filter):
            widget.currentIndexChanged.connect(self.filters_changed)
        self.sort_direction.toggled.connect(self.filters_changed)
        self.search_tags.toggled.connect(self.filters_changed)
        self.library_stack = QStackedWidget()
        self.gallery = QListView()
        self.gallery.setObjectName('gallery')
        self.gallery.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.gallery.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.gallery.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.gallery.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.gallery_model = GalleryModel(self.gallery)
        self.gallery.setModel(self.gallery_model)
        # Dedicated read connection prevents a busy scanner from blocking painting.
        self.gallery_db = sqlite3.connect(DB,timeout=.02)
        self.gallery_cache = PreviewCache(self.gallery_db)
        self.gallery_delegate = CardDelegate(self.gallery_cache,size,self.gallery)
        configure_view(self.gallery,self.gallery_delegate)
        self.gallery.selectionModel().currentChanged.connect(self.gallery_selected)
        self.library_stack.addWidget(self.gallery)
        self.library_stack.addWidget(self.table)
        layout.addWidget(self.library_stack,1)
        self.size_slider.valueChanged.connect(self.change_thumbnail_size)
        self.set_library_view(self.gallery_mode)

    def restore_library_filters(self):
        controls=(self.sort_box,self.size_filter,self.sort_direction,self.search_tags,self.root_filter)
        for widget in controls: widget.blockSignals(True)
        try:
            self.sort_box.setCurrentIndex(max(0,self.sort_box.findData(self.settings.value('library/sort','default'))))
            self.size_filter.setCurrentIndex(max(0,self.size_filter.findData(self.settings.value('library/size_filter','any'))))
            self.sort_direction.setChecked(self.settings.value('library/descending',False,type=bool))
            self.search_tags.setChecked(self.settings.value('library/search_tags',True,type=bool))
            self.root_filter.setCurrentIndex(max(0,self.root_filter.findData(self.settings.value('library/root',''))))
        finally:
            for widget in controls: widget.blockSignals(False)
        self.update_filter_controls()

    def update_filter_controls(self):
        self.sort_direction.setText('Descending' if self.sort_direction.isChecked() else 'Ascending')
        self.sort_direction.setEnabled(self.sort_box.currentData()!='default')

    def filters_changed(self,*_):
        self.update_filter_controls()
        self.settings.setValue('library/sort',self.sort_box.currentData())
        self.settings.setValue('library/size_filter',self.size_filter.currentData())
        self.settings.setValue('library/descending',self.sort_direction.isChecked())
        self.settings.setValue('library/search_tags',self.search_tags.isChecked())
        self.settings.setValue('library/root',self.root_filter.currentData() or '')
        self.refresh(reload_selection=False)

    def reset_filters(self):
        controls=(self.sort_box,self.size_filter,self.sort_direction,self.search_tags,self.root_filter,self.nav,self.search)
        for widget in controls: widget.blockSignals(True)
        try:
            self.timer.stop()
            self.search.clear()
            self.scope='all'
            self.scope_value=None
            self.nav.setCurrentRow(0)
            self.tag_list.clearSelection()
            self.root_filter.setCurrentIndex(0)
            self.sort_box.setCurrentIndex(0)
            self.size_filter.setCurrentIndex(0)
            self.sort_direction.setChecked(False)
            self.search_tags.setChecked(True)
        finally:
            for widget in controls: widget.blockSignals(False)
        self.filters_changed()

    @staticmethod
    def format_bytes(value):
        for unit in ('B','KiB','MiB','GiB','TiB'):
            if value<1024 or unit=='TiB':
                return f'{value:,.0f} {unit}' if unit=='B' else f'{value:,.2f} {unit}'
            value/=1024

    def show_statistics(self):
        dialog=QDialog(self)
        dialog.setWindowTitle('MeshDex · Library statistics')
        layout=QVBoxLayout(dialog)
        form=QFormLayout()
        labels={}
        for key,label in [('total','Total indexed models'),('size','Indexed model size'),('favorites','Favorites'),('tags','Custom tags'),('recent','Recently viewed'),('locations','Scan locations'),('ready','Cached thumbnails'),('pending','Queued thumbnails'),('failed','Rejected thumbnails'),('retry','Retrying thumbnails'),('bytes','Encoded thumbnail data'),('scan','Scan access issues')]:
            labels[key]=QLabel('…')
            form.addRow(label,labels[key])
        layout.addLayout(form)
        note=QLabel('Cache size measures encoded images, not the allocated SQLite database file.')
        note.setWordWrap(True)
        layout.addWidget(note)
        def update():
            try:
                stats=org.library_statistics(self.db)
                _,ready,failed,retry,pending=thumbs.counts(self.db)
                stats.update(ready=ready,failed=failed,retry=retry,pending=pending,bytes=thumbs.cache_bytes(self.db),
                             scan=self.db.execute('SELECT COUNT(*) FROM scan_issues').fetchone()[0])
                for key,label in labels.items():
                    label.setText(self.format_bytes(stats[key]) if key in ('size','bytes') else f'{stats[key]:,}')
            except sqlite3.OperationalError:
                pass
        for title,action,restart in [('Clear cache (pause generation)','clear',False),('Rebuild cache','clear',True),('Retry failed thumbnails','retry',True)]:
            button=QPushButton(title)
            def invoke(checked=False,a=action,r=restart):
                self.cache_action(a,r)
                update()
            button.clicked.connect(invoke)
            layout.addWidget(button)
        issues=QPushButton('View scan and rejection details')
        issues.clicked.connect(self.show_issues)
        layout.addWidget(issues)
        close=QPushButton('Close')
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        timer=QTimer(dialog)
        timer.setInterval(2000)
        timer.timeout.connect(update)
        update()
        timer.start()
        dialog.resize(440,540)
        dialog.exec()
        timer.stop()

    def cache_action(self,action,restart):
        if action=='clear':
            title='Rebuild cache' if restart else 'Clear cache'
            message='Delete generated thumbnails only? Indexed models, tags, favorites and original files remain unchanged.'
            if QMessageBox.question(self,title,message)!=QMessageBox.StandardButton.Yes:
                return
        was_running=self.thumb_process.state()!=QProcess.ProcessState.NotRunning
        self.thumb_paused=True
        self.stop_thumbnail_worker()
        if self.thumb_process.state()!=QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self,'Cache management','Worker has not stopped. Try again.')
            return
        self.thumb_pause.setText('Resume thumbnails')
        ok=self.organization_write(lambda: thumbs.manage_cache(self.db,action))
        if ok:
            self.gallery_cache.clear()
            self.thumb_key=None
        if (ok and restart) or (not ok and was_running):
            self.start_thumbnail_worker()
        self.update_thumbnail_status()

    def show_issues(self):
        dialog=QDialog(self)
        dialog.setWindowTitle('MeshDex · Scan and rejection details')
        layout=QVBoxLayout(dialog)
        intro=QLabel('Scan access issues prevent indexing. Thumbnail rejection does not remove a model from the library. Some valid models exceed the thumbnail renderer limits.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        search=QLineEdit()
        search.setPlaceholderText('Filter by file, path, reason or issue type…')
        layout.addWidget(search)
        table=QTableWidget(0,4)
        table.setHorizontalHeaderLabels(['Issue','Path','Reason','Next action'])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table,1)
        details=QPlainTextEdit()
        details.setReadOnly(True)
        details.setMaximumHeight(130)
        layout.addWidget(details)
        count=QLabel()
        layout.addWidget(count)
        displayed=[]
        def refresh_issues(*_):
            q=search.text().strip().casefold()
            displayed[:]=[row for row in diagnostics.list_issues(self.db,thumbs.RENDER_VERSION)
                          if q in ' '.join(row).casefold()]
            table.setRowCount(len(displayed))
            for i,(kind,path,root,reason,action) in enumerate(displayed):
                for j,value in enumerate((kind,path,reason,action)):
                    item=QTableWidgetItem(value)
                    item.setToolTip(value)
                    table.setItem(i,j,item)
            table.clearSelection()
            details.clear()
            count.setText(f'{len(displayed):,} issues shown · refresh to update')
        def selected():
            i=table.currentRow()
            if 0<=i<len(displayed) and table.selectedItems():
                return displayed[i]
            return None
        def show_detail():
            row=selected()
            if row:
                kind,path,root,reason,action=row
                details.setPlainText(f'{kind}\nPath: {path}\nLocation: {root}\nReason: {reason}\nNext action: {action}')
            else:
                details.clear()
        def reveal():
            row=selected()
            if not row: return
            path=row[1]
            try:
                if os.path.isfile(path):
                    subprocess.Popen(['explorer.exe','/select,',path])
                elif os.path.isdir(path):
                    subprocess.Popen(['explorer.exe',path])
                else:
                    QMessageBox.information(dialog,'Unavailable','This path is currently unavailable.')
            except OSError as exc:
                QMessageBox.warning(dialog,'Explorer',str(exc))
        def copy_details():
            row=selected()
            if row: QApplication.clipboard().setText(details.toPlainText())
        row=QHBoxLayout()
        for label,callback in [('Refresh',refresh_issues),('Copy details',copy_details),('Show in Explorer',reveal)]:
            button=QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        retry=QPushButton('Retry failed thumbnails')
        retry.clicked.connect(lambda: (self.cache_action('retry',True),refresh_issues()))
        row.addWidget(retry)
        close=QPushButton('Close')
        close.clicked.connect(dialog.accept)
        row.addWidget(close)
        layout.addLayout(row)
        table.itemSelectionChanged.connect(show_detail)
        search.textChanged.connect(refresh_issues)
        refresh_issues()
        dialog.resize(960,560)
        dialog.exec()

    def set_library_view(self, mode):
        self.gallery_mode = view_mode(mode)
        grid = self.gallery_mode == 'grid'
        self.library_stack.setCurrentWidget(self.gallery if grid else self.table)
        self.grid_button.setChecked(grid)
        self.list_button.setChecked(not grid)
        self.size_slider.setEnabled(grid)
        self.size_label.setEnabled(grid)
        self.settings.setValue('library/view',self.gallery_mode)
        if self.path:
            self.sync_library_selection(self.path)
            if grid:
                idx = self.gallery_model.index_for(self.path)
                if idx.isValid():
                    self.gallery.scrollTo(idx)
            else:
                row = self.table_positions.get(self.path)
                if row is not None:
                    self.table.scrollToItem(self.table.item(row,0))
        if grid:
            self.gallery.viewport().update()

    def change_thumbnail_size(self, value):
        size = thumbnail_size(value)
        self.gallery_delegate.thumb_size = size
        self.gallery.setGridSize(self.gallery_delegate.card_size())
        self.gallery.doItemsLayout()
        self.size_label.setText(f'{size} px')
        self.settings.setValue('library/thumb_size',size)
        if self.path:
            idx = self.gallery_model.index_for(self.path)
            if idx.isValid():
                self.gallery.scrollTo(idx)
        self.gallery.viewport().update()

    def sync_library_selection(self, path):
        self.syncing_selection = True
        try:
            idx = self.gallery_model.index_for(path)
            selection = self.gallery.selectionModel()
            if idx.isValid():
                selection.setCurrentIndex(idx,QItemSelectionModel.SelectionFlag.ClearAndSelect)
            else:
                selection.clear()
            row = self.table_positions.get(path)
            if row is not None:
                self.table.selectRow(row)
            else:
                self.table.clearSelection()
        finally:
            self.syncing_selection = False

    def gallery_selected(self, current, previous):
        if self.syncing_selection or self.gallery_mode != 'grid':
            return
        if current.isValid():
            path = current.data(PATH_ROLE)
            if path != self.path:
                self.sync_library_selection(path)
                self.load_model(path)

    def setup_thumbnail_engine(self, layout):
        # Preserve worker controls and selected-model diagnostic preview.
        self.thumb_paused = False
        self.thumb_closing = False
        self.thumb_error = ''
        self.thumb_key = None
        self.thumb_process = QProcess(self)
        self.thumb_process.finished.connect(self.thumbnail_worker_finished)
        self.thumb_process.errorOccurred.connect(self.thumbnail_worker_error)
        row = QHBoxLayout()
        self.thumb_image = QLabel('No preview')
        self.thumb_image.setFixedSize(96,96)
        self.thumb_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_image.setStyleSheet('background:#131821;border:1px solid #344154;border-radius:5px')
        row.addWidget(self.thumb_image)
        info = QVBoxLayout()
        info.addWidget(QLabel('THUMBNAIL CACHE'))
        self.thumb_status = QLabel('Starting background worker…')
        self.thumb_status.setWordWrap(True)
        info.addWidget(self.thumb_status)
        self.thumb_selected = QLabel('Select a model to inspect its cached thumbnail.')
        self.thumb_selected.setWordWrap(True)
        info.addWidget(self.thumb_selected)
        self.thumb_pause = QPushButton('Pause thumbnails')
        self.thumb_pause.clicked.connect(self.toggle_thumbnails)
        info.addWidget(self.thumb_pause)
        issues=QPushButton('View scan / rejection details'); issues.clicked.connect(self.show_issues); info.addWidget(issues)
        row.addLayout(info,1)
        layout.addLayout(row)
        self.thumb_timer = QTimer(self)
        self.thumb_timer.setInterval(2000)
        self.thumb_timer.timeout.connect(self.update_thumbnail_status)
        self.thumb_timer.start()

    def start_thumbnail_worker(self):
        if self.thumb_closing or self.thumb_process.state() != QProcess.ProcessState.NotRunning:
            return
        self.thumb_error = ''
        self.thumb_paused = False
        self.thumb_pause.setText('Pause thumbnails')
        args = ['--thumbnail-worker',str(DB),str(os.getpid())]
        if not getattr(sys,'frozen',False):
            args.insert(0,str(Path(__file__).resolve()))
        self.thumb_process.start(sys.executable,args)

    def thumbnail_worker_finished(self, code, status):
        if not self.thumb_paused and not self.thumb_closing:
            self.thumb_error = f'Worker stopped (exit {code}); see thumbnail-worker.log if present.'
            self.thumb_pause.setText('Restart thumbnails')
        self.update_thumbnail_status()

    def thumbnail_worker_error(self, error):
        if not self.thumb_paused and not self.thumb_closing:
            self.thumb_error = self.thumb_process.errorString()
            self.thumb_pause.setText('Restart thumbnails')

    def stop_thumbnail_worker(self):
        if self.thumb_process.state() != QProcess.ProcessState.NotRunning:
            # A killed job is not committed; the worker resumes it next time.
            self.thumb_process.kill()
            self.thumb_process.waitForFinished(1000)

    def toggle_thumbnails(self):
        if self.thumb_process.state() == QProcess.ProcessState.NotRunning:
            self.start_thumbnail_worker()
        else:
            self.thumb_paused = True
            self.thumb_pause.setText('Resume thumbnails')
            self.stop_thumbnail_worker()
        self.update_thumbnail_status()

    def prioritize_thumbnail(self,path):
        # Best-effort priority update, never wait on a scanner's write lock.
        try:
            self.db.execute('PRAGMA busy_timeout=50')
            thumbs.request(self.db,path)
        except sqlite3.OperationalError:
            self.db.rollback()
        finally:
            self.db.execute('PRAGMA busy_timeout=15000')

    def update_thumbnail_status(self):
        if self.thumb_closing:
            return
        try:
            total,ready,failed,retry,pending = thumbs.counts(self.db)
            state = ('Paused' if self.thumb_paused else
                     ('Stopped' if self.thumb_error else 'Background'))
            self.thumb_status.setText(
                f'{state} · {ready:,}/{total:,} cached · {pending:,} queued · '
                f'{failed:,} rejected · {retry:,} retrying')
            if self.thumb_error:
                self.thumb_status.setToolTip(self.thumb_error)
            else:
                self.thumb_status.setToolTip('')
            self.update_thumbnail_preview()
            if self.gallery_mode == 'grid':
                self.gallery.viewport().update()
        except sqlite3.OperationalError:
            self.thumb_status.setText('Thumbnail cache busy; retrying…')

    def update_thumbnail_preview(self):
        if not self.path:
            return
        row = thumbs.cached(self.db,self.path)
        key = (self.path, row[0],row[3],row[4],row[5],row[2]) if row else (self.path,None)
        if key == self.thumb_key:
            return
        self.thumb_key = key
        self.thumb_image.clear()
        if not row:
            self.thumb_image.setText('Queued')
            self.thumb_selected.setText('Waiting for background generation.')
            return
        status, image, error = row[:3]
        if status == 'ready' and image:
            pix = QPixmap()
            if pix.loadFromData(image):
                self.thumb_image.setPixmap(pix.scaled(92,92,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
                self.thumb_selected.setText('Cached · 256 × 256 WebP')
            else:
                self.thumb_image.setText('Cached')
                self.thumb_selected.setText('Thumbnail saved; Qt could not decode the preview.')
        else:
            self.thumb_image.setText('Retry' if status == 'retry' else 'Unavailable')
            self.thumb_selected.setText(error or 'No thumbnail available.')

    def load_locations(self):
        paths=[p for (p,) in self.db.execute('SELECT path FROM locations ORDER BY path')]
        self.locations.clear(); self.locations.addItems(paths)
        previous=self.root_filter.currentData()
        self.root_filter.blockSignals(True)
        self.root_filter.clear()
        self.root_filter.addItem('All locations',None)
        for path in paths:
            self.root_filter.addItem(path,path)
        self.root_filter.setCurrentIndex(max(0,self.root_filter.findData(previous)))
        self.root_filter.blockSignals(False)
    def add_location(self):
        p = QFileDialog.getExistingDirectory(self,'Choose a folder or drive');
        if not p: return
        p = norm(p)
        for (existing,) in self.db.execute('SELECT path FROM locations'):
            try: common = os.path.commonpath([p,existing])
            except ValueError: continue
            if common in (p,existing):
                QMessageBox.information(self,'Overlapping location','This location overlaps an existing scan folder. Choose a separate folder or remove the existing location first.'); return
        self.db.execute('INSERT INTO locations VALUES(?)',(p,)); self.db.commit(); self.load_locations()
    def remove_location(self):
        item = self.locations.currentItem()
        if not item: return
        p = item.text(); self.db.execute('DELETE FROM models WHERE root=?',(p,)); self.db.execute('DELETE FROM locations WHERE path=?',(p,)); self.db.commit(); self.load_locations(); self.refresh()
    def start_scan(self):
        roots = [p for (p,) in self.db.execute('SELECT path FROM locations')]
        if not roots: QMessageBox.information(self,'Scan locations','Add a folder first.'); return
        self.worker = Scanner(roots); self.worker.progress.connect(lambda folder,n: self.status.setText(f'Scanning · {n:,} files · {folder}')); self.worker.completed.connect(self.scan_done); self.worker.finished.connect(self.scan_finished)
        for b in (self.add,self.remove,self.scan): b.setEnabled(False)
        self.cancel.setEnabled(True); self.busy.show(); self.status.setText('Scanning…'); self.worker.start()
    def cancel_scan(self):
        if self.worker: self.worker.stop.set(); self.cancel.setEnabled(False); self.status.setText('Canceling…')
    def scan_done(self,message): self.refresh(); self.status.setText(message)
    def scan_finished(self):
        for b in (self.add,self.remove,self.scan): b.setEnabled(True)
        self.cancel.setEnabled(False); self.busy.hide(); self.worker.deleteLater(); self.worker = None
    def refresh(self, reload_selection=True):
        self.update_organization()
        rows = org.query_models(self.db,self.search.text(),self.scope,self.scope_value,self.root_filter.currentData(),
                                sort=self.sort_box.currentData(),descending=self.sort_direction.isChecked(),
                                size_range=self.size_filter.currentData(),search_tags=self.search_tags.isChecked())
        # Preserve an existing selection when switching filters or rescanning.
        previous = self.path
        self.syncing_selection = True
        self.table.blockSignals(True)
        try:
            self.gallery_cache.clear()
            self.gallery_model.replace(rows)
            self.table_positions = {path:i for i,(path,size) in enumerate(rows)}
            self.table.setRowCount(len(rows))
            for i,(path,size) in enumerate(rows):
                for j,value in enumerate((os.path.basename(path),f'{size/1048576:.2f} MB',os.path.dirname(path))):
                    item=QTableWidgetItem(value)
                    item.setToolTip(path)
                    item.setData(Qt.ItemDataRole.UserRole,path)
                    self.table.setItem(i,j,item)
            self.table.clearSelection()
        finally:
            self.table.blockSignals(False)
            self.syncing_selection = False
        if previous in self.table_positions:
            self.sync_library_selection(previous)
            if reload_selection:
                self.load_model(previous,record_recent=False)
            else:
                self.update_model_actions()
        else:
            self.clear_model()
        self.update_list_stars()
        self.status.setText(f'{len(rows):,} models shown')
        self.gallery.viewport().update()
    def clear_model(self):
        self.thumb_key=None; self.thumb_image.clear(); self.thumb_image.setText('No preview'); self.thumb_selected.setText('Select a model to inspect its cached thumbnail.')
        self.path=None; self.update_model_actions(); self.actor=None; self.renderer.RemoveAllViewProps(); self.vtk.GetRenderWindow().Render(); self.model.setText('Select a model'); self.details.clear(); self.open.setEnabled(False); self.reveal.setEnabled(False)
    def select_model(self):
        if self.syncing_selection or self.gallery_mode != 'list':
            return
        items=self.table.selectedItems()
        if not items: return
        path=items[0].data(Qt.ItemDataRole.UserRole)
        if path != self.path:
            self.sync_library_selection(path)
            self.load_model(path)

    def load_model(self,path,record_recent=True):
        self.clear_model(); self.path=path; self.model.setText(os.path.basename(path)); self.reveal.setEnabled(os.path.isfile(path)); self.open.setEnabled(os.path.isfile(path))
        self.update_model_actions(); self.prioritize_thumbnail(path); self.update_thumbnail_preview()
        if not os.path.isfile(path): self.details.setText('File unavailable. Reconnect its drive or rescan.'); return
        try:
            validate_stl(path)
            reader=vtkSTLReader(); errors=[]
            def on_error(obj, event): errors.append(event)
            reader.AddObserver('ErrorEvent', on_error)
            reader.GetExecutive().AddObserver('ErrorEvent', on_error)
            reader.SetFileName(path); reader.Update(); mesh=reader.GetOutput()
            if errors or reader.GetErrorCode():
                raise ValueError('STL reader rejected the model. It may be malformed or incomplete.')
            if not mesh.GetNumberOfCells(): raise ValueError('No triangles found')
            mapper=vtkPolyDataMapper(); mapper.SetInputData(mesh); self.actor=vtkActor(); self.actor.SetMapper(mapper); self.actor.GetProperty().SetColor(.50,.72,.92); self.renderer.AddActor(self.actor); self.wireframe(self.wire.isChecked()); self.reset_view()
            if record_recent:
                try:
                    self.db.execute('PRAGMA busy_timeout=50')
                    org.record_view(self.db,path)
                except sqlite3.OperationalError:
                    self.db.rollback()
                finally:
                    self.db.execute('PRAGMA busy_timeout=15000')
                self.update_organization()
            b=mesh.GetBounds(); self.details.setText(f'Dimensions: {b[1]-b[0]:.2f} × {b[3]-b[2]:.2f} × {b[5]-b[4]:.2f} (file units)\nTriangles: {mesh.GetNumberOfCells():,}   ·   Vertices: {mesh.GetNumberOfPoints():,}\nSTL does not specify measurement units.')
        except Exception as e:
            self.actor=None; self.renderer.RemoveAllViewProps(); self.vtk.GetRenderWindow().Render()
            self.open.setEnabled(False)
            self.details.setText(f'Unable to preview this STL.\n{e}\nFile: {path}\nOriginal file unchanged. Select another model or inspect the file in Explorer.')
            self.status.setText(f'Preview failed: {os.path.basename(path)}')
    def reset_view(self):
        if self.actor is None:
            return
        # Restore a consistent camera before fitting the model to the viewport.
        camera = self.renderer.GetActiveCamera()
        camera.SetFocalPoint(0.0, 0.0, 0.0)
        camera.SetPosition(1.0, -1.0, 1.0)
        camera.SetViewUp(0.0, 0.0, 1.0)
        camera.OrthogonalizeViewUp()
        camera.SetViewAngle(30.0)
        camera.SetWindowCenter(0.0, 0.0)
        self.renderer.ResetCamera(self.actor.GetBounds())
        self.renderer.ResetCameraClippingRange()
        self.vtk.GetRenderWindow().Render()
    def wireframe(self,enabled):
        if self.actor:
            prop=self.actor.GetProperty(); prop.SetRepresentationToWireframe() if enabled else prop.SetRepresentationToSurface(); self.vtk.GetRenderWindow().Render()
    def choose_slicer(self):
        p,_=QFileDialog.getOpenFileName(self,'Choose slicer executable',self.settings.value('slicer',''),'Applications (*.exe);;All files (*)')
        if p: self.settings.setValue('slicer',p); self.status.setText(f'Slicer: {os.path.basename(p)}')
    def open_slicer(self):
        if not self.path or not os.path.isfile(self.path): return
        exe=self.settings.value('slicer','')
        if not exe or not os.path.isfile(exe): self.choose_slicer(); exe=self.settings.value('slicer','')
        if not exe or not os.path.isfile(exe): return
        try: subprocess.Popen([exe,self.path],cwd=os.path.dirname(exe))
        except OSError as e: QMessageBox.warning(self,'Unable to launch slicer',str(e))
    def show_file(self):
        if self.path and os.path.isfile(self.path):
            try: subprocess.Popen(['explorer.exe','/select,',self.path])
            except OSError as e: QMessageBox.warning(self,'Explorer',str(e))
    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            self.worker.stop.set(); event.ignore(); self.status.setText('Canceling scan; close again when it finishes.'); return
        self.thumb_closing=True; self.thumb_timer.stop(); self.stop_thumbnail_worker()
        if self.thumb_process.state()!=QProcess.ProcessState.NotRunning:
            self.thumb_closing=False; self.thumb_timer.start(); event.ignore()
            self.status.setText('Thumbnail worker is stopping; close again shortly.'); return
        self.settings.sync()
        self.gallery_cache.clear(); self.gallery_db.close()
        self.vtk.Finalize(); self.db.close(); event.accept()


if __name__=='__main__':
    if sys.platform=='win32':
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ATOMNFT.MeshDex')
        except (AttributeError,OSError):
            pass
    app=QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setWindowIcon(QIcon(str(ICON)))
    settings=QSettings('ATOMNFT','STLVault')
    apply_theme(app,settings.value('appearance/theme','blue'))
    window=Window()
    window.show()
    sys.exit(app.exec())
