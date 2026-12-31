"""Documentation page: table of contents plus a rendered Markdown viewer."""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QSizePolicy, QTextBrowser, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from ...docs import (
    DocDocument, current_markdown, heading_anchors, load_documents, render_markdown,
)
from ..context import AppContext, open_url
from ..theme import C, RADIUS_XS, RADIUS_LG, rgba
from ..widgets import SurfaceCard
from .common import PageHeader


class DocsPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self._docs: list[DocDocument] = []
        self._docs_by_id: dict[str, DocDocument] = {}
        self._syncing = False
        self._build()
        self.retranslate()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 22, 12)
        root.setSpacing(14)

        self.header = PageHeader("", "")
        root.addWidget(self.header)

        content = QHBoxLayout()
        content.setSpacing(14)
        root.addLayout(content, 1)

        toc_card = SurfaceCard(radius=RADIUS_LG, base=C.SURFACE, border=C.BORDER)
        toc_card.setFixedWidth(248)
        toc_lay = QVBoxLayout(toc_card)
        toc_lay.setContentsMargins(12, 12, 8, 12)
        toc_lay.setSpacing(8)
        self.toc_label = QLabel("")
        self.toc_label.setObjectName("sectionTitle")
        toc_lay.addWidget(self.toc_label)

        self.tree = QTreeWidget()
        self.tree.setObjectName("docsToc")
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(14)
        self.tree.setColumnCount(1)
        self.tree.setSelectionMode(QTreeWidget.SingleSelection)
        self.tree.setFrameShape(QTreeWidget.NoFrame)
        self.tree.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.tree.setStyleSheet(
            f"QTreeWidget#docsToc {{"
            f" background: {C.SURFACE}; border: none; color: {C.TEXT_MUTED}; font-size: 9.5pt;"
            f" outline: 0; }}"
            f"QTreeWidget#docsToc::item {{"
            f" padding: 5px 6px; border-radius: {RADIUS_XS}px; color: {C.TEXT_MUTED}; }}"
            f"QTreeWidget#docsToc::item:hover {{"
            f" background: {C.SURFACE_2}; color: {C.TEXT}; }}"
            f"QTreeWidget#docsToc::item:selected {{"
            f" background: {rgba(C.ACCENT, 0.16)}; color: {C.TEXT}; }}"
        )
        self.tree.currentItemChanged.connect(self._on_current_changed)
        toc_lay.addWidget(self.tree, 1)
        content.addWidget(toc_card)

        self.viewer_card = SurfaceCard(radius=RADIUS_LG, base=C.SURFACE, border=C.BORDER)
        viewer_lay = QVBoxLayout(self.viewer_card)
        viewer_lay.setContentsMargins(1, 1, 1, 1)
        viewer_lay.setSpacing(0)
        self.viewer = QTextBrowser()
        self.viewer.setObjectName("docsViewer")
        self.viewer.setFrameShape(QTextBrowser.NoFrame)
        self.viewer.setOpenLinks(False)
        self.viewer.setOpenExternalLinks(False)
        self.viewer.setReadOnly(True)
        self.viewer.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.viewer.document().setDocumentMargin(22)
        self.viewer.setStyleSheet(
            f"QTextBrowser#docsViewer {{ background: {C.SURFACE}; color: {C.TEXT}; border: none; }}"
        )
        self.viewer.anchorClicked.connect(self._on_anchor_clicked)
        viewer_lay.addWidget(self.viewer)
        content.addWidget(self.viewer_card, 1)

    def _reload_documents(self) -> None:
        self._syncing = True
        try:
            self._docs = load_documents(self.ctx.i18n.language)
            self._docs_by_id = {doc.doc_id: doc for doc in self._docs}
            self.tree.clear()
            normal_font = QFont(self.font())
            normal_font.setPointSizeF(9.5)
            bold_font = QFont(normal_font)
            bold_font.setWeight(QFont.DemiBold)
            for doc in self._docs:
                title_item = QTreeWidgetItem(self.tree, [doc.title])
                title_item.setData(0, Qt.UserRole, (doc.doc_id, -1, doc.anchor))
                title_item.setFont(0, bold_font)
                title_item.setForeground(0, QColor(C.TEXT))
                title_item.setSizeHint(0, QSize(0, 36))
                for chapter_index, chapter in enumerate(doc.chapters):
                    chapter_item = QTreeWidgetItem(title_item, [chapter.title])
                    chapter_item.setData(0, Qt.UserRole, (doc.doc_id, chapter_index, chapter.anchor))
                    chapter_item.setFont(0, normal_font)
                    chapter_item.setSizeHint(0, QSize(0, 32))
                    chapter_item.setToolTip(0, chapter.title)
                    for sub in chapter.subsections:
                        sub_item = QTreeWidgetItem(chapter_item, [sub.title])
                        sub_item.setData(0, Qt.UserRole, (doc.doc_id, chapter_index, sub.anchor))
                        sub_item.setFont(0, normal_font)
                        sub_item.setSizeHint(0, QSize(0, 28))
                        sub_item.setToolTip(0, sub.title)
            self.tree.expandAll()
            first = self.tree.topLevelItem(0)
            if first is not None:
                self.tree.setCurrentItem(first)
                self._show_item(first)
            else:
                self.viewer.setHtml("")
        finally:
            self._syncing = False

    def _on_current_changed(self, current: QTreeWidgetItem | None, _previous) -> None:
        if self._syncing or current is None:
            return
        self._show_item(current)

    def _show_item(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        doc_id, chapter_index, anchor = data
        doc = self._docs_by_id.get(doc_id)
        if doc is None:
            return
        markdown = current_markdown(doc, chapter_index)
        anchors = heading_anchors(doc, chapter_index)
        colors = {
            "text": C.TEXT,
            "muted": C.TEXT_MUTED,
            "faint": C.TEXT_FAINT,
            "border": C.BORDER,
            "border_light": C.BORDER_LIGHT,
            "surface": C.SURFACE,
            "surface2": C.SURFACE_2,
            "surface3": C.SURFACE_3,
            "accent": C.ACCENT,
            "code_bg": C.SURFACE_2,
            "head_bg": C.SURFACE_3,
            "quote_bg": C.SURFACE_2,
        }
        self.viewer.setHtml(render_markdown(markdown, anchors, colors))
        self.viewer.verticalScrollBar().setValue(0)
        if anchor:
            QTimer.singleShot(0, lambda a=anchor: self.viewer.scrollToAnchor(a))

    def _on_anchor_clicked(self, url) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            open_url(url.toString())
            return
        fragment = url.fragment()
        if fragment:
            self.viewer.scrollToAnchor(fragment)

    def on_show(self) -> None:
        if not self._docs:
            self._reload_documents()

    def _apply_theme_colors(self) -> None:
        self.tree.setStyleSheet(
            f"QTreeWidget#docsToc {{"
            f" background: {C.SURFACE}; border: none; color: {C.TEXT_MUTED}; font-size: 9.5pt;"
            f" outline: 0; }}"
            f"QTreeWidget#docsToc::item {{"
            f" padding: 5px 6px; border-radius: {RADIUS_XS}px; color: {C.TEXT_MUTED}; }}"
            f"QTreeWidget#docsToc::item:hover {{"
            f" background: {C.SURFACE_2}; color: {C.TEXT}; }}"
            f"QTreeWidget#docsToc::item:selected {{"
            f" background: {rgba(C.ACCENT, 0.16)}; color: {C.TEXT}; }}"
        )
        self.viewer.setStyleSheet(
            f"QTextBrowser#docsViewer {{ background: {C.SURFACE}; color: {C.TEXT}; border: none; }}"
        )

    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.header.title.setText(tr("docs.title"))
        self.header.subtitle.setText(tr("docs.subtitle"))
        self.toc_label.setText(tr("docs.toc"))
        self._reload_documents()