"""Dialog that collects engine, model file and run parameters for one model."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .. import paths as app_paths
from ..core.inference import (
    InferenceError, RunSpec, default_engine_id, engine_adapters,
    find_mmproj_candidates, get_engine, is_mmproj_file, numbered_output_path,
    split_tts_prompts,
)
from .context import AppContext
from .theme import C, RADIUS_MD, RADIUS_SM, rgba
from .widgets import ComboBox, ElidedLabel, SpinBox, SurfaceCard, ToggleSwitch
from .pages.common import make_button


TTS_PROMPT_LINES = 5
PARAMS_MAX_HEIGHT = 400


def prompt_edit_height(edit: QPlainTextEdit, lines: int = TTS_PROMPT_LINES) -> int:
    """Pixel height that shows exactly *lines* text lines without scrolling."""
    edit.ensurePolished()
    margins = edit.contentsMargins()
    doc_margin = round(edit.document().documentMargin())
    return (
        lines * edit.fontMetrics().lineSpacing()
        + 2 * doc_margin
        + margins.top() + margins.bottom()
        + 1
    )


def _section(title: str, parent: QWidget | None = None):
    card = SurfaceCard(parent, radius=RADIUS_MD, base=C.SURFACE, border=C.BORDER)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 12, 16, 14)
    lay.setSpacing(10)
    label = QLabel(title)
    label.setStyleSheet(f"color: {C.TEXT}; font-size: 10pt; font-weight: 600;")
    lay.addWidget(label)
    card.title_label = label
    return card, lay


def _form_row(lay: QVBoxLayout, label: str, widgets: list[tuple[QWidget, int]],
              stretch_tail: bool = False) -> QWidget:
    box = QVBoxLayout()
    box.setSpacing(5)
    head = QLabel(label)
    head.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
    box.addWidget(head)
    row = QHBoxLayout()
    row.setSpacing(8)
    for widget, stretch in widgets:
        row.addWidget(widget, stretch)
    if stretch_tail:
        row.addStretch(1)
    box.addLayout(row)
    return box


class RunModelDialog(QDialog):
    """Modal dialog for launching a local model with an inference engine."""

    def __init__(self, ctx: AppContext, model, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.model = model
        self.started_run = None
        self.started_runs: list = []
        self._fitting_size = False
        tr = ctx.tr
        self.setWindowTitle(tr("run.title"))
        self.setMinimumWidth(600)
        self.setStyleSheet(f"QDialog {{ background: {C.BG}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        head = QVBoxLayout()
        head.setSpacing(2)
        title = ElidedLabel(model.name or model.repo_id, C.TEXT, 13, 700)
        sub = ElidedLabel(str(model.path), C.TEXT_MUTED, 9, mode=Qt.ElideMiddle)
        head.addWidget(title)
        head.addWidget(sub)
        root.addLayout(head)

        # ------------------------------------------------------------ engine
        engine_card, engine_lay = _section(tr("run.section_engine"), self)
        self.engine_combo = ComboBox()
        self.engine_combo.setMinimumHeight(38)
        for adapter in engine_adapters():
            self.engine_combo.addItem(adapter.name, adapter.id)
        preferred = (ctx.settings.inference_engine or "").strip() or default_engine_id()
        preferred_index = self.engine_combo.findData(preferred)
        if preferred_index >= 0:
            self.engine_combo.setCurrentIndex(preferred_index)
        self.mode_combo = ComboBox()
        self.mode_combo.setMinimumHeight(38)
        row = QHBoxLayout()
        row.setSpacing(10)
        for label_key, widget in (("run.engine", self.engine_combo), ("run.mode", self.mode_combo)):
            col = QVBoxLayout()
            col.setSpacing(5)
            lbl = QLabel(tr(label_key))
            lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
            col.addWidget(lbl)
            col.addWidget(widget)
            row.addLayout(col, 1)
        engine_lay.addLayout(row)

        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        ml = QLabel(tr("run.model_file"))
        ml.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        self.model_file_combo = ComboBox()
        self.model_file_combo.setMinimumHeight(38)
        self._model_gguf_files = [
            filename for filename in (model.gguf_files or [])
            if not is_mmproj_file(filename)
        ]
        for filename in self._model_gguf_files:
            self.model_file_combo.addItem(filename, str(Path(model.path) / filename))
        if not self._model_gguf_files:
            self.model_file_combo.addItem(tr("run.no_gguf"), "")
        mcol = QVBoxLayout()
        mcol.setSpacing(5)
        mcol.addWidget(ml)
        mcol.addWidget(self.model_file_combo)
        engine_lay.addLayout(mcol)

        self.mmproj_combo = ComboBox()
        self.mmproj_combo.setMinimumHeight(38)
        self.mmproj_browse_btn = make_button(tr("common.browse"), "secondary", "folder")
        self.mmproj_browse_btn.clicked.connect(self._browse_mmproj)
        mmproj_lbl = QLabel(tr("run.mmproj"))
        mmproj_lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        mmproj_row = QHBoxLayout()
        mmproj_row.setSpacing(8)
        mmproj_row.addWidget(self.mmproj_combo, 1)
        mmproj_row.addWidget(self.mmproj_browse_btn, 0)
        mmproj_col = QVBoxLayout()
        mmproj_col.setSpacing(5)
        mmproj_col.addWidget(mmproj_lbl)
        mmproj_col.addLayout(mmproj_row)
        engine_lay.addLayout(mmproj_col)
        self.mmproj_hint = QLabel(tr("run.mmproj_hint"))
        self.mmproj_hint.setWordWrap(True)
        self.mmproj_hint.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        engine_lay.addWidget(self.mmproj_hint)
        self.executable_label = ElidedLabel("", C.TEXT_MUTED, 8.5, mode=Qt.ElideMiddle)
        engine_lay.addWidget(self.executable_label)
        root.addWidget(engine_card)

        # ---------------------------------------------------------- parameters
        params_card, params_lay = _section(tr("run.section_params"), self)
        params_card.setMaximumHeight(PARAMS_MAX_HEIGHT)
        self.params_card = params_card
        self.params_scroll = QScrollArea(params_card)
        self.params_scroll.setWidgetResizable(True)
        self.params_scroll.setFrameShape(QFrame.NoFrame)
        self.params_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.params_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.params_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.params_scroll.viewport().setAutoFillBackground(False)
        self.params_content = QWidget()
        self.params_content.setObjectName("scrollContent")
        self.params_content.setAutoFillBackground(False)
        self.params_body = QVBoxLayout(self.params_content)
        self.params_body.setContentsMargins(0, 0, 0, 0)
        self.params_body.setSpacing(10)
        self.params_scroll.setWidget(self.params_content)
        # setWidget() re-enables autoFillBackground; keep the content transparent
        # without a cascading stylesheet rule so descendant buttons keep their fills.
        self.params_content.setAutoFillBackground(False)
        params_lay.addWidget(self.params_scroll, 1)

        self.device_box = QWidget()
        device_lay = QVBoxLayout(self.device_box)
        device_lay.setContentsMargins(0, 0, 0, 0)
        device_lay.setSpacing(5)
        device_lbl = QLabel(tr("run.device"))
        device_lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        self.device_combo = ComboBox()
        self.device_combo.setMinimumHeight(38)
        # Device labels include the full backend description; keep the dialog
        # width stable and expose the full text through the tooltip.
        self.device_combo.setSizeAdjustPolicy(
            ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_combo.setMinimumContentsLength(24)
        self.device_combo.currentTextChanged.connect(self.device_combo.setToolTip)
        device_lay.addWidget(device_lbl)
        device_lay.addWidget(self.device_combo)
        self.device_hint = QLabel(tr("run.device_hint"))
        self.device_hint.setWordWrap(True)
        self.device_hint.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        device_lay.addWidget(self.device_hint)
        self.params_body.addWidget(self.device_box)
        self.server_box = QWidget()
        grid = QGridLayout(self.server_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        self.ngl_spin = SpinBox()
        self.ngl_spin.setRange(0, 1000)
        self.ngl_spin.setValue(99)
        self.ngl_spin.setMinimumHeight(38)
        self._saved_ngl = self.ngl_spin.value()
        self._device_is_cpu = False
        self.ctx_spin = SpinBox()
        self.ctx_spin.setRange(256, 2_000_000)
        self.ctx_spin.setSingleStep(512)
        self.ctx_spin.setValue(4096)
        self.ctx_spin.setMinimumHeight(38)
        self.threads_spin = SpinBox()
        self.threads_spin.setRange(0, 1024)
        self.threads_spin.setValue(0)
        self.threads_spin.setMinimumHeight(38)
        self.host_edit = QLineEdit("127.0.0.1")
        self.host_edit.setMinimumHeight(38)
        self.port_spin = SpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(self._initial_port())
        self.port_spin.setMinimumHeight(38)
        self.port_auto_btn = make_button(tr("run.port_auto"), "secondary", "spark")
        self.port_auto_btn.clicked.connect(self._pick_port)

        def cell(r: int, c: int, key: str, widget: QWidget, span: int = 1) -> QWidget:
            box = QVBoxLayout()
            box.setSpacing(5)
            lbl = QLabel(tr(key))
            lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
            box.addWidget(lbl)
            box.addWidget(widget)
            field = QWidget(self.server_box)
            field.setLayout(box)
            grid.addWidget(field, r, c, 1, span)
            return field

        self.ngl_field = cell(0, 0, "run.ngl", self.ngl_spin)
        cell(0, 1, "run.ctx_size", self.ctx_spin)
        cell(0, 2, "run.threads", self.threads_spin)
        host_row = QHBoxLayout()
        host_row.setSpacing(6)
        host_row.addWidget(self.host_edit, 1)
        port_box = QVBoxLayout()
        port_box.setSpacing(5)
        plbl = QLabel(tr("run.port"))
        plbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        port_box.addWidget(plbl)
        port_row = QHBoxLayout()
        port_row.setSpacing(6)
        port_row.addWidget(self.port_spin, 1)
        port_row.addWidget(self.port_auto_btn)
        port_box.addLayout(port_row)
        host_box = QVBoxLayout()
        host_box.setSpacing(5)
        hlbl = QLabel(tr("run.host"))
        hlbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        host_box.addWidget(hlbl)
        host_box.addWidget(self.host_edit)
        grid.addLayout(host_box, 1, 0, 1, 2)
        grid.addLayout(port_box, 1, 2, 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        grid.setRowStretch(3, 1)
        self.params_body.addWidget(self.server_box)

        self.tts_box = QWidget()
        tts_lay = QVBoxLayout(self.tts_box)
        tts_lay.setContentsMargins(0, 0, 0, 0)
        tts_lay.setSpacing(10)
        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText(tr("run.prompt_placeholder"))
        self.prompt_edit.setFixedHeight(prompt_edit_height(self.prompt_edit))
        pt_box = QVBoxLayout()
        pt_box.setSpacing(5)
        pt_lbl = QLabel(tr("run.prompt"))
        pt_lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        pt_box.addWidget(pt_lbl)
        pt_box.addWidget(self.prompt_edit)
        tts_lay.addLayout(pt_box)

        split_row = QHBoxLayout()
        split_row.setSpacing(12)
        split_text = QVBoxLayout()
        split_text.setSpacing(2)
        split_lbl = QLabel(tr("run.tts_split"))
        split_lbl.setStyleSheet(f"color: {C.TEXT}; font-size: 9.5pt; font-weight: 600;")
        split_hint = QLabel(tr("run.tts_split_hint"))
        split_hint.setWordWrap(True)
        split_hint.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        split_text.addWidget(split_lbl)
        split_text.addWidget(split_hint)
        split_row.addLayout(split_text, 1)
        self.tts_split_toggle = ToggleSwitch(self.tts_box, checked=False)
        self.tts_split_toggle.setAccessibleName(tr("run.tts_split"))
        self.tts_split_toggle.setToolTip(tr("run.tts_split_hint"))
        split_row.addWidget(self.tts_split_toggle, 0, Qt.AlignVCenter)
        tts_lay.addLayout(split_row)

        self.parallel_box = QWidget()
        parallel_row = QHBoxLayout(self.parallel_box)
        parallel_row.setContentsMargins(0, 0, 0, 0)
        parallel_row.setSpacing(12)
        parallel_text = QVBoxLayout()
        parallel_text.setSpacing(2)
        parallel_lbl = QLabel(tr("run.tts_parallel"))
        parallel_lbl.setStyleSheet(f"color: {C.TEXT}; font-size: 9.5pt; font-weight: 600;")
        parallel_hint = QLabel(tr("run.tts_parallel_hint"))
        parallel_hint.setWordWrap(True)
        parallel_hint.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        parallel_text.addWidget(parallel_lbl)
        parallel_text.addWidget(parallel_hint)
        parallel_row.addLayout(parallel_text, 1)
        self.parallel_spin = SpinBox()
        self.parallel_spin.setRange(1, 32)
        self.parallel_spin.setValue(1)
        self.parallel_spin.setMinimumHeight(38)
        self.parallel_spin.setFixedWidth(110)
        self.parallel_spin.setAccessibleName(tr("run.tts_parallel"))
        self.parallel_spin.setToolTip(tr("run.tts_parallel_hint"))
        parallel_row.addWidget(self.parallel_spin, 0, Qt.AlignVCenter)
        self.parallel_box.setVisible(False)
        tts_lay.addWidget(self.parallel_box)

        self.output_edit = QLineEdit(str(Path(model.path) / "tts_output.wav"))
        self.output_edit.setMinimumHeight(38)
        self.output_browse_btn = make_button(tr("common.browse"), "secondary", "folder")
        self.output_browse_btn.clicked.connect(self._browse_output)
        tts_lay.addLayout(_form_row(tts_lay, tr("run.output"), [
            (self.output_edit, 1), (self.output_browse_btn, 0),
        ]))
        self.speaker_edit = QLineEdit("")
        self.speaker_edit.setMinimumHeight(38)
        self.speaker_edit.setPlaceholderText(tr("run.speaker_placeholder"))
        self.speaker_browse_btn = make_button(tr("common.browse"), "secondary", "folder")
        self.speaker_browse_btn.clicked.connect(self._browse_speaker)
        tts_lay.addLayout(_form_row(tts_lay, tr("run.speaker"), [
            (self.speaker_edit, 1), (self.speaker_browse_btn, 0),
        ]))
        self.params_body.addWidget(self.tts_box)

        tts_hint = QLabel(tr("run.tts_hint"))
        tts_hint.setWordWrap(True)
        tts_hint.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        self.tts_hint = tts_hint
        self.params_body.addWidget(tts_hint)

        extra_row = QHBoxLayout()
        extra_row.setSpacing(8)
        ex_lbl = QLabel(tr("run.extra_args"))
        ex_lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt; font-weight: 600;")
        extra_row.addWidget(ex_lbl, 0)
        self.extra_edit = QLineEdit("")
        self.extra_edit.setMinimumHeight(38)
        self.extra_edit.setPlaceholderText(tr("run.extra_placeholder"))
        extra_row.addWidget(self.extra_edit, 1)
        self.params_body.addLayout(extra_row)
        root.addWidget(params_card)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(
            f"color: {C.ERR}; font-size: 9pt;"
            f" background: {rgba(C.ERR, 0.10)}; border: 1px solid {rgba(C.ERR, 0.35)};"
            f" border-radius: {RADIUS_SM}px; padding: 8px 10px;"
        )
        self.error_label.hide()
        root.addWidget(self.error_label)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        footer.addStretch(1)
        self.cancel_btn = make_button(tr("common.cancel"), "secondary", small=False)
        self.cancel_btn.clicked.connect(self.reject)
        self.run_btn = make_button(tr("run.start"), "primary", "play", small=False)
        self.run_btn.clicked.connect(self._start)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.run_btn)
        root.addLayout(footer)

        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.device_combo.currentIndexChanged.connect(self._on_device_changed)
        self.model_file_combo.currentIndexChanged.connect(self._on_model_file_changed)
        self.tts_split_toggle.toggled.connect(self._on_tts_split_toggled)
        self._on_engine_changed()
        self._refresh_mmproj_choices()
        if not self._model_gguf_files:
            self._show_error(tr("run.no_gguf"))
            self.model_file_combo.setEnabled(False)
            self.run_btn.setEnabled(False)
        self._fit_params_scroll()

    # ---------------------------------------------------------------- helpers
    def _initial_port(self) -> int:
        manager = self.ctx.inference
        if manager is not None:
            try:
                return manager.find_free_port(8080)
            except Exception:  # noqa: BLE001
                pass
        return 8080

    def _pick_port(self) -> None:
        manager = self.ctx.inference
        if manager is None:
            return
        try:
            port = manager.find_free_port(self.port_spin.value(), self.host_edit.text().strip() or "127.0.0.1")
            self.port_spin.setValue(port)
        except InferenceError as exc:
            self._show_error(str(exc))

    def _on_engine_changed(self) -> None:
        engine_id = self.engine_combo.currentData()
        self.mode_combo.blockSignals(True)
        self.mode_combo.clear()
        try:
            adapter = get_engine(str(engine_id or ""))
        except InferenceError:
            adapter = None
        if adapter is not None:
            for mode in adapter.modes():
                self.mode_combo.addItem(self.ctx.tr(mode.label_key), mode.id)
        self.mode_combo.blockSignals(False)
        self._refresh_devices()
        self._on_mode_changed()

    def _refresh_devices(self) -> None:
        """Populate the device list from the adapter, defaulting to no --device."""
        engine_id = str(self.engine_combo.currentData() or "")
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        self.device_combo.addItem(self.ctx.tr("run.device_none"), "")
        try:
            adapter = get_engine(engine_id)
        except InferenceError:
            adapter = None
        supported = adapter is not None and adapter.supports_device
        self.device_box.setVisible(supported)
        error = ""
        if supported:
            self.device_combo.addItem(self.ctx.tr("run.device_cpu"), "none")
            try:
                devices = adapter.list_devices(self.ctx.settings, app_dir=app_paths.app_dir())
            except Exception as exc:  # noqa: BLE001
                devices = []
                error = str(exc)
            for ident, label in devices:
                # The explicit CPU option always maps to --device none, so a
                # probed CPU backend entry would be a conflicting duplicate.
                if ident.casefold() == "cpu":
                    continue
                self.device_combo.addItem(label, ident)
            self.device_combo.setCurrentIndex(0)
            self.device_combo.setToolTip(self.device_combo.currentText())
        self.device_combo.blockSignals(False)
        self._on_device_changed()
        if error:
            self.device_hint.setStyleSheet(f"color: {C.WARN}; font-size: 8.5pt;")
            self.device_hint.setText(self.ctx.tr("run.device_error", detail=error))
        else:
            self.device_hint.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
            self.device_hint.setText(self.ctx.tr("run.device_hint"))

    def _on_device_changed(self) -> None:
        """CPU disables GPU layers and runs with -ngl 0; restore saved ngl on return."""
        cpu = str(self.device_combo.currentData() or "") == "none"
        if cpu != self._device_is_cpu:
            if cpu:
                self._saved_ngl = self.ngl_spin.value()
                self.ngl_spin.setValue(0)
            else:
                self.ngl_spin.setValue(self._saved_ngl)
            self._device_is_cpu = cpu
        self.ngl_spin.setEnabled(not cpu)
        QTimer.singleShot(0, self._fit_to_content)

    def _on_mode_changed(self) -> None:
        mode = self.mode_combo.currentData() or "server"
        self.server_box.setVisible(mode == "server")
        self.tts_box.setVisible(mode == "tts")
        self.tts_hint.setVisible(mode == "tts")
        self.parallel_box.setVisible(mode == "tts" and self.tts_split_toggle.isChecked())
        self._refresh_service_lock()
        self._update_executable_hint()
        # Layout invalidation caused by hiding a whole section is posted to
        # the event loop; fit once it has been processed.
        QTimer.singleShot(0, self._fit_to_content)

    def _refresh_service_lock(self) -> None:
        """Lock host/port while a llama.cpp server service is already running."""
        mode = self.mode_combo.currentData() or "server"
        endpoint = None
        if mode == "server":
            engine_id = str(self.engine_combo.currentData() or "")
            try:
                adapter = get_engine(engine_id)
                endpoint = adapter.background_service_address(
                    self.ctx.settings, app_dir=app_paths.app_dir(),
                )
            except Exception:  # noqa: BLE001 - probing must never break the dialog
                endpoint = None
        locked = endpoint is not None
        if locked:
            host, port = endpoint
            self.host_edit.setText(host)
            self.port_spin.setValue(int(port))
        self.host_edit.setEnabled(not locked)
        self.port_spin.setEnabled(not locked)
        self.port_auto_btn.setEnabled(not locked)
        tip = self.ctx.tr("run.service_locked_hint") if locked else ""
        self.host_edit.setToolTip(tip)
        self.port_spin.setToolTip(tip)
        self.port_auto_btn.setToolTip(tip)

    def _on_tts_split_toggled(self, checked: bool) -> None:
        mode = self.mode_combo.currentData() or "server"
        self.parallel_box.setVisible(mode == "tts" and bool(checked))
        QTimer.singleShot(0, self._fit_to_content)

    def _fit_to_content(self) -> None:
        """Resize the dialog height to the current content without stale layout hints."""
        if not self.isVisible():
            return
        width = max(self.width(), self.minimumWidth())
        scroll_changed = self._fit_params_scroll(width)
        layout = self.layout()
        if layout is None:
            return
        # setVisible() inside a signal does not synchronously refresh a parent
        # layout's cached sizeHint; activating it first avoids keeping the
        # height of just-hidden widgets (the llama-tts content).
        layout.invalidate()
        layout.activate()
        QCoreApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        layout.activate()
        if layout.hasHeightForWidth():
            height = layout.heightForWidth(width)
        else:
            height = layout.sizeHint().height()
        height = max(height, layout.minimumSize().height(), self.minimumSizeHint().height())
        if width == self.width() and height == self.height():
            return
        self._fitting_size = True
        try:
            self.resize(width, height)
        finally:
            self._fitting_size = False
        if scroll_changed:
            # The scroll height change was just propagated to the root layout;
            # run one more synchronous pass so the window picks up the new hint.
            self._fit_to_content()

    def _fit_params_scroll(self, dialog_width: int | None = None) -> bool:
        """Fit the parameters card to its content, capped and scrollable at 400px."""
        card_lay = self.params_card.layout()
        if card_lay is None:
            return False
        margins = card_lay.contentsMargins()
        chrome = (
            margins.top() + margins.bottom() + card_lay.spacing()
            + self.params_card.title_label.sizeHint().height()
        )
        max_viewport = max(0, PARAMS_MAX_HEIGHT - chrome)
        if dialog_width is None:
            dialog_width = max(self.width(), self.minimumWidth())
        root_margins = self.layout().contentsMargins() if self.layout() is not None else None
        inner_width = self.params_scroll.width()
        if root_margins is not None:
            inner_width = dialog_width - root_margins.left() - root_margins.right()
        inner_width -= margins.left() + margins.right()
        inner_width = max(1, inner_width - self.params_scroll.frameWidth() * 2)
        body = self.params_body
        if body.hasHeightForWidth():
            content_height = body.heightForWidth(inner_width)
        else:
            content_height = body.sizeHint().height()
        if content_height > max_viewport:
            bar_width = self.params_scroll.verticalScrollBar().sizeHint().width()
            measure_width = max(1, inner_width - bar_width)
            if body.hasHeightForWidth():
                content_height = body.heightForWidth(measure_width)
        target = min(content_height, max_viewport)
        if self.params_scroll.height() != target or self.params_scroll.maximumHeight() != target:
            self.params_scroll.setFixedHeight(target)
            QCoreApplication.sendPostedEvents(self, QEvent.LayoutRequest)
            return True
        return False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit_to_content()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if (
            not self._fitting_size
            and event.oldSize().width() > 0
            and event.oldSize().width() != event.size().width()
        ):
            self._fit_to_content()

    def _on_model_file_changed(self, _index: int = 0) -> None:
        self._refresh_mmproj_choices()

    def _refresh_mmproj_choices(self) -> None:
        """Rebuild mmproj options for the selected model and auto-select its match."""
        model_path = str(self.model_file_combo.currentData() or "")
        candidates = find_mmproj_candidates(model_path) if model_path else []
        self.mmproj_combo.blockSignals(True)
        self.mmproj_combo.clear()
        self.mmproj_combo.addItem(self.ctx.tr("run.mmproj_none"), "")
        for candidate in candidates:
            self.mmproj_combo.addItem(candidate.name, str(candidate))
        self.mmproj_combo.setCurrentIndex(1 if candidates else 0)
        self.mmproj_combo.blockSignals(False)

    def _update_executable_hint(self) -> None:
        engine_id = str(self.engine_combo.currentData() or "")
        mode = str(self.mode_combo.currentData() or "")
        try:
            adapter = get_engine(engine_id)
            path = adapter.resolve_executable(
                self.ctx.settings, mode, app_dir=app_paths.app_dir(),
            )
            self.executable_label.setColor(C.TEXT_FAINT)
            self.executable_label.setFullText(self.ctx.tr("run.executable", path=path))
        except InferenceError as exc:
            self.executable_label.setColor(C.WARN)
            self.executable_label.setFullText(self.ctx.tr("run.executable_missing", detail=str(exc)))
        except Exception as exc:  # noqa: BLE001
            self.executable_label.setColor(C.WARN)
            self.executable_label.setFullText(str(exc))

    def _browse_output(self) -> None:
        start_dir = str(Path(self.output_edit.text().strip() or str(self.model.path)).expanduser())
        if Path(start_dir).is_file() or not Path(start_dir).exists():
            start_dir = str(Path(start_dir).parent)
        chosen, _ = QFileDialog.getSaveFileName(
            self, self.ctx.tr("run.output"), start_dir, "WAV (*.wav);;All files (*)",
        )
        if chosen:
            self.output_edit.setText(os.path.normpath(chosen))

    def _browse_speaker(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, self.ctx.tr("run.speaker"), str(self.model.path),
            "Audio (*.wav *.mp3 *.flac *.ogg);;All files (*)",
        )
        if chosen:
            self.speaker_edit.setText(os.path.normpath(chosen))

    def _browse_mmproj(self) -> None:
        model_path = str(self.model_file_combo.currentData() or "")
        start_dir = str(Path(model_path).parent) if model_path else str(self.model.path)
        chosen, _ = QFileDialog.getOpenFileName(
            self, self.ctx.tr("run.mmproj"), start_dir,
            "GGUF (*.gguf);;All files (*)",
        )
        if not chosen:
            return
        path = os.path.normpath(chosen)
        index = self.mmproj_combo.findData(path)
        if index < 0:
            self.mmproj_combo.addItem(Path(path).name, path)
            index = self.mmproj_combo.count() - 1
        self.mmproj_combo.setCurrentIndex(index)

    def _show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_label.setVisible(bool(text))
        self._fit_to_content()
        QTimer.singleShot(0, self._fit_to_content)

    # ------------------------------------------------------------------ start
    def _start(self) -> None:
        tr = self.ctx.tr
        manager = self.ctx.inference
        if manager is None:
            self._show_error(tr("run.error", detail="inference manager unavailable"))
            return
        self._refresh_service_lock()
        model_path = str(self.model_file_combo.currentData() or "")
        if not model_path:
            self._show_error(tr("run.no_gguf"))
            return
        mode = str(self.mode_combo.currentData() or "server")
        base = dict(
            model_id=self.model.repo_id,
            model_name=self.model.name or self.model.repo_id,
            model_path=model_path,
            mmproj_path=str(self.mmproj_combo.currentData() or ""),
            engine_id=str(self.engine_combo.currentData() or ""),
            mode=mode,
            ngl=int(self.ngl_spin.value()),
            ctx_size=int(self.ctx_spin.value()),
            threads=int(self.threads_spin.value()),
            host=self.host_edit.text().strip() or "127.0.0.1",
            port=int(self.port_spin.value()),
            speaker_file=self.speaker_edit.text().strip(),
            extra_args=self.extra_edit.text(),
            device=str(self.device_combo.currentData() or ""),
        )
        prompt = self.prompt_edit.toPlainText()
        output_text = self.output_edit.text().strip()
        targets: list[tuple[str, str]] = []
        if mode == "tts" and self.tts_split_toggle.isChecked():
            parts = split_tts_prompts(prompt)
            if not parts:
                self._show_error(tr("run.start_failed", detail=tr("run.tts_split_empty")))
                return
            try:
                targets = [
                    (part, numbered_output_path(output_text, index))
                    for index, part in enumerate(parts, start=1)
                ]
            except InferenceError as exc:
                self._show_error(tr("run.start_failed", detail=str(exc)))
                return
        else:
            targets = [(prompt, output_text)]
        try:
            batch_id = uuid.uuid4().hex if len(targets) > 1 else ""
            total = len(targets)
            specs = []
            for index, (text, out) in enumerate(targets, start=1):
                extra = (
                    {"batch_id": batch_id, "task_index": index, "task_total": total}
                    if batch_id else {}
                )
                specs.append(RunSpec(**base, prompt=text, output_path=out, **extra))
            # Validate every task before starting any of them so an invalid
            # task never leaves earlier llama-tts processes running.
            for spec in specs:
                manager.prepare(spec)
            if len(specs) > 1:
                parallel = max(1, int(self.parallel_spin.value()))
                started = list(manager.start_batch(specs, max_parallel=parallel))
            else:
                started = [manager.start(specs[0])]
        except InferenceError as exc:
            self._show_error(tr("run.start_failed", detail=str(exc)))
            return
        except Exception as exc:  # noqa: BLE001
            self._show_error(tr("run.start_failed", detail=str(exc)))
            return
        self.started_runs = started
        self.started_run = started[0] if started else None
        self.accept()
