"""Virtualized thumbnail gallery. Only painted cards decode cached images."""
import os
import sqlite3
import time
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import Qt, QAbstractListModel, QModelIndex, QSize, QRect, Signal, QEvent
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap, QPen, QPainter
from PySide6.QtWidgets import QStyledItemDelegate, QStyle, QListView

from thumbnail_engine import cached
from themes import THEMES

MIN_SIZE = 96
MAX_SIZE = 224
DEFAULT_SIZE = 144
CACHE_LIMIT = 128
NEGATIVE_TTL = 2.0
PATH_ROLE = int(Qt.ItemDataRole.UserRole) + 1
SIZE_ROLE = PATH_ROLE + 1
FAVORITE_ROLE = SIZE_ROLE + 1


def thumbnail_size(value):
    try:
        return max(MIN_SIZE, min(MAX_SIZE, int(value)))
    except (ValueError, TypeError, OverflowError):
        return DEFAULT_SIZE


def view_mode(value):
    return value if value in ('grid', 'list') else 'grid'


class GalleryModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.positions = {}
        self.favorites = set()

    def set_favorites(self, paths):
        self.favorites = set(paths)
        if self.rows:
            self.dataChanged.emit(self.index(0,0),self.index(len(self.rows)-1,0),[FAVORITE_ROLE])

    def replace(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        self.positions = {path: i for i, (path, size) in enumerate(self.rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        path, size = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return os.path.basename(path)
        if role == Qt.ItemDataRole.ToolTipRole:
            return path
        if role == PATH_ROLE:
            return path
        if role == FAVORITE_ROLE:
            return path in self.favorites
        if role == SIZE_ROLE:
            return size
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f'{os.path.basename(path)}, {size/1048576:.2f} MB'
        return None

    def index_for(self, path):
        row = self.positions.get(path)
        return self.index(row, 0) if row is not None else QModelIndex()


class PreviewCache:
    """Bounded GUI-thread LRU; no pixmaps are constructed by the worker."""
    def __init__(self, db, limit=CACHE_LIMIT, clock=time.monotonic, loader=cached):
        self.db = db
        self.limit = max(1, int(limit))
        self.clock = clock
        self.loader = loader
        self.entries = OrderedDict()

    def clear(self):
        self.entries.clear()

    def get(self, path):
        now = self.clock()
        entry = self.entries.pop(path, None)
        if entry is not None:
            expires, status, pixmap = entry
            if expires > now:
                self.entries[path] = entry
                return status, pixmap
        try:
            row = self.loader(self.db, path)
        except sqlite3.OperationalError:
            return 'queued', None
        status, pixmap = 'queued', None
        if row:
            status, image = row[:2]
            if status == 'ready':
                pix = QPixmap()
                if image and pix.loadFromData(image):
                    pixmap = pix
                else:
                    status = 'unavailable'
            elif status not in ('retry', 'error'):
                status = 'unavailable'
        # Ready entries stay until a library refresh or LRU eviction.
        # Pending/error states refresh periodically as the worker progresses.
        expires = float('inf') if pixmap is not None else now + NEGATIVE_TTL
        self.entries[path] = (expires, status, pixmap)
        while len(self.entries) > self.limit:
            self.entries.popitem(last=False)
        return status, pixmap


class CardDelegate(QStyledItemDelegate):
    favoriteRequested = Signal(str)

    def star_rect(self,rect):
        return QRect(rect.right()-34,rect.top()+10,26,26)

    def editorEvent(self,event,model,option,index):
        if event.type()==QEvent.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton and self.star_rect(option.rect).contains(event.position().toPoint()):
            self.favoriteRequested.emit(index.data(PATH_ROLE))
            return True
        return super().editorEvent(event,model,option,index)
    def __init__(self, cache, size=DEFAULT_SIZE, parent=None):
        super().__init__(parent)
        self.cache = cache
        self.colors = THEMES['blue']
        self.thumb_size = thumbnail_size(size)

    def card_size(self):
        return QSize(self.thumb_size+24, self.thumb_size+64)

    def sizeHint(self, option, index):
        return self.card_size()

    def paint(self, painter, option, index):
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
            focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
            rect = option.rect.adjusted(4,4,-4,-4)
            painter.setPen(QPen(QColor(self.colors['accent'] if selected else self.colors['border']),2 if selected else 1))
            painter.setBrush(QColor(self.colors['card_selected'] if selected else self.colors['card_hover'] if hovered else self.colors['panel']))
            painter.drawRoundedRect(rect,7,7)
            if focused:
                painter.setPen(QPen(QColor(self.colors['focus']),1,Qt.PenStyle.DotLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(3,3,-3,-3),5,5)
            image_rect = QRect(rect.x()+8,rect.y()+8,self.thumb_size,self.thumb_size)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors['preview']))
            painter.drawRoundedRect(image_rect,5,5)
            path = index.data(PATH_ROLE)
            status, pix = self.cache.get(path)
            if pix is not None:
                scaled = pix.scaled(image_rect.size(),Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
                painter.drawPixmap(image_rect.center().x()-scaled.width()//2,
                                   image_rect.center().y()-scaled.height()//2, scaled)
            else:
                text = {'queued':'Generating…','retry':'Retry pending',
                        'error':'Unavailable','unavailable':'No preview'}.get(status,'No preview')
                painter.setPen(QColor('#e6a06a' if status in ('error','unavailable') else '#93a6bd'))
                painter.setFont(option.font)
                painter.drawText(image_rect.adjusted(4,4,-4,-4),
                                 Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,text)
            star=self.star_rect(option.rect)
            painter.setPen(QColor(self.colors['star'] if index.data(FAVORITE_ROLE) else self.colors['muted']))
            painter.setBrush(QColor(self.colors['star_bg']))
            painter.drawRoundedRect(star,5,5)
            star_font=QFont(option.font); star_font.setPointSize(14); painter.setFont(star_font)
            painter.drawText(star,Qt.AlignmentFlag.AlignCenter,'★' if index.data(FAVORITE_ROLE) else '☆')
            x = rect.x()+8
            width = rect.width()-16
            name_rect = QRect(x,image_rect.bottom()+5,width,20)
            font = QFont(option.font)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(self.colors['text']))
            name = painter.fontMetrics().elidedText(index.data(Qt.ItemDataRole.DisplayRole),
                                                  Qt.TextElideMode.ElideMiddle,width)
            painter.drawText(name_rect,Qt.AlignmentFlag.AlignVCenter,name)
            painter.setFont(option.font)
            painter.setPen(QColor(self.colors['muted']))
            size = index.data(SIZE_ROLE)
            painter.drawText(QRect(x,name_rect.bottom()+1,width,18),
                             Qt.AlignmentFlag.AlignVCenter,f'{size/1048576:.2f} MB')
        finally:
            painter.restore()


def configure_view(view, delegate):
    view.setViewMode(QListView.ViewMode.IconMode)
    view.setFlow(QListView.Flow.LeftToRight)
    view.setWrapping(True)
    view.setMovement(QListView.Movement.Static)
    view.setResizeMode(QListView.ResizeMode.Adjust)
    view.setLayoutMode(QListView.LayoutMode.Batched)
    view.setBatchSize(100)
    view.setUniformItemSizes(True)
    view.setMouseTracking(True)
    view.setGridSize(delegate.card_size())
    view.setItemDelegate(delegate)
