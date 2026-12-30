"""Sidebar panel listing live inference engine runs."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ..core.inference import RunGroup, RunSnapshot, group_runs
from .context import AppContext
from .theme import C, RADIUS_MD, RADIUS_PILL, rgba
from .widgets import ElidedLabel, IconButton, ProgressBar, SurfaceCard


class RunStatusPanel(QWidget):
    """Compact list shown in the sidebar; one card per active run or task batch."""

    MAX_HEIGHT = 236

    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self._runs: tuple[RunSnapshot, ...] = ()
        self._groups: tuple[RunGroup, ...] = ()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 4)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(6, 0, 6, 0)
        head.setSpacing(6)
        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {C.ACCENT}; font-size: 8pt;")
        head.addWidget(self._dot)
        self._title = QLabel("")
        self._title.setStyleSheet(
            f"color: {C.TEXT_MUTED}; font-size: 8.5pt; font-weight: 700; letter-spacing: 0.4px;"
        )
        head.addWidget(self._title, 1)
        self._count = QLabel("")
        self._count.setAlignment(Qt.AlignCenter)
        self._count.setMinimumWidth(22)
        self._count.setStyleSheet(
            f"color: {C.ACCENT}; background: {rgba(C.ACCENT, 0.16)};"
            f" border-radius: {RADIUS_PILL}px; padding: 1px 7px; font-size: 8.5pt; font-weight: 700;"
        )
        head.addWidget(self._count)
        root.addLayout(head)

        self._empty = QLabel("")
        self._empty.setWordWrap(True)
        self._empty.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt; padding: 0 6px;")
        root.addWidget(self._empty)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.viewport().setAutoFillBackground(False)
        self._content = QWidget()
        self._content.setAutoFillBackground(False)
        self._body = QVBoxLayout(self._content)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(6)
        self._scroll.setWidget(self._content)
        root.addWidget(self._scroll)

        self.retranslate()
        self.set_runs(())

    # ------------------------------------------------------------- updates
    @staticmethod
    def _signature(groups: tuple[RunGroup, ...]) -> tuple:
        return tuple(
            (
                g.key, g.status, g.is_batch, g.done, g.total,
                g.lead.model_name, g.lead.engine_name, g.lead.mode,
                g.lead.host, g.lead.port, g.lead.output_path,
                tuple(r.run_id for r in g.active),
                tuple((r.run_id, r.status) for r in g.runs),
            )
            for g in groups
        )

    def set_runs(self, snapshots) -> None:
        groups = group_runs(snapshots or ())
        signature = self._signature(groups)
        old = self._signature(self._groups)
        self._runs = tuple(run for group in groups for run in group.active)
        self._groups = groups
        if signature == old and self._body.count() == len(groups):
            self._refresh_header()
            return
        self._rebuild()

    def _clear(self) -> None:
        while self._body.count():
            item = self._body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rebuild(self) -> None:
        self._clear()
        cards = []
        for group in self._groups:
            card = self._make_item(group)
            cards.append(card)
            self._body.addWidget(card)
        self._body.addStretch(1)
        count = len(self._groups)
        self._scroll.setVisible(count > 0)
        self._empty.setVisible(count == 0)
        if count:
            # Measure real card heights so a rounded card is never clipped
            # into a flat edge by a guessed fixed height.
            self._body.activate()
            content_height = sum(card.sizeHint().height() for card in cards)
            content_height += 6 * max(0, count - 1) + 2
            self._scroll.setFixedHeight(min(self.MAX_HEIGHT, content_height))
        self._refresh_header()

    def _refresh_header(self) -> None:
        tr = self.ctx.tr
        count = len(self._groups)
        self._title.setText(tr("runpanel.title"))
        self._count.setText(str(count))
        self._count.setVisible(count > 0)
        self._dot.setStyleSheet(
            f"color: {C.OK if count else C.TEXT_FAINT}; font-size: 8pt;"
        )
        self._empty.setText(tr("runpanel.empty"))

    def _make_item(self, group: RunGroup) -> QWidget:
        tr = self.ctx.tr
        run = group.lead
        is_batch = group.is_batch
        status = group.status if is_batch else run.status
        card = SurfaceCard(radius=RADIUS_MD, base=C.SURFACE, border=C.BORDER)
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 6, 8)
        lay.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(4)
        status_color = {
            "running": C.OK, "starting": C.WARN, "stopping": C.WARN,
        }.get(status, C.TEXT_MUTED)
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {status_color}; font-size: 7.5pt;")
        dot.setFixedWidth(10)
        top.addWidget(dot)
        top.addWidget(ElidedLabel(run.model_name, C.TEXT, 9.5, 600), 1)
        stop_tip = tr("runpanel.stop_batch") if is_batch else tr("runpanel.stop")
        stop_btn = IconButton("stop", stop_tip, 22, 12, C.TEXT_MUTED)
        if is_batch:
            batch_id = run.batch_id
            stop_btn.clicked.connect(
                lambda _c=False, bid=batch_id: self._stop_batch(bid)
            )
        else:
            stop_btn.clicked.connect(
                lambda _c=False, ids=(run.run_id,): self._stop_runs(ids)
            )
        top.addWidget(stop_btn)
        lay.addLayout(top)

        mode_label = tr(f"engine.mode.{run.mode}")
        engine_line = ElidedLabel(
            f"{run.engine_name} · {mode_label}", C.TEXT_MUTED, 8.5,
        )
        lay.addWidget(engine_line)

        endpoint = ""
        if run.port is not None:
            endpoint = f"{run.host or '127.0.0.1'}:{run.port}"
        elif run.output_path:
            endpoint = run.output_path.replace("\\", "/").rsplit("/", 1)[-1]
        status_text = tr(f"runpanel.status.{status}")
        tip_lines: list[str] = []
        if is_batch:
            progress_text = tr("runpanel.progress", done=group.done, total=group.total)
            queued_text = (
                tr("runpanel.queued", count=group.queued) if group.queued else ""
            )
            meta = " · ".join(filter(None, [status_text, queued_text, progress_text]))
            tip_lines.append(
                " · ".join(filter(None, [
                    run.engine_name, mode_label, status_text, queued_text, progress_text,
                ]))
            )
            for item in sorted(group.runs, key=lambda r: (r.task_index, r.created_at)):
                item_status = tr(f"runpanel.status.{item.status}")
                task_label = (
                    tr("runpanel.task", index=item.task_index, total=item.task_total)
                    if item.task_index and item.task_total else item.run_id[:8]
                )
                tip_lines.append(
                    " · ".join(filter(None, [
                        task_label, item_status, item.output_path or item.log_path,
                    ]))
                )
            meta_label = ElidedLabel(meta, C.TEXT_MUTED, 8.5)
            meta_label.setToolTip("\n".join(tip_lines))
            lay.addWidget(meta_label)
            bar = ProgressBar(height=5)
            bar.set_value(group.done / group.total if group.total else 0.0)
            bar.setAccessibleName(progress_text)
            bar.setToolTip(progress_text)
            lay.addSpacing(3)
            lay.addWidget(bar)
            card.setToolTip("\n".join(tip_lines))
            return card

        meta = f"{status_text} · {endpoint}" if endpoint else status_text
        meta_label = ElidedLabel(meta, status_color if not endpoint else C.TEXT_MUTED, 8.5)
        meta_label.setToolTip(
            "\n".join(filter(None, [
                f"{run.engine_name} · {mode_label} · {status_text}",
                endpoint,
                run.output_path,
                run.log_path,
            ]))
        )
        lay.addWidget(meta_label)
        card.setToolTip(run.log_path)
        return card

    def _stop_runs(self, run_ids: tuple[str, ...]) -> None:
        manager = self.ctx.inference
        if manager is None:
            return
        try:
            for run_id in run_ids:
                manager.stop(run_id)
        except Exception as exc:  # noqa: BLE001
            self.ctx.toast(self.ctx.tr("run.error", detail=str(exc)), "err")

    def _stop_batch(self, batch_id: str) -> None:
        manager = self.ctx.inference
        if manager is None:
            return
        try:
            stop_batch = getattr(manager, "stop_batch", None)
            if callable(stop_batch):
                stop_batch(batch_id)
            else:
                self._stop_runs(tuple(
                    r.run_id for r in self._runs if r.batch_id == batch_id
                ))
        except Exception as exc:  # noqa: BLE001
            self.ctx.toast(self.ctx.tr("run.error", detail=str(exc)), "err")

    def _stop(self, run_id: str) -> None:
        self._stop_runs((run_id,))

    # ------------------------------------------------------------ interface
    def retranslate(self) -> None:
        self._rebuild()

    def runs(self) -> tuple[RunSnapshot, ...]:
        """Active runs across all displayed groups."""
        return self._runs

    def groups(self) -> tuple[RunGroup, ...]:
        return self._groups
