"""MeshDex appearance presets; cached thumbnail pixels are theme independent."""
from PySide6.QtGui import QColor, QPalette

THEMES = {
    'blue': dict(label='Original Blue', bg='#141922', text='#e3e9f2',
        panel='#1b2330', button='#252e3c', border='#344154', hover='#34445a',
        selected='#315c8a', card_selected='#253b53', card_hover='#253141',
        accent='#70b5ff', primary='#2368ad', disabled='#697688', muted='#a0afc2',
        preview='#131821', star='#efc75e', star_bg='#202b39', error='#e6a06a',
        focus='#91caff', viewer=(.075,.095,.13)),
    'dark': dict(label='Dark', bg='#171717', text='#eeeeee',
        panel='#222222', button='#303030', border='#454545', hover='#414141',
        selected='#344d66', card_selected='#293d50', card_hover='#323232',
        accent='#86b9ef', primary='#235f9c', disabled='#838383', muted='#b4b4b4',
        preview='#131821', star='#efc75e', star_bg='#303030', error='#ffad80',
        focus='#a3cdff', viewer=(.09,.09,.09)),
    'light': dict(label='Light', bg='#f3f5f7', text='#202a36',
        panel='#ffffff', button='#e8edf3', border='#b9c5d2', hover='#d8e5f2',
        selected='#d0e5fa', card_selected='#dcecff', card_hover='#edf4fb',
        accent='#185b9c', primary='#2164a5', disabled='#6f7986', muted='#48576a',
        preview='#131821', star='#946200', star_bg='#f1f4f8', error='#9a431b',
        focus='#2468ac', viewer=(.88,.90,.93)),
}

def theme_key(value):
    return value if isinstance(value,str) and value in THEMES else 'blue'

def stylesheet(key):
    t=THEMES[theme_key(key)]
    return f"""
    QWidget {{ background:{t['bg']}; color:{t['text']}; font-size:13px; }}
    QPushButton {{ background:{t['button']}; border:1px solid {t['border']}; border-radius:6px; padding:8px; }}
    QPushButton:hover {{ background:{t['hover']}; }}
    QPushButton:checked {{ background:{t['selected']}; border:1px solid {t['accent']}; }}
    QPushButton:disabled {{ color:{t['disabled']}; }}
    QPushButton#primary {{ background:{t['primary']}; color:white; font-weight:bold; }}
    QPushButton#primary:disabled {{ background:{t['button']}; color:{t['disabled']}; }}
    QLineEdit,QListWidget,QTableWidget,QPlainTextEdit,QComboBox {{
        background:{t['panel']}; border:1px solid {t['border']}; border-radius:5px;
        padding:5px; selection-background-color:{t['selected']}; selection-color:{t['text']}; }}
    QListView#gallery {{ background:{t['bg']}; border:1px solid {t['border']}; border-radius:5px; }}
    QHeaderView::section {{ background:{t['button']}; color:{t['text']}; padding:7px; border:0; }}
    QSplitter::handle {{ background:{t['border']}; }}
    QMenu {{ background:{t['panel']}; border:1px solid {t['border']}; }}
    QMenu::item:selected {{ background:{t['selected']}; }}
    QToolTip {{ background:{t['panel']}; color:{t['text']}; border:1px solid {t['border']}; }}
    QProgressBar {{ border:1px solid {t['border']}; border-radius:4px; text-align:center; }}
    QProgressBar::chunk {{ background:{t['primary']}; }}
    """

def apply_theme(app,key):
    t=THEMES[theme_key(key)]
    p=QPalette()
    for role,color in {
        QPalette.ColorRole.Window:t['bg'], QPalette.ColorRole.WindowText:t['text'],
        QPalette.ColorRole.Base:t['panel'], QPalette.ColorRole.AlternateBase:t['button'],
        QPalette.ColorRole.Text:t['text'], QPalette.ColorRole.Button:t['button'],
        QPalette.ColorRole.ButtonText:t['text'], QPalette.ColorRole.Highlight:t['selected'],
        QPalette.ColorRole.HighlightedText:t['text'], QPalette.ColorRole.ToolTipBase:t['panel'],
        QPalette.ColorRole.ToolTipText:t['text'], QPalette.ColorRole.Link:t['accent'],
        QPalette.ColorRole.PlaceholderText:t['muted'],
    }.items():
        p.setColor(role,QColor(color))
    for role in (QPalette.ColorRole.Text,QPalette.ColorRole.WindowText,QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled,role,QColor(t['disabled']))
    app.setPalette(p)
    app.setStyleSheet(stylesheet(key))
    return t
