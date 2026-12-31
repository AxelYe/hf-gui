"""Application entry point and dependency wiring."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from .config import SettingsStore
from .core.download import DownloadManager
from .core.hub import HubService
from .core.inference import InferenceManager
from .i18n import ensure_locale_files, i18n
from .paths import APP_ID, APP_NAME, app_dir
from .ui import icons
from .ui.async_utils import configure_pool
from .ui.context import AppContext
from .ui.main_window import MainWindow, ManagerBridge
from .ui.theme import apply_theme


def _configure_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


def main(argv: list[str] | None = None) -> int:
    """Create the application, wire services and run the event loop."""
    _configure_windows_app_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setWindowIcon(icons.app_icon())
    configure_pool(16)
    try:
        ensure_locale_files()
    except Exception:  # noqa: BLE001 - translations fall back to bundled copies
        pass

    store = SettingsStore()
    settings = store.get()
    i18n.load(settings.language)
    apply_theme(app, settings.theme)

    hub = HubService(settings.effective_endpoint, settings.effective_proxy, settings.effective_token)
    bridge = ManagerBridge()
    manager = DownloadManager(
        hub,
        state_path=app_dir() / "downloads.json",
        listener=bridge.on_event,
        max_concurrent=settings.max_concurrent,
        speed_limit_kbps=settings.speed_limit_kbps,
    )
    inference = InferenceManager(store=store, listener=bridge.on_event)
    ctx = AppContext(hub=hub, manager=manager, store=store, i18n=i18n, inference=inference)
    window = MainWindow(ctx, bridge)
    window.show()
    smoke = os.environ.get("HF_MODEL_MANAGER_SMOKE")
    if smoke:
        # Automation hook: open the window and quit after a short delay.
        try:
            delay_ms = max(100, int(float(smoke) * 1000))
        except ValueError:
            delay_ms = 1500
        QTimer.singleShot(delay_ms, lambda: app.exit(0))
    try:
        return int(app.exec())
    finally:
        inference.shutdown()
        manager.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
