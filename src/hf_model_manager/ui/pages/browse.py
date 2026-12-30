"""Model browsing page with search, filters and a card grid."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QGraphicsOpacityEffect, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget,
)

from ...core.download import ACTIVE_STATUSES, EVENT_STRUCTURE, EVENT_TICK
from ...core.hub import COMMON_LIBRARIES, COMMON_TASKS, HubError
from ...core.local_models import downloaded_repo_ids
from .. import icons
from ..async_utils import run_async
from ..context import AppContext
from ..dialogs import ModelDetailDialog
from ..fmt import format_count, format_date
from ..theme import C, RADIUS_LG, RADIUS_PILL, qcolor
from ..widgets import Avatar, CheckBox, ComboBox, ElidedLabel, IconButton, Pill, SkeletonCard, SurfaceCard
from .common import CardGrid, EmptyState, PageHeader, ScrollColumn, make_button

PAGE_SIZE = 24
SORT_ORDER = ("downloads", "trendingScore", "likes", "lastModified", "createdAt")


def _rgba(hex_value: str, alpha: float) -> str:
    c = qcolor(hex_value, alpha)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha()})"


class Chip(QPushButton):
    """Rounded filter chip."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(30)
        self.setFocusPolicy(Qt.NoFocus)
        self.toggled.connect(self._apply_style)
        self._apply_style(False)

    def _apply_style(self, checked: bool) -> None:
        if checked:
            self.setStyleSheet(
                "QPushButton {"
                f" background: {_rgba(C.ACCENT, 0.18)};"
                f" color: {C.TEXT};"
                f" border: 1px solid {_rgba(C.ACCENT, 0.65)};"
                f" border-radius: {RADIUS_PILL}px; padding: 4px 14px; font-size: 9pt; font-weight: 600; }}"
            )
        else:
            self.setStyleSheet(
                "QPushButton {"
                f" background: {C.SURFACE};"
                f" color: {C.TEXT_MUTED};"
                f" border: 1px solid {C.BORDER};"
                f" border-radius: {RADIUS_PILL}px; padding: 4px 14px; font-size: 9pt; }}"
                "QPushButton:hover {"
                f" color: {C.TEXT}; border-color: {C.BORDER_LIGHT}; background: {C.SURFACE_2}; }}"
            )


def _metric(icon_name: str, text: str, tooltip: str = "") -> QWidget:
    box = QWidget()
    box.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    if tooltip:
        box.setToolTip(tooltip)
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    ic = QLabel()
    ic.setFixedSize(14, 14)
    ic.setPixmap(icons.pixmap(icon_name, C.TEXT_FAINT, 14))
    lbl = QLabel(text)
    lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
    lay.addWidget(ic)
    lay.addWidget(lbl)
    return box


class ModelCard(SurfaceCard):
    """Card summarizing a model returned by the Hub search."""

    def __init__(self, model, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent, radius=RADIUS_LG, hoverable=True, clickable=True)
        self.ctx = ctx
        self.model = model
        self._downloaded = False
        self._active = False
        self.setFixedHeight(180)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(240)
        self.setToolTip(model.id)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 15, 18, 13)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(Avatar(model.author or model.name, 38), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.name_label = ElidedLabel(model.name, C.TEXT, 11, 700)
        self.author_label = ElidedLabel(model.author or "—", C.TEXT_MUTED, 9)
        col.addWidget(self.name_label)
        col.addWidget(self.author_label)
        top.addLayout(col, 1)
        badges = QHBoxLayout()
        badges.setSpacing(6)
        self.pill_active = Pill(ctx.tr("browse.downloading"), "info")
        self.pill_done = Pill(ctx.tr("browse.downloaded"), "ok")
        self.pill_active.hide()
        self.pill_done.hide()
        badges.addWidget(self.pill_active)
        badges.addWidget(self.pill_done)
        top.addLayout(badges)
        lay.addLayout(top)

        self.pills_row = QHBoxLayout()
        self.pills_row.setSpacing(6)
        self._gated_pill: Pill | None = None
        if model.is_gated:
            self._gated_pill = Pill(ctx.tr("browse.gated"), "warn")
            self.pills_row.addWidget(self._gated_pill)
        if model.pipeline_tag:
            self.pills_row.addWidget(Pill(model.pipeline_tag[:26], "accent"))
        if model.library_name:
            self.pills_row.addWidget(Pill(model.library_name[:18], "info"))
        if model.is_gguf or any(str(t).lower() == "gguf" for t in model.tags):
            self.pills_row.addWidget(Pill(ctx.tr("browse.gguf"), "purple"))
        self.pills_row.addStretch(1)
        lay.addLayout(self.pills_row)

        tags = [str(t) for t in model.tags if not str(t).startswith("base_model:")]
        self.tags_label = ElidedLabel(" · ".join(tags[:5]) if tags else "", C.TEXT_FAINT, 8)
        self.tags_label.setVisible(bool(tags))
        lay.addWidget(self.tags_label)
        lay.addStretch(1)

        metrics = QHBoxLayout()
        metrics.setSpacing(14)
        metrics.addWidget(_metric("download", format_count(model.downloads), ctx.tr("browse.downloads_tip")))
        metrics.addWidget(_metric("heart", format_count(model.likes), ctx.tr("browse.likes_tip")))
        if model.last_modified:
            metrics.addWidget(_metric("clock", ctx.tr("browse.updated", date=format_date(model.last_modified))))
        metrics.addStretch(1)
        lay.addLayout(metrics)

    def set_status(self, downloaded: bool, active: bool) -> None:
        if downloaded == self._downloaded and active == self._active:
            return
        self._downloaded = downloaded
        self._active = active
        self.pill_active.setVisible(active)
        self.pill_done.setVisible(downloaded and not active)
        self.updateGeometry()

    def retranslate(self) -> None:
        self.pill_active.setText(self.ctx.tr("browse.downloading"))
        self.pill_done.setText(self.ctx.tr("browse.downloaded"))
        if self._gated_pill is not None:
            self._gated_pill.setText(self.ctx.tr("browse.gated"))


class BrowsePage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self._models: list = []
        self._cards: dict[str, ModelCard] = {}
        self._downloaded: set[str] = set()
        self._active: set[str] = set()
        self._generation = 0
        self._offset = 0
        self._has_more = False
        self._loading = False
        self._loading_more = False
        self._loaded_once = False
        self._detail_loading = False
        self._dialog: ModelDetailDialog | None = None
        self._filter_effect: QGraphicsOpacityEffect | None = None
        self._filter_anim: QPropertyAnimation | None = None

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(450)
        self._debounce.timeout.connect(self._new_search)
        self._local_timer = QTimer(self)
        self._local_timer.setSingleShot(True)
        self._local_timer.setInterval(700)
        self._local_timer.timeout.connect(self._refresh_local)

        self._build()
        self._apply_snapshots(self.ctx.manager.snapshot())
        self._refresh_local()
        QTimer.singleShot(0, self._new_search)

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 22, 12)
        root.setSpacing(14)

        self.header = PageHeader(self.ctx.tr("browse.title"), self.ctx.tr("browse.subtitle"))
        self.refresh_btn = IconButton("refresh", self.ctx.tr("common.refresh"), 38, 18, C.TEXT_MUTED)
        self.refresh_btn.clicked.connect(self._reload)
        self.header.add_action(self.refresh_btn)
        root.addWidget(self.header)

        # search + sort row
        row = QHBoxLayout()
        row.setSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("searchInput")
        self.search.setPlaceholderText(self.ctx.tr("browse.search_placeholder"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(42)
        self.search.addAction(icons.icon("search", C.TEXT_MUTED, 18), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(lambda _text: self._debounce.start())
        self.search.returnPressed.connect(self._new_search)
        row.addWidget(self.search, 1)
        self.sort_label = QLabel(self.ctx.tr("browse.sort_label"))
        self.sort_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9.5pt;")
        row.addWidget(self.sort_label)
        self.sort = ComboBox()
        self.sort.setMinimumWidth(140)
        for key in SORT_ORDER:
            self.sort.addItem(self.ctx.tr(f"browse.sort.{key}"), key)
        self.sort.currentIndexChanged.connect(self._on_sort_changed)
        row.addWidget(self.sort)
        self.filter_btn = make_button(self.ctx.tr("browse.filters"), "secondary", "sliders", small=False)
        self.filter_btn.setCheckable(True)
        self.filter_btn.setMinimumHeight(38)
        self.filter_btn.toggled.connect(self._toggle_filters)
        row.addWidget(self.filter_btn)
        root.addLayout(row)

        # quick chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        self.quick_label = QLabel(self.ctx.tr("browse.quick"))
        self.quick_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9.5pt;")
        chips_row.addWidget(self.quick_label)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        self.chips: dict[str, Chip] = {}
        for key in ("all", "gguf", "transformers", "safetensors"):
            chip = Chip(self.ctx.tr(f"browse.chip.{key}"))
            chip.clicked.connect(lambda _checked, k=key: self._on_chip(k))
            self.chip_group.addButton(chip)
            self.chips[key] = chip
            chips_row.addWidget(chip)
        self.chips["all"].setChecked(True)
        chips_row.addStretch(1)
        root.addLayout(chips_row)

        # collapsible filter panel
        self.filter_panel = SurfaceCard(radius=RADIUS_LG, base=C.SURFACE, border=C.BORDER)
        grid = QGridLayout(self.filter_panel)
        grid.setContentsMargins(16, 14, 16, 14)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self._filter_labels: dict[str, QLabel] = {}

        def add_field(row_i: int, col_i: int, key: str, widget: QWidget, placeholder: str = "") -> None:
            box = QVBoxLayout()
            box.setSpacing(4)
            lbl = QLabel(self.ctx.tr(key))
            lbl.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
            self._filter_labels[key] = lbl
            box.addWidget(lbl)
            if isinstance(widget, QLineEdit):
                widget.setPlaceholderText(placeholder)
                self._placeholders[key] = (widget, placeholder)
            elif isinstance(widget, QComboBox):
                if widget.isEditable() and widget.lineEdit() is not None:
                    widget.lineEdit().setPlaceholderText(placeholder)
                    self._placeholders[key] = (widget, placeholder)
            box.addWidget(widget)
            grid.addLayout(box, row_i, col_i)

        self._placeholders: dict[str, tuple[QWidget, str]] = {}

        def line_edit() -> QLineEdit:
            e = QLineEdit()
            e.setClearButtonEnabled(True)
            return e

        def editable_combo(items, placeholder: str) -> ComboBox:
            c = ComboBox()
            c.setEditable(True)
            c.setInsertPolicy(QComboBox.NoInsert)
            c.addItems([""] + list(items))
            c.setCurrentIndex(0)
            c.lineEdit().setPlaceholderText(placeholder)
            return c

        self.f_author = line_edit()
        self.f_task = editable_combo(COMMON_TASKS, "")
        self.f_library = editable_combo(COMMON_LIBRARIES, "")
        self.f_language = line_edit()
        self.f_tags = line_edit()
        self.f_dataset = line_edit()
        self.f_apps = line_edit()
        self.f_params = line_edit()

        add_field(0, 0, "browse.filter.author", self.f_author, self.ctx.tr("browse.filter.author_ph"))
        add_field(0, 1, "browse.filter.task", self.f_task, self.ctx.tr("browse.filter.task_ph"))
        add_field(0, 2, "browse.filter.library", self.f_library, self.ctx.tr("browse.filter.library_ph"))
        add_field(0, 3, "browse.filter.language", self.f_language, self.ctx.tr("browse.filter.language_ph"))
        add_field(1, 0, "browse.filter.tags", self.f_tags, self.ctx.tr("browse.filter.tags_ph"))
        add_field(1, 1, "browse.filter.dataset", self.f_dataset, self.ctx.tr("browse.filter.dataset_ph"))
        add_field(1, 2, "browse.filter.apps", self.f_apps, self.ctx.tr("browse.filter.apps_ph"))
        add_field(1, 3, "browse.filter.params", self.f_params, self.ctx.tr("browse.filter.params_ph"))

        for c in range(4):
            grid.setColumnStretch(c, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        self.chk_gated = CheckBox(self.ctx.tr("browse.filter.gated"))
        self.chk_inference = CheckBox(self.ctx.tr("browse.filter.inference"))
        bottom.addWidget(self.chk_gated)
        bottom.addWidget(self.chk_inference)
        bottom.addStretch(1)
        self.filter_reset_btn = make_button(self.ctx.tr("browse.filter_reset"), "ghost")
        self.filter_reset_btn.clicked.connect(self._on_filter_reset)
        self.filter_apply_btn = make_button(self.ctx.tr("browse.filter_apply"), "primary", "search")
        self.filter_apply_btn.clicked.connect(self._on_filter_apply)
        bottom.addWidget(self.filter_reset_btn)
        bottom.addWidget(self.filter_apply_btn)
        grid.addLayout(bottom, 2, 0, 1, 4)
        self.filter_panel.hide()
        root.addWidget(self.filter_panel)

        # status line
        status_row = QHBoxLayout()
        self.count_label = QLabel("")
        self.count_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9.5pt;")
        status_row.addWidget(self.count_label)
        status_row.addStretch(1)
        root.addLayout(status_row)

        # scrollable results
        self.scroll = ScrollColumn()
        body = self.scroll.body
        self.skeleton_grid = CardGrid(min_col=300, gap=16, max_cols=5)
        for _ in range(8):
            self.skeleton_grid.add(SkeletonCard(330, 180))
        body.addWidget(self.skeleton_grid)
        self.cards_grid = CardGrid(min_col=300, gap=16, max_cols=5)
        self.cards_grid.hide()
        body.addWidget(self.cards_grid)
        self.empty = EmptyState("search", self.ctx.tr("browse.empty_title"), self.ctx.tr("browse.empty_desc"))
        self.empty.hide()
        body.addWidget(self.empty)
        # error panel
        self.error_box = QWidget()
        err_lay = QVBoxLayout(self.error_box)
        err_lay.setContentsMargins(20, 60, 20, 60)
        err_lay.setAlignment(Qt.AlignCenter)
        err_lay.setSpacing(10)
        err_icon = QLabel()
        err_icon.setPixmap(icons.pixmap("warn", C.ERR, 34))
        err_icon.setAlignment(Qt.AlignCenter)
        err_lay.addWidget(err_icon, 0, Qt.AlignHCenter)
        self.error_title = QLabel(self.ctx.tr("browse.error_title"))
        self.error_title.setAlignment(Qt.AlignCenter)
        self.error_title.setStyleSheet(f"color: {C.TEXT}; font-size: 13pt; font-weight: 700;")
        err_lay.addWidget(self.error_title)
        self.error_detail = QLabel("")
        self.error_detail.setAlignment(Qt.AlignCenter)
        self.error_detail.setWordWrap(True)
        self.error_detail.setMaximumWidth(620)
        self.error_detail.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 10pt;")
        err_lay.addWidget(self.error_detail, 0, Qt.AlignHCenter)
        self.error_retry_btn = make_button(self.ctx.tr("common.retry"), "primary", "retry", small=False)
        self.error_retry_btn.clicked.connect(self._new_search)
        err_lay.addWidget(self.error_retry_btn, 0, Qt.AlignHCenter)
        self.error_box.hide()
        body.addWidget(self.error_box)

        self.load_more_btn = make_button(self.ctx.tr("browse.load_more"), "secondary", small=False)
        self.load_more_btn.setMinimumWidth(180)
        self.load_more_btn.clicked.connect(self._load_more)
        self.load_more_btn.hide()
        body.addWidget(self.load_more_btn, 0, Qt.AlignHCenter)
        body.addStretch(1)
        root.addWidget(self.scroll, 1)

    # ------------------------------------------------------------ query state
    def _query(self) -> dict:
        q: dict = {}
        text = self.search.text().strip()
        if text:
            q["search"] = text
        for widget, key in (
            (self.f_author, "author"),
            (self.f_language, "language"),
            (self.f_dataset, "trained_dataset"),
            (self.f_apps, "apps"),
            (self.f_params, "num_parameters"),
        ):
            value = widget.text().strip()
            if value:
                q[key] = value
        tags = self.f_tags.text().strip()
        if tags:
            q["filters"] = tags
        task = self.f_task.currentText().strip()
        if task:
            q["pipeline_tag"] = task
        library = self.f_library.currentText().strip()
        if library:
            q["library"] = library
        if self.chk_gated.isChecked():
            q["gated"] = True
        if self.chk_inference.isChecked():
            q["inference"] = "true"
        return q

    def _sort_key(self) -> str:
        data = self.sort.currentData()
        return str(data) if data else "downloads"

    def _describe_error(self, exc: Exception) -> str:
        kind = getattr(exc, "kind", "") if isinstance(exc, HubError) else ""
        mapping = {
            "network": "downloads.err.network",
            "timeout": "downloads.err.network",
            "auth": "downloads.err.auth",
            "not_found": "downloads.err.not_found",
        }
        detail = getattr(exc, "detail", "") or str(exc) or exc.__class__.__name__
        if kind in mapping:
            base = self.ctx.tr(mapping[kind])
            return f"{base} ({detail})" if detail and detail.lower() != kind.lower() else base
        return detail

    # ------------------------------------------------------------- searching
    def _reload(self) -> None:
        self._refresh_local()
        self._new_search()

    def _on_sort_changed(self, _index: int) -> None:
        if self._loaded_once or self._loading:
            self._new_search()

    def _new_search(self) -> None:
        self._debounce.stop()
        self._generation += 1
        gen = self._generation
        self._loading = True
        self._loading_more = False
        self._offset = 0
        self._has_more = False
        self._models = []
        self._cards = {}
        self.cards_grid.clear()
        self.cards_grid.hide()
        self.empty.hide()
        self.error_box.hide()
        self.load_more_btn.hide()
        self.skeleton_grid.show()
        self.count_label.setText(self.ctx.tr("browse.searching"))
        query = self._query()
        sort = self._sort_key()
        hub = self.ctx.hub
        run_async(
            lambda: hub.search_models(limit=PAGE_SIZE, skip=0, sort=sort, **query),
            on_success=lambda models: self._on_results(gen, models, False),
            on_error=lambda exc: self._on_error(gen, exc, False),
            owner=self,
        )

    def _load_more(self) -> None:
        if self._loading or self._loading_more or not self._has_more or not self._loaded_once:
            return
        self._loading_more = True
        gen = self._generation
        self.load_more_btn.setEnabled(False)
        self.load_more_btn.setText(self.ctx.tr("browse.loading_more"))
        query = self._query()
        sort = self._sort_key()
        skip = self._offset
        hub = self.ctx.hub
        run_async(
            lambda: hub.search_models(limit=PAGE_SIZE, skip=skip, sort=sort, **query),
            on_success=lambda models: self._on_results(gen, models, True),
            on_error=lambda exc: self._on_error(gen, exc, True),
            owner=self,
        )

    def _on_results(self, gen: int, models: list, append: bool) -> None:
        if gen != self._generation:
            return
        self._loading = False
        self._loading_more = False
        self._loaded_once = True
        self.skeleton_grid.hide()
        new_cards: list[ModelCard] = []
        if append:
            self._models.extend(models)
        else:
            self._models = list(models)
        for model in models:
            if model.id in self._cards:
                continue
            card = ModelCard(model, self.ctx)
            card.clicked.connect(lambda c=card: self._open_detail(c))
            self._cards[model.id] = card
            new_cards.append(card)
        self._apply_status_all()
        self._has_more = len(models) >= PAGE_SIZE
        self._offset = len(self._models)
        if new_cards:
            self.cards_grid.add_many(new_cards)
            self.cards_grid.show()
        if not self._models:
            self.cards_grid.hide()
            self.empty.show()
        self.load_more_btn.setText(self.ctx.tr("browse.load_more"))
        self.load_more_btn.setEnabled(True)
        self.load_more_btn.setVisible(bool(self._models) and self._has_more)
        self.count_label.setText(self.ctx.tr("browse.count", count=len(self._models)))

    def _on_error(self, gen: int, exc: Exception, append: bool) -> None:
        if gen != self._generation:
            return
        self._loading = False
        self._loading_more = False
        self.skeleton_grid.hide()
        detail = self._describe_error(exc)
        if append:
            self.load_more_btn.setEnabled(True)
            self.load_more_btn.setText(self.ctx.tr("browse.load_more"))
            self.ctx.toast(f"{self.ctx.tr('browse.error_title')}: {detail}", "err")
            return
        self._loaded_once = True
        self.cards_grid.hide()
        self.empty.hide()
        self.load_more_btn.hide()
        self.error_detail.setText(detail)
        self.error_box.show()
        self.count_label.setText("")

    # --------------------------------------------------------------- filters
    def _toggle_filters(self, checked: bool) -> None:
        self.filter_btn.setText(self.ctx.tr("browse.filters_hide" if checked else "browse.filters"))
        if self._filter_anim is not None:
            self._filter_anim.stop()
        if checked:
            effect = QGraphicsOpacityEffect(self.filter_panel)
            effect.setOpacity(0.0)
            self._filter_panel_set_effect(effect)
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(180)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            self._filter_anim = anim
            self.filter_panel.show()
            anim.start()
        else:
            effect = self.filter_panel.graphicsEffect()
            if effect is None:
                self.filter_panel.hide()
                return
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(140)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.finished.connect(self._finish_hide_filters)
            self._filter_anim = anim
            anim.start()

    def _filter_panel_set_effect(self, effect: QGraphicsOpacityEffect) -> None:
        self._filter_effect = effect
        self.filter_panel.setGraphicsEffect(effect)

    def _finish_hide_filters(self) -> None:
        if self.filter_btn.isChecked():
            return
        self.filter_panel.hide()
        self.filter_panel.setGraphicsEffect(None)
        self._filter_effect = None

    def _on_chip(self, key: str) -> None:
        if key == "gguf":
            self.f_tags.setText("gguf")
            self.f_library.setCurrentText("")
        elif key == "transformers":
            self.f_library.setCurrentText("transformers")
            self.f_tags.setText("")
        elif key == "safetensors":
            self.f_tags.setText("safetensors")
            self.f_library.setCurrentText("")
        else:
            self.f_tags.setText("")
            self.f_library.setCurrentText("")
        self._new_search()

    def _sync_chip_from_fields(self) -> None:
        tags = [t.strip().lower() for t in self.f_tags.text().split(",") if t.strip()]
        library = self.f_library.currentText().strip().lower()
        key = "all"
        if library == "transformers":
            key = "transformers"
        elif "gguf" in tags:
            key = "gguf"
        elif "safetensors" in tags:
            key = "safetensors"
        self.chips[key].setChecked(True)

    def _on_filter_apply(self) -> None:
        self._sync_chip_from_fields()
        self._new_search()

    def _on_filter_reset(self) -> None:
        for widget in (self.f_author, self.f_language, self.f_tags, self.f_dataset, self.f_apps, self.f_params):
            widget.clear()
        self.f_task.setCurrentIndex(0)
        self.f_task.setCurrentText("")
        self.f_library.setCurrentIndex(0)
        self.f_library.setCurrentText("")
        self.chk_gated.setChecked(False)
        self.chk_inference.setChecked(False)
        self._sync_chip_from_fields()
        self._new_search()

    # ---------------------------------------------------------------- details
    def _open_detail(self, card: ModelCard) -> None:
        if self._detail_loading:
            return
        self._detail_loading = True
        model = card.model
        hub = self.ctx.hub
        self.setCursor(Qt.WaitCursor)

        def done(detail) -> None:
            self._detail_loading = False
            self.unsetCursor()
            self._show_detail(detail)

        def fail(exc: Exception) -> None:
            self._detail_loading = False
            self.unsetCursor()
            self.ctx.toast(f"{self.ctx.tr('browse.error_title')}: {self._describe_error(exc)}", "err")

        run_async(lambda: hub.get_model_detail(model.id), on_success=done, on_error=fail, owner=self)

    def _show_detail(self, detail) -> None:
        downloaded = detail.id in self._downloaded
        active = detail.id in self._active
        dialog = ModelDetailDialog(
            self.ctx, detail, downloaded=downloaded, active=active,
            parent=self.ctx.window or self,
        )
        dialog.downloadRequested.connect(
            lambda files, sha, d=dialog, rid=detail.id: self._on_download(rid, files, sha, d)
        )
        dialog.finished.connect(lambda _r: self._schedule_local_refresh())
        dialog.finished.connect(lambda _r, d=dialog: self._on_dialog_closed(d))
        self._dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_dialog_closed(self, dialog: ModelDetailDialog) -> None:
        if self._dialog is dialog:
            self._dialog = None

    def _on_download(self, repo_id: str, files: list, sha: str, dialog: ModelDetailDialog) -> None:
        try:
            _task_id, created = self.ctx.enqueue(repo_id, files=files, sha=sha)
        except Exception as exc:  # pragma: no cover - defensive
            dialog._active = False
            dialog._update_download_button()
            self.ctx.toast(str(exc), "err")
            return
        if created:
            self.ctx.toast(self.ctx.tr("toast.download_queued", repo=repo_id), "ok")
            self._active.add(repo_id)
        else:
            self.ctx.toast(self.ctx.tr("toast.already_active"), "info")
        self._apply_status_all()

    # -------------------------------------------------------------- local/state
    def _refresh_local(self) -> None:
        root = str(self.ctx.download_dir())
        run_async(
            lambda: downloaded_repo_ids(root),
            on_success=self._apply_downloaded,
            on_error=lambda _exc: None,
            owner=self,
        )

    def _apply_downloaded(self, ids) -> None:
        new_ids = set(ids)
        if new_ids != self._downloaded:
            self._downloaded = new_ids
            self._apply_status_all()

    def _apply_snapshots(self, snapshots) -> None:
        active = {s.repo_id for s in snapshots if s.status in ACTIVE_STATUSES}
        if active != self._active:
            self._active = active
            self._apply_status_all()

    def _apply_status_all(self) -> None:
        for repo_id, card in self._cards.items():
            card.set_status(repo_id in self._downloaded, repo_id in self._active)

    def _schedule_local_refresh(self) -> None:
        self._local_timer.start()

    def on_manager_event(self, event: str, payload) -> None:
        if event in (EVENT_TICK, EVENT_STRUCTURE):
            self._apply_snapshots(payload)
            if event == EVENT_STRUCTURE:
                self._schedule_local_refresh()

    def on_show(self) -> None:
        self._apply_snapshots(self.ctx.manager.snapshot())
        self._refresh_local()
        self.search.setFocus()

    # ------------------------------------------------------------- retranslate
    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.header.title.setText(tr("browse.title"))
        self.header.subtitle.setText(tr("browse.subtitle"))
        self.refresh_btn.set_tooltip(tr("common.refresh"))
        self.search.setPlaceholderText(tr("browse.search_placeholder"))
        self.sort_label.setText(tr("browse.sort_label"))
        self.sort.blockSignals(True)
        for i in range(self.sort.count()):
            key = self.sort.itemData(i)
            self.sort.setItemText(i, tr(f"browse.sort.{key}"))
        self.sort.blockSignals(False)
        self.filter_btn.setText(tr("browse.filters_hide" if self.filter_btn.isChecked() else "browse.filters"))
        self.quick_label.setText(tr("browse.quick"))
        for key, chip in self.chips.items():
            chip.setText(tr(f"browse.chip.{key}"))
        for key, lbl in self._filter_labels.items():
            lbl.setText(tr(key))
        for key, (widget, _old) in self._placeholders.items():
            placeholder = tr(f"{key}_ph")
            if isinstance(widget, QLineEdit):
                widget.setPlaceholderText(placeholder)
            else:
                widget.lineEdit().setPlaceholderText(placeholder)
        self.chk_gated.setText(tr("browse.filter.gated"))
        self.chk_inference.setText(tr("browse.filter.inference"))
        self.filter_reset_btn.setText(tr("browse.filter_reset"))
        self.filter_apply_btn.setText(tr("browse.filter_apply"))
        self.empty.set_texts(tr("browse.empty_title"), tr("browse.empty_desc"))
        self.error_title.setText(tr("browse.error_title"))
        self.error_retry_btn.setText(tr("common.retry"))
        self.load_more_btn.setText(tr("browse.loading_more") if self._loading_more else tr("browse.load_more"))
        if self._loading:
            self.count_label.setText(tr("browse.searching"))
        elif self._models:
            self.count_label.setText(tr("browse.count", count=len(self._models)))
        for card in self._cards.values():
            card.retranslate()
