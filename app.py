"""MeshDex v0.2.0-dev — local, read-only STL library."""
import os
import sys
import sqlite3
import subprocess
import threading
import struct
from pathlib import Path
import thumbnail_engine as thumbs

# Worker dispatch precedes Qt/VTK imports, including in frozen builds.
if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--thumbnail-worker":
    thumbs.worker_loop(sys.argv[2])
    sys.exit(0)
from PySide6.QtCore import Qt, QThread, Signal, QSettings, QTimer, QProcess
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QFileDialog, QListWidget, QLineEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QSplitter, QMessageBox,
    QAbstractItemView, QProgressBar)
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkRenderingCore import vtkRenderer, vtkActor, vtkPolyDataMapper
from vtkmodules.vtkIOGeometry import vtkSTLReader
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
import vtkmodules.vtkRenderingOpenGL2

VERSION = '0.2.0-dev'
DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'STLVault'
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'library.sqlite3'


def connect():
    db = sqlite3.connect(DB, timeout=15)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS locations(path TEXT PRIMARY KEY)')
    db.execute('CREATE TABLE IF NOT EXISTS models(path TEXT PRIMARY KEY, root TEXT NOT NULL, size INTEGER, mtime REAL)')
    thumbs.migrate(db)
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
                            except OSError as e: failed.append(e)
                    # Never remove entries after an incomplete or inaccessible scan.
                    if not failed and not self.stop.is_set():
                        old = db.execute('SELECT path FROM models WHERE root=?',(root,)).fetchall()
                        db.executemany('DELETE FROM models WHERE path=?', ((p,) for (p,) in old if p not in seen))
                    errors += len(failed); db.commit()
            self.completed.emit(f"{'Canceled' if self.stop.is_set() else 'Scan complete'} · {count:,} STL files found · {errors} access issues")
        except Exception as e: self.completed.emit(f'Scan failed: {e}')


class Window(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('MeshDex · v'+VERSION); self.resize(1360,800)
        self.db = connect(); self.settings = QSettings('ATOMNFT','STLVault'); self.worker = None; self.path = None; self.actor = None
        root = QWidget(); self.setCentralWidget(root); layout = QVBoxLayout(root)
        top = QHBoxLayout(); brand = QLabel('Mesh<span style="color:#70b5ff">Dex</span>'); brand.setStyleSheet('font-size:25px;font-weight:700'); top.addWidget(brand); top.addStretch()
        self.configure = QPushButton('Slicer settings'); self.configure.clicked.connect(self.choose_slicer); top.addWidget(self.configure); layout.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal); layout.addWidget(split,1)
        left = QWidget(); l = QVBoxLayout(left); l.addWidget(QLabel('SCAN LOCATIONS')); self.locations = QListWidget(); l.addWidget(self.locations)
        self.add = QPushButton('+ Add folder'); self.add.clicked.connect(self.add_location); l.addWidget(self.add)
        self.remove = QPushButton('Remove selected'); self.remove.clicked.connect(self.remove_location); l.addWidget(self.remove)
        self.scan = QPushButton('Scan all locations'); self.scan.clicked.connect(self.start_scan); l.addWidget(self.scan)
        self.cancel = QPushButton('Cancel scan'); self.cancel.setEnabled(False); self.cancel.clicked.connect(self.cancel_scan); l.addWidget(self.cancel); split.addWidget(left)
        middle = QWidget(); m = QVBoxLayout(middle); self.search = QLineEdit(); self.search.setPlaceholderText('Search file names or paths…'); m.addWidget(self.search)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(180); self.timer.timeout.connect(self.refresh); self.search.textChanged.connect(lambda _: self.timer.start())
        self.table = QTableWidget(0,3); self.table.setHorizontalHeaderLabels(['Model','Size','Location']); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); self.table.verticalHeader().hide(); self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch); self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch); self.table.itemSelectionChanged.connect(self.select_model); m.addWidget(self.table); split.addWidget(middle)
        right = QWidget(); r = QVBoxLayout(right); self.model = QLabel('Select a model'); self.model.setWordWrap(True); r.addWidget(self.model)
        self.vtk = QVTKRenderWindowInteractor(right); r.addWidget(self.vtk,1); self.renderer = vtkRenderer(); self.renderer.SetBackground(0.075,0.095,0.13); self.vtk.GetRenderWindow().AddRenderer(self.renderer); self.vtk.SetInteractorStyle(vtkInteractorStyleTrackballCamera()); self.vtk.Initialize()
        controls = QHBoxLayout(); reset = QPushButton('Reset view'); reset.clicked.connect(self.reset_view); controls.addWidget(reset); self.wire = QPushButton('Wireframe'); self.wire.setCheckable(True); self.wire.toggled.connect(self.wireframe); controls.addWidget(self.wire); r.addLayout(controls)
        self.details = QLabel(''); self.details.setWordWrap(True); r.addWidget(self.details)
        self.open = QPushButton('Open in Slicer'); self.open.setObjectName('primary'); self.open.setEnabled(False); self.open.clicked.connect(self.open_slicer); r.addWidget(self.open)
        self.reveal = QPushButton('Show in Explorer'); self.reveal.setEnabled(False); self.reveal.clicked.connect(self.show_file); r.addWidget(self.reveal); split.addWidget(right); split.setSizes([230,540,570])
        self.status = QLabel('Ready'); layout.addWidget(self.status); self.busy = QProgressBar(); self.busy.setRange(0,0); self.busy.hide(); layout.addWidget(self.busy)
        self.setup_thumbnail_engine(m)
        self.load_locations(); self.refresh()
        QTimer.singleShot(0,self.start_thumbnail_worker)
    def setup_thumbnail_engine(self, layout):
        # Phase 1 diagnostic controls; the visual gallery comes in Phase 2.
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
        info.addWidget(QLabel('THUMBNAIL CACHE · PHASE 1'))
        self.thumb_status = QLabel('Starting background worker…')
        self.thumb_status.setWordWrap(True)
        info.addWidget(self.thumb_status)
        self.thumb_selected = QLabel('Select a model to inspect its cached thumbnail.')
        self.thumb_selected.setWordWrap(True)
        info.addWidget(self.thumb_selected)
        self.thumb_pause = QPushButton('Pause thumbnails')
        self.thumb_pause.clicked.connect(self.toggle_thumbnails)
        info.addWidget(self.thumb_pause)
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
        args = ['--thumbnail-worker',str(DB)]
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
        self.locations.clear(); self.locations.addItems([p for (p,) in self.db.execute('SELECT path FROM locations ORDER BY path')])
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
    def refresh(self):
        q = self.search.text().strip().lower(); rows = self.db.execute('SELECT path,size FROM models WHERE instr(lower(path),?)>0 ORDER BY path',(q,)).fetchall()
        self.table.blockSignals(True); self.table.setRowCount(len(rows))
        for i,(path,size) in enumerate(rows):
            for j,value in enumerate((os.path.basename(path), f'{size/1048576:.2f} MB', os.path.dirname(path))):
                item=QTableWidgetItem(value); item.setToolTip(path); item.setData(Qt.ItemDataRole.UserRole,path); self.table.setItem(i,j,item)
        self.table.clearSelection(); self.table.blockSignals(False); self.clear_model(); self.status.setText(f'{len(rows):,} models shown')
    def clear_model(self):
        self.thumb_key=None; self.thumb_image.clear(); self.thumb_image.setText('No preview'); self.thumb_selected.setText('Select a model to inspect its cached thumbnail.')
        self.path=None; self.actor=None; self.renderer.RemoveAllViewProps(); self.vtk.GetRenderWindow().Render(); self.model.setText('Select a model'); self.details.clear(); self.open.setEnabled(False); self.reveal.setEnabled(False)
    def select_model(self):
        items=self.table.selectedItems()
        if not items: return
        path=items[0].data(Qt.ItemDataRole.UserRole); self.clear_model(); self.path=path; self.model.setText(os.path.basename(path)); self.reveal.setEnabled(os.path.isfile(path)); self.open.setEnabled(os.path.isfile(path))
        self.prioritize_thumbnail(path); self.update_thumbnail_preview()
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
        self.vtk.Finalize(); self.db.close(); event.accept()


STYLE='''QWidget { background:#141922; color:#e3e9f2; font-size:13px; } QPushButton { background:#252e3c; border:1px solid #38465a; border-radius:6px; padding:8px; } QPushButton:hover { background:#34445a; } QPushButton:disabled { color:#697688; } QPushButton#primary { background:#2368ad; color:white; font-weight:bold; } QLineEdit,QListWidget,QTableWidget { background:#1b2330; border:1px solid #344154; border-radius:5px; padding:5px; selection-background-color:#315c8a; } QHeaderView::section { background:#252e3c; padding:7px; border:0; } QSplitter::handle { background:#344154; }'''
if __name__=='__main__':
    app=QApplication(sys.argv); app.setStyle('Fusion'); app.setStyleSheet(STYLE); window=Window(); window.show(); sys.exit(app.exec())
