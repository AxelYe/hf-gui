"""Visual design tokens, palette and global stylesheet."""
from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QObject, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


DARK_TOKENS = {
    "BG": "#0E1117",
    "BG_SIDEBAR": "#12161F",
    "SIDEBAR_TOP": "#131823",
    "SURFACE": "#171C26",
    "SURFACE_2": "#1E2432",
    "SURFACE_3": "#252C3D",
    "BORDER": "#272F40",
    "BORDER_LIGHT": "#39445C",
    "TEXT": "#E9EDF6",
    "TEXT_MUTED": "#8F99AE",
    "TEXT_FAINT": "#616B80",
    "ACCENT": "#6D8BFF",
    "ACCENT_2": "#9A7BFF",
    "ACCENT_DIM": "#3E4F96",
    "ACCENT_HOVER": "#7F9BFF",
    "ACCENT_HOVER_2": "#AC90FF",
    "ACCENT_PRESSED": "#5B78E6",
    "ACCENT_PRESSED_2": "#8668E6",
    "PRIMARY_DISABLED_BG": "#3E4F96",
    "PRIMARY_DISABLED_FG": "#C9D2EA",
    "OK": "#3DDC97",
    "WARN": "#F7B955",
    "ERR": "#FF6B7A",
    "INFO": "#4CC9F0",
    "PURPLE": "#C084FC",
    "SHADOW": "#05070B",
    "OVERLAY": "#FFFFFF",
    "ON_ACCENT": "#FFFFFF",
    "SCROLL_HANDLE_HOVER": "#4A5876",
    "BACKDROP": "rgba(5, 7, 11, 170)",
    "CARD_TOP": "#FFFFFF",
}

LIGHT_TOKENS = {
    "BG": "#F3F5FA",
    "BG_SIDEBAR": "#EAEEF7",
    "SIDEBAR_TOP": "#F8FAFE",
    "SURFACE": "#FFFFFF",
    "SURFACE_2": "#F2F5FB",
    "SURFACE_3": "#E5EAF4",
    "BORDER": "#D9E0EC",
    "BORDER_LIGHT": "#B9C4D8",
    "TEXT": "#1A2233",
    "TEXT_MUTED": "#5C6880",
    "TEXT_FAINT": "#8994A9",
    "ACCENT": "#4F6EF7",
    "ACCENT_2": "#7C5CFC",
    "ACCENT_DIM": "#C6D0FB",
    "ACCENT_HOVER": "#5F7CFF",
    "ACCENT_HOVER_2": "#8D70FF",
    "ACCENT_PRESSED": "#3E5AE0",
    "ACCENT_PRESSED_2": "#6A4BE0",
    "PRIMARY_DISABLED_BG": "#D5DCF7",
    "PRIMARY_DISABLED_FG": "#8E99BC",
    "OK": "#12A26A",
    "WARN": "#C58110",
    "ERR": "#DC4759",
    "INFO": "#1B9CC4",
    "PURPLE": "#8B5CF6",
    "SHADOW": "#1A2233",
    "OVERLAY": "#0B1220",
    "ON_ACCENT": "#FFFFFF",
    "SCROLL_HANDLE_HOVER": "#95A2BA",
    "BACKDROP": "rgba(20, 30, 55, 120)",
    "CARD_TOP": "#FFFFFF",
}

_THEME_TOKENS = {"dark": DARK_TOKENS, "light": LIGHT_TOKENS}
_current_theme = "dark"

# Corner radii used by QSS rules and custom painting.  Keep every rounded
# surface on this scale instead of inventing one-off values.
RADIUS_XS = 6          # tiny items: tooltips, list/menu items, checkboxes
RADIUS_SM = 8          # small buttons, flat icon buttons, popups
RADIUS_MD = 10         # regular buttons and inputs
RADIUS_LG = 14         # cards and large surfaces
RADIUS_PILL = 999      # pills, chips, toggles, scrollbar handles


class _ThemeBus(QObject):
    """Notifies theme-aware widgets after tokens and QSS have been updated."""

    changed = Signal(str)


theme_bus = _ThemeBus()


class C:
    """Active colour tokens, mutated in place when the theme changes."""


def _apply_tokens(tokens: dict[str, str]) -> None:
    for key, value in tokens.items():
        setattr(C, key, value)
    PILL_KINDS.update({
        "accent": (C.ACCENT, 0.16),
        "ok": (C.OK, 0.14),
        "warn": (C.WARN, 0.15),
        "err": (C.ERR, 0.15),
        "info": (C.INFO, 0.14),
        "purple": (C.PURPLE, 0.15),
        "muted": (C.TEXT_MUTED, 0.12),
    })


def set_theme(name: str) -> None:
    """Activate ``dark`` or ``light`` colour tokens (in place)."""
    global _current_theme
    if name not in _THEME_TOKENS:
        name = "dark"
    _current_theme = name
    _apply_tokens(_THEME_TOKENS[name])


def current_theme() -> str:
    return _current_theme


# Text/icon role for each button variant.  Icons must use the same role as
# the stylesheet text colour, otherwise one of them stays in the old theme.
_BUTTON_TEXT_TOKENS = {
    "primary": "ON_ACCENT",
    "secondary": "TEXT",
    "ghost": "TEXT_MUTED",
    "danger": "ERR",
}


def button_text_token(variant: str) -> str:
    return _BUTTON_TEXT_TOKENS.get((variant or "").strip(), "TEXT")


def button_fg_color(variant: str, enabled: bool = True) -> str:
    """Foreground/icon colour token for a button variant in the active theme."""
    if not enabled:
        return C.PRIMARY_DISABLED_FG if variant == "primary" else C.TEXT_FAINT
    return getattr(C, button_text_token(variant))


def button_icon_color(variant: str, enabled: bool = True) -> str:
    return button_fg_color(variant, enabled)


def token_name_for(color: str) -> str | None:
    """Best-effort reverse lookup of a theme token from its current value."""
    normalized = (color or "").strip().upper()
    if not normalized:
        return None
    # Semantic colours first: several surfaces share #FFFFFF in the light
    # theme, but an icon asking for white means the on-accent role.
    for key in (
        "TEXT", "TEXT_MUTED", "TEXT_FAINT", "ACCENT", "ACCENT_2", "ACCENT_HOVER",
        "ACCENT_HOVER_2", "ACCENT_PRESSED", "ACCENT_PRESSED_2", "ERR", "OK", "WARN",
        "INFO", "PURPLE", "PRIMARY_DISABLED_FG", "ON_ACCENT", "SURFACE", "SURFACE_2",
        "SURFACE_3", "BORDER", "BORDER_LIGHT", "BG", "BG_SIDEBAR",
    ):
        value = getattr(C, key, None)
        if value is not None and value.strip().upper() == normalized:
            return key
    return None


# Platform appropriate UI fonts (first installed family wins).
if sys.platform == "win32":
    FONT_FAMILIES = ["Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei"]
elif sys.platform == "darwin":
    FONT_FAMILIES = ["PingFang SC", "SF Pro Text", "Helvetica Neue"]
else:
    FONT_FAMILIES = ["Noto Sans CJK SC", "Noto Sans", "WenQuanYi Micro Hei", "DejaVu Sans", "Liberation Sans"]
FONT_FAMILIES_CSS = ", ".join(f'"{name}"' for name in FONT_FAMILIES) + ", sans-serif"


# Helper values used by custom painting (kept as plain tuples for speed).
def qcolor(hex_value: str, alpha: float = 1.0) -> QColor:
    color = QColor(hex_value)
    color.setAlphaF(alpha)
    return color


def mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    t = max(0.0, min(1.0, t))
    r = ca.red() + (cb.red() - ca.red()) * t
    g = ca.green() + (cb.green() - ca.green()) * t
    bl = ca.blue() + (cb.blue() - ca.blue()) * t
    return QColor(int(round(r)), int(round(g)), int(round(bl)))


PILL_KINDS: dict[str, tuple[str, float]] = {}
set_theme("dark")


def rgba(hex_value: str, alpha: float) -> str:
    """CSS rgba() text for a colour token."""
    color = QColor(hex_value)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})"


def build_stylesheet() -> str:
    return f"""
* {{
    outline: 0;
}}
QWidget {{
    color: {C.TEXT};
    font-family: {FONT_FAMILIES_CSS};
    font-size: 10pt;
}}
QMainWindow, QDialog {{
    background: {C.BG};
}}
QToolTip {{
    background: {C.SURFACE_3};
    color: {C.TEXT};
    border: 1px solid {C.BORDER_LIGHT};
    border-radius: {RADIUS_XS}px;
    padding: 5px 8px;
}}
QFrame#sidebar {{
    background: transparent;
    border: none;
}}
QFrame#content {{
    background: transparent;
}}
QLabel#pageTitle {{
    font-size: 21pt;
    font-weight: 700;
    color: {C.TEXT};
}}
QLabel#pageSubtitle {{
    font-size: 10pt;
    color: {C.TEXT_MUTED};
}}
QLabel#sectionTitle {{
    font-size: 11pt;
    font-weight: 600;
    color: {C.TEXT};
}}
QLabel#muted {{
    color: {C.TEXT_MUTED};
}}
QLabel#faint {{
    color: {C.TEXT_FAINT};
    font-size: 9pt;
}}
QLabel#errorText {{
    color: {C.ERR};
}}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {C.SURFACE_2};
    color: {C.TEXT};
    border: 1px solid {C.BORDER};
    border-radius: {RADIUS_MD}px;
    padding: 8px 12px;
    min-height: 20px;
    selection-background-color: {C.ACCENT};
    selection-color: {C.ON_ACCENT};
}}
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {C.BORDER_LIGHT};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {C.ACCENT};
    background: {C.SURFACE_3};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {C.TEXT_FAINT};
    background: {C.SURFACE};
}}
QLineEdit#searchInput {{
    border-radius: {RADIUS_MD}px;
    padding: 10px 14px 10px 8px;
    font-size: 10.5pt;
}}
QComboBox {{
    padding-right: 28px;
    combobox-popup: 0;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 26px;
    border: none;
    background: transparent;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0;
    height: 0;
}}
QComboBox QAbstractItemView {{
    background: {C.SURFACE_2};
    color: {C.TEXT};
    border: 1px solid {C.BORDER_LIGHT};
    border-radius: {RADIUS_SM}px;
    padding: 4px;
    outline: 0;
    selection-background-color: {C.SURFACE_3};
    selection-color: {C.TEXT};
}}
QComboBox QAbstractItemView::item {{
    padding: 6px 10px;
    border-radius: {RADIUS_XS}px;
    min-height: 24px;
}}
QComboBox QAbstractItemView::item:hover {{
    background: {C.SURFACE_3};
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 18px;
    border: none;
    background: transparent;
    subcontrol-origin: border;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-position: top right;
    margin: 3px 3px 0 0;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-position: bottom right;
    margin: 0 3px 3px 0;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
    background: {C.SURFACE_3};
    border-radius: {RADIUS_XS}px;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: none;
    width: 0;
    height: 0;
    border: none;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: none;
    width: 0;
    height: 0;
    border: none;
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 28px;
}}
QPushButton {{
    border: none;
    border-radius: {RADIUS_MD}px;
    padding: 9px 16px;
    background: {C.SURFACE_2};
    color: {C.TEXT};
    font-weight: 500;
    min-height: 20px;
}}
QPushButton:hover {{
    background: {C.SURFACE_3};
}}
QPushButton:pressed {{
    background: {C.BORDER};
}}
QPushButton:disabled {{
    color: {C.TEXT_FAINT};
    background: {C.SURFACE};
}}
QPushButton[variant="primary"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {C.ACCENT}, stop:1 {C.ACCENT_2});
    color: {C.ON_ACCENT};
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {C.ACCENT_HOVER}, stop:1 {C.ACCENT_HOVER_2});
}}
QPushButton[variant="primary"]:pressed {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {C.ACCENT_PRESSED}, stop:1 {C.ACCENT_PRESSED_2});
}}
QPushButton[variant="primary"]:disabled {{
    background: {C.PRIMARY_DISABLED_BG};
    color: {C.PRIMARY_DISABLED_FG};
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    color: {C.TEXT_MUTED};
    border: 1px solid transparent;
}}
QPushButton[variant="ghost"]:hover {{
    background: {C.SURFACE_2};
    color: {C.TEXT};
}}
QPushButton[variant="secondary"] {{
    background: transparent;
    border: 1px solid {C.BORDER_LIGHT};
    color: {C.TEXT};
}}
QPushButton[variant="secondary"]:hover {{
    background: {C.SURFACE_2};
    border-color: {C.ACCENT};
}}
QPushButton[variant="danger"] {{
    background: {rgba(C.ERR, 0.12)};
    color: {C.ERR};
}}
QPushButton[variant="danger"]:hover {{
    background: {rgba(C.ERR, 0.22)};
}}
QPushButton[variant="danger"]:disabled {{
    background: {C.SURFACE};
    color: {C.TEXT_FAINT};
}}
QPushButton[size="small"] {{
    padding: 5px 12px;
    border-radius: {RADIUS_SM}px;
    font-size: 9.5pt;
    min-height: 18px;
}}
QPushButton[flat="true"] {{
    background: transparent;
    padding: 6px;
    border-radius: {RADIUS_SM}px;
}}
QPushButton[flat="true"]:hover {{
    background: {C.SURFACE_3};
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {C.BORDER_LIGHT};
    border-radius: {RADIUS_PILL}px;
    min-height: 36px;
}}
QScrollBar::handle:vertical:hover {{
    background: {C.SCROLL_HANDLE_HOVER};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {C.BORDER_LIGHT};
    border-radius: {RADIUS_PILL}px;
    min-width: 36px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0;
}}
QCheckBox {{
    color: {C.TEXT};
    spacing: 8px;
}}
QMenu {{
    background: {C.SURFACE_2};
    border: 1px solid {C.BORDER_LIGHT};
    border-radius: {RADIUS_SM}px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: {RADIUS_XS}px;
}}
QMenu::item:selected {{
    background: {C.SURFACE_3};
}}
QSplitter::handle {{
    background: {C.BORDER};
}}
"""


def _tooltip_palette() -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(C.SURFACE_3))
    palette.setColor(QPalette.Base, QColor(C.SURFACE_3))
    palette.setColor(QPalette.ToolTipBase, QColor(C.SURFACE_3))
    palette.setColor(QPalette.ToolTipText, QColor(C.TEXT))
    palette.setColor(QPalette.WindowText, QColor(C.TEXT))
    palette.setColor(QPalette.Text, QColor(C.TEXT))
    palette.setColor(QPalette.Button, QColor(C.SURFACE_3))
    palette.setColor(QPalette.ButtonText, QColor(C.TEXT))
    palette.setColor(QPalette.Highlight, QColor(C.SURFACE_2))
    palette.setColor(QPalette.HighlightedText, QColor(C.TEXT))
    palette.setColor(QPalette.PlaceholderText, QColor(C.TEXT_FAINT))
    return palette


def _is_tip_label(widget) -> bool:
    if widget is None:
        return False
    meta = widget.metaObject()
    return meta is not None and meta.className() == "QTipLabel"


class _TooltipThemeSync(QObject):
    """Keep native QToolTip windows on the active theme palette.

    Qt builds a tooltip's palette from the widget it is attached to. Widgets
    styled with a transparent background (flat buttons, cards, labels) carry a
    black Window colour, so their tooltips would otherwise show a dark window
    in the light theme.
    """

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Show and _is_tip_label(watched):
            watched.setPalette(_tooltip_palette())
        elif event.type() == QEvent.ToolTip:
            for widget in QApplication.topLevelWidgets():
                if _is_tip_label(widget):
                    widget.setPalette(_tooltip_palette())
        return False


def _sync_existing_tooltips() -> None:
    for widget in QApplication.topLevelWidgets():
        if _is_tip_label(widget):
            widget.setPalette(_tooltip_palette())


def apply_theme(app: QApplication, theme_name: str | None = None) -> None:
    if theme_name is not None:
        set_theme(theme_name)
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSize(10)
    font.setStyleStrategy(QFont.PreferAntialias)
    app.setFont(font)

    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(C.BG))
    palette.setColor(QPalette.WindowText, QColor(C.TEXT))
    palette.setColor(QPalette.Base, QColor(C.SURFACE))
    palette.setColor(QPalette.AlternateBase, QColor(C.SURFACE_2))
    palette.setColor(QPalette.Text, QColor(C.TEXT))
    palette.setColor(QPalette.Button, QColor(C.SURFACE_2))
    palette.setColor(QPalette.ButtonText, QColor(C.TEXT))
    palette.setColor(QPalette.ToolTipBase, QColor(C.SURFACE_3))
    palette.setColor(QPalette.ToolTipText, QColor(C.TEXT))
    palette.setColor(QPalette.Highlight, QColor(C.ACCENT))
    palette.setColor(QPalette.HighlightedText, QColor(C.ON_ACCENT))
    palette.setColor(QPalette.PlaceholderText, QColor(C.TEXT_FAINT))
    palette.setColor(QPalette.Link, QColor(C.ACCENT))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(C.TEXT_FAINT))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(C.TEXT_FAINT))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet())
    if not isinstance(getattr(app, "_tooltip_theme_sync", None), _TooltipThemeSync):
        sync = _TooltipThemeSync(app)
        app._tooltip_theme_sync = sync
        app.installEventFilter(sync)
    _sync_existing_tooltips()
    theme_bus.changed.emit(_current_theme)
