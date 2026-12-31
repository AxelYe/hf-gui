"""UI tests for inference engine dialogs, cards, sidebar panel and local page."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from test_inference import FakePopen, _spec, inf_env  # noqa: F401

from PySide6.QtCore import QEvent, QPoint, QSize
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

from hf_model_manager.core.inference import EVENT_INFERENCE, InferenceError, RunSnapshot
from hf_model_manager.core.local_models import LocalFile, LocalModel
from hf_model_manager.i18n import Translator
from hf_model_manager.ui.context import AppContext
from hf_model_manager.ui.pages.local import LocalModelCard, LocalPage
from hf_model_manager.ui.pages.common import CardGrid
from hf_model_manager.ui.run_dialog import RunModelDialog
from hf_model_manager.ui.run_panel import RunStatusPanel
from hf_model_manager.ui.widgets import ElidedLabel, IconButton, ProgressBar, ToggleSwitch


def _local_with_files(folder: Path, *files: Path) -> LocalModel:
    return LocalModel(
        path=folder,
        repo_id="org/demo",
        files=[LocalFile(p.name, p.stat().st_size, True) for p in files],
    )


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _local_model(gguf_path: Path) -> LocalModel:
    return LocalModel(
        path=gguf_path.parent,
        repo_id="org/demo",
        files=[LocalFile(gguf_path.name, gguf_path.stat().st_size, True)],
    )


@pytest.fixture
def ui_ctx(inf_env):
    manager, store, _events, _model_path = inf_env
    context = AppContext(
        hub=None,  # type: ignore[arg-type]
        manager=None,  # type: ignore[arg-type]
        store=store,
        i18n=Translator("zh_CN"),
        inference=manager,
    )
    context.toasts = []  # type: ignore[attr-defined]
    context.toast = lambda text, kind="info": context.toasts.append((kind, text))  # type: ignore[attr-defined]
    return context


def test_run_dialog_defaults_and_mode_switch(app, ui_ctx, inf_env):
    _manager, _store, _events, model_path = inf_env
    local = _local_model(model_path)
    dialog = RunModelDialog(ui_ctx, local)
    assert dialog.engine_combo.currentData() == "llama.cpp"
    modes = [dialog.mode_combo.itemData(i) for i in range(dialog.mode_combo.count())]
    assert modes == ["server", "tts"]
    assert [dialog.mode_combo.itemText(i) for i in range(dialog.mode_combo.count())] == [
        "llama serve", ui_ctx.tr("engine.mode.tts"),
    ]
    assert dialog.mode_combo.currentData() == "server"
    assert not dialog.server_box.isHidden() and dialog.tts_box.isHidden()
    assert dialog.model_file_combo.currentData() == str(model_path)
    assert dialog.mmproj_combo.count() == 1 and dialog.mmproj_combo.currentData() == ""
    assert 1 <= dialog.port_spin.value() <= 65535
    assert dialog.ngl_spin.value() == 99 and dialog.ctx_spin.value() == 4096
    assert dialog.threads_spin.value() == 0 and dialog.host_edit.text() == "127.0.0.1"
    executable = ui_ctx.settings.engine_paths["llama.cpp"]["server"]
    assert executable in dialog.executable_label.text()

    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    assert dialog.server_box.isHidden() and not dialog.tts_box.isHidden()
    default_output = Path(dialog.output_edit.text())
    assert default_output.name == "tts_output.wav" and default_output.parent == model_path.parent
    tts_executable = ui_ctx.settings.engine_paths["llama.cpp"]["tts"]
    assert tts_executable in dialog.executable_label.text()
    assert dialog.run_btn.isEnabled()


def test_settings_engine_path_label_uses_llama_executable(app, ui_ctx, inf_env):
    from hf_model_manager.ui.pages.settings import SettingsPage

    page = SettingsPage(ui_ctx)
    rows = {row["mode"].id: row["label"].text() for row in page._engine_path_rows}
    expected = ui_ctx.tr("settings.engine_path", engine="llama.cpp", mode="llama")
    assert rows["server"] == expected
    assert "llama 可执行文件" in rows["server"]
    assert "llama serve" not in rows["server"]
    assert rows["tts"] == ui_ctx.tr("settings.engine_path", engine="llama.cpp", mode="llama-tts")
    assert ui_ctx.tr("engine.mode.server") == "llama serve"
    server_edit = page.engine_path_edits[("llama.cpp", "server")]
    assert server_edit.placeholderText() == ui_ctx.tr("settings.engine_path_placeholder")
    assert "llama.exe" in server_edit.placeholderText()


def test_run_dialog_height_follows_content_after_mode_switch(app, ui_ctx, inf_env):
    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.show()
    app.processEvents()
    try:
        def expected_height() -> int:
            layout = dialog.layout()
            height = layout.heightForWidth(dialog.width()) if layout.hasHeightForWidth() else layout.sizeHint().height()
            return max(height, layout.minimumSize().height(), dialog.minimumSizeHint().height())

        server_height = dialog.height()
        assert server_height == expected_height()
        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
        app.processEvents()
        tts_height = dialog.height()
        assert tts_height == expected_height()
        assert tts_height > server_height
        # Switching back used to leave a blank strip the height of the hidden
        # llama-tts section because the layout hint was stale inside the signal.
        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("server"))
        app.processEvents()
        assert dialog.height() == expected_height() == server_height
        dialog._show_error("invalid output path")
        app.processEvents()
        assert dialog.height() == expected_height() > server_height
        dialog._show_error("")
        app.processEvents()
        assert dialog.height() == expected_height() == server_height
    finally:
        dialog.close()


def test_run_dialog_parameters_card_scrolls_above_400px(app, ui_ctx, inf_env):
    from hf_model_manager.ui.run_dialog import PARAMS_MAX_HEIGHT

    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.show()
    app.processEvents()
    try:
        assert PARAMS_MAX_HEIGHT == 400
        assert dialog.params_card.maximumHeight() == 400
        bar = dialog.params_scroll.verticalScrollBar()
        # The server mode form fits inside the cap: no scrollbar and no blank
        # space between the last row and the card bottom.
        server_card_height = dialog.params_card.height()
        server_scroll_height = dialog.params_scroll.height()
        server_dialog_height = dialog.height()
        assert server_card_height < PARAMS_MAX_HEIGHT
        assert not bar.isVisible()
        assert bar.maximum() == 0
        assert server_scroll_height == dialog.params_body.heightForWidth(
            dialog.params_scroll.viewport().width()
        )

        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
        app.processEvents()
        assert dialog.params_card.height() == PARAMS_MAX_HEIGHT
        assert bar.isVisible()
        assert bar.maximum() > 0
        assert dialog.params_scroll.viewport().height() < dialog.params_body.sizeHint().height()
        assert dialog.height() > server_dialog_height

        dialog.tts_split_toggle.setChecked(True)
        app.processEvents()
        assert dialog.params_card.height() == PARAMS_MAX_HEIGHT
        assert dialog.params_scroll.verticalScrollBar().maximum() > 0

        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("server"))
        app.processEvents()
        assert dialog.params_card.height() == server_card_height
        assert dialog.params_scroll.height() == server_scroll_height
        assert not dialog.params_scroll.verticalScrollBar().isVisible()
        assert dialog.height() == server_dialog_height
    finally:
        dialog.close()


def test_run_dialog_starts_server_run(app, ui_ctx, inf_env):
    manager, _store, events, model_path = inf_env
    local = _local_model(model_path)
    dialog = RunModelDialog(ui_ctx, local)
    port = dialog.port_spin.value()
    dialog.ngl_spin.setValue(12)
    dialog.ctx_spin.setValue(2048)
    dialog.threads_spin.setValue(4)
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    run = dialog.started_run
    assert run is not None and run.mode == "server"
    assert run.status == "running" and run.host == "127.0.0.1" and run.port == port
    assert list(run.argv)[1:] == [
        "serve", "-m", str(model_path), "--host", "127.0.0.1", "--port", str(port),
        "-c", "2048", "-ngl", "12", "-t", "4",
    ]
    assert Path(run.log_path).is_file()
    assert Path(run.log_path).parent == Path(manager._log_dir)
    assert any(event == EVENT_INFERENCE for event, _payload in events)
    assert manager.is_active("org/demo")


def test_run_dialog_lists_devices_and_passes_selected_device(app, ui_ctx, inf_env, monkeypatch):
    from hf_model_manager.core.inference.llama_cpp import LlamaCppAdapter

    _manager, _store, _events, model_path = inf_env
    calls = []

    def fake_list(self, settings, app_dir=None):
        calls.append((settings, app_dir))
        return [("CUDA0", "CUDA0: Test GPU"), ("CPU", "CPU: Test CPU")]

    monkeypatch.setattr(LlamaCppAdapter, "list_devices", fake_list)
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    try:
        assert not dialog.device_box.isHidden()
        assert [dialog.device_combo.itemData(i) for i in range(dialog.device_combo.count())] == [
            "", "none", "CUDA0",
        ]
        assert [dialog.device_combo.itemText(i) for i in range(dialog.device_combo.count())] == [
            ui_ctx.tr("run.device_none"), ui_ctx.tr("run.device_cpu"), "CUDA0: Test GPU",
        ]
        assert dialog.device_combo.currentData() == ""
        assert dialog.device_hint.text() == ui_ctx.tr("run.device_hint")
        assert len(calls) == 1 and calls[0][0] is ui_ctx.settings

        dialog.device_combo.setCurrentIndex(dialog.device_combo.findData("CUDA0"))
        dialog.run_btn.click()
        run = dialog.started_run
        assert run is not None
        idx = list(run.argv).index("--device")
        assert list(run.argv[idx:idx + 2]) == ["--device", "CUDA0"]

        tts_dialog = RunModelDialog(ui_ctx, _local_model(model_path))
        try:
            tts_dialog.mode_combo.setCurrentIndex(tts_dialog.mode_combo.findData("tts"))
            tts_dialog.prompt_edit.setPlainText("hello")
            tts_dialog.output_edit.setText(str(model_path.parent / "device.wav"))
            tts_dialog.device_combo.setCurrentIndex(tts_dialog.device_combo.findData("none"))
            tts_dialog.run_btn.click()
            tts_run = tts_dialog.started_run
            assert tts_run is not None and tts_run.mode == "tts"
            idx = list(tts_run.argv).index("--device")
            assert list(tts_run.argv[idx:idx + 2]) == ["--device", "none"]
            ngl_idx = list(tts_run.argv).index("-ngl")
            assert list(tts_run.argv[ngl_idx:ngl_idx + 2]) == ["-ngl", "0"]
        finally:
            tts_dialog.close()
    finally:
        dialog.close()


def test_run_dialog_device_list_failure_keeps_default_and_shows_hint(app, ui_ctx, inf_env, monkeypatch):
    from hf_model_manager.core.inference.llama_cpp import LlamaCppAdapter

    def fail_list(self, settings, app_dir=None):
        raise InferenceError("no backend available")

    monkeypatch.setattr(LlamaCppAdapter, "list_devices", fail_list)
    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    try:
        assert not dialog.device_box.isHidden()
        assert dialog.device_combo.count() == 2
        assert [dialog.device_combo.itemData(i) for i in range(dialog.device_combo.count())] == ["", "none"]
        assert dialog.device_combo.currentData() == ""
        assert "no backend available" in dialog.device_hint.text()
        assert dialog.error_label.isHidden()
        dialog.run_btn.click()
        run = dialog.started_run
        assert run is not None and "--device" not in run.argv
    finally:
        dialog.close()


def test_run_dialog_cpu_disables_ngl_and_restores_value(app, ui_ctx, inf_env, monkeypatch):
    from hf_model_manager.core.inference.llama_cpp import LlamaCppAdapter

    monkeypatch.setattr(
        LlamaCppAdapter, "list_devices",
        lambda self, settings, app_dir=None: [("CUDA0", "CUDA0: Test GPU")],
    )
    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    try:
        assert not dialog.ngl_field.isHidden()
        assert dialog.ngl_spin.isEnabled()
        dialog.ngl_spin.setValue(17)
        dialog.device_combo.setCurrentIndex(dialog.device_combo.findData("none"))
        assert not dialog.ngl_field.isHidden()
        assert not dialog.ngl_spin.isEnabled()
        assert dialog.ngl_spin.value() == 0
        dialog.run_btn.click()
        run = dialog.started_run
        assert run is not None
        idx = list(run.argv).index("--device")
        assert list(run.argv[idx:idx + 2]) == ["--device", "none"]
        ngl_idx = list(run.argv).index("-ngl")
        assert list(run.argv[ngl_idx:ngl_idx + 2]) == ["-ngl", "0"]
    finally:
        dialog.close()

    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    try:
        dialog.ngl_spin.setValue(17)
        dialog.device_combo.setCurrentIndex(dialog.device_combo.findData("none"))
        assert not dialog.ngl_field.isHidden()
        assert not dialog.ngl_spin.isEnabled()
        dialog.device_combo.setCurrentIndex(dialog.device_combo.findData("CUDA0"))
        assert not dialog.ngl_field.isHidden()
        assert dialog.ngl_spin.isEnabled()
        assert dialog.ngl_spin.value() == 17
    finally:
        dialog.close()


def test_run_dialog_locks_host_and_port_for_running_service(app, ui_ctx, inf_env, monkeypatch):
    from hf_model_manager.core.inference.llama_cpp import LlamaCppAdapter

    def fake_address(self, settings, app_dir=None):
        return ("127.0.0.1", 8155)

    monkeypatch.setattr(LlamaCppAdapter, "background_service_address", fake_address)
    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    try:
        assert dialog.host_edit.text() == "127.0.0.1"
        assert dialog.port_spin.value() == 8155
        assert not dialog.host_edit.isEnabled()
        assert not dialog.port_spin.isEnabled()
        assert not dialog.port_auto_btn.isEnabled()
        assert dialog.host_edit.toolTip() == ui_ctx.tr("run.service_locked_hint")

        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
        assert dialog.host_edit.isEnabled()
        assert dialog.port_spin.isEnabled()
        assert dialog.port_auto_btn.isEnabled()
        assert dialog.host_edit.toolTip() == ""

        dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("server"))
        assert not dialog.host_edit.isEnabled()
        assert not dialog.port_spin.isEnabled()
        assert not dialog.port_auto_btn.isEnabled()

        dialog.run_btn.click()
        run = dialog.started_run
        assert run is not None and run.host == "127.0.0.1" and run.port == 8155
        argv = list(run.argv)
        assert argv[argv.index("--port") + 1] == "8155"

        monkeypatch.setattr(
            LlamaCppAdapter, "background_service_address",
            lambda self, settings, app_dir=None: None,
        )
        dialog._refresh_service_lock()
        assert dialog.host_edit.isEnabled()
        assert dialog.port_spin.isEnabled()
        assert dialog.port_auto_btn.isEnabled()
    finally:
        dialog.close()


def test_run_dialog_tts_validation_and_start(app, ui_ctx, inf_env, tmp_path):
    manager, _store, _events, model_path = inf_env
    local = _local_model(model_path)
    dialog = RunModelDialog(ui_ctx, local)
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    dialog.output_edit.setText(str(tmp_path / "out" / "hello.wav"))
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.error_label.isHidden()
    assert dialog.error_label.text()
    prefix = ui_ctx.tr("run.start_failed", detail="x").split("x")[0]
    assert dialog.error_label.text().startswith(prefix)
    assert dialog.started_run is None
    assert manager.snapshot() == ()

    dialog.prompt_edit.setPlainText("hello tts")
    dialog.speaker_edit.setText(str(tmp_path / "missing-speaker.wav"))
    dialog.run_btn.click()
    assert dialog.started_run is None and manager.snapshot() == ()

    dialog.speaker_edit.setText("")
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    run = dialog.started_run
    assert run is not None and run.mode == "tts"
    assert run.port is None and run.host == ""
    argv = list(run.argv)
    assert "-p" in argv and "hello tts" in argv
    assert "--output" in argv and str(tmp_path / "out" / "hello.wav") in argv
    assert (tmp_path / "out").is_dir()
    assert Path(run.log_path).is_file()
    assert manager.runs_for_model("org/demo")[0].run_id == run.run_id
    assert run.batch_id == "" and run.task_index == 0 and run.task_total == 0


def test_run_dialog_rejects_model_without_gguf(app, ui_ctx, inf_env, tmp_path):
    model_path = inf_env[3]
    local = LocalModel(path=model_path.parent, repo_id="org/demo", files=[])
    dialog = RunModelDialog(ui_ctx, local)
    assert not dialog.run_btn.isEnabled()
    assert dialog.error_label.text() == ui_ctx.tr("run.no_gguf")
    assert not dialog.model_file_combo.isEnabled()


def test_run_dialog_auto_matches_and_overrides_mmproj(app, ui_ctx, inf_env, tmp_path):
    manager, _store, _events, model_path = inf_env
    folder = model_path.parent
    second_model = folder / "second-model-Q4_K_M.gguf"
    best = folder / "zeta-mmproj-demo-F16.gguf"
    weak = folder / "alpha-mmproj-other-F16.gguf"
    second_mmproj = folder / "mmproj-second-model-F16.gguf"
    for path in (second_model, best, weak, second_mmproj):
        path.write_bytes(b"GGUF")
    local = _local_with_files(folder, model_path, second_model, best, weak, second_mmproj)
    dialog = RunModelDialog(ui_ctx, local)

    # mmproj files never appear as the main model file; the best match is preselected.
    model_items = [dialog.model_file_combo.itemData(i) for i in range(dialog.model_file_combo.count())]
    assert model_items == [str(model_path), str(second_model)]
    assert [dialog.mmproj_combo.itemData(i) for i in range(dialog.mmproj_combo.count())] == [
        "", str(best), str(weak), str(second_mmproj),
    ]
    assert dialog.mmproj_combo.currentData() == str(best)

    # Choosing another model file re-runs the match for that model's folder.
    dialog.model_file_combo.setCurrentIndex(dialog.model_file_combo.findData(str(second_model)))
    assert dialog.mmproj_combo.currentData() == str(second_mmproj)

    # The auto-selected value can be changed manually, including clearing it.
    dialog.model_file_combo.setCurrentIndex(dialog.model_file_combo.findData(str(model_path)))
    dialog.mmproj_combo.setCurrentIndex(dialog.mmproj_combo.findData(str(weak)))
    assert dialog.mmproj_combo.currentData() == str(weak)
    dialog.mmproj_combo.setCurrentIndex(dialog.mmproj_combo.findData(""))
    assert dialog.mmproj_combo.currentData() == ""

    dialog.ngl_spin.setValue(7)
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    first = dialog.started_run
    assert first is not None and "--mmproj" not in first.argv

    # A fresh dialog selects the match automatically and passes --mmproj to llama serve.
    dialog2 = RunModelDialog(ui_ctx, local)
    assert dialog2.mmproj_combo.currentData() == str(best)
    dialog2.run_btn.click()
    assert dialog2.result() == QDialog.DialogCode.Accepted
    second = dialog2.started_run
    assert second is not None
    argv = list(second.argv)
    assert argv[argv.index("--mmproj") + 1] == str(best)
    assert argv.count("--mmproj") == 1
    assert manager.is_active("org/demo")


def test_run_dialog_mmproj_browse_overrides_auto_match(app, ui_ctx, inf_env, monkeypatch):
    from hf_model_manager.ui import run_dialog as run_dialog_module

    _manager, _store, _events, model_path = inf_env
    folder = model_path.parent
    auto = folder / "mmproj-demo-F16.gguf"
    auto.write_bytes(b"GGUF")
    external = model_path.parents[1] / "custom-mmproj-Q8_0.gguf"
    external.write_bytes(b"GGUF")
    local = _local_with_files(folder, model_path, auto)
    dialog = RunModelDialog(ui_ctx, local)
    assert dialog.mmproj_combo.currentData() == str(auto)

    monkeypatch.setattr(
        run_dialog_module.QFileDialog, "getOpenFileName",
        lambda *args, **kwargs: (str(external), "GGUF (*.gguf)"),
    )
    dialog.mmproj_browse_btn.click()
    assert dialog.mmproj_combo.currentData() == str(external)
    assert dialog.mmproj_combo.currentText() == external.name

    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    run = dialog.started_run
    assert run is not None
    argv = list(run.argv)
    assert argv[argv.index("--mmproj") + 1] == str(external)


def test_local_card_run_and_stop_controls(app, ui_ctx, inf_env):
    manager, _store, _events, model_path = inf_env
    local = _local_model(model_path)
    calls: list[str] = []
    card = LocalModelCard(
        ui_ctx, local,
        lambda m: calls.append("details"),
        lambda m: calls.append("delete"),
        lambda m: calls.append("open"),
        lambda m: calls.append("copy"),
        lambda m: calls.append("run"),
        lambda m: calls.append("stop"),
        run=None,
    )
    assert not card._run_btn.isHidden() and card._stop_btn.isHidden()
    assert card._run_pill.isHidden()
    card._run_btn.click()
    assert calls == ["run"]

    run = manager.start(_spec(model_path))
    card.set_run(run)
    assert not card._run_pill.isHidden()
    assert card._run_pill.text() == ui_ctx.tr("local.badge.running")
    assert card._run_btn.isHidden() and not card._stop_btn.isHidden()
    assert card._stop_btn.isEnabled()
    assert card._stop_btn.text() == ui_ctx.tr("local.stop_run")
    card._stop_btn.click()
    assert calls == ["run", "stop"]

    from dataclasses import replace
    card.set_run(replace(run, status="stopping"))
    assert not card._run_pill.isHidden()
    assert card._run_pill.text() == ui_ctx.tr("runpanel.status.stopping")
    assert not card._stop_btn.isEnabled()

    from conftest import wait_until
    manager.stop(run.run_id)
    wait_until(lambda: manager.get(run.run_id).status == "stopped", timeout=3)
    card.set_run(None)
    assert card._run_pill.isHidden() and not card._run_btn.isHidden()
    assert card._stop_btn.isHidden()


def test_run_panel_lists_runs_and_stops(app, ui_ctx, inf_env, tmp_path):
    from conftest import wait_until

    manager, _store, _events, model_path = inf_env
    tr = ui_ctx.tr
    panel = RunStatusPanel(ui_ctx)
    assert panel.runs() == ()
    assert not panel._empty.isHidden() and panel._scroll.isHidden()
    assert panel._title.text() == tr("runpanel.title")
    assert panel._empty.text() == tr("runpanel.empty")

    run = manager.start(_spec(model_path))
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    assert [r.run_id for r in panel.runs()] == [run.run_id]
    assert panel._count.text() == "1" and not panel._count.isHidden()
    assert panel._empty.isHidden() and not panel._scroll.isHidden()
    texts = [w.text() for w in panel._content.findChildren(ElidedLabel)]
    assert "Demo Model" in texts
    assert f"llama.cpp · {tr('engine.mode.server')}" in texts
    assert f"{tr('runpanel.status.running')} · 127.0.0.1:8123" in texts
    stops = [b for b in panel._content.findChildren(IconButton) if b.toolTip() == tr("runpanel.stop")]
    assert len(stops) == 1
    stops[0].click()
    wait_until(lambda: manager.get(run.run_id).status == "stopped", timeout=3)
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    assert panel.runs() == ()
    assert panel._empty.isHidden() is False and panel._scroll.isHidden()
    assert panel._count.isHidden()

    tts = RunSnapshot(
        run_id="tts-run", model_id="org/demo", model_name="Voice Model",
        model_path=str(model_path), engine_id="llama.cpp", engine_name="llama.cpp",
        mode="tts", executable="llama-tts", argv=(), status="starting", pid=1,
        created_at=1.0, port=None, output_path=str(tmp_path / "voice.wav"),
        log_path=str(tmp_path / "tts.log"),
    )
    panel.set_runs((tts,))
    QApplication.processEvents()
    texts = [w.text() for w in panel._content.findChildren(ElidedLabel)]
    assert "Voice Model" in texts
    assert f"llama.cpp · {tr('engine.mode.tts')}" in texts
    assert f"{tr('runpanel.status.starting')} · voice.wav" in texts
    panel.set_runs(())
    QApplication.processEvents()
    assert panel.runs() == ()


def test_local_page_follows_inference_events(app, ui_ctx, inf_env, monkeypatch):
    from conftest import wait_until

    manager, _store, _events, model_path = inf_env
    local = _local_model(model_path)
    monkeypatch.setattr(LocalPage, "_rescan", lambda self: None)
    page = LocalPage(ui_ctx)
    page._models = [local]
    page._apply_filter()
    assert len(page._cards) == 1
    card = page._cards[0]
    assert not card._run_btn.isHidden() and card._stop_btn.isHidden()

    run = manager.start(_spec(model_path))
    page.on_manager_event(EVENT_INFERENCE, manager.snapshot())
    assert not card._run_pill.isHidden()
    assert card._run_pill.text() == ui_ctx.tr("local.badge.running")
    assert card._run_btn.isHidden() and not card._stop_btn.isHidden()

    page._stop_model(local)
    wait_until(lambda: manager.get(run.run_id).status == "stopped", timeout=3)
    page.on_manager_event(EVENT_INFERENCE, manager.snapshot())
    assert card._run_pill.isHidden() and not card._run_btn.isHidden()
    assert card._stop_btn.isHidden()
    assert page._runs == {}

    # A new card built while a run is active picks up the stored state.
    running = manager.start(_spec(model_path))
    page._sync_runs()
    page._apply_filter()
    fresh = page._cards[0]
    assert fresh.run is not None and fresh.run.run_id == running.run_id
    assert not fresh._run_pill.isHidden() and not fresh._stop_btn.isHidden()
    page._stop_model(local)
    wait_until(lambda: manager.get(running.run_id).status == "stopped", timeout=3)
    page.on_show()
    assert page._cards[0]._run_pill.isHidden()
    page.deleteLater()
    QApplication.processEvents()


def test_sidebar_run_panel_sits_directly_above_settings(app, ui_ctx, inf_env):
    from hf_model_manager.ui.main_window import NAV_ICONS, NAV_ORDER, Sidebar

    sidebar = Sidebar()
    for key in NAV_ORDER:
        sidebar.add_nav(key, ui_ctx.tr(f"nav.{key}"), NAV_ICONS[key])
    panel = RunStatusPanel(ui_ctx)
    sidebar.add_status_panel(panel)
    layout = sidebar._lay
    settings_index = layout.indexOf(sidebar.buttons["settings"])
    panel_index = layout.indexOf(panel)
    assert settings_index > 0 and panel_index == settings_index - 1
    assert layout.itemAt(panel_index).widget() is panel
    assert panel_index > layout.indexOf(sidebar.buttons["local"])
    sidebar.close()


def test_run_dialog_tts_prompt_is_five_lines_and_split_defaults_off(app, ui_ctx, inf_env):
    from hf_model_manager.ui.run_dialog import prompt_edit_height

    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    edit = dialog.prompt_edit
    edit.ensurePolished()
    margins = edit.contentsMargins()
    expected = (
        5 * edit.fontMetrics().lineSpacing()
        + 2 * round(edit.document().documentMargin())
        + margins.top() + margins.bottom() + 1
    )
    assert edit.height() == expected == prompt_edit_height(edit)

    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    assert isinstance(dialog.tts_split_toggle, ToggleSwitch)
    assert not dialog.tts_split_toggle.isChecked()
    assert dialog.tts_box.isAncestorOf(dialog.tts_split_toggle)

    dialog.show()
    QApplication.processEvents()
    edit.setPlainText("line1\nline2\nline3\nline4\nline5")
    QApplication.processEvents()
    assert edit.verticalScrollBar().maximum() == 0
    edit.setPlainText("line1\nline2\nline3\nline4\nline5\nline6")
    QApplication.processEvents()
    assert edit.verticalScrollBar().maximum() > 0
    dialog.close()


def test_run_dialog_tts_split_off_synthesizes_full_text(app, ui_ctx, inf_env, tmp_path):
    manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    output = tmp_path / "out" / "full.wav"
    dialog.output_edit.setText(str(output))
    dialog.prompt_edit.setPlainText("  first line  \n\n  second line  ")
    assert not dialog.tts_split_toggle.isChecked()
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert len(dialog.started_runs) == 1 and dialog.started_run is dialog.started_runs[0]
    run = dialog.started_run
    argv = list(run.argv)
    assert argv[argv.index("-p") + 1] == "first line  \n\n  second line"
    assert argv[argv.index("--output") + 1] == str(output)
    assert len(manager.runs_for_model("org/demo")) == 1
    assert run.batch_id == "" and run.task_index == 0 and run.task_total == 0


def test_run_dialog_tts_split_creates_numbered_runs(app, ui_ctx, inf_env, tmp_path):
    manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    output = tmp_path / "out" / "voice.wav"
    dialog.output_edit.setText(str(output))
    dialog.prompt_edit.setPlainText("  first line  \n\n  second line\r\n\r\n\r\n third line  ")
    dialog.tts_split_toggle.setChecked(True)
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    runs = dialog.started_runs
    assert len(runs) == 3 and dialog.started_run is runs[0]
    prompts, outputs = [], []
    for run in runs:
        argv = list(run.argv)
        prompts.append(argv[argv.index("-p") + 1])
        outputs.append(argv[argv.index("--output") + 1])
    assert prompts == ["first line", "second line", "third line"]
    assert outputs == [str(tmp_path / "out" / f"voice_{i}.wav") for i in (1, 2, 3)]
    assert len({run.run_id for run in runs}) == 3
    # Default parallelism is 1: only the first line runs, the rest wait queued.
    assert dialog.parallel_spin.value() == 1
    assert [run.status for run in runs] == ["running", "queued", "queued"]
    assert len(FakePopen.instances) == 1
    assert Path(runs[0].log_path).is_file()
    assert all(run.log_path == "" and run.pid == 0 for run in runs[1:])
    assert len(manager.runs_for_model("org/demo")) == 3
    assert manager.is_active("org/demo")
    assert runs[0].batch_id and len({run.batch_id for run in runs}) == 1
    assert [(run.task_index, run.task_total) for run in runs] == [(1, 3), (2, 3), (3, 3)]


def test_run_dialog_tts_parallel_control_and_limit(app, ui_ctx, inf_env, tmp_path):
    _manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    QApplication.processEvents()
    assert dialog.parallel_spin.minimum() == 1
    assert dialog.parallel_spin.maximum() == 32
    assert dialog.parallel_spin.value() == 1
    assert dialog.parallel_box.isHidden()

    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    QApplication.processEvents()
    assert dialog.parallel_box.isHidden()
    dialog.tts_split_toggle.setChecked(True)
    QApplication.processEvents()
    assert not dialog.parallel_box.isHidden()
    dialog.tts_split_toggle.setChecked(False)
    QApplication.processEvents()
    assert dialog.parallel_box.isHidden()
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("server"))
    QApplication.processEvents()
    assert dialog.parallel_box.isHidden()

    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    dialog.tts_split_toggle.setChecked(True)
    dialog.parallel_spin.setValue(2)
    dialog.output_edit.setText(str(tmp_path / "out" / "voice.wav"))
    dialog.prompt_edit.setPlainText("one\ntwo\nthree\nfour")
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    runs = dialog.started_runs
    assert [run.status for run in runs] == ["running", "running", "queued", "queued"]
    assert len(FakePopen.instances) == 2
    assert all(Path(run.log_path).is_file() for run in runs[:2])
    assert all(run.log_path == "" for run in runs[2:])
    assert len({run.batch_id for run in runs}) == 1
    assert [(run.task_index, run.task_total) for run in runs] == [(1, 4), (2, 4), (3, 4), (4, 4)]


def test_run_dialog_tts_split_single_line_and_empty_input(app, ui_ctx, inf_env, tmp_path):
    manager, _store, _events, model_path = inf_env
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    output = tmp_path / "out" / "voice"
    dialog.output_edit.setText(str(output))
    dialog.tts_split_toggle.setChecked(True)
    dialog.prompt_edit.setPlainText(" \n\n \t\n ")
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert dialog.started_run is None and dialog.started_runs == []
    assert dialog.error_label.text() == ui_ctx.tr(
        "run.start_failed", detail=ui_ctx.tr("run.tts_split_empty"),
    )
    assert manager.snapshot() == ()

    dialog.prompt_edit.setPlainText("  \n\n  only line \n\n ")
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert len(dialog.started_runs) == 1
    run = dialog.started_run
    argv = list(run.argv)
    assert argv[argv.index("-p") + 1] == "only line"
    assert argv[argv.index("--output") + 1] == str(tmp_path / "out" / "voice_1")
    assert run.batch_id == "" and run.task_index == 0 and run.task_total == 0


def test_run_dialog_tts_split_prevalidates_all_tasks(app, ui_ctx, inf_env, tmp_path):
    manager, _store, _events, model_path = inf_env
    out = tmp_path / "out"
    (out / "voice_2.wav").mkdir(parents=True)
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    dialog.output_edit.setText(str(out / "voice.wav"))
    dialog.prompt_edit.setPlainText("one\ntwo")
    dialog.tts_split_toggle.setChecked(True)
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert "directory" in dialog.error_label.text()
    assert dialog.started_run is None and dialog.started_runs == []
    assert manager.snapshot() == ()


def test_run_dialog_tts_split_stops_started_runs_when_later_start_fails(
    app, ui_ctx, inf_env, tmp_path, monkeypatch,
):
    from conftest import wait_until
    from hf_model_manager.core.inference import manager as manager_module

    manager, _store, _events, model_path = inf_env
    real_popen = manager_module.subprocess.Popen
    calls: list[list[str]] = []

    def flaky_popen(argv, **kwargs):
        calls.append(list(argv))
        if len(calls) == 2:
            raise OSError("second task failed")
        return real_popen(argv, **kwargs)

    monkeypatch.setattr(manager_module.subprocess, "Popen", flaky_popen)
    dialog = RunModelDialog(ui_ctx, _local_model(model_path))
    dialog.mode_combo.setCurrentIndex(dialog.mode_combo.findData("tts"))
    dialog.output_edit.setText(str(tmp_path / "out" / "voice.wav"))
    dialog.prompt_edit.setPlainText("one\ntwo\nthree")
    dialog.tts_split_toggle.setChecked(True)
    dialog.parallel_spin.setValue(2)
    dialog.run_btn.click()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert "second task failed" in dialog.error_label.text()
    assert len(calls) == 2 and dialog.started_runs == []
    runs = manager.runs_for_model("org/demo")
    assert len(runs) == 3
    by_index = {run.task_index: run for run in runs}
    assert by_index[2].status == "failed" and "second task failed" in by_index[2].error
    assert by_index[3].status == "cancelled"
    wait_until(lambda: manager.get(by_index[1].run_id).status == "stopped", timeout=3)
    assert FakePopen.instances[0].terminated
    assert len(FakePopen.instances) == 1
    assert manager.active_runs() == ()


def test_run_panel_merges_batch_tasks_and_stops_them_together(app, ui_ctx, inf_env, tmp_path):
    from conftest import wait_until
    from dataclasses import replace

    manager, _store, _events, model_path = inf_env
    tr = ui_ctx.tr
    runs = [
        manager.start(_spec(
            model_path, mode="tts", prompt=f"line {i}",
            output_path=str(tmp_path / f"voice_{i}.wav"),
            batch_id="batch-xyz", task_index=i, task_total=3,
        ))
        for i in (1, 2, 3)
    ]
    panel = RunStatusPanel(ui_ctx)
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    assert panel._count.text() == "1"
    assert len(panel.groups()) == 1 and len(panel.runs()) == 3
    group = panel.groups()[0]
    assert group.is_batch and (group.done, group.total) == (0, 3)
    texts = [w.text() for w in panel._content.findChildren(ElidedLabel)]
    assert "Demo Model" in texts
    assert f"llama.cpp · {tr('engine.mode.tts')}" in texts
    assert f"{tr('runpanel.status.running')} · {tr('runpanel.progress', done=0, total=3)}" in texts
    bars = panel._content.findChildren(ProgressBar)
    assert len(bars) == 1
    assert bars[0].accessibleName() == tr("runpanel.progress", done=0, total=3)
    assert bars[0]._target == 0.0
    stops = [b for b in panel._content.findChildren(IconButton) if b.toolTip() == tr("runpanel.stop_batch")]
    assert len(stops) == 1
    tooltip = stops[0].parentWidget().toolTip()
    assert tr("runpanel.task", index=1, total=3) in tooltip and "voice_3.wav" in tooltip

    FakePopen.instances[0].finish(0)
    wait_until(lambda: manager.get(runs[0].run_id).status == "completed", timeout=3)
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    group = panel.groups()[0]
    assert (group.done, group.total) == (1, 3) and len(group.active) == 2
    texts = [w.text() for w in panel._content.findChildren(ElidedLabel)]
    assert f"{tr('runpanel.status.running')} · {tr('runpanel.progress', done=1, total=3)}" in texts
    bars = panel._content.findChildren(ProgressBar)
    assert len(bars) == 1 and abs(bars[0]._target - 1 / 3) < 1e-6
    stops = [b for b in panel._content.findChildren(IconButton) if b.toolTip() == tr("runpanel.stop_batch")]
    assert len(stops) == 1
    stops[0].click()
    wait_until(lambda: all(manager.get(run.run_id).status == "stopped" for run in runs[1:]), timeout=4)
    assert FakePopen.instances[-2].terminated and FakePopen.instances[-1].terminated
    assert not FakePopen.instances[-3].terminated
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    assert panel.groups() == () and panel.runs() == ()
    assert panel._empty.isHidden() is False and panel._scroll.isHidden()
    assert panel._count.isHidden()


def test_run_panel_shows_queued_batch_tasks_and_stops_whole_batch(app, ui_ctx, inf_env, tmp_path):
    from conftest import wait_until

    manager, _store, _events, model_path = inf_env
    tr = ui_ctx.tr
    specs = [
        _spec(
            model_path, mode="tts", prompt=f"line {i}",
            output_path=str(tmp_path / f"voice_{i}.wav"),
            batch_id="batch-queue", task_index=i, task_total=3,
        )
        for i in (1, 2, 3)
    ]
    runs = manager.start_batch(specs, max_parallel=1)
    panel = RunStatusPanel(ui_ctx)
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    assert panel._count.text() == "1" and len(panel.runs()) == 3
    group = panel.groups()[0]
    assert (group.done, group.total, group.queued) == (0, 3, 2)
    assert group.status == "running" and len(group.active) == 3
    texts = [w.text() for w in panel._content.findChildren(ElidedLabel)]
    expected = (
        f"{tr('runpanel.status.running')} · {tr('runpanel.queued', count=2)} · "
        f"{tr('runpanel.progress', done=0, total=3)}"
    )
    assert expected in texts
    bars = panel._content.findChildren(ProgressBar)
    assert len(bars) == 1 and bars[0]._target == 0.0
    stops = [b for b in panel._content.findChildren(IconButton) if b.toolTip() == tr("runpanel.stop_batch")]
    assert len(stops) == 1
    assert tr("runpanel.status.queued") in stops[0].parentWidget().toolTip()
    stops[0].click()
    wait_until(lambda: manager.get(runs[0].run_id).status == "stopped", timeout=4)
    assert [manager.get(run.run_id).status for run in runs] == ["stopped", "cancelled", "cancelled"]
    assert len(FakePopen.instances) == 1
    panel.set_runs(manager.snapshot())
    QApplication.processEvents()
    assert panel.groups() == () and panel.runs() == ()


def test_local_card_shows_batch_progress_badge(app, ui_ctx, inf_env):
    from dataclasses import replace

    manager, _store, _events, model_path = inf_env
    tr = ui_ctx.tr
    local = _local_model(model_path)
    card = LocalModelCard(
        ui_ctx, local, lambda m: None, lambda m: None, lambda m: None,
        lambda m: None, lambda m: None, lambda m: None, run=None,
    )
    base = manager.start(_spec(
        model_path, mode="tts", prompt="a", output_path=str(model_path.parent / "a.wav"),
        batch_id="b1", task_index=1, task_total=3,
    ))
    card.set_run(base, (1, 3))
    assert not card._run_pill.isHidden()
    assert card._run_pill.text() == tr("local.badge.running_progress", done=1, total=3)
    assert card._run_btn.isHidden()
    assert not card._stop_btn.isHidden()
    card.set_run(replace(base, status="starting"), (0, 3))
    assert card._run_pill.text() == tr(
        "local.badge.status_progress", status=tr("runpanel.status.starting"), done=0, total=3,
    )
    card.set_run(replace(base, status="queued"), (0, 3))
    assert card._run_pill.text() == tr(
        "local.badge.status_progress", status=tr("runpanel.status.queued"), done=0, total=3,
    )
    assert card._stop_btn.isEnabled()
    card.set_run(replace(base, status="stopping"), (2, 3))
    assert card._run_pill.text() == tr(
        "local.badge.status_progress", status=tr("runpanel.status.stopping"), done=2, total=3,
    )
    assert not card._stop_btn.isEnabled()
    card.set_run(base, (0, 1))
    assert card._run_pill.text() == tr("local.badge.running")
    card.set_run(None)
    assert card._run_pill.isHidden() and not card._run_btn.isHidden()


def test_local_page_picks_latest_batch_and_passes_progress(app, ui_ctx, inf_env, monkeypatch):
    from dataclasses import replace

    manager, _store, _events, model_path = inf_env
    local = _local_model(model_path)
    monkeypatch.setattr(LocalPage, "_rescan", lambda self: None)
    page = LocalPage(ui_ctx)
    page._models = [local]
    base = manager.start(_spec(model_path))
    older = replace(
        base, run_id="old-1", batch_id="older", task_index=1, task_total=2,
        created_at=10.0, status="running",
    )
    newer = replace(
        base, run_id="new-2", batch_id="newer", task_index=2, task_total=4,
        created_at=20.0, status="running",
    )
    page._store_runs((
        older,
        newer,
        replace(older, run_id="old-2", batch_id="older", task_index=2, created_at=11.0, status="completed"),
        replace(newer, run_id="new-1", batch_id="newer", task_index=1, created_at=21.0, status="completed"),
    ))
    tr = ui_ctx.tr
    assert page._runs["org/demo"].run_id == "new-2"
    assert page._run_progress["org/demo"] == (1, 4)
    page._apply_filter()
    card = page._cards[0]
    assert card._run_pill.text() == tr("local.badge.running_progress", done=1, total=4)
    assert not card._stop_btn.isHidden()
    page.deleteLater()
    QApplication.processEvents()


def _make_local_card(ui_ctx, local, calls, **kwargs) -> LocalModelCard:
    return LocalModelCard(
        ui_ctx, local,
        lambda m: calls.append("details"),
        lambda m: calls.append("delete"),
        lambda m: calls.append("open"),
        lambda m: calls.append("copy"),
        lambda m: calls.append("run"),
        lambda m: calls.append("stop"),
        **kwargs,
    )


def test_local_card_folds_secondary_actions_into_menu(app, ui_ctx, inf_env):
    _manager, _store, _events, model_path = inf_env
    tr = ui_ctx.tr
    calls: list[str] = []
    card = _make_local_card(ui_ctx, _local_model(model_path), calls)
    assert not card._details_btn.isHidden() and not card._run_btn.isHidden()
    assert not card._more_btn.isHidden() and card._more_btn.toolTip() == tr("local.more_actions")
    assert not hasattr(card, "_open_btn") and not hasattr(card, "_copy_btn") and not hasattr(card, "_del_btn")

    menu_actions = card._actions_menu.actions()
    normal = [a for a in menu_actions if not a.isSeparator()]
    assert [a.text() for a in normal] == [
        tr("local.open_folder"), tr("local.copy_path"), tr("local.delete"),
    ]
    assert [a.isSeparator() for a in menu_actions] == [False, False, True, False]

    card._details_btn.click()
    card._open_action.trigger()
    card._copy_action.trigger()
    card._delete_action.trigger()
    assert calls == ["details", "open", "copy", "delete"]

    # Delete keeps the danger role; the remaining actions use the muted role.
    from test_theme_switch import _assert_icon_color as assert_icon_color
    from hf_model_manager.ui.theme import C, apply_theme

    class _ActionIcon:
        def __init__(self, action):
            self._action = action

        def icon(self):
            return self._action.icon()

        def iconSize(self):
            return QSize(15, 15)

    apply_theme(app, "dark")
    card._refresh_menu_icons()
    assert_icon_color(_ActionIcon(card._delete_action), C.ERR)
    assert_icon_color(_ActionIcon(card._open_action), C.TEXT_MUTED)
    assert_icon_color(_ActionIcon(card._copy_action), C.TEXT_MUTED)

    apply_theme(app, "light")
    card._popup_actions_menu(by_hover=False)
    app.processEvents()
    try:
        menu = card._actions_menu
        assert menu.isVisible()
        assert menu.palette().color(QPalette.Window).name().upper() == C.SURFACE_2.upper()
        assert not menu.mask().isEmpty()
        assert not card._auto_close_timer.isActive()
        assert_icon_color(_ActionIcon(card._delete_action), C.ERR)
        assert_icon_color(_ActionIcon(card._copy_action), C.TEXT_MUTED)
    finally:
        card._actions_menu.close()
        app.processEvents()
    assert card._more_btn.toolTip() == tr("local.more_actions")
    apply_theme(app, "dark")


def test_local_card_more_hover_opens_and_keeps_menu_while_pointer_moves_into_it(
    app, ui_ctx, inf_env, monkeypatch,
):
    from hf_model_manager.ui.pages import local as local_module

    _manager, _store, _events, model_path = inf_env
    calls: list[str] = []
    card = _make_local_card(ui_ctx, _local_model(model_path), calls)
    assert card.eventFilter(card._more_btn, QEvent(QEvent.Type.Enter)) is False
    assert card._hover_timer.isActive()
    card._hover_timer.timeout.emit()
    app.processEvents()
    menu = card._actions_menu
    assert menu.isVisible()
    assert card._auto_close_timer.isActive()
    try:
        class _FakeCursor:
            position = QPoint(0, 0)

            @classmethod
            def pos(cls):
                return cls.position

        monkeypatch.setattr(local_module, "QCursor", _FakeCursor)
        menu_center = menu.mapToGlobal(menu.rect().center())
        _FakeCursor.position = menu_center
        for _ in range(5):
            card._check_popup_hover()
        assert menu.isVisible(), "menu closed while the pointer moved from the icon into it"

        _FakeCursor.position = QPoint(menu_center.x() + menu.width() + 400, menu_center.y() + 400)
        for _ in range(2):
            card._check_popup_hover()
        assert menu.isVisible()
        card._check_popup_hover()
        app.processEvents()
        assert not menu.isVisible()
    finally:
        if menu.isVisible():
            menu.close()

    # Leaving the icon before the hover delay expires cancels opening.
    card.eventFilter(card._more_btn, QEvent(QEvent.Type.Enter))
    assert card._hover_timer.isActive()
    card.eventFilter(card._more_btn, QEvent(QEvent.Type.Leave))
    assert not card._hover_timer.isActive()
    card._more_btn.click()
    app.processEvents()
    assert menu.isVisible()
    menu.close()
    app.processEvents()


def test_local_cards_shrink_without_clipping_at_two_columns(app, ui_ctx, inf_env):
    _manager, _store, _events, model_path = inf_env
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    grid = CardGrid(min_col=470, gap=14, max_cols=2)
    layout.addWidget(grid)
    cards = [_make_local_card(ui_ctx, _local_model(model_path), []) for _ in range(3)]
    grid.add_many(cards)
    host.resize(954, 900)
    host.show()
    app.processEvents()
    try:
        assert grid._cols == 2
        assert cards[0].width() == cards[1].width() == 470
        assert cards[0].minimumSizeHint().width() <= 470
        assert cards[0].geometry().right() <= grid.width()
        assert cards[1].geometry().right() <= grid.width()
        assert cards[2].geometry().top() > cards[0].geometry().bottom()
        assert cards[2].geometry().left() == cards[0].geometry().left()

        host.resize(640, 900)
        app.processEvents()
        assert grid._cols == 1
        assert all(card.geometry().right() <= grid.width() for card in cards)
        assert cards[1].geometry().top() > cards[0].geometry().bottom()
        assert cards[2].geometry().top() > cards[1].geometry().bottom()
        assert cards[0].width() == cards[1].width() == cards[2].width() == grid.width()
    finally:
        host.close()
