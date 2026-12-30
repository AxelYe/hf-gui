"""Download manager page: live progress, speed, pause/resume/cancel."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from ...core.download import EVENT_STRUCTURE, EVENT_TICK
from .. import icons
from ..context import AppContext, open_local_path
from ..fmt import format_bytes, format_duration, format_speed
from ..theme import C, RADIUS_LG
from ..widgets import (
    ConfirmDialog, ElidedLabel, IconButton, Pill, ProgressBar, StatCard, SurfaceCard,
)
from .common import EmptyState, PageHeader, ScrollColumn, make_button

FINISHED_STATUSES = ("completed", "failed", "cancelled")

STATUS_KIND = {
    "queued": "muted",
    "running": "accent",
    "pausing": "warn",
    "cancelling": "warn",
    "paused": "warn",
    "completed": "ok",
    "failed": "err",
    "cancelled": "muted",
}


def _progress_colors(status: str) -> tuple[str, str]:
    if status == "running":
        return C.ACCENT, C.ACCENT_2
    if status in ("pausing", "paused"):
        return C.WARN, C.WARN
    if status == "completed":
        return C.OK, C.OK
    if status == "failed":
        return C.ERR, C.ERR
    if status in ("cancelling", "cancelled"):
        return C.TEXT_FAINT, C.TEXT_FAINT
    return C.ACCENT_DIM, C.ACCENT_DIM


class TaskRow(SurfaceCard):
    """One download task with live progress, stats and contextual actions."""

    def __init__(self, ctx: AppContext, task, on_action, parent: QWidget | None = None):
        super().__init__(parent, radius=RADIUS_LG, hoverable=True)
        self.ctx = ctx
        self.task = task
        self._on_action = on_action
        self._status: str | None = None
        self._action_sig: tuple | None = None
        self._buttons: list[IconButton] = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        root = QHBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.name_label = ElidedLabel(task.repo_id, C.TEXT, 11, 600)
        top.addWidget(self.name_label, 1)
        self.pill = Pill("", "muted")
        top.addWidget(self.pill)
        left.addLayout(top)

        self.target_label = ElidedLabel("", C.TEXT_MUTED, 8, 400, mode=Qt.ElideMiddle)
        left.addWidget(self.target_label)

        self.bar = ProgressBar(8)
        left.addWidget(self.bar)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
        self.speed_label = QLabel("")
        self.speed_label.setStyleSheet(f"color: {C.INFO}; font-size: 9pt; font-weight: 600;")
        self.eta_label = QLabel("")
        self.eta_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
        stats.addWidget(self.progress_label)
        stats.addStretch(1)
        stats.addWidget(self.speed_label)
        stats.addWidget(self.eta_label)
        left.addLayout(stats)

        files_row = QHBoxLayout()
        files_row.setSpacing(10)
        self.file_label = ElidedLabel("", C.TEXT_FAINT, 8, mode=Qt.ElideMiddle)
        self.files_label = QLabel("")
        self.files_label.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
        files_row.addWidget(self.file_label, 1)
        files_row.addWidget(self.files_label)
        left.addLayout(files_row)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {C.ERR}; font-size: 9pt;")
        self.error_label.hide()
        left.addWidget(self.error_label)

        root.addLayout(left, 1)

        self.actions_host = QWidget()
        self.actions_host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.actions_layout = QHBoxLayout(self.actions_host)
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(6)
        root.addWidget(self.actions_host, 0, Qt.AlignTop)

        self.update_snapshot(task)

    # ------------------------------------------------------------------ update
    def _actions_for(self, status: str) -> list[tuple[str, str, str, str]]:
        tr = self.ctx.tr
        if status in ("queued", "running"):
            return [
                ("pause", "pause", tr("downloads.action.pause"), C.TEXT_MUTED),
                ("cancel", "close", tr("downloads.action.cancel"), C.ERR),
            ]
        if status == "paused":
            return [
                ("resume", "play", tr("downloads.action.resume"), C.OK),
                ("cancel", "close", tr("downloads.action.cancel"), C.ERR),
            ]
        if status in ("failed", "cancelled"):
            return [
                ("retry", "retry", tr("downloads.action.retry"), C.ACCENT),
                ("remove", "trash", tr("downloads.action.remove"), C.TEXT_MUTED),
            ]
        if status == "completed":
            return [
                ("open_folder", "folder-open", tr("downloads.action.open_folder"), C.OK),
                ("remove", "trash", tr("downloads.action.remove"), C.TEXT_MUTED),
            ]
        return []

    def _rebuild_actions(self, actions: list[tuple[str, str, str, str]]) -> None:
        while self.actions_layout.count():
            item = self.actions_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._buttons = []
        for action, icon_name, tip, color in actions:
            btn = IconButton(icon_name, tip, 34, 17, color)
            btn.clicked.connect(lambda _checked=False, a=action: self._on_action(self.task.id, a))
            self.actions_layout.addWidget(btn)
            self._buttons.append(btn)
        self.actions_host.setVisible(bool(actions))

    def _describe_error(self) -> str:
        alias = {
            "notfound": "not_found", "proxy": "network", "http": "network",
            "range": "network", "incomplete": "network", "hub": "unknown",
        }
        kind = self.task.error_kind or "unknown"
        kind = alias.get(kind, kind)
        known = ("network", "auth", "not_found", "disk", "unknown")
        base = self.ctx.tr(f"downloads.err.{kind if kind in known else 'unknown'}")
        detail = self.task.error_detail or ""
        return f"{base} ({detail})" if detail and detail != kind else base

    def update_snapshot(self, task) -> None:
        self.task = task
        tr = self.ctx.tr
        status = task.status
        total = int(task.total_bytes or 0)
        received = int(task.received_bytes or 0)

        self.name_label.setFullText(task.repo_id)
        self.target_label.setFullText(tr("downloads.target", path=str(task.local_dir)))
        self.pill.set_content(tr(f"downloads.status.{status}"), STATUS_KIND.get(status, "muted"))

        if status == "completed":
            value: float | None = 1.0
        elif total > 0:
            value = min(1.0, max(0.0, received / total))
        elif status in ("running", "pausing", "cancelling"):
            value = None
        else:
            value = 0.0
        if self._status != status:
            c1, c2 = _progress_colors(status)
            self.bar.set_colors(c1, c2)
        self.bar.set_value(value, running=status == "running")

        if total > 0:
            pct = int(round((value if value is not None else 0.0) * 100))
            self.progress_label.setText(tr(
                "downloads.progress_text",
                pct=pct, received=format_bytes(received), total=format_bytes(total),
            ))
        else:
            self.progress_label.setText(format_bytes(received))

        speed = float(task.speed_bps or 0.0)
        self.speed_label.setText(format_speed(speed) if status == "running" and speed > 0 else "")
        if status == "running":
            if task.eta_seconds is not None and task.eta_seconds > 0:
                self.eta_label.setText(tr("downloads.eta", time=format_duration(task.eta_seconds)))
            elif total > 0 and speed > 0:
                self.eta_label.setText(tr("downloads.eta_calculating"))
            else:
                self.eta_label.setText("")
        else:
            self.eta_label.setText("")

        current = ""
        for f in task.files:
            if f.status == "downloading":
                current = f.filename.rsplit("/", 1)[-1]
                break
        self.file_label.setFullText(tr("downloads.current_file", name=current) if current else "")
        self.files_label.setText(
            tr("downloads.files_progress", done=task.files_done, total=task.files_total)
            if task.files_total else ""
        )

        if status == "failed":
            self.error_label.setText(tr("downloads.error", detail=self._describe_error()))
            self.error_label.show()
        else:
            self.error_label.hide()

        actions = self._actions_for(status)
        sig = tuple(a[0] for a in actions)
        if sig != self._action_sig:
            self._action_sig = sig
            self._rebuild_actions(actions)
        self._status = status

    def retranslate(self) -> None:
        self._action_sig = None
        self.update_snapshot(self.task)


class DownloadsPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self._rows: dict[str, TaskRow] = {}
        self._build()
        self._apply_snapshots(self.ctx.manager.snapshot())

    def _build(self) -> None:
        tr = self.ctx.tr
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 22, 12)
        root.setSpacing(14)

        self.header = PageHeader(tr("downloads.title"), tr("downloads.subtitle"))
        self.clear_btn = make_button(tr("downloads.clear_finished"), "secondary", "trash")
        self.clear_btn.clicked.connect(self._clear_finished)
        self.header.add_action(self.clear_btn)
        root.addWidget(self.header)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self.stat_active = StatCard(tr("downloads.stat.active"), "0", "download", C.ACCENT)
        self.stat_queued = StatCard(tr("downloads.stat.queued"), "0", "clock", C.INFO)
        self.stat_completed = StatCard(tr("downloads.stat.completed"), "0", "check", C.OK)
        self.stat_speed = StatCard(tr("downloads.stat.speed"), "—", "spark", C.ACCENT_2)
        for card in (self.stat_active, self.stat_queued, self.stat_completed, self.stat_speed):
            stats_row.addWidget(card, 1)
        root.addLayout(stats_row)

        self.scroll = ScrollColumn()
        body = self.scroll.body
        body.setSpacing(10)
        self.empty = EmptyState(
            "download", tr("downloads.empty_title"), tr("downloads.empty_desc"),
            accent=C.ACCENT,
        )
        body.addWidget(self.empty)
        self.rows_widget = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_widget)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(10)
        body.addWidget(self.rows_widget)
        body.addStretch(1)
        root.addWidget(self.scroll, 1)

    # ------------------------------------------------------------------ state
    def _fade_in(self, row: TaskRow) -> None:
        effect = QGraphicsOpacityEffect(row)
        effect.setOpacity(0.0)
        row.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", row)
        anim.setDuration(240)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(lambda r=row: r.setGraphicsEffect(None))
        anim.start()

    def _apply_snapshots(self, snapshots) -> None:
        tr = self.ctx.tr
        by_id = {s.id: s for s in snapshots}
        for task_id in list(self._rows):
            if task_id not in by_id:
                row = self._rows.pop(task_id)
                self.rows_layout.removeWidget(row)
                row.setParent(None)
                row.deleteLater()
        for snap in snapshots:
            row = self._rows.get(snap.id)
            if row is None:
                row = TaskRow(self.ctx, snap, self._on_row_action)
                self._rows[snap.id] = row
                self.rows_layout.insertWidget(0, row)
                self._fade_in(row)
            else:
                row.update_snapshot(snap)

        has_rows = bool(self._rows)
        self.rows_widget.setVisible(has_rows)
        self.empty.setVisible(not has_rows)

        active = sum(1 for s in snapshots if s.status in ("running", "pausing", "cancelling"))
        queued = sum(1 for s in snapshots if s.status == "queued")
        completed = sum(1 for s in snapshots if s.status == "completed")
        speed = sum(float(s.speed_bps or 0.0) for s in snapshots if s.status == "running")
        self.stat_active.set_value(str(active))
        self.stat_queued.set_value(str(queued))
        self.stat_completed.set_value(str(completed))
        self.stat_speed.set_value(format_speed(speed) if speed > 0 else "—")
        self.clear_btn.setEnabled(any(s.status in FINISHED_STATUSES for s in snapshots))

    def _on_row_action(self, task_id: str, action: str) -> None:
        manager = self.ctx.manager
        tr = self.ctx.tr
        row = self._rows.get(task_id)
        if row is None:
            return
        repo = row.task.repo_id
        parent = self.ctx.window or self
        if action == "pause":
            manager.pause(task_id)
        elif action == "resume":
            manager.resume(task_id)
        elif action == "retry":
            manager.retry(task_id)
        elif action == "cancel":
            ConfirmDialog.ask(
                parent,
                tr("downloads.confirm_cancel_title"),
                tr("downloads.confirm_cancel_text", repo=repo),
                tr("downloads.action.cancel"),
                tr("common.close"),
                danger=True,
                on_confirm=lambda: manager.cancel(task_id),
            )
        elif action == "remove":
            ConfirmDialog.ask(
                parent,
                tr("downloads.confirm_remove_title"),
                tr("downloads.confirm_remove_text"),
                tr("downloads.action.remove"),
                tr("common.cancel"),
                danger=True,
                on_confirm=lambda: self._remove_task(task_id),
            )
        elif action == "open_folder":
            error = open_local_path(row.task.local_dir)
            if error:
                self.ctx.toast(tr("toast.open_failed", detail=error), "err")

    def _remove_task(self, task_id: str) -> None:
        self.ctx.manager.remove(task_id)
        self.ctx.toast(self.ctx.tr("toast.task_removed"), "info")

    def _clear_finished(self) -> None:
        finished = [t for t in self.ctx.manager.snapshot() if t.status in FINISHED_STATUSES]
        if not finished:
            return
        tr = self.ctx.tr
        ConfirmDialog.ask(
            self.ctx.window or self,
            tr("downloads.clear_finished"),
            tr("downloads.confirm_remove_text"),
            tr("downloads.clear_finished"),
            tr("common.cancel"),
            on_confirm=self.ctx.manager.clear_finished,
        )

    # --------------------------------------------------------------- interface
    def on_manager_event(self, event: str, payload) -> None:
        if event in (EVENT_TICK, EVENT_STRUCTURE):
            self._apply_snapshots(payload)

    def on_show(self) -> None:
        self._apply_snapshots(self.ctx.manager.snapshot())

    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.header.title.setText(tr("downloads.title"))
        self.header.subtitle.setText(tr("downloads.subtitle"))
        self.clear_btn.setText(tr("downloads.clear_finished"))
        self.stat_active.set_title(tr("downloads.stat.active"))
        self.stat_queued.set_title(tr("downloads.stat.queued"))
        self.stat_completed.set_title(tr("downloads.stat.completed"))
        self.stat_speed.set_title(tr("downloads.stat.speed"))
        self.empty.set_texts(tr("downloads.empty_title"), tr("downloads.empty_desc"))
        for row in self._rows.values():
            row.retranslate()
