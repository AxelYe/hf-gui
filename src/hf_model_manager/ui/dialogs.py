"""Modal dialogs: model details with README, file list and GGUF metadata."""
from __future__ import annotations

import threading

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

from ..core.hub import ModelDetail, RepoFile
from ..core.local_models import format_bytes
from . import icons
from .async_utils import run_async
from .context import AppContext, open_local_path, open_url
from .fmt import format_count, format_date
from .theme import C, mix
from .widgets import (Avatar, CheckBox, ElidedLabel, IconButton, Pill, Spinner,
                      SurfaceCard, ToggleSwitch, restyle)


class FileRow(QWidget):
    """One file entry in the model files list."""

    toggled = Signal()

    def __init__(self, file: RepoFile, checked: bool = True, parent: QWidget | None = None):
        super().__init__(parent)
        self.filename = file.filename
        self.size = int(file.size or 0)
        self._hover = False
        self._checked = checked
        self.setFixedHeight(42)
        self.setAttribute(Qt.WA_Hover, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 10, 0)
        lay.setSpacing(8)
        self.check = CheckBox("", self)
        self.check.setChecked(checked)
        self.check.setFixedWidth(26)
        self.check.toggled.connect(self._on_toggle)
        lay.addWidget(self.check)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(18, 18)
        self.icon_label.setPixmap(icons.pixmap("file", C.TEXT_FAINT if not file.is_gguf else C.PURPLE, 16))
        lay.addWidget(self.icon_label)
        self.name_label = ElidedLabel(file.filename, C.TEXT, 9.5, 500, self, Qt.ElideMiddle)
        lay.addWidget(self.name_label, 1)
        self.size_label = QLabel(format_bytes(self.size) if self.size else "—")
        self.size_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
        self.size_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.size_label.setFixedWidth(82)
        lay.addWidget(self.size_label)
        self.badge = None
        if file.is_gguf:
            self.badge = Pill("GGUF", "purple", self)
            self.badge.setMinimumWidth(118)
            lay.addWidget(self.badge)
        else:
            spacer = QWidget(self)
            spacer.setFixedWidth(118)
            lay.addWidget(spacer)

    def _on_toggle(self, checked: bool) -> None:
        self._checked = checked
        self.update()
        self.toggled.emit()

    def is_checked(self) -> bool:
        return self.check.isChecked()

    def set_checked(self, checked: bool) -> None:
        self.check.setChecked(checked)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            # Clicking anywhere on the row (outside the checkbox itself) toggles.
            pos = self.check.mapFrom(self, event.position().toPoint())
            if not self.check.rect().contains(pos):
                self.check.toggle()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect().adjusted(0, 1, -1, -1)
        if self._checked:
            p.setPen(Qt.NoPen)
            p.setBrush(mix(C.SURFACE_2, C.ACCENT, 0.08 if self._hover else 0.045))
            p.drawRoundedRect(r, 9, 9)
        elif self._hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C.SURFACE_2))
            p.drawRoundedRect(r, 9, 9)
        p.end()


class TabButton(QPushButton):
    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._apply(False)

    def _apply(self, active: bool) -> None:
        self.setStyleSheet(
            f"QPushButton {{ background: {'rgba(109, 139, 255, 0.16)' if active else 'transparent'};"
            f" color: {C.ACCENT if active else C.TEXT_MUTED}; font-weight: {600 if active else 500};"
            f" border: none; border-radius: 9px; padding: 7px 16px; }}"
            f"QPushButton:hover {{ color: {C.TEXT}; background: rgba(109, 139, 255, 0.10); }}"
        )

    def setActive(self, active: bool) -> None:
        self.setChecked(active)
        self._apply(active)


class ModelDetailDialog(QDialog):
    """Shows model metadata, README and the (selectable) file list."""

    downloadRequested = Signal(list, str)  # files [(name, size)], sha

    def __init__(self, ctx: AppContext, detail: ModelDetail, *, downloaded: bool,
                 active: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.detail = detail
        self._downloaded = downloaded
        self._active = active
        self._rows: list[FileRow] = []
        self._readme_loaded = False
        self._gguf_started = False
        self._gguf_sem = threading.Semaphore(4)
        self._closing = False
        self.setWindowTitle(detail.id)
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.WindowCloseButtonHint)
        self.setMinimumSize(860, 600)
        self.resize(940, 690)
        self._build()
        self._start_readme()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        tr = self.ctx.tr
        d = self.detail
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(14)
        header.addWidget(Avatar(d.id, 58))
        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        self._name = ElidedLabel(d.id, C.TEXT, 16, 700, self, Qt.ElideMiddle, min_width=200)
        self._name.setFixedHeight(34)
        title_col.addWidget(self._name)
        self._author = QLabel(d.author or "—")
        self._author.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 10pt;")
        title_col.addWidget(self._author)
        header.addLayout(title_col, 1)

        self._btn_copy = IconButton("copy", tr("detail.copy_id"), parent=self)
        self._btn_copy.clicked.connect(self._copy_id)
        self._btn_hub = IconButton("external", tr("detail.open_hub"), parent=self)
        self._btn_hub.clicked.connect(self._open_hub)
        self._btn_close = IconButton("close", tr("common.close"), parent=self)
        self._btn_close.clicked.connect(self.reject)
        for b in (self._btn_copy, self._btn_hub, self._btn_close):
            header.addWidget(b, 0, Qt.AlignTop)
        root.addLayout(header)

        pills = QHBoxLayout()
        pills.setSpacing(6)
        if d.pipeline_tag:
            pills.addWidget(Pill(d.pipeline_tag, "accent"))
        if d.library_name:
            pills.addWidget(Pill(d.library_name, "info"))
        if d.is_gguf:
            pills.addWidget(Pill(tr("browse.gguf"), "purple"))
        if d.gated:
            pills.addWidget(Pill(tr("detail.gated"), "warn"))
        if d.private:
            pills.addWidget(Pill(tr("detail.private"), "err"))
        if self._downloaded:
            pills.addWidget(Pill(tr("detail.downloaded"), "ok"))
        pills.addStretch(1)
        if d.sha:
            rev = QLabel(tr("detail.sha", sha=d.sha[:10]))
            rev.setStyleSheet(f"color: {C.TEXT_FAINT}; font-size: 8.5pt;")
            rev.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            pills.addWidget(rev)
        root.addLayout(pills)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self._btn_download = QPushButton(tr("detail.download"))
        self._btn_download.setCursor(Qt.PointingHandCursor)
        self._btn_download.setIcon(icons.icon("download", "#FFFFFF", 17))
        self._btn_download.setIconSize(QSize(17, 17))
        self._btn_download.clicked.connect(self._download)
        actions.addWidget(self._btn_download)
        self._btn_folder = QPushButton(tr("detail.open_folder"))
        self._btn_folder.setProperty("variant", "secondary")
        self._btn_folder.setCursor(Qt.PointingHandCursor)
        self._btn_folder.setIcon(icons.icon("folder-open", C.TEXT, 17))
        self._btn_folder.setIconSize(QSize(17, 17))
        self._btn_folder.clicked.connect(self._open_folder)
        actions.addWidget(self._btn_folder)
        actions.addStretch(1)
        root.addLayout(actions)

        # stats row
        stats_card = SurfaceCard(self, radius=12, base=C.SURFACE, border=C.BORDER)
        stats = QHBoxLayout(stats_card)
        stats.setContentsMargins(18, 12, 18, 12)
        stats.setSpacing(8)
        items = [
            (format_count(d.downloads), tr("detail.downloads")),
            (format_count(d.likes), tr("detail.likes")),
            (format_date(d.last_modified), tr("detail.updated")),
            (str(len(d.files)), tr("detail.files_count")),
            (format_bytes(d.total_size) if d.total_size else "—", tr("detail.size")),
            (d.license or "—", tr("detail.license")),
        ]
        for value, caption in items:
            col = QVBoxLayout()
            col.setSpacing(1)
            v = QLabel(value)
            v.setStyleSheet(f"color: {C.TEXT}; font-size: 12pt; font-weight: 700;")
            v.setToolTip(value)
            c = QLabel(caption)
            c.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 8.5pt;")
            col.addWidget(v)
            col.addWidget(c)
            stats.addLayout(col, 1)
        root.addWidget(stats_card)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self._tab_overview = TabButton(tr("detail.overview"), self)
        self._tab_files = TabButton(tr("detail.files", count=len(d.files)), self)
        self._tab_overview.clicked.connect(lambda: self._select_tab(0))
        self._tab_files.clicked.connect(lambda: self._select_tab(1))
        tab_row.addWidget(self._tab_overview)
        tab_row.addWidget(self._tab_files)
        tab_row.addStretch(1)
        root.addLayout(tab_row)

        self._stack = QStackedWidget(self)
        self._stack.addWidget(self._build_overview())
        self._stack.addWidget(self._build_files())
        root.addWidget(self._stack, 1)

        self._select_tab(0)
        self._update_download_button()

    def _build_overview(self) -> QWidget:
        tr = self.ctx.tr
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self._readme_spinner_row = QWidget(page)
        row = QHBoxLayout(self._readme_spinner_row)
        row.setContentsMargins(4, 10, 4, 10)
        row.setSpacing(10)
        self._readme_spinner = Spinner(18, C.ACCENT, 2.0, self)
        row.addWidget(self._readme_spinner)
        self._readme_status = QLabel(tr("detail.readme_loading"))
        self._readme_status.setStyleSheet(f"color: {C.TEXT_MUTED};")
        row.addWidget(self._readme_status)
        row.addStretch(1)
        lay.addWidget(self._readme_spinner_row)
        self._readme_browser = QTextBrowser(page)
        self._readme_browser.setOpenExternalLinks(True)
        self._readme_browser.setFrameShape(QFrame.NoFrame)
        self._readme_browser.setStyleSheet(
            f"QTextBrowser {{ background: transparent; border: none; color: {C.TEXT};"
            f" font-size: 10pt; padding: 2px 6px; selection-background-color: {C.ACCENT}; }}"
        )
        self._readme_browser.hide()
        lay.addWidget(self._readme_browser, 1)
        self._readme_empty = QLabel(tr("detail.no_readme"))
        self._readme_empty.setAlignment(Qt.AlignCenter)
        self._readme_empty.setStyleSheet(f"color: {C.TEXT_FAINT}; padding: 40px;")
        self._readme_empty.hide()
        lay.addWidget(self._readme_empty, 1)
        return page

    def _build_files(self) -> QWidget:
        tr = self.ctx.tr
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        b_all = QPushButton(tr("detail.select_all"))
        b_all.setProperty("variant", "ghost")
        b_all.setProperty("size", "small")
        b_all.setCursor(Qt.PointingHandCursor)
        b_all.clicked.connect(lambda: self._set_all(True))
        b_none = QPushButton(tr("detail.select_none"))
        b_none.setProperty("variant", "ghost")
        b_none.setProperty("size", "small")
        b_none.setCursor(Qt.PointingHandCursor)
        b_none.clicked.connect(lambda: self._set_all(False))
        top.addWidget(b_all)
        top.addWidget(b_none)
        top.addStretch(1)
        self._selected_label = QLabel("")
        self._selected_label.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
        top.addWidget(self._selected_label)
        lay.addLayout(top)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(2)
        files = [f for f in self.detail.files if not f.filename.endswith("/")]
        if not files:
            empty = QLabel(tr("detail.files_empty"))
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color: {C.TEXT_FAINT}; padding: 40px;")
            v.addWidget(empty)
        for f in files:
            row = FileRow(f, True, holder)
            row.toggled.connect(self._update_download_button)
            self._rows.append(row)
            v.addWidget(row)
        v.addStretch(1)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)
        return page

    # ------------------------------------------------------------ behaviour
    def _select_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        self._tab_overview.setActive(index == 0)
        self._tab_files.setActive(index == 1)
        if index == 1:
            self._start_gguf_queries()

    def _start_readme(self) -> None:
        if self._readme_loaded:
            return
        self._readme_loaded = True
        repo = self.detail.id

        def on_success(readme) -> None:
            if self._closing:
                return
            self._readme_spinner.stop()
            self._readme_spinner_row.hide()
            text = (readme or "").strip()
            if not text:
                self._readme_empty.show()
                return
            try:
                self._readme_browser.setMarkdown(text[:200_000])
            except Exception:  # noqa: BLE001 - markdown parser edge cases
                self._readme_browser.setPlainText(text[:200_000])
            self._readme_browser.verticalScrollBar().setValue(0)
            self._readme_browser.show()

        def on_error(exc) -> None:
            if self._closing:
                return
            self._readme_spinner.stop()
            self._readme_spinner_row.hide()
            self._readme_status.setText(self.ctx.tr("detail.readme_error"))
            self._readme_spinner_row.show()
            self._readme_spinner.hide()
            self._readme_status.setStyleSheet(f"color: {C.WARN};")

        run_async(lambda: self.ctx.hub.get_readme(repo), on_success, on_error, owner=self)

    def _start_gguf_queries(self) -> None:
        if self._gguf_started:
            return
        self._gguf_started = True
        tr = self.ctx.tr
        repo = self.detail.id
        for row in self._rows:
            if not row.filename.lower().endswith(".gguf"):
                continue
            row.badge.setText(tr("detail.gguf_loading"))
            filename = row.filename

            def fetch(name=filename):
                with self._gguf_sem:
                    return self.ctx.hub.remote_gguf_info(repo, name)

            def on_success(info, r=row):
                if self._closing or r.badge is None:
                    return
                if info is None:
                    r.badge.set_content(tr("detail.gguf_unknown"), "muted")
                    return
                quant = info.quantization or tr("detail.gguf_unknown")
                params = info.param_label or tr("detail.gguf_unknown")
                r.badge.set_content(tr("detail.gguf_badge", quant=quant, params=params), "purple")
                tip = [tr("detail.gguf_meta", quant=quant, params=params)]
                if info.architecture:
                    tip.append(f"arch: {info.architecture}")
                if info.context_length:
                    tip.append(f"ctx: {info.context_length}")
                r.badge.setToolTip("\n".join(tip))
                r.badge.setMinimumWidth(0)
                r.badge.adjustSize()

            def on_error(exc, r=row):
                if self._closing or r.badge is None:
                    return
                r.badge.set_content(tr("detail.gguf_unknown"), "muted")

            run_async(fetch, on_success, on_error, owner=self)

    def _set_all(self, checked: bool) -> None:
        for row in self._rows:
            row.set_checked(checked)

    def _selected_files(self) -> list[tuple[str, int]]:
        return [(r.filename, r.size) for r in self._rows if r.is_checked()]

    def _update_download_button(self) -> None:
        tr = self.ctx.tr
        selected = self._selected_files()
        total = sum(size for _, size in selected)
        if self._active:
            self._btn_download.setEnabled(False)
            self._btn_download.setText(tr("detail.downloading"))
            self._btn_download.setProperty("variant", "primary")
        elif self._downloaded:
            self._btn_download.setEnabled(bool(selected))
            self._btn_download.setText(tr("detail.redownload"))
            self._btn_download.setProperty("variant", "secondary")
            self._btn_download.setIcon(icons.icon("retry", C.TEXT, 17))
        else:
            self._btn_download.setEnabled(bool(selected))
            self._btn_download.setText(
                tr("detail.download_selected", count=len(selected), size=format_bytes(total)) if total
                else tr("detail.download", )
            )
            self._btn_download.setProperty("variant", "primary")
            self._btn_download.setIcon(icons.icon("download", "#FFFFFF", 17))
        restyle(self._btn_download)
        if hasattr(self, "_selected_label"):
            self._selected_label.setText(
                tr("detail.selected", count=len(selected), size=format_bytes(total))
            )
        self._btn_folder.setVisible(self._downloaded and not self._active)

    def _download(self) -> None:
        selected = self._selected_files()
        if not selected:
            return
        sha = self.detail.sha or ""
        self.downloadRequested.emit(selected, sha)
        self._active = True
        self._update_download_button()

    def _copy_id(self) -> None:
        QApplication.clipboard().setText(self.detail.id)
        self.ctx.toast(self.ctx.tr("common.copied"), "ok")

    def _open_hub(self) -> None:
        url = self.ctx.hub.endpoint.rstrip("/") + "/" + self.detail.id
        error = open_url(url)
        if error:
            self.ctx.toast(self.ctx.tr("toast.open_failed", detail=error), "err")

    def _open_folder(self) -> None:
        target = self.ctx.target_dir(self.detail.id)
        if not target.exists():
            target = self.ctx.download_dir()
        error = open_local_path(target)
        if error:
            self.ctx.toast(self.ctx.tr("toast.open_failed", detail=error), "err")

    def reject(self) -> None:
        self._closing = True
        super().reject()

    def closeEvent(self, event) -> None:
        self._closing = True
        super().closeEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        try:
            self.setWindowOpacity(0.0)
            self._fade = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade.setDuration(210)
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.setEasingCurve(QEasingCurve.OutCubic)
            self._fade.start()
        except Exception:  # noqa: BLE001 - transparency unsupported on some platforms
            self.setWindowOpacity(1.0)
