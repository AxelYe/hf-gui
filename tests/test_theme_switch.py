import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QPalette  # noqa: E402
    from PySide6.QtWidgets import QApplication  # noqa: E402

    from hf_model_manager.ui.theme import C, apply_theme  # noqa: E402
    from hf_model_manager.ui.widgets import ComboBox  # noqa: E402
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
