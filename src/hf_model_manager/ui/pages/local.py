"""Local model management page."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget,
)

from ...core.download import EVENT_STRUCTURE
from ...core.inference import ACTIVE_STATUSES as RUN_ACTIVE, EVENT_INFERENCE, group_runs
from ...core.local_models import (
    LocalModel, delete_local_model, read_gguf_cached, scan_local_models,
)
from .. import icons
from ..async_utils import run_async
from ..context import AppContext, open_local_path
from ..fmt import format_bytes, format_timestamp
from ..run_dialog import RunModelDialog
from ..theme import C, RADIUS_LG, RADIUS_MD
from ..widgets import ActionMenu, Avatar, ConfirmDialog, ElidedLabel, IconButton, Pill, SurfaceCard
from .common import CardGrid, EmptyState, PageHeader, ScrollColumn, hline, make_button


def _badges_for(model: LocalModel, tr, run=None) -> list[tuple[str, str]]:
    badges: list[tuple[str, str]] = []
    if run is not None and run.status in RUN_ACTIVE:
        text = tr("local.badge.running") if run.status == "running" else tr(f"runpanel.status.{run.status}")
        badges.append((text, "ok" if run.status == "running" else "warn"))
    if model.valid:
        badges.append((tr("local.badge.valid"), "ok"))
    if model.missing:
        badges.append((tr("local.badge.broken", count=len(model.missing)), "err"))
    if model.size_mismatch:
        badges.append((tr("local.badge.mismatch", count=len(model.size_mismatch)), "warn"))
    if model.gguf_files:
        badges.append((tr("local.badge.gguf"), "purple"))
    return badges


class LocalModelCard(SurfaceCard):
    """Row card describing one downloaded model."""

    def __init__(self, ctx: AppContext, model: LocalModel, on_details, on_delete, on_open,
                 on_copy, on_run, on_stop_run, run=None,
                 progress: tuple[int, int] | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent, radius=RADIUS_LG, hoverable=True)
        self.ctx = ctx
        self.model = model
        self.run = run
        self.run_progress: tuple[int, int] | None = None
        tr = ctx.tr
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(str(model.path))

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 16, 12)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(Avatar(model.author or model.name, 44), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addWidget(ElidedLabel(model.name, C.TEXT, 11.5, 600))
        col.addWidget(ElidedLabel(model.author or "—", C.TEXT_MUTED, 9))
        top.addLayout(col, 1)
        badges = QHBoxLayout()
        badges.setSpacing(6)
        self._run_pill = Pill("", "ok")
        self._run_pill.hide()
        badges.addWidget(self._run_pill)
        self._badges: list[Pill] = []
        for text, kind in _badges_for(model, tr):
            pill = Pill(text, kind)
            self._badges.append(pill)
            badges.addWidget(pill)
        top.addLayout(badges)
        root.addLayout(top)

        parts = [tr("local.files", count=len(model.files)), tr("local.size", size=format_bytes(model.total_bytes))]
        if model.completed_at:
            parts.append(tr("local.downloaded_at", date=format_timestamp(model.completed_at)))
        self.info_label = ElidedLabel(" · ".join(parts), C.TEXT_MUTED, 9)
        root.addWidget(self.info_label)

        self._gguf_pills: list[Pill] = []
        gguf_names = model.gguf_files
        if gguf_names:
            for filename in gguf_names[:3]:
                row = QHBoxLayout()
                row.setSpacing(6)
                ic = QLabel()
                ic.setFixedSize(14, 14)
                ic.setPixmap(icons.pixmap("file", C.TEXT_FAINT, 14))
                row.addWidget(ic)
                base = filename.rsplit("/", 1)[-1]
                row.addWidget(ElidedLabel(base, C.TEXT_MUTED, 9, mode=Qt.ElideMiddle), 1)
                pill = Pill(tr("detail.gguf_loading"), "muted")
                self._gguf_pills.append(pill)
                row.addWidget(pill)
                root.addLayout(row)
                full = str(model.path / filename)
                run_async(
                    lambda p=full: read_gguf_cached(p),
                    on_success=lambda info, pl=pill: self._set_gguf(pl, info),
                    on_error=lambda _exc, pl=pill: self._set_gguf(pl, None),
                    owner=self,
                )
            if len(gguf_names) > 3:
                more = QLabel(f"+{len(gguf_names) - 3}")
                more.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
                root.addWidget(more)

        root.addSpacing(2)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        details_btn = make_button(tr("local.details"), "ghost", "info")
        details_btn.clicked.connect(lambda: on_details(model))
        run_btn = make_button(tr("local.run"), "primary", "play")
        run_btn.clicked.connect(lambda: on_run(model))
        stop_run_btn = make_button(tr("local.stop_run"), "danger", "stop")
        stop_run_btn.clicked.connect(lambda: on_stop_run(model))
        more_btn = IconButton("chevron-down", tr("local.more_actions"), 34, 18, C.TEXT_MUTED)
        more_btn.clicked.connect(self._toggle_actions_menu)
        actions.addWidget(details_btn)
        actions.addWidget(run_btn)
        actions.addWidget(stop_run_btn)
        actions.addStretch(1)
        actions.addWidget(more_btn)
        root.addLayout(actions)
        self._details_btn = details_btn
        self._run_btn = run_btn
        self._stop_btn = stop_run_btn
        self._more_btn = more_btn

        self._actions_menu = ActionMenu(self)
        self._open_action = self._add_menu_action("folder-open", tr("local.open_folder"), on_open)
        self._copy_action = self._add_menu_action("copy", tr("local.copy_path"), on_copy)
        self._actions_menu.addSeparator()
        self._delete_action = self._add_menu_action("trash", tr("local.delete"), on_delete)
        self._actions_menu.aboutToHide.connect(self._on_actions_menu_hidden)
        self._refresh_menu_icons()

        self._more_btn.installEventFilter(self)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(140)
        self._hover_timer.timeout.connect(self._on_more_hover_timeout)
        self._outside_ticks = 0
        self._auto_close_timer = QTimer(self)
        self._auto_close_timer.setInterval(150)
        self._auto_close_timer.timeout.connect(self._check_popup_hover)
        self.set_run(run, progress)

    def _add_menu_action(self, icon_name: str, text: str, callback):
        action = self._actions_menu.addAction(text)
        action.setIcon(icons.icon(icon_name, C.TEXT_MUTED, 15))
        action.setData(icon_name)
        action.triggered.connect(lambda _checked=False, fn=callback, m=self.model: fn(m))
        return action

    def _refresh_menu_icons(self) -> None:
        for action in (self._open_action, self._copy_action, self._delete_action):
            icon_name = action.data()
            color = C.ERR if action is self._delete_action else C.TEXT_MUTED
            action.setIcon(icons.icon(icon_name, color, 15))

    def eventFilter(self, watched, event) -> bool:
        if watched is self._more_btn:
            if event.type() == QEvent.Enter:
                if not self._actions_menu.isVisible():
                    self._hover_timer.start()
            elif event.type() == QEvent.Leave:
                self._hover_timer.stop()
        return super().eventFilter(watched, event)

    def _toggle_actions_menu(self) -> None:
        if self._actions_menu.isVisible():
            self._actions_menu.close()
        else:
            self._popup_actions_menu(by_hover=False)

    def _popup_actions_menu(self, by_hover: bool) -> None:
        if self._actions_menu.isVisible():
            return
        self._hover_timer.stop()
        self._refresh_menu_icons()
        self._actions_menu.popup_for(self._more_btn)
        self._more_btn.set_icon_name("chevron-up")
        self._outside_ticks = 0
        if by_hover:
            self._auto_close_timer.start()
        else:
            self._auto_close_timer.stop()

    def _on_more_hover_timeout(self) -> None:
        self._popup_actions_menu(by_hover=True)

    def _check_popup_hover(self) -> None:
        menu = self._actions_menu
        if not menu.isVisible():
            self._auto_close_timer.stop()
            return
        cursor = QCursor.pos()
        in_more = self._more_btn.rect().contains(self._more_btn.mapFromGlobal(cursor))
        menu_rect = QRect(menu.mapToGlobal(QPoint(0, 0)), menu.size()).adjusted(-4, -4, 4, 4)
        if in_more or menu_rect.contains(cursor):
            self._outside_ticks = 0
            return
        self._outside_ticks += 1
        if self._outside_ticks >= 3:
            self._outside_ticks = 0
            menu.close()

    def _on_actions_menu_hidden(self) -> None:
        self._hover_timer.stop()
        self._auto_close_timer.stop()
        self._outside_ticks = 0
        self._more_btn.set_icon_name("chevron-down")

    def set_run(self, run, progress: tuple[int, int] | None = None) -> None:
        """Reflect the active inference run (or its absence) on this card."""
        self.run = run
        self.run_progress = progress if progress and progress[1] > 1 else None
        active = run is not None and run.status in RUN_ACTIVE
        if active:
            if run.status == "running":
                if self.run_progress:
                    self._run_pill.set_content(
                        self.ctx.tr(
                            "local.badge.running_progress",
                            done=self.run_progress[0], total=self.run_progress[1],
                        ),
                        "ok",
                    )
                else:
                    self._run_pill.set_content(self.ctx.tr("local.badge.running"), "ok")
            else:
                status_text = self.ctx.tr(f"runpanel.status.{run.status}")
                if self.run_progress:
                    status_text = self.ctx.tr(
                        "local.badge.status_progress", status=status_text,
                        done=self.run_progress[0], total=self.run_progress[1],
                    )
                self._run_pill.set_content(status_text, "warn")
            self._run_pill.show()
            self._run_btn.hide()
            self._stop_btn.show()
            self._stop_btn.setEnabled(run.status != "stopping")
        else:
            self._run_pill.hide()
            self._run_btn.show()
            self._stop_btn.hide()

    def _set_gguf(self, pill: Pill, info) -> None:
        tr = self.ctx.tr
        if info is None or (not info.quantization and not info.param_label):
            pill.set_content(tr("local.gguf_unknown"), "muted")
            return
        pill.set_content(
            tr(
                "local.gguf_meta",
                quant=info.quantization or tr("common.unknown"),
                params=info.param_label or tr("common.unknown"),
            ),
            "purple",
        )
        tip = tr(
            "detail.gguf_meta",
            quant=info.quantization or tr("common.unknown"),
            params=info.param_label or tr("common.unknown"),
        )
        if info.architecture:
            tip += f" · arch {info.architecture}"
        if info.context_length:
            tip += f" · ctx {info.context_length}"
        pill.setToolTip(tip)

    def retranslate(self) -> None:
        tr = self.ctx.tr
        self._details_btn.setText(tr("local.details"))
        self._run_btn.setText(tr("local.run"))
        self._stop_btn.setText(tr("local.stop_run"))
        self._more_btn.set_tooltip(tr("local.more_actions"))
        self._open_action.setText(tr("local.open_folder"))
        self._copy_action.setText(tr("local.copy_path"))
        self._delete_action.setText(tr("local.delete"))
        self._refresh_menu_icons()
        self.set_run(self.run, self.run_progress)


class LocalDetailDialog(QDialog):
    """Modal-ish detail window for one downloaded model."""

    def __init__(self, ctx: AppContext, model: LocalModel, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.model = model
        tr = ctx.tr
        self.setWindowTitle(f"{tr('local.details')} · {model.repo_id}")
        self.setMinimumSize(620, 460)
        self.resize(700, 580)
        self.setStyleSheet(f"QDialog {{ background: {C.BG}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(Avatar(model.author or model.name, 46), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(ElidedLabel(model.name, C.TEXT, 13, 700))
        col.addWidget(ElidedLabel(model.repo_id, C.TEXT_MUTED, 9.5))
        head.addLayout(col, 1)
        root.addLayout(head)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        for text, kind in _badges_for(model, tr):
            badges.addWidget(Pill(text, kind))
        badges.addStretch(1)
        root.addLayout(badges)

        root.addWidget(ElidedLabel(str(model.path), C.TEXT_MUTED, 9, mode=Qt.ElideMiddle))
        if model.completed_at:
            meta = tr("local.downloaded_at", date=format_timestamp(model.completed_at))
            if model.sha:
                meta += f" · {tr('detail.sha', sha=model.sha[:10])}"
            root.addWidget(ElidedLabel(meta, C.TEXT_FAINT, 9))
        root.addWidget(hline())

        scroll = ScrollColumn()
        body = scroll.body
        gguf_names = model.gguf_files
        if gguf_names:
            title = QLabel(tr("local.gguf_title"))
            title.setObjectName("sectionTitle")
            body.addWidget(title)
            for filename in gguf_names:
                box = SurfaceCard(radius=RADIUS_MD, base=C.SURFACE, border=C.BORDER)
                lay = QVBoxLayout(box)
                lay.setContentsMargins(14, 10, 14, 10)
                lay.setSpacing(4)
                lay.addWidget(ElidedLabel(filename, C.TEXT, 9.5, 600, mode=Qt.ElideMiddle))
                full = str(model.path / filename)
                size = format_bytes(_file_size(full))
                info = read_gguf_cached(full)
                if info is None or (not info.quantization and not info.param_label):
                    lay.addWidget(ElidedLabel(
                        f"{size} · {tr('local.gguf_unknown')}", C.TEXT_MUTED, 9,
                    ))
                else:
                    txt = tr(
                        "local.gguf_meta",
                        quant=info.quantization or tr("common.unknown"),
                        params=info.param_label or tr("common.unknown"),
                    )
                    extras = [p for p in (
                        info.architecture,
                        f"ctx {info.context_length}" if info.context_length else "",
                        size,
                    ) if p]
                    lay.addWidget(ElidedLabel(" · ".join([txt] + extras), C.TEXT_MUTED, 9))
                body.addWidget(box)
            body.addSpacing(4)

        files_title = QLabel(tr("local.files_title"))
        files_title.setObjectName("sectionTitle")
        body.addWidget(files_title)
        files_box = SurfaceCard(radius=RADIUS_MD, base=C.SURFACE, border=C.BORDER)
        files_lay = QVBoxLayout(files_box)
        files_lay.setContentsMargins(14, 8, 14, 8)
        files_lay.setSpacing(0)
        for index, entry in enumerate(model.files):
            if index:
                files_lay.addWidget(hline())
            row_w = QWidget()
            row = QHBoxLayout(row_w)
            row.setContentsMargins(0, 7, 0, 7)
            row.setSpacing(8)
            missing = entry.filename in model.missing
            mismatch = entry.filename in model.size_mismatch
            status_icon = "close" if missing else ("warn" if mismatch else "check")
            status_color = C.ERR if missing else (C.WARN if mismatch else C.OK)
            ic = QLabel()
            ic.setFixedSize(15, 15)
            ic.setPixmap(icons.pixmap(status_icon, status_color, 15))
            row.addWidget(ic)
            row.addWidget(ElidedLabel(entry.filename, C.TEXT, 9.5, mode=Qt.ElideMiddle), 1)
            if missing:
                row.addWidget(Pill(tr("local.missing"), "err"))
            elif mismatch:
                row.addWidget(Pill(tr("local.mismatch"), "warn"))
            size_lbl = QLabel(format_bytes(entry.size))
            size_lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
            size_lbl.setMinimumWidth(76)
            size_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(size_lbl)
            files_lay.addWidget(row_w)
        body.addWidget(files_box)
        body.addStretch(1)
        root.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        open_btn = make_button(tr("local.open_folder"), "secondary", "folder-open", small=False)
        open_btn.clicked.connect(lambda: self._open_folder())
        close_btn = make_button(tr("common.close"), "primary", small=False)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(open_btn)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

    def _open_folder(self) -> None:
        error = open_local_path(self.model.path)
        if error:
            self.ctx.toast(self.ctx.tr("toast.open_failed", detail=error), "err")


def _file_size(path: str) -> int:
    import os
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


class LocalPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self._models: list[LocalModel] = []
        self._cards: list[LocalModelCard] = []
        self._runs: dict[str, object] = {}
        self._run_progress: dict[str, tuple[int, int]] = {}
        self._scanning = False
        self._scan_generation = 0
        self._detail_dialog: LocalDetailDialog | None = None
        self._rescan_timer = QTimer(self)
        self._rescan_timer.setSingleShot(True)
        self._rescan_timer.setInterval(800)
        self._rescan_timer.timeout.connect(self._rescan)
        self._sync_runs()
        self._build()
        QTimer.singleShot(0, self._rescan)

    def _build(self) -> None:
        tr = self.ctx.tr
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 22, 12)
        root.setSpacing(14)

        self.header = PageHeader(tr("local.title"), tr("local.subtitle"))
        self.refresh_btn = IconButton("refresh", tr("common.refresh"), 38, 18, C.TEXT_MUTED)
        self.refresh_btn.clicked.connect(self._rescan)
        self.header.add_action(self.refresh_btn)
        root.addWidget(self.header)

        dir_card = SurfaceCard(radius=RADIUS_MD, base=C.SURFACE, border=C.BORDER)
        dir_lay = QHBoxLayout(dir_card)
        dir_lay.setContentsMargins(14, 8, 10, 8)
        dir_lay.setSpacing(10)
        folder_ic = QLabel()
        folder_ic.setFixedSize(18, 18)
        folder_ic.setPixmap(icons.pixmap("folder", C.ACCENT, 18))
        dir_lay.addWidget(folder_ic)
        self.dir_label = ElidedLabel("", C.TEXT_MUTED, 9.5, mode=Qt.ElideMiddle)
        dir_lay.addWidget(self.dir_label, 1)
        self.open_dir_btn = make_button(tr("local.open_folder"), "secondary", "folder-open")
        self.open_dir_btn.clicked.connect(self._open_download_dir)
        dir_lay.addWidget(self.open_dir_btn)
        root.addWidget(dir_card)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(12)
        self.search = QLineEdit()
        self.search.setObjectName("searchInput")
        self.search.setPlaceholderText(tr("local.search_placeholder"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(38)
        self.search.setMaximumWidth(440)
        self.search.addAction(icons.icon("search", C.TEXT_MUTED, 17), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(lambda _t: self._apply_filter())
        filter_row.addWidget(self.search, 1)
        filter_row.addStretch(1)
        self.count_label = QLabel("")
        self.count_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9.5pt;")
        filter_row.addWidget(self.count_label)
        root.addLayout(filter_row)

        self.scroll = ScrollColumn()
        body = self.scroll.body
        body.setSpacing(12)
        self.empty = EmptyState(
            "folder", tr("local.empty_title"), tr("local.empty_desc"), accent=C.ACCENT_2,
        )
        body.addWidget(self.empty)
        self.cards_grid = CardGrid(min_col=470, gap=14, max_cols=2)
        body.addWidget(self.cards_grid)
        self.no_match = QLabel(tr("browse.empty_title"))
        self.no_match.setAlignment(Qt.AlignCenter)
        self.no_match.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 10.5pt; padding: 40px;")
        self.no_match.hide()
        body.addWidget(self.no_match)
        body.addStretch(1)
        root.addWidget(self.scroll, 1)

    # ------------------------------------------------------------------ scan
    def _rescan(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self._scan_generation += 1
        gen = self._scan_generation
        root = str(self.ctx.download_dir())
        self.dir_label.setFullText(self.ctx.tr("local.dir", path=root))
        hub = None  # placeholder to keep closure simple
        run_async(
            lambda: scan_local_models(root),
            on_success=lambda models: self._on_scanned(gen, models),
            on_error=lambda exc: self._on_scan_error(gen, exc),
            owner=self,
        )

    def _on_scanned(self, gen: int, models: list[LocalModel]) -> None:
        if gen != self._scan_generation:
            return
        self._scanning = False
        self._models = models
        self._apply_filter()

    def _on_scan_error(self, gen: int, exc: Exception) -> None:
        if gen != self._scan_generation:
            return
        self._scanning = False
        self.ctx.toast(str(exc), "err")

    def _apply_filter(self) -> None:
        tr = self.ctx.tr
        query = self.search.text().strip().lower()
        visible = [m for m in self._models if not query or query in m.repo_id.lower()]
        self.cards_grid.clear()
        self._cards = []
        cards: list[LocalModelCard] = []
        for model in visible:
            card = LocalModelCard(
                self.ctx, model, self._show_details, self._confirm_delete,
                self._open_model_folder, self._copy_path, self._run_model,
                self._stop_model, run=self._runs.get(model.repo_id),
                progress=self._run_progress.get(model.repo_id),
            )
            cards.append(card)
        self._cards = cards
        self.cards_grid.add_many(cards)
        self.cards_grid.setVisible(bool(cards))
        has_models = bool(self._models)
        has_visible = bool(visible)
        self.empty.setVisible(not has_models)
        self.no_match.setVisible(has_models and not has_visible)
        total = sum(m.total_bytes for m in visible)
        self.count_label.setText(tr("local.count", count=len(visible), size=format_bytes(total)))

    # --------------------------------------------------------------- actions
    def _open_download_dir(self) -> None:
        directory = self.ctx.download_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        error = open_local_path(directory)
        if error:
            self.ctx.toast(self.ctx.tr("toast.open_failed", detail=error), "err")

    def _open_model_folder(self, model: LocalModel) -> None:
        error = open_local_path(model.path)
        if error:
            self.ctx.toast(self.ctx.tr("toast.open_failed", detail=error), "err")

    def _copy_path(self, model: LocalModel) -> None:
        from PySide6.QtWidgets import QApplication
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(model.path))
        self.ctx.toast(self.ctx.tr("common.copied"), "info")

    def _run_model(self, model: LocalModel) -> None:
        tr = self.ctx.tr
        if self.ctx.inference is None:
            self.ctx.toast(tr("run.error", detail="inference manager unavailable"), "err")
            return
        if not model.gguf_files:
            self.ctx.toast(tr("run.no_gguf"), "err")
            return
        dialog = RunModelDialog(self.ctx, model, parent=self.ctx.window or self)
        if dialog.exec() == QDialog.Accepted and dialog.started_run is not None:
            self.ctx.toast(tr("run.started", name=model.name or model.repo_id), "ok")

    def _stop_model(self, model: LocalModel) -> None:
        manager = self.ctx.inference
        if manager is None:
            return
        for snap in manager.runs_for_model(model.repo_id):
            if snap.status in RUN_ACTIVE:
                manager.stop(snap.run_id)

    def _show_details(self, model: LocalModel) -> None:
        dialog = LocalDetailDialog(self.ctx, model, parent=self.ctx.window or self)
        self._detail_dialog = dialog
        dialog.finished.connect(lambda _r, d=dialog: self._on_detail_closed(d))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_detail_closed(self, dialog: LocalDetailDialog) -> None:
        if self._detail_dialog is dialog:
            self._detail_dialog = None

    def _confirm_delete(self, model: LocalModel) -> None:
        tr = self.ctx.tr
        ConfirmDialog.ask(
            self.ctx.window or self,
            tr("local.confirm_delete_title"),
            tr("local.confirm_delete_text", name=model.repo_id, size=format_bytes(model.total_bytes)),
            tr("local.delete"),
            tr("common.cancel"),
            danger=True,
            on_confirm=lambda: self._delete(model),
        )

    def _delete(self, model: LocalModel) -> None:
        tr = self.ctx.tr
        run_async(
            lambda: delete_local_model(model),
            on_success=lambda _res: self._on_deleted(model),
            on_error=lambda exc: self.ctx.toast(tr("local.delete_failed", detail=str(exc)), "err"),
            owner=self,
        )

    def _on_deleted(self, model: LocalModel) -> None:
        self.ctx.toast(self.ctx.tr("local.deleted", name=model.repo_id), "ok")
        self._rescan()

    # ------------------------------------------------------------- interface
    def on_manager_event(self, event: str, payload) -> None:
        if event == EVENT_INFERENCE:
            self._store_runs(payload or ())
            for card in self._cards:
                card.set_run(
                    self._runs.get(card.model.repo_id),
                    self._run_progress.get(card.model.repo_id),
                )
        elif event == EVENT_STRUCTURE:
            self._rescan_timer.start()

    def on_show(self) -> None:
        self._sync_runs()
        for card in self._cards:
            card.set_run(
                self._runs.get(card.model.repo_id),
                self._run_progress.get(card.model.repo_id),
            )
        self._rescan()

    def _store_runs(self, snapshots) -> None:
        latest: dict[str, tuple[float, object, tuple[int, int] | None]] = {}
        for group in group_runs(snapshots):
            if not group.active:
                continue
            stamp = max(run.created_at for run in group.active)
            progress = (group.done, group.total) if group.is_batch else None
            for model_id in {run.model_id for run in group.active}:
                current = latest.get(model_id)
                if current is None or stamp >= current[0]:
                    latest[model_id] = (stamp, group.lead, progress)
        self._runs = {model_id: item[1] for model_id, item in latest.items()}
        self._run_progress = {
            model_id: item[2] for model_id, item in latest.items() if item[2]
        }

    def _sync_runs(self) -> None:
        manager = self.ctx.inference
        self._store_runs(manager.snapshot() if manager is not None else ())

    def on_settings_changed(self) -> None:
        self._rescan()

    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.header.title.setText(tr("local.title"))
        self.header.subtitle.setText(tr("local.subtitle"))
        self.refresh_btn.set_tooltip(tr("common.refresh"))
        self.open_dir_btn.setText(tr("local.open_folder"))
        self.search.setPlaceholderText(tr("local.search_placeholder"))
        self.dir_label.setFullText(
            tr("local.dir", path=str(self.ctx.download_dir())),
        )
        self.empty.set_texts(tr("local.empty_title"), tr("local.empty_desc"))
        self.no_match.setText(tr("browse.empty_title"))
        for card in self._cards:
            card.retranslate()
        self._apply_filter()
