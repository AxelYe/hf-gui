import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QPoint  # noqa: E402
    from PySide6.QtGui import QColor, QPalette  # noqa: E402
    from PySide6.QtWidgets import QApplication, QToolTip, QWidget  # noqa: E402

    from hf_model_manager.ui.pages.common import ScrollColumn  # noqa: E402
    from hf_model_manager.ui.theme import (  # noqa: E402
        C, DARK_TOKENS, LIGHT_TOKENS, RADIUS_LG, RADIUS_MD, RADIUS_PILL,
        RADIUS_SM, RADIUS_XS, apply_theme, button_fg_color, button_icon_color,
    )
    from hf_model_manager.ui.widgets import (  # noqa: E402
        ActionMenu, ComboBox, IconButton, Toast, make_button,
    )
except ImportError as exc:  # Missing Qt system libraries on a headless host.
    pytest.skip(f"PySide6 is not usable: {exc}", allow_module_level=True)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _hex(palette: QPalette, role: QPalette.ColorRole) -> str:
    return palette.color(role).name().upper()


def test_combo_popup_palette_follows_runtime_theme_switch(app):
    # Switching at runtime used to leave combo popups (native top-level windows)
    # with an all-black palette, making the items unreadable.
    apply_theme(app, "dark")
    apply_theme(app, "light")
    combo = ComboBox()
    combo.addItems(["alpha", "beta"])
    combo.resize(200, 40)
    combo.show()
    combo.showPopup()
    try:
        view = combo.view()
        assert _hex(view.palette(), QPalette.Base) == C.SURFACE_2.upper()
        assert _hex(view.palette(), QPalette.Text) == C.TEXT.upper()
        combo.setEditable(True)
        assert _hex(combo.palette(), QPalette.PlaceholderText) == C.TEXT_FAINT.upper()
        container = view.window()
        assert container is not combo
        assert _hex(container.palette(), QPalette.Window) == C.SURFACE_2.upper()
        # The native popup window is clipped to rounded corners.
        assert not container.mask().isEmpty()
    finally:
        combo.hidePopup()
        combo.close()

    apply_theme(app, "dark")


def test_combo_popup_palette_dark_theme(app):
    apply_theme(app, "dark")
    combo = ComboBox()
    combo.addItems(["alpha"])
    combo.show()
    combo.showPopup()
    try:
        view = combo.view()
        assert _hex(view.palette(), QPalette.Base) == C.SURFACE_2.upper()
        assert _hex(view.palette(), QPalette.Text) == C.TEXT.upper()
    finally:
        combo.hidePopup()
        combo.close()
        apply_theme(app, "dark")


def test_tooltip_palette_ignores_transparent_target_palette(app):
    # Flat/transparent-styled widgets carry a black Window colour; Qt builds
    # the tooltip palette from the target widget, so tooltips used to render
    # dark even in the light theme.
    apply_theme(app, "light")
    button = IconButton("folder-open", "打开模型目录")
    button.move(40, 40)
    button.show()
    app.processEvents()
    try:
        QToolTip.showText(button.mapToGlobal(QPoint(10, button.height())), button.toolTip(), button)
        app.processEvents()
        tips = [w for w in QApplication.topLevelWidgets() if w.metaObject().className() == "QTipLabel"]
        if not tips:
            pytest.skip("QToolTip is not available on this platform")
        tip = tips[0]
        assert _hex(tip.palette(), QPalette.Window) == C.SURFACE_3.upper()
        assert _hex(tip.palette(), QPalette.Base) == C.SURFACE_3.upper()
        assert _hex(tip.palette(), QPalette.Text) == C.TEXT.upper()
    finally:
        QToolTip.hideText()
        button.close()
        apply_theme(app, "dark")


def _assert_icon_color(button, expected: str) -> None:
    """Every opaque icon pixel must be the expected colour (small AA tolerance)."""
    target = QColor(expected)
    image = button.icon().pixmap(button.iconSize()).toImage()
    diffs: list[int] = []
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() >= 200:
                diffs.append(max(
                    abs(color.red() - target.red()),
                    abs(color.green() - target.green()),
                    abs(color.blue() - target.blue()),
                ))
    assert diffs, "icon rendered no opaque pixels"
    assert max(diffs) <= 16, f"icon is not {target.name()} (max channel diff {max(diffs)})"


def test_theme_tokens_and_radius_scale_are_paired():
    assert set(DARK_TOKENS) == set(LIGHT_TOKENS)
    assert RADIUS_XS < RADIUS_SM < RADIUS_MD < RADIUS_LG < RADIUS_PILL


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_toast_uses_rounded_rectangle_instead_of_pill(app, theme_name):
    apply_theme(app, theme_name)
    host = QWidget()
    host.resize(360, 120)
    toast = Toast(host, "这是一条消息提示", "info")
    toast._effect.setOpacity(1.0)
    toast.show()
    app.processEvents()
    try:
        image = toast.grab().toImage()
        # A pill with radius 22 on a 44px-high toast clips the diagonal corner
        # transparent; RADIUS_LG (14) keeps this point inside the rounded rect.
        assert image.pixelColor(5, 5).alpha() > 0
        assert image.pixelColor(0, 0).alpha() == 0
    finally:
        toast.close()
        host.close()
        apply_theme(app, "dark")


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_make_button_icon_and_text_share_theme_role(app, theme_name):
    apply_theme(app, theme_name)
    try:
        for variant in ("primary", "secondary", "ghost", "danger"):
            button = make_button("操作", variant, "play", small=False)
            button.show()
            app.processEvents()
            try:
                _assert_icon_color(button, button_icon_color(variant))
                _assert_icon_color(button, button_fg_color(variant))
                text_color = button.palette().color(QPalette.ColorRole.ButtonText).name().upper()
                assert text_color == QColor(button_fg_color(variant)).name().upper(), variant
            finally:
                button.close()
        # The danger action must use the error colour for the icon, not white.
        danger = make_button("停止", "danger", "stop", small=False)
        danger.show()
        app.processEvents()
        try:
            _assert_icon_color(danger, C.ERR)
            assert C.ERR.upper() != "#FFFFFF"
        finally:
            danger.close()
    finally:
        apply_theme(app, "dark")


def test_button_and_icon_button_icons_refresh_on_theme_switch(app):
    apply_theme(app, "dark")
    button = make_button("目录", "secondary", "folder", small=False)
    icon_button = IconButton("folder-open", "目录")
    button.show()
    icon_button.show()
    app.processEvents()
    try:
        _assert_icon_color(button, DARK_TOKENS["TEXT"])
        _assert_icon_color(icon_button, DARK_TOKENS["TEXT_MUTED"])

        apply_theme(app, "light")
        app.processEvents()
        _assert_icon_color(button, LIGHT_TOKENS["TEXT"])
        _assert_icon_color(icon_button, LIGHT_TOKENS["TEXT_MUTED"])
        _assert_icon_color(button, C.TEXT)
        assert button.palette().color(QPalette.ColorRole.ButtonText).name().upper() == C.TEXT.upper()

        # Restore the icon through the enabled-state path as well.
        button.setEnabled(False)
        app.processEvents()
        _assert_icon_color(button, LIGHT_TOKENS["TEXT_FAINT"])
    finally:
        button.close()
        icon_button.close()
        apply_theme(app, "dark")


def test_primary_button_keeps_accent_background_inside_scroll_column(app):
    # Regression: ScrollColumn used to call setStyleSheet("background: transparent;")
    # on its content widget, which cascaded into every descendant button and wiped
    # out their variant backgrounds on LocalPage and the details dialogs.
    apply_theme(app, "light")
    scroll = ScrollColumn()
    scroll.resize(420, 220)
    button = make_button("运行模型", "primary", "play", small=False)
    scroll.body.addWidget(button)
    scroll.show()
    app.processEvents()
    try:
        assert scroll._content.styleSheet() == ""
        assert scroll._content.autoFillBackground() is False
        image = button.grab().toImage()
        assert image.width() > 20 and image.height() > 10
        color = image.pixelColor(6, image.height() // 2)
        assert color.alpha() == 255
        assert color.blue() - color.red() > 30, color.name()
    finally:
        scroll.close()
        apply_theme(app, "dark")


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_action_menu_paints_explicit_border_in_both_themes(app, theme_name):
    # Regression: the folded-actions menu merged into the card because native
    # QMenu popups did not reliably paint their QSS border. ActionMenu now
    # draws the outline itself, even if a stylesheet removes the QMenu border.
    apply_theme(app, theme_name)
    menu = ActionMenu()
    menu.setStyleSheet("QMenu { border: 0px; }")
    menu.addAction("Open folder")
    menu.addAction("Copy path")
    menu.show()
    app.processEvents()
    try:
        image = menu.grab().toImage()
        width, height = image.width(), image.height()
        expected = QColor(C.BORDER_LIGHT)
        samples = [
            image.pixelColor(0, height // 2),
            image.pixelColor(width - 1, height // 2),
            image.pixelColor(width // 2, 0),
            image.pixelColor(width // 2, height - 1),
        ]
        for color in samples:
            assert color.alpha() == 255
            assert abs(color.red() - expected.red()) <= 8, color.name()
            assert abs(color.green() - expected.green()) <= 8, color.name()
            assert abs(color.blue() - expected.blue()) <= 8, color.name()
    finally:
        menu.close()
        apply_theme(app, "dark")
