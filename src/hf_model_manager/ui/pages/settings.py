"""Application settings page."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QVBoxLayout,
    QWidget,
)

from ...config import (
    CLOSE_ACTION_EXIT, CLOSE_ACTION_TRAY, CONCURRENCY_MAX, CONCURRENCY_MIN, DEFAULT_CLOSE_ACTION,
    MIRROR_ENDPOINT, OFFICIAL_ENDPOINT, PROXY_SCHEMES, Settings, build_proxy, normalize_endpoint,
    normalize_token, split_proxy,
)
from ...core.inference import engine_adapters
from ... import paths as app_paths
from ..context import AppContext
from ..fmt import format_bytes
from ..theme import C, RADIUS_LG
from ..widgets import ComboBox, SpinBox, SurfaceCard
from .common import PageHeader, ScrollColumn, make_button


class SettingsPage(QWidget):
    settingsApplied = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self._labels: dict[str, QLabel] = {}
        self._hints: dict[str, QLabel] = {}
        self._placeholder_labels: dict[str, tuple] = {}
        self._token_visible = False
        self._engine_path_rows: list[dict] = []
        self.engine_path_edits: dict[tuple[str, str], QLineEdit] = {}
        self._build()
        self._fill(ctx.settings)

    # ------------------------------------------------------------------ build
    def _card(self, layout: QVBoxLayout, title_key: str) -> QVBoxLayout:
        card = SurfaceCard(radius=RADIUS_LG, base=C.SURFACE, border=C.BORDER)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 18)
        lay.setSpacing(14)
        title = QLabel(self.ctx.tr(title_key))
        title.setObjectName("sectionTitle")
        self._labels[title_key] = title
        lay.addWidget(title)
        layout.addWidget(card)
        return lay

    def _field(self, lay: QVBoxLayout, label_key: str, widgets: list[tuple[QWidget, int]],
               hint_key: str | None = None, trailing_stretch: bool = False) -> QVBoxLayout:
        tr = self.ctx.tr
        box = QVBoxLayout()
        box.setSpacing(6)
        label = QLabel(tr(label_key))
        label.setStyleSheet(f"color: {C.TEXT}; font-size: 10pt; font-weight: 600;")
        self._labels[label_key] = label
        box.addWidget(label)
        row = QHBoxLayout()
        row.setSpacing(8)
        for widget, stretch in widgets:
            row.addWidget(widget, stretch)
        if trailing_stretch:
            row.addStretch(1)
        box.addLayout(row)
        if hint_key:
            hint = QLabel(tr(hint_key))
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 8.5pt;")
            self._hints[hint_key] = hint
            box.addWidget(hint)
        lay.addLayout(box)
        return box

    def _build_proxy_field(self, lay: QVBoxLayout) -> None:
        """Proxy editor split into protocol / IP address / port columns."""
        tr = self.ctx.tr
        box = QVBoxLayout()
        box.setSpacing(6)
        label = QLabel(tr("settings.proxy"))
        label.setStyleSheet(f"color: {C.TEXT}; font-size: 10pt; font-weight: 600;")
        self._labels["settings.proxy"] = label
        box.addWidget(label)

        row = QHBoxLayout()
        row.setSpacing(10)

        def column(key: str, widget: QWidget, stretch: int) -> None:
            col = QVBoxLayout()
            col.setSpacing(4)
            sub = QLabel(tr(key))
            sub.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 8.5pt; font-weight: 600;")
            self._labels[key] = sub
            col.addWidget(sub)
            col.addWidget(widget)
            row.addLayout(col, stretch)

        self.proxy_proto = ComboBox()
        self.proxy_proto.setMinimumHeight(38)
        self.proxy_proto.setFixedWidth(132)
        for scheme in PROXY_SCHEMES:
            self.proxy_proto.addItem(scheme, scheme)
        column("settings.proxy_protocol", self.proxy_proto, 0)

        self.proxy_host = QLineEdit()
        self.proxy_host.setMinimumHeight(38)
        self.proxy_host.setClearButtonEnabled(True)
        column("settings.proxy_host", self.proxy_host, 1)

        self.proxy_port = QLineEdit()
        self.proxy_port.setMinimumHeight(38)
        self.proxy_port.setFixedWidth(96)
        self.proxy_port.setValidator(QIntValidator(1, 65535, self))
        column("settings.proxy_port", self.proxy_port, 0)

        box.addLayout(row)
        hint = QLabel(tr("settings.proxy_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 8.5pt;")
        self._hints["settings.proxy_hint"] = hint
        box.addWidget(hint)
        lay.addLayout(box)

    def _build(self) -> None:
        tr = self.ctx.tr
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 22, 12)
        root.setSpacing(14)

        self.header = PageHeader(tr("settings.title"), tr("settings.subtitle"))
        root.addWidget(self.header)

        self.scroll = ScrollColumn()
        body = self.scroll.body
        self.form = QWidget()
        self.form.setMaximumWidth(880)
        self.form.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.form_layout = QVBoxLayout(self.form)
        self.form_layout.setContentsMargins(0, 0, 0, 4)
        self.form_layout.setSpacing(14)
        body.addWidget(self.form)
        body.addStretch(1)
        root.addWidget(self.scroll, 1)

        # ---- network ----
        net = self._card(self.form_layout, "settings.section_network")
        self.endpoint_edit = QLineEdit()
        self.endpoint_edit.setPlaceholderText(tr("settings.endpoint_placeholder"))
        self.endpoint_edit.setMinimumHeight(38)
        self.endpoint_edit.setClearButtonEnabled(True)
        self._placeholder_labels["endpoint_edit"] = (self.endpoint_edit, "placeholder")
        self.btn_official = make_button(tr("settings.use_official"), "secondary", "globe")
        self.btn_official.clicked.connect(lambda: self.endpoint_edit.setText(""))
        self.btn_mirror = make_button(tr("settings.use_mirror"), "secondary", "globe")
        self.btn_mirror.clicked.connect(lambda: self.endpoint_edit.setText(MIRROR_ENDPOINT))
        self._field(
            net, "settings.endpoint",
            [(self.endpoint_edit, 1), (self.btn_official, 0), (self.btn_mirror, 0)],
            hint_key="settings.endpoint_hint",
        )

        self._build_proxy_field(net)

        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText(tr("settings.token_placeholder"))
        self.token_edit.setMinimumHeight(38)
        self.token_edit.setClearButtonEnabled(True)
        self._placeholder_labels["token_edit"] = (self.token_edit, "placeholder")
        self.token_toggle_btn = make_button(tr("settings.token_show"), "secondary")
        self.token_toggle_btn.clicked.connect(self._toggle_token_visibility)
        self._field(
            net, "settings.token",
            [(self.token_edit, 1), (self.token_toggle_btn, 0)],
            hint_key="settings.token_hint",
        )

        # ---- download ----
        dl = self._card(self.form_layout, "settings.section_download")
        self.dir_edit = QLineEdit()
        self.dir_edit.setMinimumHeight(38)
        self.dir_edit.setClearButtonEnabled(True)
        self.browse_btn = make_button(tr("common.browse"), "secondary", "folder")
        self.browse_btn.clicked.connect(self._browse_dir)
        self.dir_reset_btn = make_button(tr("settings.dir_reset"), "ghost", "retry")
        self.dir_reset_btn.clicked.connect(self.dir_edit.clear)
        dir_box = self._field(
            dl, "settings.download_dir",
            [(self.dir_edit, 1), (self.browse_btn, 0), (self.dir_reset_btn, 0)],
            hint_key="settings.download_dir_hint",
        )
        self.dir_current_label = QLabel("")
        self.dir_current_label.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        dir_box.addWidget(self.dir_current_label)

        self.spin_concurrency = SpinBox()
        self.spin_concurrency.setRange(CONCURRENCY_MIN, CONCURRENCY_MAX)
        self.spin_concurrency.setMinimumHeight(38)
        self.spin_concurrency.setFixedWidth(120)
        self._field(
            dl, "settings.concurrency", [(self.spin_concurrency, 0)],
            hint_key="settings.concurrency_hint", trailing_stretch=True,
        )

        self.spin_speed = SpinBox()
        self.spin_speed.setRange(0, 10_000_000)
        self.spin_speed.setSingleStep(256)
        self.spin_speed.setMinimumHeight(38)
        self.spin_speed.setFixedWidth(190)
        self.spin_speed.setSpecialValueText(tr("settings.speed_unlimited"))
        self._field(
            dl, "settings.speed_limit", [(self.spin_speed, 0)],
            hint_key="settings.speed_limit_hint", trailing_stretch=True,
        )

        # ---- inference engines ----
        inf = self._card(self.form_layout, "settings.section_inference")
        self.engine_combo = ComboBox()
        self.engine_combo.setMinimumWidth(240)
        self.engine_combo.addItem(tr("settings.engine_auto"), "")
        for adapter in engine_adapters():
            self.engine_combo.addItem(adapter.name, adapter.id)
        self._field(
            inf, "settings.default_engine", [(self.engine_combo, 0)],
            hint_key="settings.engine_hint", trailing_stretch=True,
        )
        for adapter in engine_adapters():
            for mode in adapter.modes():
                box = QVBoxLayout()
                box.setSpacing(6)
                label = QLabel(tr(
                    "settings.engine_path", engine=adapter.name, mode=tr(mode.executable_label_key),
                ))
                label.setStyleSheet(f"color: {C.TEXT}; font-size: 10pt; font-weight: 600;")
                box.addWidget(label)
                row = QHBoxLayout()
                row.setSpacing(8)
                edit = QLineEdit()
                edit.setMinimumHeight(38)
                edit.setClearButtonEnabled(True)
                edit.setPlaceholderText(tr("settings.engine_path_placeholder"))
                browse = make_button(tr("common.browse"), "secondary", "folder")
                browse.clicked.connect(
                    lambda _checked=False, field=edit, ad=adapter, md=mode: self._browse_engine_path(field, ad, md)
                )
                clear = make_button(tr("settings.clear_path"), "ghost", "close")
                clear.clicked.connect(edit.clear)
                row.addWidget(edit, 1)
                row.addWidget(browse, 0)
                row.addWidget(clear, 0)
                box.addLayout(row)
                inf.addLayout(box)
                self._engine_path_rows.append({
                    "adapter": adapter, "mode": mode, "label": label,
                    "edit": edit, "browse": browse, "clear": clear,
                })
                self.engine_path_edits[(adapter.id, mode.executable_key)] = edit

        # ---- general ----
        gen = self._card(self.form_layout, "settings.section_general")
        self.theme_combo = ComboBox()
        self.theme_combo.setMinimumWidth(190)
        self.theme_combo.addItem(tr("settings.theme_dark"), "dark")
        self.theme_combo.addItem(tr("settings.theme_light"), "light")
        self._field(
            gen, "settings.theme", [(self.theme_combo, 0)],
            hint_key="settings.theme_hint", trailing_stretch=True,
        )
        self.close_action_combo = ComboBox()
        self.close_action_combo.setMinimumWidth(190)
        self.close_action_combo.addItem(tr("settings.close_action_exit"), CLOSE_ACTION_EXIT)
        self.close_action_combo.addItem(tr("settings.close_action_tray"), CLOSE_ACTION_TRAY)
        self._field(
            gen, "settings.close_action", [(self.close_action_combo, 0)],
            hint_key="settings.close_action_hint", trailing_stretch=True,
        )
        self.lang_combo = ComboBox()
        self.lang_combo.setMinimumWidth(190)
        for code, name in self.ctx.i18n.available_languages():
            self.lang_combo.addItem(name, code)
        self.reload_locale_btn = make_button(tr("settings.reload_locale"), "ghost", "retry")
        self.reload_locale_btn.clicked.connect(self._reload_locale)
        lang_box = self._field(
            gen, "settings.language", [(self.lang_combo, 0), (self.reload_locale_btn, 0)],
            hint_key="settings.language_hint", trailing_stretch=True,
        )
        self.lang_current_label = QLabel("")
        self.lang_current_label.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        lang_box.addWidget(self.lang_current_label)

        # ---- footer ----
        footer_bar = QWidget()
        footer_bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        footer = QHBoxLayout(footer_bar)
        footer.setContentsMargins(0, 6, 0, 6)
        footer.setSpacing(10)
        self.reset_btn = make_button(tr("settings.reset"), "secondary", "retry", small=False)
        self.reset_btn.clicked.connect(self._reset_form)
        self.save_btn = make_button(tr("settings.save"), "primary", "check", small=False)
        self.save_btn.clicked.connect(self._save)
        footer.addWidget(self.reset_btn)
        footer.addStretch(1)
        footer.addWidget(self.save_btn)
        root.addWidget(footer_bar)

    # ------------------------------------------------------------------ state
    def _browse_dir(self) -> None:
        start = str(self.ctx.settings.effective_download_dir)
        chosen = QFileDialog.getExistingDirectory(self, self.ctx.tr("settings.download_dir"), start)
        if chosen:
            self.dir_edit.setText(os.path.normpath(chosen))

    def _toggle_token_visibility(self) -> None:
        self._token_visible = not self._token_visible
        mode = QLineEdit.EchoMode.Normal if self._token_visible else QLineEdit.EchoMode.Password
        self.token_edit.setEchoMode(mode)
        self._refresh_token_button()

    def _browse_engine_path(self, edit: QLineEdit, adapter, mode) -> None:
        tr = self.ctx.tr
        current = edit.text().strip()
        if current:
            path = Path(current)
            start = str(path if path.is_dir() else path.parent)
        else:
            start = str(app_paths.app_dir())
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            tr("settings.engine_path", engine=adapter.name, mode=tr(mode.executable_label_key)),
            start,
            tr("settings.engine_filter"),
        )
        if chosen:
            edit.setText(os.path.normpath(chosen))

    def _refresh_token_button(self) -> None:
        key = "settings.token_hide" if self._token_visible else "settings.token_show"
        self.token_toggle_btn.setText(self.ctx.tr(key))

    def _fill(self, s: Settings) -> None:
        self.endpoint_edit.setText(s.endpoint)
        scheme, host, port = split_proxy(s.proxy)
        index = self.proxy_proto.findData(scheme)
        self.proxy_proto.setCurrentIndex(index if index >= 0 else 0)
        self.proxy_host.setText(host)
        self.proxy_port.setText(port)
        self.token_edit.setText(s.hf_token)
        self.dir_edit.setText(s.download_dir)
        self.spin_concurrency.setValue(int(s.max_concurrent))
        self.spin_speed.setValue(int(s.speed_limit_kbps))
        index = self.lang_combo.findData(s.language)
        if index >= 0:
            self.lang_combo.setCurrentIndex(index)
        theme_index = self.theme_combo.findData(s.theme)
        if theme_index >= 0:
            self.theme_combo.setCurrentIndex(theme_index)
        close_index = self.close_action_combo.findData(s.close_action)
        if close_index < 0:
            close_index = self.close_action_combo.findData(DEFAULT_CLOSE_ACTION)
        self.close_action_combo.setCurrentIndex(close_index if close_index >= 0 else 0)
        engine_index = self.engine_combo.findData(s.inference_engine or "")
        self.engine_combo.setCurrentIndex(engine_index if engine_index >= 0 else 0)
        for row in self._engine_path_rows:
            engine_paths = s.engine_paths.get(row["adapter"].id, {}) or {}
            row["edit"].setText(str(engine_paths.get(row["mode"].executable_key, "") or ""))
        self._update_current_labels()

    def _language_name(self, code: str) -> str:
        for lang_code, name in self.ctx.i18n.available_languages():
            if lang_code == code:
                return name
        return code

    def _update_current_labels(self) -> None:
        tr = self.ctx.tr
        s = self.ctx.store.get()
        self.dir_current_label.setText(tr("settings.current_dir", path=str(s.effective_download_dir)))
        self.lang_current_label.setText(
            tr("settings.current_language", lang=self._language_name(self.ctx.i18n.language))
        )

    def _reset_form(self) -> None:
        self._fill(Settings())

    def _reload_locale(self) -> None:
        self.ctx.i18n.reload()
        self.ctx.toast(self.ctx.tr("settings.locale_reloaded"), "ok")

    def _save(self) -> None:
        ctx = self.ctx
        tr = ctx.tr
        endpoint_text = self.endpoint_edit.text().strip()
        try:
            endpoint = normalize_endpoint(endpoint_text) if endpoint_text else ""
        except ValueError:
            ctx.toast(tr("settings.invalid_endpoint"), "err")
            self.endpoint_edit.setFocus()
            return
        proxy_host = self.proxy_host.text().strip()
        proxy_port = self.proxy_port.text().strip()
        try:
            proxy = build_proxy(str(self.proxy_proto.currentData() or "http"), proxy_host, proxy_port)
        except ValueError:
            ctx.toast(tr("settings.invalid_proxy"), "err")
            (self.proxy_host if not proxy_host else self.proxy_port).setFocus()
            return
        dir_text = self.dir_edit.text().strip()
        download_dir = ""
        if dir_text:
            expanded = Path(os.path.expandvars(os.path.expanduser(dir_text)))
            if not expanded.is_absolute():
                ctx.toast(tr("settings.invalid_dir"), "err")
                self.dir_edit.setFocus()
                return
            download_dir = str(expanded)
        language = str(self.lang_combo.currentData() or ctx.settings.language)
        theme = str(self.theme_combo.currentData() or "dark")
        close_action = str(self.close_action_combo.currentData() or DEFAULT_CLOSE_ACTION)
        engine_paths: dict[str, dict[str, str]] = {}
        for engine_id, paths in (ctx.settings.engine_paths or {}).items():
            if isinstance(paths, dict):
                cleaned = {
                    str(key): str(value).strip()
                    for key, value in paths.items()
                    if isinstance(value, str) and value.strip()
                }
                if cleaned:
                    engine_paths[str(engine_id)] = cleaned
        for row in self._engine_path_rows:
            bucket = engine_paths.setdefault(row["adapter"].id, {})
            value = row["edit"].text().strip()
            if value:
                bucket[row["mode"].executable_key] = value
            else:
                bucket.pop(row["mode"].executable_key, None)
        engine_paths = {key: paths for key, paths in engine_paths.items() if paths}
        new_settings = Settings(
            endpoint=endpoint,
            download_dir=download_dir,
            max_concurrent=int(self.spin_concurrency.value()),
            speed_limit_kbps=int(self.spin_speed.value()),
            proxy=proxy,
            hf_token=normalize_token(self.token_edit.text()),
            language=language,
            theme=theme,
            close_action=close_action,
            inference_engine=str(self.engine_combo.currentData() or ""),
            engine_paths=engine_paths,
        )
        try:
            saved = ctx.store.save(new_settings)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            ctx.toast(tr("settings.save_failed", detail=str(exc)), "err")
            return
        ctx.hub.configure(saved.effective_endpoint, saved.effective_proxy, saved.effective_token)
        ctx.manager.configure(saved.max_concurrent, saved.speed_limit_kbps)
        if saved.language != ctx.i18n.language:
            ctx.i18n.set_language(saved.language)
        self._fill(saved)
        self.settingsApplied.emit()
        ctx.toast(ctx.tr("settings.saved"), "ok")

    # ------------------------------------------------------------- interface
    def on_show(self) -> None:
        pass

    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.header.title.setText(tr("settings.title"))
        self.header.subtitle.setText(tr("settings.subtitle"))
        for key, label in self._labels.items():
            label.setText(tr(key))
        default_dir = str(Settings().effective_download_dir)
        for key, hint in self._hints.items():
            if key == "settings.download_dir_hint":
                hint.setText(tr(key, path=default_dir))
            else:
                hint.setText(tr(key))
        self.endpoint_edit.setPlaceholderText(tr("settings.endpoint_placeholder"))
        self.proxy_host.setPlaceholderText("127.0.0.1")
        self.proxy_port.setPlaceholderText("7890")
        self.token_edit.setPlaceholderText(tr("settings.token_placeholder"))
        for i in range(self.theme_combo.count()):
            code = self.theme_combo.itemData(i)
            self.theme_combo.setItemText(i, tr("settings.theme_dark" if code == "dark" else "settings.theme_light"))
        for i in range(self.close_action_combo.count()):
            code = self.close_action_combo.itemData(i)
            key = "settings.close_action_tray" if code == CLOSE_ACTION_TRAY else "settings.close_action_exit"
            self.close_action_combo.setItemText(i, tr(key))
        self._refresh_token_button()
        self.spin_speed.setSpecialValueText(tr("settings.speed_unlimited"))
        self.btn_official.setText(tr("settings.use_official"))
        self.btn_mirror.setText(tr("settings.use_mirror"))
        self.browse_btn.setText(tr("common.browse"))
        self.dir_reset_btn.setText(tr("settings.dir_reset"))
        self.engine_combo.setItemText(0, tr("settings.engine_auto"))
        for row in self._engine_path_rows:
            row["label"].setText(tr(
                "settings.engine_path", engine=row["adapter"].name,
                mode=tr(row["mode"].executable_label_key),
            ))
            row["edit"].setPlaceholderText(tr("settings.engine_path_placeholder"))
            row["browse"].setText(tr("common.browse"))
            row["clear"].setText(tr("settings.clear_path"))
        self.reload_locale_btn.setText(tr("settings.reload_locale"))
        self.reset_btn.setText(tr("settings.reset"))
        self.save_btn.setText(tr("settings.save"))
        self._update_current_labels()
