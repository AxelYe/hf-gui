"""Tests for close-button behavior, system tray, and inference quit confirmation."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget

from hf_model_manager.config import Settings, SettingsStore
from hf_model_manager.i18n import Translator
from hf_model_manager.ui import close_behavior
from hf_model_manager.ui.close_behavior import WindowCloseHandler
from hf_model_manager.ui.context import AppContext
from hf_model_manager.ui.pages.settings import SettingsPage
from hf_model_manager.ui.tray import SystemTray
from hf_model_manager.ui.widgets import ThemedButton


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeEvent:
    def __init__(self):
        self.accepted = False
        self.ignored = False

    def accept(self):
        self.accepted = True
        self.ignored = False

    def ignore(self):
        self.ignored = True
        self.accepted = False


class FakeInference:
    def __init__(self, runs=()):
        self.runs = tuple(runs)
        self.shutdown_count = 0

    def active_runs(self):
        return self.runs

    def shutdown(self, *args, **kwargs):
        self.shutdown_count += 1


class FakeManager:
    def __init__(self):
        self.shutdown_count = 0
        self.configured = []

    def shutdown(self):
        self.shutdown_count += 1

    def configure(self, *args):
        self.configured.append(args)


class FakeHub:
    def __init__(self):
        self.configured = []

    def configure(self, *args):
        self.configured.append(args)


class FakeTray:
    def __init__(self, available=True):
        self.available = available
        self.hidden = False

    def ensure_visible(self):
        if not self.available:
            return False
        return True

    def hide(self):
        self.hidden = True


class CloseWindow(QWidget):
    def __init__(self, handler=None):
        super().__init__()
        self.handler = handler

    def closeEvent(self, event):
        if self.handler is None:
            super().closeEvent(event)
        else:
            self.handler.close_event(event)


def make_context(inference=None, manager=None, close_action="tray"):
    store = SettingsStore.__new__(SettingsStore)
    return SimpleNamespace(
        settings=Settings(close_action=close_action),
        inference=inference,
        manager=manager or FakeManager(),
        tr=lambda key, **kwargs: key,
    )


def test_default_close_action_hides_to_tray_without_stopping_inference(app):
    inference = FakeInference(runs=(object(),))
    manager = FakeManager()
    ctx = make_context(inference, manager, close_action="tray")
    tray = FakeTray()
    window = CloseWindow()
    handler = WindowCloseHandler(window, ctx, tray)
    window.handler = handler
    window.show()
    app.processEvents()

    window.close()
    app.processEvents()

    assert not window.isVisible()
    assert inference.shutdown_count == 0
    assert manager.shutdown_count == 0
    assert tray.hidden is False


def test_exit_action_without_active_runs_exits_and_shuts_down(app):
    inference = FakeInference(runs=())
    manager = FakeManager()
    ctx = make_context(inference, manager, close_action="exit")
    tray = FakeTray()
    window = CloseWindow()
    handler = WindowCloseHandler(window, ctx, tray)
    window.handler = handler
    window.show()
    app.processEvents()

    window.close()
    app.processEvents()

    assert not window.isVisible()
    assert inference.shutdown_count == 1
    assert manager.shutdown_count == 1
    assert tray.hidden is True


def test_exit_action_with_active_runs_requires_confirmation(app):
    inference = FakeInference(runs=(object(),))
    manager = FakeManager()
    ctx = make_context(inference, manager, close_action="exit")
    tray = FakeTray()
    window = CloseWindow()
    handler = WindowCloseHandler(window, ctx, tray)
    window.handler = handler
    window.show()
    app.processEvents()
    asks = []
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(handler, "_ask_exit_confirmation", lambda: asks.append(1) or False)
        window.close()
        app.processEvents()
        assert window.isVisible()
        assert inference.shutdown_count == 0
        assert manager.shutdown_count == 0
        assert tray.hidden is False

        monkeypatch.setattr(handler, "_ask_exit_confirmation", lambda: True)
        window.close()
        app.processEvents()
        assert not window.isVisible()
        assert inference.shutdown_count == 1
        assert manager.shutdown_count == 1
        assert tray.hidden is True
        assert len(asks) == 1
    finally:
        monkeypatch.undo()


def test_tray_unavailable_falls_back_to_exit_flow(app):
    inference = FakeInference(runs=())
    manager = FakeManager()
    ctx = make_context(inference, manager, close_action="tray")
    tray = FakeTray(available=False)
    window = CloseWindow()
    handler = WindowCloseHandler(window, ctx, tray)
    window.handler = handler
    window.show()
    app.processEvents()

    window.close()
    app.processEvents()

    assert not window.isVisible()
    assert inference.shutdown_count == 1
    assert manager.shutdown_count == 1


def test_confirm_dialog_cancel_and_confirm_paths(app):
    for confirm in (False, True):
        inference = FakeInference(runs=(object(),))
        ctx = make_context(inference, FakeManager(), close_action="exit")
        window = CloseWindow()
        handler = WindowCloseHandler(window, ctx, FakeTray())
        window.handler = handler

        def click_button():
            for button in window.findChildren(ThemedButton):
                if button.text() == ("close.confirm_exit" if confirm else "close.confirm_cancel"):
                    button.click()
                    return
            QTimer.singleShot(10, click_button)

        QTimer.singleShot(0, click_button)
        result = handler._ask_exit_confirmation()
        assert result is confirm


def test_request_quit_confirms_only_when_inference_active(app, monkeypatch):
    class FakeApplication:
        quit_calls = 0

        @classmethod
        def instance(cls):
            return cls

        @classmethod
        def quit(cls):
            cls.quit_calls += 1

    monkeypatch.setattr(close_behavior, "QApplication", FakeApplication)

    inference = FakeInference(runs=(object(),))
    manager = FakeManager()
    ctx = make_context(inference, manager, close_action="tray")
    tray = FakeTray()
    window = CloseWindow()
    handler = WindowCloseHandler(window, ctx, tray)
    window.handler = handler
    window.show()
    app.processEvents()
    answers = [False, True]
    monkeypatch.setattr(handler, "_ask_exit_confirmation", lambda: answers.pop(0))

    assert handler.request_quit() is False
    assert inference.shutdown_count == 0
    assert FakeApplication.quit_calls == 0
    assert window.isVisible()

    assert handler.request_quit() is True
    assert inference.shutdown_count == 1
    assert manager.shutdown_count == 1
    assert tray.hidden is True
    assert not window.isVisible()
    assert FakeApplication.quit_calls == 1


def test_settings_close_action_default_save_and_retranslate(app, tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    hub = FakeHub()
    manager = FakeManager()
    ctx = AppContext(hub=hub, manager=manager, store=store, i18n=Translator("zh_CN"), inference=None)
    page = SettingsPage(ctx)
    try:
        combo = page.close_action_combo
        assert [combo.itemData(i) for i in range(combo.count())] == ["exit", "tray"]
        assert combo.currentData() == "tray"
        assert combo.itemText(combo.findData("exit")) == "退出程序"
        assert combo.itemText(combo.findData("tray")) == "缩小到系统托盘"

        combo.setCurrentIndex(combo.findData("exit"))
        page._save()
        assert store.get().close_action == "exit"
        assert store.get().theme == "dark"
        assert hub.configured and manager.configured

        ctx.i18n.set_language("en_US")
        page.retranslate()
        assert combo.itemText(combo.findData("exit")) == "Exit Program"
        assert combo.itemText(combo.findData("tray")) == "Minimize to System Tray"
    finally:
        page.deleteLater()


def test_system_tray_actions_and_double_click_delegate_to_current_window(app):
    calls = []

    class TrayWindow:
        def show_from_tray(self):
            calls.append("show")

        def request_quit(self):
            calls.append("quit")

    ctx = SimpleNamespace(window=TrayWindow(), tr=lambda key, **kwargs: key)
    tray = SystemTray(ctx)
    assert tray.show_action.text() == "tray.show"
    assert tray.quit_action.text() == "tray.exit"
    assert tray.icon.toolTip() == "tray.tooltip"

    tray.show_action.trigger()
    tray.quit_action.trigger()
    tray.icon.activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
    tray.icon.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert calls == ["show", "quit", "show"]

    ctx.window = TrayWindow()
    tray.show_action.trigger()
    assert calls == ["show", "quit", "show", "show"]
