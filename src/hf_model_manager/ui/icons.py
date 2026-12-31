"""Vector icons painted with QPainter (no external assets required)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap)

from .theme import C


def _pen(p: QPainter, color: str, width: float = 1.9) -> None:
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _poly(p: QPainter, *points: tuple[float, float]) -> None:
    path = QPainterPath(QPointF(*points[0]))
    for pt in points[1:]:
        path.lineTo(QPointF(*pt))
    p.drawPath(path)


def _draw_browse(p: QPainter) -> None:
    p.drawEllipse(QRectF(3.2, 3.2, 17.6, 17.6))
    p.drawEllipse(QRectF(8.2, 3.2, 7.6, 17.6))
    _poly(p, (3.4, 12.0), (20.6, 12.0))
    _poly(p, (5.0, 7.2), (19.0, 7.2))
    _poly(p, (5.0, 16.8), (19.0, 16.8))


def _draw_download(p: QPainter) -> None:
    _poly(p, (12.0, 3.5), (12.0, 15.0))
    _poly(p, (7.3, 10.5), (12.0, 15.2), (16.7, 10.5))
    _poly(p, (4.5, 16.5), (4.5, 19.0), (5.5, 20.5), (18.5, 20.5), (19.5, 19.0), (19.5, 16.5))


def _draw_arrow_down(p: QPainter) -> None:
    _poly(p, (12.0, 4.0), (12.0, 19.5))
    _poly(p, (6.8, 14.3), (12.0, 19.5), (17.2, 14.3))


def _draw_folder(p: QPainter) -> None:
    _poly(p, (3.5, 7.0), (3.5, 18.3), (5.2, 20.0), (18.8, 20.0), (20.5, 18.3), (20.5, 8.7), (18.8, 7.0),
          (13.4, 7.0), (11.2, 4.6), (5.2, 4.6), (3.5, 6.3), (3.5, 7.0))


def _draw_folder_open(p: QPainter) -> None:
    _poly(p, (3.5, 7.0), (3.5, 18.3), (5.2, 20.0), (17.0, 20.0), (21.0, 10.5), (8.3, 10.5),
          (6.6, 7.0), (13.4, 7.0), (11.2, 4.6), (5.2, 4.6), (3.5, 6.3), (3.5, 7.0))


def _draw_book(p: QPainter) -> None:
    _poly(p, (3.5, 5.5), (3.5, 18.5), (5.2, 20.0), (12.0, 20.0), (12.0, 7.0),
          (10.5, 5.5), (3.5, 5.5))
    _poly(p, (20.5, 5.5), (20.5, 18.5), (18.8, 20.0), (12.0, 20.0), (12.0, 7.0),
          (13.5, 5.5), (20.5, 5.5))
    _poly(p, (12.0, 7.0), (12.0, 20.0))
    _poly(p, (6.2, 9.0), (9.4, 9.0))
    _poly(p, (6.2, 12.2), (9.4, 12.2))
    _poly(p, (14.6, 9.0), (17.8, 9.0))
    _poly(p, (14.6, 12.2), (17.8, 12.2))


def _draw_settings(p: QPainter) -> None:
    p.drawEllipse(QRectF(8.6, 8.6, 6.8, 6.8))
    for i in range(8):
        ang = math.radians(i * 45)
        x1, y1 = 12 + 6.4 * math.cos(ang), 12 + 6.4 * math.sin(ang)
        x2, y2 = 12 + 9.4 * math.cos(ang), 12 + 9.4 * math.sin(ang)
        _poly(p, (x1, y1), (x2, y2))


def _draw_search(p: QPainter) -> None:
    p.drawEllipse(QRectF(3.6, 3.6, 12.4, 12.4))
    _poly(p, (14.6, 14.6), (20.2, 20.2))


def _draw_play(p: QPainter) -> None:
    path = QPainterPath(QPointF(8.0, 5.2))
    path.lineTo(19.2, 12.0)
    path.lineTo(8.0, 18.8)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    # Use the requested icon colour (stored by pixmap()); reading it from the
    # pen after setPen(Qt.NoPen) produced a black play icon on every button.
    p.setBrush(QColor(_current_color))
    p.drawPath(path)


def _draw_pause(p: QPainter) -> None:
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(_current_color))
    p.drawRoundedRect(QRectF(6.4, 5.0, 4.0, 14.0), 1.4, 1.4)
    p.drawRoundedRect(QRectF(13.6, 5.0, 4.0, 14.0), 1.4, 1.4)


def _draw_stop(p: QPainter) -> None:
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(_current_color))
    p.drawRoundedRect(QRectF(6.5, 6.5, 11.0, 11.0), 2.0, 2.0)


def _draw_close(p: QPainter) -> None:
    _poly(p, (6.0, 6.0), (18.0, 18.0))
    _poly(p, (18.0, 6.0), (6.0, 18.0))


def _draw_check(p: QPainter) -> None:
    _poly(p, (4.8, 12.6), (9.8, 17.6), (19.4, 7.0))


def _draw_retry(p: QPainter) -> None:
    rect = QRectF(5.0, 5.0, 14.0, 14.0)
    p.drawArc(rect, 55 * 16, 280 * 16)
    _poly(p, (17.6, 6.2), (17.4, 11.4), (12.4, 10.6))


def _draw_trash(p: QPainter) -> None:
    _poly(p, (4.2, 6.8), (19.8, 6.8))
    _poly(p, (9.2, 6.8), (9.2, 4.6), (10.6, 3.6), (13.4, 3.6), (14.8, 4.6), (14.8, 6.8))
    _poly(p, (6.2, 6.8), (7.0, 19.0), (8.6, 20.4), (15.4, 20.4), (17.0, 19.0), (17.8, 6.8))
    _poly(p, (10.2, 10.6), (10.2, 16.8))
    _poly(p, (13.8, 10.6), (13.8, 16.8))


def _draw_copy(p: QPainter) -> None:
    _poly(p, (9.0, 8.6), (9.0, 6.0), (10.4, 4.6), (17.6, 4.6), (19.0, 6.0), (19.0, 15.0), (17.6, 16.4), (14.8, 16.4))
    _poly(p, (5.0, 8.6), (6.4, 7.2), (14.6, 7.2), (16.0, 8.6), (16.0, 18.0), (14.6, 19.4), (6.4, 19.4), (5.0, 18.0), (5.0, 8.6))


def _draw_external(p: QPainter) -> None:
    _poly(p, (13.6, 4.2), (19.8, 4.2), (19.8, 10.4))
    _poly(p, (19.8, 4.2), (11.0, 13.0))
    _poly(p, (18.0, 13.6), (18.0, 18.2), (16.6, 19.6), (5.4, 19.6), (4.0, 18.2), (4.0, 7.0), (5.4, 5.6), (10.0, 5.6))


def _draw_chevron_down(p: QPainter) -> None:
    _poly(p, (5.8, 9.2), (12.0, 15.4), (18.2, 9.2))


def _draw_chevron_up(p: QPainter) -> None:
    _poly(p, (5.8, 14.8), (12.0, 8.6), (18.2, 14.8))


def _draw_sliders(p: QPainter) -> None:
    for y, kx in ((6.4, 9.0), (12.0, 15.0), (17.6, 7.8)):
        _poly(p, (4.0, y), (20.0, y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(_current_color))
        p.drawEllipse(QPointF(kx, y), 2.6, 2.6)
        p.setPen(QPen(QColor(_current_color), 1.9))
        p.setBrush(Qt.NoBrush)


def _draw_heart(p: QPainter) -> None:
    path = QPainterPath(QPointF(12.0, 20.2))
    path.cubicTo(3.2, 14.6, 3.6, 7.6, 7.4, 5.6)
    path.cubicTo(9.6, 4.4, 11.6, 6.4, 12.0, 8.2)
    path.cubicTo(12.4, 6.4, 14.4, 4.4, 16.6, 5.6)
    path.cubicTo(20.4, 7.6, 20.8, 14.6, 12.0, 20.2)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(_current_color))
    p.drawPath(path)


def _draw_clock(p: QPainter) -> None:
    p.drawEllipse(QRectF(3.4, 3.4, 17.2, 17.2))
    _poly(p, (12.0, 7.2), (12.0, 12.2), (15.6, 14.4))


def _draw_file(p: QPainter) -> None:
    _poly(p, (6.0, 3.6), (13.6, 3.6), (18.0, 8.0), (18.0, 19.0), (16.6, 20.4), (7.4, 20.4), (6.0, 19.0), (6.0, 3.6))
    _poly(p, (13.6, 3.6), (13.6, 8.0), (18.0, 8.0))


def _draw_info(p: QPainter) -> None:
    p.drawEllipse(QRectF(3.4, 3.4, 17.2, 17.2))
    _poly(p, (12.0, 11.0), (12.0, 16.6))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(_current_color))
    p.drawEllipse(QPointF(12.0, 7.8), 1.15, 1.15)


def _draw_warn(p: QPainter) -> None:
    _poly(p, (12.0, 3.8), (21.2, 19.6), (2.8, 19.6), (12.0, 3.8))
    _poly(p, (12.0, 9.6), (12.0, 14.4))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(_current_color))
    p.drawEllipse(QPointF(12.0, 17.0), 1.1, 1.1)


def _draw_globe(p: QPainter) -> None:
    _draw_browse(p)


def _draw_hash(p: QPainter) -> None:
    _poly(p, (9.2, 4.2), (7.4, 19.8))
    _poly(p, (15.6, 4.2), (13.8, 19.8))
    _poly(p, (4.8, 9.0), (19.6, 9.0))
    _poly(p, (4.2, 15.0), (19.0, 15.0))


def _draw_spark(p: QPainter) -> None:
    _poly(p, (12.0, 3.2), (13.8, 9.6), (20.0, 12.0), (13.8, 14.4), (12.0, 20.8), (10.2, 14.4), (4.0, 12.0), (10.2, 9.6), (12.0, 3.2))


_DRAWERS = {
    "browse": _draw_browse,
    "globe": _draw_globe,
    "download": _draw_download,
    "arrow-down": _draw_arrow_down,
    "folder": _draw_folder,
    "folder-open": _draw_folder_open,
    "book": _draw_book,
    "settings": _draw_settings,
    "search": _draw_search,
    "play": _draw_play,
    "pause": _draw_pause,
    "stop": _draw_stop,
    "close": _draw_close,
    "check": _draw_check,
    "retry": _draw_retry,
    "refresh": _draw_retry,
    "trash": _draw_trash,
    "copy": _draw_copy,
    "external": _draw_external,
    "chevron-down": _draw_chevron_down,
    "chevron-up": _draw_chevron_up,
    "sliders": _draw_sliders,
    "heart": _draw_heart,
    "clock": _draw_clock,
    "file": _draw_file,
    "info": _draw_info,
    "warn": _draw_warn,
    "hash": _draw_hash,
    "spark": _draw_spark,
}

_current_color = C.TEXT


def pixmap(name: str, color: str | None = None, size: int = 20, dpr: float = 2.0) -> QPixmap:
    global _current_color
    color = color or C.TEXT
    _current_color = color
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    drawer = _DRAWERS.get(name)
    if drawer is None:
        return px
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)
    _pen(p, color)
    drawer(p)
    p.end()
    return px


def icon(name: str, color: str | None = None, size: int = 20) -> QIcon:
    return QIcon(pixmap(name, color, size))


def app_icon(dpr: float = 2.0) -> QIcon:
    """Gradient rounded-square logo with a download glyph."""
    size = 64
    px = QPixmap(int(size * dpr), int(size * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 64.0, size / 64.0)
    grad = QLinearGradient(0, 0, 64, 64)
    grad.setColorAt(0.0, QColor(C.ACCENT))
    grad.setColorAt(1.0, QColor(C.ACCENT_2))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 16, 16)
    white = QColor(C.ON_ACCENT)
    pen = QPen(white, 4.2)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    path = QPainterPath(QPointF(32, 16))
    path.lineTo(32, 38)
    path.moveTo(21.5, 28.5)
    path.lineTo(32, 39)
    path.lineTo(42.5, 28.5)
    path.moveTo(17, 45)
    path.lineTo(17, 48)
    path.quadTo(17, 51, 20, 51)
    path.lineTo(44, 51)
    path.quadTo(47, 51, 47, 48)
    path.lineTo(47, 45)
    p.drawPath(path)
    p.end()
    return QIcon(px)