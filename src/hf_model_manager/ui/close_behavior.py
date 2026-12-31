"""Main-window close and exit handling, including inference confirmation."""
from __future__ import annotations

from PySide6.QtCore import QEventLoop
from PySide6.QtWidgets import QApplication

from ..config import CLOSE_ACTION_TRAY
from .widgets import ConfirmDialog


class WindowCloseHandler:
    """Decides whether a close hides to tray, exits, or asks for confirmation."""

    def __init__(self, window, ctx, tray=None):
        self.window = window
        self.ctx = ctx
        self.tray = tray
        self._exiting = False
        self._finalized = False
        self._confirming = False

    def has_active_inference(self) -> bool:
        inference = self.ctx.inference
        if inference is None:
            return False
        try:
            return bool(inference.active_runs())
        except Exception:  # noqa: BLE001 - safer to confirm than kill silently
            return True

    def _ask_exit_confirmation(self) -> bool:
        if not self.has_active_inference():
            return True
        tr = self.ctx.tr
        if not self.window.isVisible():
            self.window.show()
        self.window.raise_()
        self.window.activateWindow()
        self._confirming = True
        accepted = False
        loop = QEventLoop()

        def _on_accept() -> None:
            nonlocal accepted
            accepted = True

        try:
            dialog = ConfirmDialog.ask(
                self.window,
                tr("close.confirm_title"),
                tr("close.confirm_message"),
                tr("close.confirm_exit"),
                tr("close.confirm_cancel"),
                danger=True,
                on_confirm=_on_accept,
            )
            dialog.accepted.connect(loop.quit)
            dialog.rejected.connect(loop.quit)
            dialog.destroyed.connect(lambda *_: loop.quit())
            loop.exec()
        finally:
            self._confirming = False
        return accepted

    def finalize(self) -> None:
        if self._finalized:
            return
        self._finalized = True
        if self.tray is not None:
            self.tray.hide()
        inference = self.ctx.inference
        if inference is not None:
            try:
                inference.shutdown()
            except Exception:  # noqa: BLE001 - never block closing
                pass
        try:
            self.ctx.manager.shutdown()
        except Exception:  # noqa: BLE001 - never block closing
            pass

    def close_event(self, event) -> None:
        if self._exiting:
            event.accept()
            return
        if self._confirming:
            event.ignore()
            return
        if (self.ctx.settings.close_action == CLOSE_ACTION_TRAY
                and self.tray is not None and self.tray.ensure_visible()):
            event.ignore()
            self.window.hide()
            return
        if not self._ask_exit_confirmation():
            event.ignore()
            return
        self._exiting = True
        self.finalize()
        event.accept()

    def request_quit(self) -> bool:
        if self._exiting or self._confirming:
            return False
        if not self._ask_exit_confirmation():
            return False
        self._exiting = True
        self.finalize()
        self.window.hide()
        self.window.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()
        return True
