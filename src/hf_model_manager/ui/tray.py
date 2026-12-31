"""System tray icon with themed context menu and double-click restore."""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QSystemTrayIcon

from . import icons
from .widgets import ActionMenu


class SystemTray(QObject):
    """Application-owned tray icon; delegates actions to the current window."""

    def __init__(self, ctx, parent: QObject | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.menu = ActionMenu(None)
        self.show_action = self.menu.addAction("")
        self.quit_action = self.menu.addAction("")
        self.show_action.triggered.connect(lambda _checked=False: self._delegate("show_from_tray"))
        self.quit_action.triggered.connect(lambda _checked=False: self._delegate("request_quit"))
        self.icon = QSystemTrayIcon(icons.app_icon(), self)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._on_activated)
        self._visible = False
        self.retranslate()

    def _delegate(self, method: str) -> None:
        window = getattr(self.ctx, "window", None)
        handler = getattr(window, method, None)
        if callable(handler):
            handler()

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._delegate("show_from_tray")

    def is_available(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def ensure_visible(self) -> bool:
        if not self.is_available():
            return False
        if not self._visible:
            self.icon.show()
            self._visible = True
        return True

    def hide(self) -> None:
        self.icon.hide()
        self._visible = False

    def refresh(self) -> None:
        self.icon.setIcon(icons.app_icon())
        self.retranslate()

    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.icon.setToolTip(tr("tray.tooltip"))
        self.show_action.setText(tr("tray.show"))
        self.quit_action.setText(tr("tray.exit"))
