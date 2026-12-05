from dataclasses import replace

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from proofline import ui_kit
from proofline.tray import TRAY_COLORS
from proofline.ui_kit import (
    DARK,
    LIGHT,
    apply_style,
    contrast_ratio,
    link_colour,
    link_html,
    readable_accent,
    stylesheet,
    text_on_accent,
)

LINK_HTML = '<a href="https://example.invalid/help">Help</a>'


def test_contrast_ratio_matches_wcag_extremes():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21, abs=0.01)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1)


def test_contrast_ratio_is_symmetric():
    assert contrast_ratio("#0067c0", "#f3f3f3") == pytest.approx(contrast_ratio("#f3f3f3", "#0067c0"))


@pytest.mark.parametrize("accent", ["#2e7d32", "#0078d4", "#ffd000"])
def test_accent_on_dark_window_is_lightened_then_checked(accent):
    colour = link_colour(accent, DARK)
    assert colour != "#0000ff"  # never Qt's default blue
    assert contrast_ratio(colour, DARK.window) >= ui_kit.LINK_MIN_CONTRAST


def test_accent_with_enough_contrast_is_used_on_light():
    assert link_colour("#2e7d32", LIGHT) == "#2e7d32"  # 4.62:1 on the window


def test_faint_accent_on_light_falls_back_to_theme_link():
    assert link_colour("#ffd000", LIGHT) == LIGHT.link


def test_accent_too_dark_for_dark_mode_uses_theme_link():
    # Lightening a near-black accent does not lift it far enough from the dark window.
    assert link_colour("#202020", DARK) == DARK.link


def test_the_card_background_is_checked_too():
    # Links sit on cards. This card is darker than the window: the accent passes on the window
    # (4.62:1) but not on the card (about 3.9:1), so the theme link colour is used.
    tokens = replace(LIGHT, card="#e0e0e0")
    assert contrast_ratio("#2e7d32", LIGHT.window) >= ui_kit.LINK_MIN_CONTRAST
    assert link_colour("#2e7d32", tokens) == tokens.link


def test_a_stricter_threshold_moves_the_choice(monkeypatch):
    monkeypatch.setattr(ui_kit, "LINK_MIN_CONTRAST", 10)
    assert link_colour("#2e7d32", LIGHT) == LIGHT.link


def test_link_html_adds_the_colour_to_each_anchor():
    styled = link_html(LINK_HTML, "#2e7d32")
    assert styled == '<a style="color:#2e7d32" href="https://example.invalid/help">Help</a>'


def test_link_html_replaces_an_earlier_colour_instead_of_stacking():
    once = link_html(LINK_HTML, "#2e7d32")
    again = link_html(once, "#4ed455")
    assert again == '<a style="color:#4ed455" href="https://example.invalid/help">Help</a>'
    assert link_html(again, "#4ed455") == again


def test_link_html_leaves_text_without_links_alone():
    assert link_html("<b>Plain</b> text", "#2e7d32") == "<b>Plain</b> text"


def test_applied_accent_is_what_the_link_renders_in(qtbot, monkeypatch):
    monkeypatch.setattr(ui_kit, "current_tokens", lambda: LIGHT)
    host = QWidget()
    qtbot.addWidget(host)
    label = QLabel(LINK_HTML)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    QVBoxLayout(host).addWidget(label)
    apply_style(host, "#2e7d32")
    apply_style(host, "#2e7d32")  # a second apply must not stack colours
    assert label.text().count("color:") == 1
    host.show()
    qtbot.waitExposed(host)
    image = label.grab().toImage()
    colours = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
    assert "#2e7d32" in colours and "#0000ff" not in colours


def test_label_without_links_is_not_changed(qtbot, monkeypatch):
    monkeypatch.setattr(ui_kit, "current_tokens", lambda: DARK)
    host = QWidget()
    qtbot.addWidget(host)
    label = QLabel("Just text")
    QVBoxLayout(host).addWidget(label)
    apply_style(host, "#2e7d32")
    assert label.text() == "Just text"


def test_faint_accent_renders_the_theme_link_colour(qtbot, monkeypatch):
    monkeypatch.setattr(ui_kit, "current_tokens", lambda: LIGHT)
    host = QWidget()
    qtbot.addWidget(host)
    label = QLabel(LINK_HTML)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    QVBoxLayout(host).addWidget(label)
    apply_style(host, "#ffd000")
    host.show()
    qtbot.waitExposed(host)
    image = label.grab().toImage()
    colours = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
    assert LIGHT.link in colours and "#ffd000" not in colours and "#0000ff" not in colours


def test_set_link_text_keeps_the_colour_apply_style_gave(qtbot):
    from PyQt6.QtWidgets import QLabel

    from proofline.ui_kit import link_html, set_link_text

    label = QLabel(link_html('<a href="https://a.example">A</a>', "#2e7d32"))
    qtbot.addWidget(label)
    set_link_text(label, '<a href="https://b.example">B</a>')
    assert label.text() == '<a style="color:#2e7d32" href="https://b.example">B</a>'


def test_set_link_text_on_an_unstyled_label_sets_the_text_as_given(qtbot):
    from PyQt6.QtWidgets import QLabel

    from proofline.ui_kit import set_link_text

    label = QLabel("")
    qtbot.addWidget(label)
    set_link_text(label, '<a href="https://b.example">B</a>')
    assert label.text() == '<a href="https://b.example">B</a>'


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("accent", list(TRAY_COLORS.values()), ids=list(TRAY_COLORS))
def test_text_on_every_accent_fill_reads_at_4_5_to_1(accent, tokens):
    fill = readable_accent(accent, tokens)
    assert contrast_ratio(text_on_accent(fill, tokens), fill) >= 4.5


def test_text_on_accent_keeps_the_theme_colour_when_it_passes():
    assert text_on_accent("#2e7d32", LIGHT) == "#ffffff"
    assert text_on_accent("#00838f", LIGHT) == "#ffffff"  # Teal: 4.52:1, still white
    assert text_on_accent("#ffc697", DARK) == "#000000"


def test_orange_accent_buttons_get_dark_text_in_light_mode():
    """White on Orange #ef6c00 is 3.08:1 (measured 2026-11-13)."""
    sheet = stylesheet(LIGHT, TRAY_COLORS["Orange"])
    rule = next(line for line in sheet.splitlines() if "QPushButton#accentButton {" in line)
    assert "color: #000000" in rule


def _spin_box_rule(sheet: str) -> str:
    """The style sheet block whose selector list names QSpinBox."""
    for block in sheet.split("}"):
        selectors = block.split("{")[0]
        if any(part.strip() == "QSpinBox" for part in selectors.split(",")):
            return block
    raise AssertionError("no rule names QSpinBox")


def test_double_spin_box_shares_the_spin_box_rule():
    """QDoubleSpinBox (the AI page's monthly cap) is not a QSpinBox subclass, so a QSpinBox
    selector alone left it with the native colours, unlike every other number box."""
    rule = _spin_box_rule(stylesheet(LIGHT, "#0078d4"))
    assert "QDoubleSpinBox" in [part.strip() for part in rule.split("{")[0].split(",")]


def test_spin_buttons_are_positioned_by_the_style_sheet():
    """Left to the base style, windows11 puts the buttons side by side and the text field covers
    the up button (see the click-through test below)."""
    sheet = stylesheet(LIGHT, "#0078d4")
    for button, corner in (("up-button", "top right"), ("down-button", "bottom right")):
        rule = next(block for block in sheet.split("}") if f"QSpinBox::{button}" in block)
        assert f"QDoubleSpinBox::{button}" in rule
        assert f"subcontrol-position: {corner}" in rule
        assert f"width: {ui_kit.SPIN_BUTTON_WIDTH}px" in rule


def _click_through(box, x, y):
    """Press and release at (x, y) on whatever widget is really under it, as a mouse does.

    The spin box's inner QLineEdit can cover the buttons; a click sent straight to the box would
    step the value regardless and hide that (it did, 2026-12-05: 0.5.1 shipped with the up button's
    left two thirds swallowed by the text field under the windows11 style)."""
    from PyQt6.QtCore import QEvent, QPoint, QPointF
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtWidgets import QApplication

    target = box.childAt(x, y) or box
    local = QPointF(target.mapFrom(box, QPoint(x, y)) if target is not box else QPoint(x, y))
    screen = QPointF(box.mapToGlobal(QPoint(x, y)))
    for kind, held in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                       (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
        QApplication.sendEvent(target, QMouseEvent(kind, local, screen, Qt.MouseButton.LeftButton, held,
                                                   Qt.KeyboardModifier.NoModifier))


@pytest.mark.parametrize("box_class", ["QSpinBox", "QDoubleSpinBox"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_pixel_of_each_spin_button_steps_the_value_under_every_style(qapp, monkeypatch, box_class, theme):
    from PyQt6 import QtWidgets
    from PyQt6.QtWidgets import QStyle, QStyleFactory, QStyleOptionSpinBox

    monkeypatch.setattr(ui_kit, "current_tokens", lambda: DARK if theme == "dark" else LIGHT)
    failures = []
    style_names = QStyleFactory.keys()  # a list of names (windows11, windowsvista, Windows, Fusion)
    if "windows11" not in style_names:
        pytest.skip("Qt lists the windows11 style only on Windows 11 builds; it is the case this test is for")
    for style_name in style_names:
        root = QWidget()
        box = getattr(QtWidgets, box_class)()
        style = QStyleFactory.create(style_name)
        style.setParent(box)
        box.setStyle(style)
        box.setRange(0, 100)
        box.setValue(50)
        QVBoxLayout(root).addWidget(box)
        apply_style(root, "#0078d4")
        root.show()
        qapp.processEvents()
        option = QStyleOptionSpinBox()
        box.initStyleOption(option)
        for name, control, step in (("up", QStyle.SubControl.SC_SpinBoxUp, 1),
                                    ("down", QStyle.SubControl.SC_SpinBoxDown, -1)):
            rect = box.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, control, box)
            for y in (rect.top(), rect.center().y(), rect.bottom()):
                for x in range(rect.left(), rect.right() + 1):
                    box.setValue(50)
                    _click_through(box, x, y)
                    qapp.processEvents()
                    if box.value() != 50 + step:
                        failures.append(f"{style_name} {name} ({x},{y}) under {type(box.childAt(x, y)).__name__}")
        root.close()
        root.deleteLater()
    assert not failures, f"{len(failures)} button pixels did not step the value, e.g. {failures[:5]}"
