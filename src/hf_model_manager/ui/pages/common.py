"""Shared page building blocks."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .. import icons
from ..theme import C, RADIUS_PILL, qcolor
from ..widgets import ThemedButton


def make_button(text: str, variant: str = "secondary", icon_name: str | None = None,
                icon_color: str | None = None, small: bool = True,
                parent: QWidget | None = None) -> QPushButton:
    """Create a styled button; icon and text colours are resolved by the theme."""
    return ThemedButton(
        text, variant=variant, icon_name=icon_name, icon_color=icon_color,
        small=small, parent=parent,
    )


class CardGrid(QWidget):
    """Responsive grid that lays its cards out in equal-width columns."""

    def __init__(self, min_col: int = 300, gap: int = 16, max_cols: int = 5,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._min_col = min_col
        self._gap = gap
        self._max_cols = max_cols
        self._items: list[QWidget] = []
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(gap)
        self._grid.setVerticalSpacing(gap)
        self._cols = 0

    def __len__(self) -> int:
        return len(self._items)

    def items(self) -> list[QWidget]:
        return list(self._items)

    def clear(self) -> None:
        while self._grid.count():
            self._grid.takeAt(0)
        for w in self._items:
            w.setParent(None)
            w.deleteLater()
        self._items = []
        self._cols = 0

    def remove(self, widget: QWidget) -> None:
        if widget in self._items:
            self._items.remove(widget)
            self._grid.removeWidget(widget)
            widget.setParent(None)
            widget.deleteLater()
            self._relayout()

    def add(self, widget: QWidget) -> None:
        self._items.append(widget)
        self._relayout()

    def add_many(self, widgets: list[QWidget]) -> None:
        self._items.extend(widgets)
        self._relayout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._cols != self._columns_for_width():
            self._relayout()

    def _columns_for_width(self) -> int:
        w = self.width()
        if w <= 0:
            return 1
        cols = (w + self._gap) // (self._min_col + self._gap)
        return max(1, min(self._max_cols, int(cols)))

    def _relayout(self) -> None:
        n = len(self._items)
        if n == 0:
            self._cols = 0
            return
        # During resize the layout width may lag behind; derive from the grid width.
        width = max(self.width(), self._grid.geometry().width())
        cols = self._columns_for_width() if self.width() > 0 else 1
        if width > 0 and self.width() <= 0:
            cols = max(1, min(self._max_cols, int((width + self._gap) // (self._min_col + self._gap))))
        # Re-adding an item to a different grid cell does not reliably move it
        # across Qt versions; clear the old cells first while keeping widgets
        # parented so their state and signals survive the relayout.
        while self._grid.count():
            self._grid.takeAt(0)
        for i, item in enumerate(self._items):
            self._grid.addWidget(item, i // cols, i % cols)
        for c in range(self._max_cols):
            self._grid.setColumnStretch(c, 1 if c < cols else 0)
        self._cols = cols


class ScrollColumn(QScrollArea):
    """Transparent vertical scroll area whose content is a QVBoxLayout."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Global QSS styles QScrollArea/viewport.  Never put a bare
        # ``background: transparent`` on the content widget: it cascades to
        # every descendant and erases button variant backgrounds.
        self.viewport().setAutoFillBackground(False)
        self._content = QWidget()
        self._content.setObjectName("scrollContent")
        self._content.setAutoFillBackground(False)
        self.body = QVBoxLayout(self._content)
        self.body.setContentsMargins(0, 0, 10, 10)
        self.body.setSpacing(12)
        self.setWidget(self._content)
        # QScrollArea.setWidget() turns autoFillBackground back on; keep it off so
        # the content stays transparent without a cascading stylesheet rule.
        self._content.setAutoFillBackground(False)


class PageHeader(QWidget):
    """Title + subtitle on the left, optional action widgets on the right."""

    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(3)
        self.title = QLabel(title)
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("pageSubtitle")
        col.addWidget(self.title)
        col.addWidget(self.subtitle)
        lay.addLayout(col, 1)
        self._actions = QHBoxLayout()
        self._actions.setSpacing(8)
        self._actions.setAlignment(Qt.AlignVCenter | Qt.AlignRight)
        lay.addLayout(self._actions)

    def add_action(self, widget: QWidget) -> None:
        self._actions.addWidget(widget)


class EmptyState(QWidget):
    """Centered icon + title + description shown when a list is empty."""

    def __init__(self, icon_name: str = "spark", title: str = "", desc: str = "",
                 accent: str = C.ACCENT, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 60, 20, 60)
        outer.setAlignment(Qt.AlignCenter)
        self._badge = QLabel()
        self._badge.setFixedSize(64, 64)
        self._badge.setAlignment(Qt.AlignCenter)
        self._set_accent(accent)
        self._badge.setPixmap(icons.pixmap(icon_name, accent, 28))
        outer.addWidget(self._badge, 0, Qt.AlignHCenter)
        outer.addSpacing(12)
        self.title = QLabel(title)
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet(f"color: {C.TEXT}; font-size: 13pt; font-weight: 700;")
        outer.addWidget(self.title)
        self.desc = QLabel(desc)
        self.desc.setAlignment(Qt.AlignCenter)
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 10pt;")
        outer.addWidget(self.desc)
        self._extra = QVBoxLayout()
        self._extra.setAlignment(Qt.AlignCenter)
        outer.addSpacing(8)
        outer.addLayout(self._extra)

    def _set_accent(self, accent: str) -> None:
        c = qcolor(accent, 0.14)
        self._badge.setStyleSheet(
            f"background: rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha()}); border-radius: {RADIUS_PILL}px;"
        )

    def add_widget(self, widget: QWidget) -> None:
        self._extra.addWidget(widget, 0, Qt.AlignHCenter)

    def set_texts(self, title: str, desc: str) -> None:
        self.title.setText(title)
        self.desc.setText(desc)


def hline() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {C.BORDER}; border: none;")
    return line
