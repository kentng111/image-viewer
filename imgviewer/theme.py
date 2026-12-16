"""テーマ(ライト/ダーク/システム)と設定値。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

ACCENTS = {"ブルー": "#3b82f6", "グリーン": "#22a06b", "パープル": "#8b5cf6", "オレンジ": "#f08a24",
           "ピンク": "#e5568f", "グレー": "#6b7280"}

TOKENS = {
    "dark": dict(bg="#1c1d21", strong="#5b606b", panel="#23252a", base="#181a1d", text="#e7e8ec", muted="#8d929c",
                 border="#33363d", hover="#2d3037", button="#2a2c33", sel_bg="#2b3a55"),
    "light": dict(bg="#eef0f3", strong="#a3abb8", panel="#ffffff", base="#ffffff", text="#1d2127", muted="#69707c",
                  border="#d5d9e0", hover="#e4e8ee", button="#f3f4f7", sel_bg="#dbe8ff"),
}

DEFAULT_TOOLBAR = ["open_folder", "new_folder_tab", "refresh", "|", "rename", "undo", "move", "copy", "delete", "|",
                   "group_new", "group_add", "auto_group", "create_folders", "export_pdf", "|", "theme_toggle", "settings"]


@dataclass
class Prefs:
    theme: str = "light"             # light / dark / system
    accent: str = ACCENTS["ブルー"]
    font_size: int = 10
    toolbar_style: str = "icon_text_side"   # icon / text / icon_text_side / icon_text_under
    icon_size: int = 22
    toolbar_locked: bool = False
    toolbar_items: list = field(default_factory=lambda: list(DEFAULT_TOOLBAR))
    thumb_size: int = 150
    show_names: bool = True
    show_tags: bool = True
    restore_panes: bool = True
    confirm_delete: bool = True

    @classmethod
    def load(cls, s: QSettings) -> "Prefs":
        p = cls()
        for k, v in list(p.__dict__.items()):
            raw = s.value("prefs/" + k)
            if raw is None:
                continue
            try:
                if isinstance(v, bool):
                    setattr(p, k, str(raw).lower() in ("true", "1"))
                elif isinstance(v, int):
                    setattr(p, k, int(raw))
                elif isinstance(v, list):
                    setattr(p, k, json.loads(raw))
                else:
                    setattr(p, k, str(raw))
            except (ValueError, TypeError):
                pass
        return p

    def save(self, s: QSettings):
        for k, v in self.__dict__.items():
            s.setValue("prefs/" + k, json.dumps(v) if isinstance(v, list) else v)


def effective_mode(app: QApplication, pref: str) -> str:
    if pref in ("light", "dark"):
        return pref
    try:
        return "dark" if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else "light"
    except Exception:
        return "dark"


def ui_assets(t: dict, mode: str) -> dict:
    """コンボボックス・チェックボックス用の矢印/チェック画像(PNG)を生成して、パスを返す。"""
    import tempfile
    from pathlib import Path
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPen, QPixmap, QPainter, QPolygonF
    d = Path(tempfile.gettempdir()) / "ImageViewerApp_ui"
    d.mkdir(exist_ok=True)
    out = {}

    def make(name, color, pts):
        f = d / f"{mode}_{name}_{color.lstrip('#')}.png"
        if not f.exists():
            S = 48
            pm = QPixmap(S, S)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(color), 5.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(x * S, y * S) for x, y in pts]))
            p.end()
            pm.save(str(f))
        out[name] = f.as_posix()

    make("down", t["muted"], [(0.22, 0.38), (0.5, 0.64), (0.78, 0.38)])
    make("up", t["muted"], [(0.22, 0.62), (0.5, 0.36), (0.78, 0.62)])
    make("check", "#ffffff", [(0.2, 0.52), (0.42, 0.72), (0.8, 0.28)])
    make("dash", "#ffffff", [(0.25, 0.5), (0.75, 0.5)])
    return out


def tokens(mode: str, accent: str) -> dict:
    """色トークン(フラット・不透明)。"""
    t = dict(TOKENS[mode])
    t["accent"] = accent
    for k in ("panel", "base", "button", "hover", "bg"):
        t[k + "_a"] = t[k]
    t["window_bg"] = t["bg"]
    # モード別の背景: アクセント色を段階的に濃くするだけ(プレビュー < グループ < 編集)
    ac, bg = QColor(accent), QColor(t["bg"])
    steps = (0.05, 0.10, 0.16) if mode == "light" else (0.07, 0.13, 0.20)
    t["bg_modes"] = tuple(QColor(int(bg.red() * (1 - k) + ac.red() * k), int(bg.green() * (1 - k) + ac.green() * k),
                                 int(bg.blue() * (1 - k) + ac.blue() * k)).name() for k in steps)
    t["assets"] = ui_assets(t, mode)
    return t


def _palette(t: dict) -> QPalette:
    p = QPalette()
    c = QColor
    R = QPalette.ColorRole
    p.setColor(R.Window, c(t["bg"]))
    p.setColor(R.WindowText, c(t["text"]))
    p.setColor(R.Base, c(t["base"]))
    p.setColor(R.AlternateBase, c(t["panel"]))
    p.setColor(R.Text, c(t["text"]))
    p.setColor(R.Button, c(t["button"]))
    p.setColor(R.ButtonText, c(t["text"]))
    p.setColor(R.ToolTipBase, c(t["panel"]))
    p.setColor(R.ToolTipText, c(t["text"]))
    p.setColor(R.Highlight, c(t["accent"]))
    p.setColor(R.HighlightedText, c("white"))
    p.setColor(R.PlaceholderText, c(t["muted"]))
    p.setColor(R.Link, c(t["accent"]))
    for role in (R.Text, R.ButtonText, R.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, c(t["muted"]))
    return p


def qss(t: dict, fs: int) -> str:
    return f"""
* {{ font-size: {fs}pt; }}
QDialog {{ background: {t['bg']}; }}
QMainWindow {{ background: {t['bg_modes'][0]}; }}
QMainWindow[modeIdx="0"] {{ background: {t['bg_modes'][0]}; }}
QMainWindow[modeIdx="1"] {{ background: {t['bg_modes'][1]}; }}
QMainWindow[modeIdx="2"] {{ background: {t['bg_modes'][2]}; }}
QComboBox {{ padding: 3px 30px 3px 10px; min-height: 20px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: none; }}
QComboBox::down-arrow {{ image: url({t['assets']['down']}); width: 12px; height: 12px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 20px; border: none; background: transparent; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 20px; border: none; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({t['assets']['up']}); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({t['assets']['down']}); width: 10px; height: 10px; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox::indicator, QGroupBox::indicator, QAbstractItemView::indicator {{
    width: 15px; height: 15px; border: 1.5px solid {t['strong']}; border-radius: 4px; background: {t['base']}; image: none; }}
QCheckBox::indicator:hover, QGroupBox::indicator:hover, QAbstractItemView::indicator:hover, QRadioButton::indicator:hover {{ border-color: {t['accent']}; }}
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QAbstractItemView::indicator:checked {{
    background: {t['accent']}; border-color: {t['accent']}; image: url({t['assets']['check']}); }}
QCheckBox::indicator:indeterminate, QAbstractItemView::indicator:indeterminate {{
    background: {t['accent']}; border-color: {t['accent']}; image: url({t['assets']['dash']}); }}
QCheckBox::indicator:disabled, QGroupBox::indicator:disabled, QAbstractItemView::indicator:disabled {{ border-color: {t['border']}; background: {t['bg']}; }}
QCheckBox::indicator:checked:disabled, QGroupBox::indicator:checked:disabled {{ background: {t['strong']}; border-color: {t['strong']}; }}
QRadioButton::indicator {{ width: 16px; height: 16px; border: 1.5px solid {t['strong']}; border-radius: 9px; background: {t['base']}; }}
QRadioButton::indicator:checked {{ border: 5px solid {t['accent']}; background: white; }}
QToolButton#tabClose {{ padding: 2px; border-radius: 5px; }}
QToolButton#tabClose:hover {{ background: {t['hover']}; }}
QToolButton#helpMark {{ border: none; padding: 1px; border-radius: 9px; background: transparent; }}
QToolButton#helpMark:hover {{ background: {t['hover']}; }}
QPushButton#iconBtn {{ padding: 0; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; border-radius: 8px; }}
QListWidget#pinned {{ background: transparent; border: none; }}
QListWidget#pinned::item {{ border-radius: 7px; padding: 4px 6px; margin: 1px 0; }}
QToolTip {{ background: {t['panel']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px; }}
QMenuBar {{ background: transparent; }}
QMenuBar::item {{ padding: 5px 10px; border-radius: 5px; background: transparent; }}
QMenuBar::item:selected {{ background: {t['hover']}; }}
QMenu {{ background: {t['panel']}; border: 1px solid {t['border']}; padding: 5px; border-radius: 8px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent']}; color: white; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 5px 8px; }}
QToolBar {{ background: {t['panel_a']}; border: none; border-bottom: 1px solid {t['border']}; padding: 1px 4px; spacing: 1px; }}
QToolBar::separator {{ width: 1px; background: {t['border']}; margin: 5px 6px; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 2px 6px; }}
QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:pressed, QToolButton:checked {{ background: {t['sel_bg']}; }}
QToolButton::menu-indicator {{ image: none; }}
QPushButton {{ background: {t['button_a']}; border: 1px solid {t['border']}; border-radius: 7px; padding: 4px 12px; }}
QPushButton:hover {{ background: {t['hover']}; border-color: {t['accent']}; }}
QPushButton:pressed {{ background: {t['sel_bg']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton:default {{ background: {t['accent']}; color: white; border-color: {t['accent']}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QDateTimeEdit, QComboBox, QPlainTextEdit {{
    background: {t['base_a']}; border: 1px solid {t['border']}; border-radius: 7px; padding: 2px 8px;
    selection-background-color: {t['accent']}; selection-color: white; }}
QLineEdit:focus, QSpinBox:focus, QDateTimeEdit:focus, QComboBox:focus {{ border-color: {t['accent']}; }}
QComboBox QAbstractItemView {{ background: {t['panel']}; border: 1px solid {t['border']};
    selection-background-color: {t['accent']}; selection-color: white; outline: none; }}
QGroupBox {{ border: 1px solid {t['border']}; border-radius: 9px; margin-top: 12px; padding: 12px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 5px; color: {t['muted']}; }}
QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 8px; background: {t['panel']}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 7px 16px; border-bottom: 2px solid transparent; color: {t['muted']}; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QDockWidget {{ titlebar-close-icon: none; titlebar-normal-icon: none; }}
QDockWidget::title {{ background: {t['panel']}; padding: 6px 10px; border-bottom: 1px solid {t['border']}; }}
QMainWindow::separator {{ background: {t['bg']}; width: 5px; height: 5px; }}
QMainWindow::separator:hover {{ background: {t['accent']}; }}
QListWidget, QTableWidget, QTreeWidget {{ background: {t['base_a']}; border: 1px solid {t['border']};
    border-radius: 8px; outline: none; alternate-background-color: {t['panel_a']}; }}
QListWidget::item {{ border-radius: 8px; padding: 2px; }}
QListWidget::item:hover {{ background: {t['hover']}; }}
QListWidget::item:selected {{ background: {t['sel_bg']}; color: {t['text']}; border: 1px solid {t['accent']}; }}
QTableWidget::item:selected {{ background: {t['sel_bg']}; color: {t['text']}; }}
QHeaderView::section {{ background: {t['panel_a']}; color: {t['muted']}; border: none;
    border-bottom: 1px solid {t['border']}; padding: 5px 8px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::handle:horizontal:hover {{ background: {t['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {t['border']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t['accent']}; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; }}
QProgressBar {{ border: 1px solid {t['border']}; border-radius: 6px; text-align: center; background: {t['base']}; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 5px; }}
QStatusBar {{ background: {t['panel_a']}; border-top: 1px solid {t['border']}; color: {t['muted']}; }}
QSplitter::handle {{ background: transparent; }}
QScrollArea {{ border: none; background: transparent; }}
QTabBar#folderTabs {{ background: transparent; }}
QTabBar#folderTabs::tab {{ padding: 4px 12px; margin: 0 2px 0 0; border: 1px solid {t['border']}; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px; color: {t['muted']}; background: {t['panel_a']}; }}
QTabBar#folderTabs::tab:selected {{ background: {t['panel_a']}; color: {t['text']}; font-weight: 600;
    border-color: {t['accent']}; border-top: 2px solid {t['accent']}; }}
QTabBar#folderTabs::tab:hover {{ color: {t['text']}; }}
QFrame#stripBody {{ background: {t['panel_a']}; border: 1px solid {t['border']}; border-radius: 0 8px 8px 8px; }}
QFrame#stripHeader {{ background: transparent; border: none; }}
QWidget#modeRail {{ background: {t['panel']}; border-right: 1px solid {t['border']}; }}
QToolButton#modeBtn {{ padding: 6px 0; margin: 2px 5px; border-radius: 8px; color: {t['muted']}; border: 1px solid transparent; }}
QToolButton#modeBtn:hover {{ background: {t['hover']}; color: {t['text']}; }}
QToolButton#modeBtn:checked {{ background: {t['sel_bg']}; color: {t['accent']}; font-weight: 700; border: 1px solid {t['accent']}; }}
QToolButton#railToggle {{ padding: 6px 0; margin: 2px 5px; border-radius: 8px; color: {t['muted']}; border: 1px solid {t['border']}; }}
QToolButton#railToggle:hover {{ background: {t['hover']}; color: {t['text']}; }}
QLabel#modeTitle {{ font-size: 13pt; font-weight: 700; }}
QToolButton#stripToggle {{ padding: 4px 12px; border: 1px solid {t['border']}; border-radius: 7px; background: {t['button_a']}; }}
QToolButton#stripToggle:checked {{ background: {t['sel_bg']}; border-color: {t['accent']}; }}
QTreeView {{ background: {t['base_a']}; border: 1px solid {t['border']}; border-radius: 8px; outline: none; }}
QTreeView::item:selected {{ background: {t['sel_bg']}; color: {t['text']}; }}
QLabel#dropZone {{ border: 2px dashed {t['border']}; border-radius: 14px; color: {t['muted']}; padding: 16px; }}
QToolButton#cardMenu {{ padding: 2px 8px; }}
QLabel#paneTitle {{ font-weight: 600; }}
QLabel#muted {{ color: {t['muted']}; }}
QGraphicsView#imageView {{ background: {t['bg_modes'][0]}; border: none; }}
QLabel#previewBox {{ background: {t['base_a']}; border: 1px solid {t['border']}; border-radius: 8px; color: {t['muted']}; }}
QFrame#paneHeader {{ background: {t['panel_a']}; border: 1px solid {t['border']}; border-radius: 8px; }}
QFrame#paneHeader[active="true"] {{ border: 1px solid {t['accent']}; }}
"""


def apply_theme(app: QApplication, prefs: Prefs) -> tuple[str, dict]:
    mode = effective_mode(app, prefs.theme)
    t = tokens(mode, prefs.accent)
    app.setStyle("Fusion")
    app.setPalette(_palette(t))
    app.setStyleSheet(qss(t, prefs.font_size))
    app.setProperty("accent", t["accent"])
    app.setProperty("mode", mode)
    return mode, t


def set_titlebar_dark(win, dark: bool):
    """Windows のタイトルバーをテーマに合わせる(失敗しても無視)。"""
    import sys
    if sys.platform != "win32" or QApplication.platformName() != "windows":
        return
    try:
        import ctypes
        d = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(win.winId()), 20, ctypes.byref(d), 4)
    except Exception:
        pass
