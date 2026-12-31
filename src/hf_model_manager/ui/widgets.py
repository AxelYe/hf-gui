"""Reusable widgets and small animated building blocks."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import (Property, QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation,
                            QRect, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                           QPainter, QPainterPath, QPalette, QPen, QPolygonF, QRegion)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QFrame, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy, QSpinBox,
                               QMenu, QStyle, QStyleOptionSpinBox, QVBoxLayout, QWidget, QWidgetItem)

from . import icons
from .theme import (
    C, PILL_KINDS, RADIUS_LG, RADIUS_MD, RADIUS_PILL, RADIUS_SM, RADIUS_XS,
    button_icon_color, mix, qcolor, theme_bus, token_name_for,
)


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def restyle(widget: QWidget, **props: str) -> None:
    """Set dynamic properties used by the stylesheet and re-apply them."""
    for key, value in props.items():
        widget.setProperty(key, value)
    repolish(widget)


def pill_style(kind: str) -> tuple[QColor, str]:
    fg_hex, alpha = PILL_KINDS.get(kind, PILL_KINDS["muted"])
    fg = QColor(fg_hex)
    bg = f"rgba({fg.red()}, {fg.green()}, {fg.blue()}, {alpha:.2f})"
    return fg, bg


class Pill(QLabel):
    """Small coloured status badge."""

    def __init__(self, text: str = "", kind: str = "muted", parent: QWidget | None = None):
        super().__init__(text, parent)
        self._kind = kind
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        fg, bg = pill_style(kind)
        self.setStyleSheet(
            f"QLabel {{ color: {fg.name()}; background: {bg}; border-radius: {RADIUS_PILL}px;"
            f" padding: 2px 9px; font-size: 9pt; font-weight: 600; }}"
        )

    def set_content(self, text: str, kind: str | None = None) -> None:
        self.setText(text)
        if kind is not None:
            self.set_kind(kind)


class ThemedButton(QPushButton):
    """Text+icon button whose foreground roles follow the active theme.

    Use ``variant`` (primary / secondary / ghost / danger) and let the theme
    pick both the stylesheet text colour and the icon colour.  Icons are
    regenerated when the theme or enabled state changes.
    """

    def __init__(self, text: str = "", variant: str = "secondary",
                 icon_name: str | None = None, icon_color: str | None = None,
                 small: bool = True, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._variant = (variant or "secondary").strip()
        self._icon_name = icon_name
        self._icon_color_override = icon_color
        self._icon_size = 16
        self.setProperty("variant", self._variant)
        if small:
            self.setProperty("size", "small")
        self.setCursor(Qt.PointingHandCursor)
        if icon_name:
            self.setIconSize(QSize(15, 15))
        self._refresh_icon()
        theme_bus.changed.connect(self._on_theme_changed)

    def _refresh_icon(self) -> None:
        if not self._icon_name:
            return
        color = self._icon_color_override or button_icon_color(self._variant, self.isEnabled())
        self.setIcon(icons.icon(self._icon_name, color, self._icon_size))

    def _on_theme_changed(self, _name: str = "") -> None:
        self._refresh_icon()
        repolish(self)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.EnabledChange:
            self._refresh_icon()
        super().changeEvent(event)

    def set_icon_name(self, name: str | None, color: str | None = None) -> None:
        self._icon_name = name
        self._icon_color_override = color
        self._refresh_icon()

    def set_variant(self, variant: str) -> None:
        self._variant = (variant or "secondary").strip()
        self.setProperty("variant", self._variant)
        repolish(self)
        self._refresh_icon()


class IconButton(QPushButton):
    """Square flat button with a painted vector icon."""

    def __init__(self, icon_name: str, tooltip: str = "", size: int = 34,
                 icon_size: int = 18, color: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._icon_name = icon_name
        self._color_token = token_name_for(color) if color else "TEXT_MUTED"
        self._icon_color = color or C.TEXT_MUTED
        self._icon_size = icon_size
        self.setFlat(True)
        self.setProperty("flat", True)
        self.setFixedSize(size, size)
        self.setIconSize(QSize(icon_size, icon_size))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(tooltip)
        self._refresh()
        theme_bus.changed.connect(self._on_theme_changed)

    def _refresh(self) -> None:
        if self._color_token:
            self._icon_color = getattr(C, self._color_token, self._icon_color)
        self.setIcon(icons.icon(self._icon_name, self._icon_color, self._icon_size))

    def set_icon_name(self, name: str, color: str | None = None) -> None:
        self._icon_name = name
        if color:
            self._icon_color = color
            self._color_token = token_name_for(color)
        self._refresh()

    def _on_theme_changed(self, _name: str = "") -> None:
        self._refresh()

    def set_tooltip(self, text: str) -> None:
        self.setToolTip(text)

    def enterEvent(self, event) -> None:
        self._refresh()
        super().enterEvent(event)


def make_button(text: str, variant: str = "secondary", icon_name: str | None = None,
                icon_color: str | None = None, small: bool = True,
                parent: QWidget | None = None) -> ThemedButton:
    """Create a themed button; preferred over constructing QPushButton directly."""
    return ThemedButton(
        text, variant=variant, icon_name=icon_name, icon_color=icon_color,
        small=small, parent=parent,
    )


class SurfaceCard(QFrame):
    """Rounded surface with an animated hover highlight and optional click signal."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None, radius: float = RADIUS_LG,
                 hoverable: bool = False, clickable: bool = False, base: str | None = None,
                 border: str | None = None, accent: str | None = None):
        super().__init__(parent)
        self._radius = radius
        self._hoverable = hoverable
        self._clickable = clickable
        self._hover = 0.0
        self._base = QColor(base or C.SURFACE)
        self._border = QColor(border or C.BORDER)
        self._accent = QColor(accent or C.ACCENT)
        self._pressed = False
        self.setAttribute(Qt.WA_Hover, True)
        self.setMouseTracking(True)
        self._anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        if clickable:
            self.setCursor(Qt.PointingHandCursor)

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, value: float) -> None:
        self._hover = float(value)
        self.update()

    hoverProgress = Property(float, _get_hover, _set_hover)

    def _animate_hover(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event) -> None:
        if self._hoverable or self._clickable:
            self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hoverable or self._clickable:
            self._animate_hover(0.0)
        self._pressed = False
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.LeftButton:
            self._pressed = True
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.LeftButton and self._pressed:
            self._pressed = False
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        h = self._hover
        bg = mix(self._base.name(), C.SURFACE_3, h * 0.55)
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0.0, mix(bg.name(), "#FFFFFF", 0.025 + h * 0.02))
        grad.setColorAt(1.0, bg)
        border = mix(QColor(self._border).name(), QColor(self._accent).name(), h * 0.7)
        p.setPen(QPen(border, 1.0))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(r, self._radius, self._radius)
        if h > 0.01:
            # subtle top highlight line
            hl = QLinearGradient(r.left(), 0, r.right(), 0)
            hl.setColorAt(0.0, qcolor(QColor(self._accent).name(), 0.0))
            hl.setColorAt(0.5, qcolor(QColor(self._accent).name(), 0.35 * h))
            hl.setColorAt(1.0, qcolor(QColor(self._accent).name(), 0.0))
            p.setPen(QPen(QBrush(hl), 1.2))
            p.drawLine(QPointF(r.left() + self._radius, r.top() + 0.6),
                       QPointF(r.right() - self._radius, r.top() + 0.6))
        p.end()


class Spinner(QWidget):
    """Rotating arc used for busy indicators."""

    def __init__(self, size: int = 20, color: str | None = None, width: float = 2.2,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._size = size
        self._color = QColor(color or C.ACCENT)
        self._width = width
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def _advance(self) -> None:
        self._angle = (self._angle + 7) % 360
        self.update()

    def showEvent(self, event) -> None:
        self.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(self._color, self._width)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        rect = QRectF(self._width, self._width, self._size - 2 * self._width,
                      self._size - 2 * self._width)
        p.drawArc(rect, int(-self._angle * 16), int(-250 * 16))
        p.end()


class ProgressBar(QWidget):
    """Smooth animated progress bar with gradient fill."""

    def __init__(self, height: int = 8, parent: QWidget | None = None):
        super().__init__(parent)
        self._height = height
        self._target = 0.0
        self._display = 0.0
        self._indeterminate = False
        self._running = False
        self._phase = 0.0
        self._c1 = QColor(C.ACCENT)
        self._c2 = QColor(C.ACCENT_2)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(height)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def set_colors(self, c1: str, c2: str | None = None) -> None:
        self._c1 = QColor(c1)
        self._c2 = QColor(c2 or c1)
        self.update()

    def set_value(self, value: float | None, running: bool = False) -> None:
        """Set progress in [0, 1]; None shows an indeterminate shimmer."""
        if value is None:
            self._indeterminate = True
        else:
            self._indeterminate = False
            self._target = max(0.0, min(1.0, float(value)))
            if not running:
                self._display = self._target
        self._running = running
        if running or self._indeterminate:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.018) % 1.0
        if self._indeterminate:
            self.update()
            return
        diff = self._target - self._display
        if abs(diff) < 0.0005:
            self._display = self._target
            if not self._running:
                self._timer.stop()
        else:
            self._display += diff * 0.22
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        r = h / 2.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C.SURFACE_3))
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), r, r)
        p.setClipPath(clip)
        if self._indeterminate:
            seg = max(0.25, 0.35)
            x = (self._phase * (1 + seg)) - seg
            x0, x1 = x * w, (x + seg) * w
            grad = QLinearGradient(x0, 0, x1, 0)
            grad.setColorAt(0.0, qcolor(self._c1.name(), 0.0))
            grad.setColorAt(0.5, self._c1)
            grad.setColorAt(1.0, qcolor(self._c1.name(), 0.0))
            p.setBrush(QBrush(grad))
            p.drawRect(QRectF(x0, 0, x1 - x0, h))
        elif self._display > 0.0:
            fw = max(h, w * self._display)
            grad = QLinearGradient(0, 0, max(fw, 1), 0)
            grad.setColorAt(0.0, self._c1)
            grad.setColorAt(1.0, self._c2)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(0, 0, fw, h), r, r)
            if self._running:
                # moving glossy band
                bx = ((self._phase * 2.0) * (fw + 80)) - 80
                band = QLinearGradient(bx, 0, bx + 80, 0)
                band.setColorAt(0.0, qcolor("#FFFFFF", 0.0))
                band.setColorAt(0.5, qcolor("#FFFFFF", 0.22))
                band.setColorAt(1.0, qcolor("#FFFFFF", 0.0))
                p.setBrush(QBrush(band))
                p.drawRect(QRectF(bx, 0, 80, h))
        p.end()


class FlowLayout(QLayout):
    """Left-to-right layout that wraps items onto new rows."""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, h_spacing: int = 14, v_spacing: int = 14):
        super().__init__(parent)
        self._items: list[QWidgetItem] = []
        self._h = h_spacing
        self._v = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self):
        while self._items:
            self.takeAt(0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        effective = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y = effective.x(), effective.y()
        line_height = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and not widget.isVisible() and not test_only:
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h
            if next_x - self._h > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v
                next_x = x + hint.width() + self._h
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + m.bottom()


class ElidedLabel(QWidget):
    """Single-line label that elides its text to fit the available width."""

    def __init__(self, text: str = "", color: str | None = None, size: int = 10,
                 weight: int = 400, parent: QWidget | None = None, mode=Qt.ElideRight,
                 min_width: int = 0):
        super().__init__(parent)
        self._text = text
        self._color = QColor(color or C.TEXT)
        self._mode = mode
        self._min_width = min_width
        self._font = QFont(self.font())
        self._font.setPointSizeF(size)
        self._font.setWeight(QFont.Weight(weight))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(min_width)
        self.setFixedHeight(QFontMetrics(self._font).height() + 2)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setToolTip(text)

    def setFullText(self, text: str, tooltip: str | None = None) -> None:
        self._text = text
        self.setToolTip(tooltip if tooltip is not None else text)
        self.update()

    def setColor(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def setPointSize(self, size: int) -> None:
        self._font.setPointSizeF(size)
        self.setFixedHeight(QFontMetrics(self._font).height() + 2)
        self.update()

    def setBold(self, on: bool) -> None:
        self._font.setWeight(QFont.Bold if on else QFont.Normal)
        self.update()

    def text(self) -> str:
        return self._text

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self._font)
        return QSize(min(fm.horizontalAdvance(self._text), 420), fm.height() + 2)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setFont(self._font)
        fm = QFontMetrics(self._font)
        text = fm.elidedText(self._text, self._mode, max(0, self.width()))
        p.setPen(self._color)
        p.drawText(QRect(0, 0, self.width(), self.height()), int(Qt.AlignLeft | Qt.AlignVCenter), text)
        p.end()


class CheckBox(QAbstractButton):
    """Custom-painted checkbox that works without image assets."""

    def __init__(self, text: str = "", parent: QWidget | None = None, color: str | None = None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._color = QColor(color or C.TEXT)
        self._hover = 0.0
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def setColor(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        return QSize(22 + fm.horizontalAdvance(self.text()) + 12, max(24, fm.height() + 8))

    def enterEvent(self, event) -> None:
        self._hover = 1.0
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = 0.0
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        box = QRectF(1, (self.height() - 17) / 2.0, 17, 17)
        if self.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C.ACCENT))
            p.drawRoundedRect(box, RADIUS_XS, RADIUS_XS)
            pen = QPen(QColor(C.ON_ACCENT), 2.1)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(box.left() + 4.0, box.center().y() + 0.3))
            path.lineTo(box.left() + 7.4, box.top() + 11.6)
            path.lineTo(box.left() + 13.2, box.top() + 5.2)
            p.drawPath(path)
        else:
            p.setPen(QPen(mix(C.BORDER_LIGHT, C.ACCENT, self._hover), 1.4))
            p.setBrush(QColor(C.SURFACE_2))
            p.drawRoundedRect(box, RADIUS_XS, RADIUS_XS)
        p.setPen(self._color)
        p.setFont(self.font())
        text_rect = QRectF(box.right() + 8, 0, self.width() - box.right() - 8, self.height())
        p.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter), self.text())
        p.end()


class ToggleSwitch(QAbstractButton):
    """Animated pill switch."""

    def __init__(self, parent: QWidget | None = None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._offset = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = r.height() / 2
        t = self._offset
        bg = mix(C.SURFACE_3, C.ACCENT, t)
        p.setPen(QPen(mix(C.BORDER_LIGHT, C.ACCENT, t), 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, radius, radius)
        d = r.height() - 6
        cx = r.left() + 3 + d / 2 + (r.width() - d - 6) * t
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C.ON_ACCENT))
        p.drawEllipse(QPointF(cx, r.center().y()), d / 2, d / 2)
        p.end()


class Avatar(QWidget):
    """Gradient circle with the initials of a repository name."""

    def __init__(self, name: str, size: int = 40, parent: QWidget | None = None):
        super().__init__(parent)
        self._text = self._initials(name)
        self._size = size
        hue = 0
        for ch in name:
            hue = (hue * 31 + ord(ch)) % 360
        self._c1 = QColor.fromHsv(hue, 150, 235)
        self._c2 = QColor.fromHsv((hue + 48) % 360, 170, 190)
        self.setFixedSize(size, size)

    @staticmethod
    def _initials(name: str) -> str:
        base = name.split("/")[-1]
        parts = [p for p in base.replace("_", "-").replace(".", "-").split("-") if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[1][0]).upper()
        if parts:
            return parts[0][:2].upper()
        return "M"

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0, 0, self._size, self._size)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0.0, self._c1)
        grad.setColorAt(1.0, self._c2)
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(r)
        p.setPen(QColor(C.ON_ACCENT))
        font = QFont(self.font())
        font.setPointSizeF(self._size * 0.32)
        font.setBold(True)
        p.setFont(font)
        p.drawText(r, int(Qt.AlignCenter), self._text)
        p.end()


class SkeletonCard(QWidget):
    """Shimmering placeholder shown while model cards are loading."""

    def __init__(self, width: int = 330, height: int = 178, parent: QWidget | None = None):
        super().__init__(parent)
        self._phase = 0.0
        self._ref_width = float(width)
        self.setFixedHeight(height)
        self.setMinimumWidth(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    def _tick(self) -> None:
        self._phase = (self._phase + 0.035) % 1.0
        self.update()

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)
        p.setPen(QPen(QColor(C.BORDER), 1))
        p.setBrush(QColor(C.SURFACE))
        p.drawRoundedRect(r, RADIUS_LG, RADIUS_LG)
        base = mix(C.SURFACE_3, C.BORDER_LIGHT, 0.35 + 0.35 * math.sin(self._phase * math.tau))
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        # Scale the fixed 310px-wide placeholder layout to the card width.
        p.save()
        p.translate(0.0, 0.0)
        p.scale(self.width() / 330.0, 1.0)
        blocks = [
            QRectF(20, 20, 40, 40), QRectF(72, 24, 150, 12), QRectF(72, 44, 90, 10),
            QRectF(20, 78, 290, 10), QRectF(20, 96, 240, 10),
            QRectF(20, 128, 62, 22), QRectF(90, 128, 58, 22),
            QRectF(20, 160, 80, 8),
        ]
        for b in blocks:
            p.drawRoundedRect(b, RADIUS_XS, RADIUS_XS)
        p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(mix(base.name(), C.SURFACE, 0.4))
        p.drawEllipse(QRectF(20, 20, 40, 40))
        p.end()


class StatCard(SurfaceCard):
    """Compact metric summary card."""

    def __init__(self, title: str, value: str, icon_name: str, accent: str | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent, radius=RADIUS_LG, hoverable=True)
        accent = accent or C.ACCENT
        self._accent_hex = accent
        self.setMinimumHeight(86)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(12)
        self._icon = QLabel()
        self._icon.setFixedSize(38, 38)
        self._icon.setAlignment(Qt.AlignCenter)
        self._icon.setPixmap(icons.pixmap(icon_name, accent, 20))
        self._icon.setStyleSheet(f"background: rgba({QColor(accent).red()}, {QColor(accent).green()}, {QColor(accent).blue()}, 0.14); border-radius: {RADIUS_MD}px;")
        lay.addWidget(self._icon)
        col = QVBoxLayout()
        col.setSpacing(1)
        self._title = QLabel(title)
        self._title.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 9pt;")
        self._value = QLabel(value)
        self._value.setStyleSheet(f"color: {C.TEXT}; font-size: 16pt; font-weight: 700;")
        col.addWidget(self._title)
        col.addWidget(self._value)
        lay.addLayout(col, 1)

    def set_value(self, value: str) -> None:
        if self._value.text() != value:
            self._value.setText(value)

    def set_title(self, title: str) -> None:
        self._title.setText(title)

    def set_icon(self, icon_name: str, accent: str) -> None:
        self._icon.setPixmap(icons.pixmap(icon_name, accent, 20))
        QColor(accent)
        self._icon.setStyleSheet(
            f"background: rgba({QColor(accent).red()}, {QColor(accent).green()}, {QColor(accent).blue()}, 0.14); border-radius: {RADIUS_MD}px;"
        )


class Toast(QWidget):
    """Floating message card with fade in/out."""

    def __init__(self, parent: QWidget, text: str = "", kind: str = "info"):
        super().__init__(parent)
        self._kind = kind
        self._text = text
        self._icon_name = {"info": "info", "ok": "check", "warn": "warn", "err": "warn"}.get(kind, "info")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        font = self.font()
        font.setPointSizeF(10)
        self.setFont(font)
        fm = QFontMetrics(font)
        self._width = fm.horizontalAdvance(text) + 62
        self.setFixedSize(self._width, 44)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self._fade_out)

    def show_message(self, text: str, kind: str, duration: int = 2600) -> None:
        self._kind = kind
        self._text = text
        self._icon_name = {"info": "info", "ok": "check", "warn": "warn", "err": "warn"}.get(kind, "info")
        fm = QFontMetrics(self.font())
        self._width = min(max(220, fm.horizontalAdvance(text) + 62), max(240, self.parentWidget().width() - 80))
        self.setFixedSize(self._width, 44)
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._hold.start(duration)
        self.show()
        self.raise_()
        self.update()

    def _fade_out(self) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()
        QTimer.singleShot(240, self._hide_if_transparent)

    def _hide_if_transparent(self) -> None:
        if self._effect.opacity() <= 0.02:
            self.hide()

    def set_text(self, text: str) -> None:
        self._text = text
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        color = {"info": C.ACCENT, "ok": C.OK, "warn": C.WARN, "err": C.ERR}.get(self._kind, C.ACCENT)
        p.setPen(QPen(mix(C.BORDER_LIGHT, color, 0.45), 1))
        p.setBrush(QColor(C.SURFACE_3))
        p.drawRoundedRect(r, RADIUS_LG, RADIUS_LG)
        p.drawPixmap(17, (self.height() - 18) // 2, icons.pixmap(self._icon_name, color, 18))
        p.setPen(QColor(C.TEXT))
        fm = QFontMetrics(self.font())
        text = fm.elidedText(self._text, Qt.ElideRight, self.width() - 58)
        p.drawText(QRectF(45, 0, self.width() - 57, self.height()), int(Qt.AlignLeft | Qt.AlignVCenter), text)
        p.end()


class ToastHost(QWidget):
    """Hosts a single reusable toast anchored at the bottom centre."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._toast = Toast(self, "", "info")
        self._toast.hide()
        parent.installEventFilter(self)

    def show_message(self, text: str, kind: str = "info", duration: int = 2600) -> None:
        self._reposition()
        self._toast.show_message(text, kind, duration)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self._reposition()
        return False

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.setGeometry(parent.rect())
        x = (parent.width() - self._toast.width()) // 2
        y = parent.height() - self._toast.height() - 28
        self._toast.move(max(16, x), max(16, y))


class ConfirmDialog(QWidget):
    """Card dialog drawn over the main window."""

    accepted = Signal()
    rejected = Signal()

    def __init__(self, parent: QWidget, title: str, message: str, confirm_text: str = "OK",
                 cancel_text: str = "Cancel", danger: bool = False):
        super().__init__(parent)
        self.setGeometry(parent.rect())
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"ConfirmDialog {{ background: {C.BACKDROP}; }}")
        self._overlay_effect = QGraphicsOpacityEffect(self)
        self._overlay_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._overlay_effect)
        self._card = SurfaceCard(self, radius=RADIUS_LG, base=C.SURFACE_2, border=C.BORDER_LIGHT)
        self._card.setFixedWidth(430)
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(10)
        icon = QLabel()
        icon.setFixedSize(34, 34)
        icon.setAlignment(Qt.AlignCenter)
        color = C.ERR if danger else C.ACCENT
        icon.setPixmap(icons.pixmap("warn" if danger else "info", color, 20))
        icon.setStyleSheet(
            f"background: rgba({QColor(color).red()}, {QColor(color).green()}, {QColor(color).blue()}, 0.15); border-radius: {RADIUS_MD}px;"
        )
        head.addWidget(icon)
        self._title = QLabel(title)
        self._title.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {C.TEXT};")
        head.addWidget(self._title, 1)
        lay.addLayout(head)
        self._message = QLabel(message)
        self._message.setWordWrap(True)
        self._message.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 10pt; line-height: 1.4;")
        self._message.setMinimumHeight(44)
        lay.addWidget(self._message)
        lay.addSpacing(6)
        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        self._cancel = ThemedButton(cancel_text, "secondary", small=False)
        self._cancel.clicked.connect(self._reject)
        self._confirm = ThemedButton(confirm_text, "danger" if danger else "primary", small=False)
        self._confirm.clicked.connect(self._accept)
        btns.addWidget(self._cancel)
        btns.addWidget(self._confirm)
        lay.addLayout(btns)
        self._card.adjustSize()
        self._anim = QPropertyAnimation(self._overlay_effect, b"opacity", self)
        self._anim.setDuration(160)
        self._anim.setEndValue(1.0)

    def showEvent(self, event) -> None:
        self.setGeometry(self.parentWidget().rect())
        self._card.adjustSize()
        self._card.move((self.width() - self._card.width()) // 2, (self.height() - self._card.height()) // 2)
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._confirm.setFocus()
        super().showEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self._reject()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if not self._card.geometry().contains(event.position().toPoint()):
            self._reject()
        event.accept()

    def _accept(self) -> None:
        self.hide()
        self.deleteLater()
        self.accepted.emit()

    def _reject(self) -> None:
        self.hide()
        self.deleteLater()
        self.rejected.emit()

    @classmethod
    def ask(cls, parent: QWidget, title: str, message: str, confirm_text: str,
            cancel_text: str, danger: bool = False, on_confirm=None) -> "ConfirmDialog":
        dialog = cls(parent, title, message, confirm_text, cancel_text, danger)
        if on_confirm is not None:
            dialog.accepted.connect(on_confirm)
        dialog.show()
        dialog.raise_()
        return dialog


class FadeStack(QWidget):
    """Page container that fades the incoming page in."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._pages: dict[int, QWidget] = {}
        self._current: QWidget | None = None

    def add_page(self, index: int, page: QWidget) -> None:
        self._pages[index] = page
        page.hide()
        self._lay.addWidget(page)

    def set_current(self, index: int, animate: bool = True) -> None:
        page = self._pages.get(index)
        if page is None or page is self._current:
            return
        if self._current is not None:
            self._current.hide()
        self._current = page
        page.show()
        page.raise_()
        if animate:
            effect = QGraphicsOpacityEffect(page)
            effect.setOpacity(0.0)
            page.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", page)
            anim.setDuration(220)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def _cleanup() -> None:
                page.setGraphicsEffect(None)

            anim.finished.connect(_cleanup)
            anim.start(QPropertyAnimation.DeleteWhenStopped)

    def page(self, index: int) -> QWidget | None:
        return self._pages.get(index)


class SpinBox(QSpinBox):
    """Spin box whose increment/decrement arrows are painted by Qt itself.

    Stylesheet triangles (``border-left: ... transparent``) are a web trick that
    Qt does not implement, which left the arrow buttons blank. Painting the
    glyphs keeps them crisp in every theme and shows hover/limit states.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._hover_button = 0
        self.setMouseTracking(True)

    def _button_rect(self, sub: QStyle.SubControl) -> QRect:
        opt = QStyleOptionSpinBox()
        self.initStyleOption(opt)
        if opt.subControls == QStyle.SubControl.SC_None:
            opt.subControls = QStyle.SubControl.SC_SpinBoxUp | QStyle.SubControl.SC_SpinBoxDown
        return self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, sub, self)

    def _button_at(self, pos: QPoint) -> int:
        if not self.isEnabled():
            return 0
        if self._button_rect(QStyle.SubControl.SC_SpinBoxUp).contains(pos):
            return 1
        if self._button_rect(QStyle.SubControl.SC_SpinBoxDown).contains(pos):
            return 2
        return 0

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        hover = self._button_at(event.position().toPoint())
        if hover != self._hover_button:
            self._hover_button = hover
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        if self._hover_button:
            self._hover_button = 0
            self.update()
        super().leaveEvent(event)

    def _arrow_enabled(self, up: bool) -> bool:
        if not self.isEnabled():
            return False
        if up:
            return self.value() < self.maximum()
        return self.value() > self.minimum()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for index, up, sub in (
            (1, True, QStyle.SubControl.SC_SpinBoxUp),
            (2, False, QStyle.SubControl.SC_SpinBoxDown),
        ):
            rect = self._button_rect(sub)
            if rect.width() <= 4 or rect.height() <= 4:
                continue
            if not self._arrow_enabled(up):
                color = QColor(C.TEXT_FAINT)
            elif self._hover_button == index:
                color = QColor(C.ACCENT)
            else:
                color = QColor(C.TEXT_MUTED)
            cx = rect.center().x() + 0.5
            cy = rect.center().y() + 0.5
            tip = 2.4
            path = QPainterPath()
            if up:
                path.moveTo(cx - 4.2, cy + tip)
                path.lineTo(cx, cy - tip)
                path.lineTo(cx + 4.2, cy + tip)
            else:
                path.moveTo(cx - 4.2, cy - tip)
                path.lineTo(cx, cy + tip)
                path.lineTo(cx + 4.2, cy - tip)
            path.closeSubpath()
            painter.fillPath(path, color)
        painter.end()


class ActionMenu(QMenu):
    """Themed, rounded popup menu used for folded card actions."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMinimumWidth(184)

    def _round_menu(self) -> None:
        if self.width() <= 0 or self.height() <= 0:
            return
        path = QPainterPath()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path.addRoundedRect(rect, RADIUS_SM, RADIUS_SM)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _sync_palette(self) -> None:
        # The popup is a native top-level window; after a runtime theme switch
        # its palette can stay all-black, so apply the active theme explicitly.
        palette = QPalette()
        palette.setColor(QPalette.Window, QColor(C.SURFACE_2))
        palette.setColor(QPalette.Base, QColor(C.SURFACE_2))
        palette.setColor(QPalette.AlternateBase, QColor(C.SURFACE_3))
        palette.setColor(QPalette.Text, QColor(C.TEXT))
        palette.setColor(QPalette.WindowText, QColor(C.TEXT))
        palette.setColor(QPalette.Highlight, QColor(C.SURFACE_3))
        palette.setColor(QPalette.HighlightedText, QColor(C.TEXT))
        palette.setColor(QPalette.Button, QColor(C.SURFACE_2))
        palette.setColor(QPalette.ButtonText, QColor(C.TEXT))
        palette.setColor(QPalette.PlaceholderText, QColor(C.TEXT_FAINT))
        self.setPalette(palette)
        self.setAutoFillBackground(True)

    def showEvent(self, event) -> None:
        self._sync_palette()
        super().showEvent(event)
        self._round_menu()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._round_menu()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        # Native QMenu popups do not always paint the QSS `border` reliably
        # (most visibly on Windows), so draw the themed outline explicitly.
        # Keep it inside the rounded mask and above the menu items.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(C.BORDER_LIGHT), 1.0))
        painter.drawRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
            RADIUS_SM,
            RADIUS_SM,
        )
        painter.end()

    def popup_for(self, anchor: QWidget) -> None:
        """Open below the anchor, right-aligned, flipping up near screen edges."""
        self._sync_palette()
        hint = self.sizeHint()
        width = max(hint.width(), self.minimumWidth())
        height = hint.height()
        screen = anchor.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry()
        margin = 8
        anchor_bottom = anchor.mapToGlobal(QPoint(anchor.width(), anchor.height() + 2))
        x = anchor_bottom.x() - width
        y = anchor_bottom.y()
        if y + height > available.bottom() - margin:
            anchor_top = anchor.mapToGlobal(QPoint(0, 0))
            y = anchor_top.y() - height - 2
        x = max(available.left() + margin, min(x, available.right() - margin - width))
        y = max(available.top() + margin, min(y, available.bottom() - margin - height))
        self.popup(QPoint(x, y))


class ComboBox(QComboBox):
    """QComboBox with a painted chevron overlay (no image assets needed)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._chevron = QLabel(self)
        self._chevron.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._chevron.setPixmap(icons.pixmap("chevron-down", C.TEXT_MUTED, 14))
        self._chevron.setStyleSheet("background: transparent; border: none; padding: 0;")
        self._chevron.setFixedSize(18, 18)
        self.setMinimumHeight(36)
        self.setCursor(Qt.PointingHandCursor)
        self._popup_container: QWidget | None = None
        self.currentTextChanged.connect(lambda _t: self._place_chevron())

    def _place_chevron(self) -> None:
        self._chevron.move(self.width() - 26, (self.height() - 18) // 2)
        self._chevron.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_chevron()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._place_chevron()

    POPUP_RADIUS = 8

    def _round_popup(self, container: QWidget) -> None:
        """Clip the native popup window to the rounded shape of its list view."""
        path = QPainterPath()
        path.addRoundedRect(QRectF(container.rect()), self.POPUP_RADIUS, self.POPUP_RADIUS)
        container.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def eventFilter(self, watched, event) -> bool:
        if watched is self._popup_container and event.type() == QEvent.Resize:
            self._round_popup(watched)
        return super().eventFilter(watched, event)

    def showPopup(self) -> None:
        # The popup is a native top-level window. After a runtime theme switch
        # its palette can stay all-black, so give it the active theme
        # explicitly before it is shown.
        palette = QPalette()
        palette.setColor(QPalette.Window, QColor(C.SURFACE_2))
        palette.setColor(QPalette.Base, QColor(C.SURFACE_2))
        palette.setColor(QPalette.AlternateBase, QColor(C.SURFACE_3))
        palette.setColor(QPalette.Text, QColor(C.TEXT))
        palette.setColor(QPalette.WindowText, QColor(C.TEXT))
        palette.setColor(QPalette.Highlight, QColor(C.SURFACE_3))
        palette.setColor(QPalette.HighlightedText, QColor(C.TEXT))
        palette.setColor(QPalette.Button, QColor(C.SURFACE_2))
        palette.setColor(QPalette.ButtonText, QColor(C.TEXT))
        palette.setColor(QPalette.PlaceholderText, QColor(C.TEXT_FAINT))
        view = self.view()
        view.setPalette(palette)
        view.viewport().setPalette(palette)
        view.viewport().setAutoFillBackground(True)
        self.setPalette(palette)
        super().showPopup()
        container = view.window()
        if container is not self and container is not self.window():
            container.setPalette(palette)
            container.setAutoFillBackground(True)
            self._popup_container = container
            container.installEventFilter(self)
            self._round_popup(container)
