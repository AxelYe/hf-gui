"""Main window: custom sidebar, page stack and toast host."""
from __future__ import annotations

from PySide6.QtCore import (
    Property, QEasingCurve, QObject, QPointF, QPropertyAnimation, QRectF, QSize, Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QKeySequence, QLinearGradient, QPainter, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QHBoxLayout, QLabel, QMainWindow, QSizePolicy, QVBoxLayout,
    QWidget,
)

from ..core.download import ACTIVE_STATUSES, EVENT_STRUCTURE, EVENT_TICK
from ..core.inference import ACTIVE_STATUSES as RUN_ACTIVE, EVENT_INFERENCE, group_runs
from . import icons
from .close_behavior import WindowCloseHandler
from .context import AppContext
from .pages.browse import BrowsePage
from .pages.docs import DocsPage
from .pages.downloads import DownloadsPage
from .pages.local import LocalPage
from .pages.settings import SettingsPage
from .run_panel import RunStatusPanel
from .theme import C, RADIUS_MD, apply_theme, current_theme, qcolor
from .tray import SystemTray
from .widgets import FadeStack, ToastHost

NAV_ORDER = ("browse", "downloads", "local", "docs", "settings")
NAV_ICONS = {
    "browse": "browse", "downloads": "download", "local": "folder",
    "docs": "book", "settings": "settings",
}
SHORTCUT_ORDER = ("browse", "downloads", "local", "settings", "docs")


class ManagerBridge(QObject):
    """Forwards DownloadManager listener callbacks onto the Qt main thread."""

    event = Signal(str, object)

    def on_event(self, event: str, payload) -> None:
        self.event.emit(event, payload)


class NavButton(QAbstractButton):
    """Sidebar navigation button with animated hover/active states."""

    def __init__(self, text: str, icon_name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self._icon_name = icon_name
        self._hover = 0.0
        self._active = False
        self._active_progress = 0.0
        self._badge = 0
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover, True)
        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(150)
        self._hover_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._active_anim = QPropertyAnimation(self, b"activeProgress", self)
        self._active_anim.setDuration(200)
        self._active_anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, value: float) -> None:
        self._hover = float(value)
        self.update()

    hoverProgress = Property(float, _get_hover, _set_hover)

    def _get_active_progress(self) -> float:
        return self._active_progress

    def _set_active_progress(self, value: float) -> None:
        self._active_progress = float(value)
        self.update()

    activeProgress = Property(float, _get_active_progress, _set_active_progress)

    def setActive(self, active: bool, animate: bool = True) -> None:
        if active == self._active:
            return
        self._active = active
        if not animate:
            self._active_anim.stop()
            self._set_active_progress(1.0 if active else 0.0)
            return
        self._active_anim.stop()
        self._active_anim.setStartValue(self._active_progress)
        self._active_anim.setEndValue(1.0 if active else 0.0)
        self._active_anim.start()

    def set_badge(self, count: int) -> None:
        count = max(0, int(count))
        if count != self._badge:
            self._badge = count
            self.update()

    def enterEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        a = self._active_progress
        hv = self._hover

        # background
        if a > 0.001:
            grad = QLinearGradient(rect.topLeft(), rect.topRight())
            grad.setColorAt(0.0, qcolor(C.ACCENT, 0.22 * a))
            grad.setColorAt(1.0, qcolor(C.ACCENT_2, 0.08 * a))
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(rect, RADIUS_MD, RADIUS_MD)
            p.setPen(qcolor(C.ACCENT, 0.38 * a))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, RADIUS_MD, RADIUS_MD)
        if hv > 0.001 and a < 0.999:
            p.setPen(Qt.NoPen)
            p.setBrush(qcolor(C.OVERLAY, 0.055 * hv * (1.0 - a)))
            p.drawRoundedRect(rect, RADIUS_MD, RADIUS_MD)

        # left accent indicator
        if a > 0.001:
            bar_h = 18.0 * a
            bar = QRectF(1.5, (h - bar_h) / 2.0, 3.0, bar_h)
            p.setPen(Qt.NoPen)
            p.setBrush(qcolor(C.ACCENT, a))
            p.drawRoundedRect(bar, 1.5, 1.5)

        # icon + text colours blend from muted to bright / accent
        t_text = max(hv * 0.55, a)
        muted = QColor(C.TEXT_MUTED)
        bright = QColor(C.TEXT)
        text_color = QColor(
            int(muted.red() + (bright.red() - muted.red()) * t_text),
            int(muted.green() + (bright.green() - muted.green()) * t_text),
            int(muted.blue() + (bright.blue() - muted.blue()) * t_text),
        )
        accent = QColor(C.ACCENT)
        t_icon = max(a, hv * 0.35)
        icon_color = QColor(
            int(muted.red() + (accent.red() - muted.red()) * t_icon),
            int(muted.green() + (accent.green() - muted.green()) * t_icon),
            int(muted.blue() + (accent.blue() - muted.blue()) * t_icon),
        )
        pm = icons.pixmap(self._icon_name, icon_color.name(), 19)
        p.drawPixmap(15, (h - 19) // 2, pm)

        # text
        font = QFont(self.font())
        font.setPointSizeF(10.5)
        font.setWeight(QFont.DemiBold if self._active else QFont.Medium)
        p.setFont(font)
        p.setPen(text_color)
        right_pad = 34 if self._badge > 0 else 10
        text_rect = QRectF(46, 0, max(0, w - 46 - right_pad), h)
        fm = QFontMetrics(font)
        elided = fm.elidedText(self.text(), Qt.ElideRight, int(text_rect.width()))
        p.drawText(text_rect, int(Qt.AlignLeft | Qt.AlignVCenter), elided)

        # badge
        if self._badge > 0:
            label = "99+" if self._badge > 99 else str(self._badge)
            bf = QFont(self.font())
            bf.setPointSizeF(8.0)
            bf.setWeight(QFont.Bold)
            bfm = QFontMetrics(bf)
            bw = max(20, bfm.horizontalAdvance(label) + 12)
            bh = 18
            bx = w - bw - 12
            by = (h - bh) / 2.0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C.ACCENT))
            p.drawRoundedRect(QRectF(bx, by, bw, bh), bh / 2.0, bh / 2.0)
            p.setFont(bf)
            p.setPen(QColor(C.ON_ACCENT))
            p.drawText(QRectF(bx, by, bw, bh), int(Qt.AlignCenter), label)
        p.end()


class Sidebar(QWidget):
    """Painted sidebar containing the brand header and navigation."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedWidth(226)
        self.setAttribute(Qt.WA_StyledBackground, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 20, 14, 16)
        lay.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo.setAlignment(Qt.AlignCenter)
        logo.setPixmap(icons.pixmap("download", C.ACCENT, 21))
        logo.setStyleSheet(
            f"background: {qcolor(C.ACCENT, 0.16).name(QColor.HexArgb)};"
            f" border-radius: {RADIUS_MD}px;"
            f" border: 1px solid {qcolor(C.ACCENT, 0.35).name(QColor.HexArgb)};"
        )
        brand.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.brand_title = QLabel("")
        self.brand_title.setStyleSheet(f"color: {C.TEXT}; font-size: 10.5pt; font-weight: 700;")
        self.brand_tagline = QLabel("")
        self.brand_tagline.setStyleSheet(f"color: {C.TEXT_MUTED}; font-size: 8pt;")
        col.addWidget(self.brand_title)
        col.addWidget(self.brand_tagline)
        brand.addLayout(col, 1)
        lay.addLayout(brand)
        lay.addSpacing(18)

        self.buttons: dict[str, NavButton] = {}
        self._lay = lay
        self._bottom_started = False

    def add_nav(self, key: str, text: str, icon_name: str) -> NavButton:
        btn = NavButton(text, icon_name)
        self.buttons[key] = btn
        if key == "settings" and not self._bottom_started:
            self._bottom_started = True
            self._lay.addStretch(1)
            line = QWidget()
            line.setFixedHeight(1)
            line.setStyleSheet(f"background: {C.BORDER};")
            wrap = QVBoxLayout()
            wrap.setContentsMargins(6, 0, 6, 8)
            wrap.addWidget(line)
            self._lay.addLayout(wrap)
        self._lay.addWidget(btn)
        return btn

    def set_badge(self, key: str, count: int) -> None:
        btn = self.buttons.get(key)
        if btn is not None:
            btn.set_badge(count)

    def add_status_panel(self, widget: QWidget) -> None:
        """Place the inference status panel at the bottom, above Settings."""
        anchor = self.buttons.get("settings")
        if anchor is not None:
            index = self._lay.indexOf(anchor)
            if index >= 0:
                self._lay.insertWidget(index, widget)
                return
        self._lay.addWidget(widget)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, QColor(C.SIDEBAR_TOP))
        grad.setColorAt(1.0, QColor(C.BG_SIDEBAR))
        p.fillRect(self.rect(), grad)
        p.setPen(QColor(C.BORDER))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        p.end()


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, bridge: ManagerBridge):
        super().__init__()
        self.ctx = ctx
        self.bridge = bridge
        self._pages: list[QWidget] = []
        self._nav: dict[str, NavButton] = {}
        self._task_status: dict[str, str] = {}
        self._run_status: dict[str, str] = {}

        ctx.window = self
        ctx.toast = self.show_toast
        ctx.navigate = self.navigate
        self._tray = self._ensure_tray()
        self._close_handler = WindowCloseHandler(self, ctx, self._tray)

        self.setWindowTitle(ctx.tr("app.title"))
        self.setWindowIcon(icons.app_icon())
        self.resize(1320, 840)
        self.setMinimumSize(1080, 700)

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar()
        root.addWidget(self.sidebar)
        self.stack = FadeStack()
        root.addWidget(self.stack, 1)

        self.browse_page = BrowsePage(ctx)
        self.downloads_page = DownloadsPage(ctx)
        self.local_page = LocalPage(ctx)
        self.docs_page = DocsPage(ctx)
        self.settings_page = SettingsPage(ctx)
        for index, page in enumerate((
            self.browse_page, self.downloads_page, self.local_page, self.docs_page,
            self.settings_page,
        )):
            self.stack.add_page(index, page)
            self._pages.append(page)

        self.run_panel = RunStatusPanel(ctx)
        for key in NAV_ORDER:
            btn = self.sidebar.add_nav(key, ctx.tr(f"nav.{key}"), NAV_ICONS[key])
            btn.clicked.connect(lambda _checked=False, k=key: self.navigate(k))
            self._nav[key] = btn
        self.sidebar.add_status_panel(self.run_panel)

        self.toast_host = ToastHost(central)
        self.toast_host.raise_()

        bridge.event.connect(self._on_manager_event)
        ctx.i18n.languageChanged.connect(self._on_language_changed)
        self.settings_page.settingsApplied.connect(self._on_settings_applied)

        self._shortcuts: list[QShortcut] = []
        for index, key in enumerate(SHORTCUT_ORDER):
            sc = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            sc.activated.connect(lambda k=key: self.navigate(k))
            self._shortcuts.append(sc)

        self._task_status = {s.id: s.status for s in ctx.manager.snapshot()}
        self.sidebar.set_badge(
            "downloads",
            sum(1 for s in ctx.manager.snapshot() if s.status in ACTIVE_STATUSES),
        )
        initial_runs = ctx.inference.snapshot() if ctx.inference is not None else ()
        self._run_status = {r.run_id: r.status for r in initial_runs}
        self.run_panel.set_runs(initial_runs)
        self.retranslate()
        self.navigate("browse", animate=False)

    def _ensure_tray(self):
        tray = self.ctx.tray
        if tray is None:
            tray = SystemTray(self.ctx)
            self.ctx.tray = tray
        else:
            tray.refresh()
        tray.ensure_visible()
        return tray

    def show_from_tray(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def request_quit(self) -> None:
        self._close_handler.request_quit()

    # ------------------------------------------------------------- navigation
    def navigate(self, key: str, animate: bool = True) -> None:
        if key not in NAV_ORDER:
            return
        index = NAV_ORDER.index(key)
        self.stack.set_current(index, animate=animate)
        for nav_key, btn in self._nav.items():
            btn.setActive(nav_key == key, animate=animate)
        page = self._pages[index]
        handler = getattr(page, "on_show", None)
        if callable(handler):
            handler()

    # ------------------------------------------------------------------ toasts
    def show_toast(self, text: str, kind: str = "info") -> None:
        host = getattr(self, "toast_host", None)
        if host is not None:
            host.show_message(text, kind)

    # ---------------------------------------------------------- manager events
    def _on_manager_event(self, event: str, payload) -> None:
        for page in self._pages:
            handler = getattr(page, "on_manager_event", None)
            if callable(handler):
                handler(event, payload)
        if event == EVENT_INFERENCE:
            self._on_inference_event(payload)
            return
        if event not in (EVENT_TICK, EVENT_STRUCTURE):
            return
        snapshots = list(payload or [])
        active = sum(1 for s in snapshots if s.status in ACTIVE_STATUSES)
        self.sidebar.set_badge("downloads", active)
        previous = self._task_status
        current: dict[str, str] = {}
        for snap in snapshots:
            current[snap.id] = snap.status
            old = previous.get(snap.id)
            if old is not None and old != snap.status:
                if snap.status == "completed":
                    self.show_toast(self.ctx.tr("toast.done", repo=snap.repo_id), "ok")
                elif snap.status == "failed":
                    self.show_toast(self.ctx.tr("toast.failed", repo=snap.repo_id), "err")
        self._task_status = current

    def _on_inference_event(self, payload) -> None:
        snapshots = tuple(payload or ())
        self.run_panel.set_runs(snapshots)
        previous = self._run_status
        current: dict[str, str] = {}
        for snap in snapshots:
            current[snap.run_id] = snap.status
            old = previous.get(snap.run_id)
            if old is not None and old != snap.status:
                if snap.status == "completed":
                    self.show_toast(self.ctx.tr("toast.run_completed", name=snap.model_name), "ok")
                elif snap.status == "failed":
                    self.show_toast(
                        self.ctx.tr("toast.run_failed", name=snap.model_name, detail=snap.error or ""),
                        "err",
                    )
                elif snap.status == "stopped":
                    self.show_toast(self.ctx.tr("toast.run_stopped", name=snap.model_name), "info")
        self._run_status = current
        active = len(group_runs(snapshots))
        self.run_panel.setToolTip(self.ctx.tr("runpanel.count_tip", count=active))

    def _on_language_changed(self, _language: str) -> None:
        self.retranslate()

    def _on_settings_applied(self) -> None:
        if self.ctx.settings.theme != current_theme():
            apply_theme(QApplication.instance(), self.ctx.settings.theme)
            self._recreate_window()
            return
        self.local_page.on_settings_changed()
        self.browse_page._refresh_local()

    def _recreate_window(self) -> None:
        """Rebuild the UI so every custom-painted surface picks up the new theme."""
        old = self
        geometry = old.geometry()
        maximized = old.isMaximized()
        window = MainWindow(old.ctx, old.bridge)
        window.setGeometry(geometry)
        if maximized:
            window.showMaximized()
        else:
            window.show()
        window.navigate("settings", animate=False)
        old.hide()
        old.deleteLater()

    # ------------------------------------------------------------ retranslate
    def retranslate(self) -> None:
        tr = self.ctx.tr
        self.setWindowTitle(tr("app.title"))
        self.sidebar.brand_title.setText(tr("app.title"))
        self.sidebar.brand_tagline.setText(tr("app.tagline"))
        for key, btn in self._nav.items():
            btn.setText(tr(f"nav.{key}"))
            btn.update()
        for page in self._pages:
            handler = getattr(page, "retranslate", None)
            if callable(handler):
                handler()
        self.run_panel.retranslate()
        tray = self.ctx.tray
        if tray is not None:
            tray.retranslate()

    def closeEvent(self, event) -> None:
        self._close_handler.close_event(event)