"""Import and Export buttons of StringListEditor. Dialogs are replaced by lambdas, never opened."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QPushButton

from proofline.list_editor import (
    MAX_IMPORT_BYTES,
    StringListEditor,
    format_entries,
    parse_entries,
)

FILE_NAME = "proofline-dictionary.txt"
BOM = b"\xef\xbb\xbf"


def _editor(qtbot, **kwargs) -> StringListEditor:
    editor = StringListEditor("Words", "Add a word", file_name=FILE_NAME, **kwargs)
    qtbot.addWidget(editor)
    return editor


def _button(editor: StringListEditor, text: str) -> QPushButton:
    for button in editor.findChildren(QPushButton):
        if button.text() == text:
            return button
    raise AssertionError(f"no button named {text!r}")


def test_parse_entries_skips_blanks_comments_and_whitespace():
    text = "  alpha  \n\n# a comment\n   \n   # indented comment\nbeta gamma\r\n\tdelta\t\n"
    assert parse_entries(text) == ("alpha", "beta gamma", "delta")


def test_format_entries_round_trip():
    items = ("alpha", "beta gamma")
    text = format_entries(items)
    assert text == "alpha\nbeta gamma\n"
    assert parse_entries(text) == items


def test_export_writes_stored_values_not_labels(qtbot, tmp_path: Path):
    target = tmp_path / "out.txt"
    editor = StringListEditor("Words", "", label=lambda value: "L-" + value, file_name=FILE_NAME)
    qtbot.addWidget(editor)
    editor.set_items(("alpha", "beta"))
    editor.choose_export_path = lambda: target
    _button(editor, "Export...").click()
    assert target.read_bytes() == b"alpha\nbeta\n"
    assert editor.status_text == "Exported 2 entries."


def test_import_adds_new_entries_and_skips_duplicates(qtbot, tmp_path: Path):
    source = tmp_path / "in.txt"
    source.write_text("alpha\nBeta\nbeta\n  gamma  \n# note\n\n", encoding="utf-8")
    editor = _editor(qtbot)
    editor.add_item("Alpha")
    assert editor.import_from(source) == 2
    assert editor.items() == ("Alpha", "Beta", "gamma")
    assert editor.status_text == "Added 2 entries; 2 were already listed."


def test_import_with_no_duplicates_reports_only_the_added_count(qtbot, tmp_path: Path):
    source = tmp_path / "in.txt"
    source.write_text("one\n", encoding="utf-8")
    editor = _editor(qtbot)
    editor.import_from(source)
    assert editor.status_text == "Added 1 entry."


def test_import_emits_items_changed_once(qtbot, tmp_path: Path):
    source = tmp_path / "in.txt"
    source.write_text("one\ntwo\nthree\n", encoding="utf-8")
    editor = _editor(qtbot)
    counts: list[int] = []
    editor.items_changed.connect(lambda: counts.append(1))
    editor.import_from(source)
    assert counts == [1]


def test_import_emits_nothing_when_all_duplicate(qtbot, tmp_path: Path):
    source = tmp_path / "in.txt"
    source.write_text("Alpha\nalpha\n", encoding="utf-8")
    editor = _editor(qtbot)
    editor.add_item("alpha")
    counts: list[int] = []
    editor.items_changed.connect(lambda: counts.append(1))
    assert editor.import_from(source) == 0
    assert counts == []
    assert editor.items() == ("alpha",)


def test_import_accepts_utf8_bom(qtbot, tmp_path: Path):
    source = tmp_path / "bom.txt"
    source.write_bytes(BOM + b"alpha\nbeta\n")
    editor = _editor(qtbot)
    assert editor.import_from(source) == 2
    assert editor.items() == ("alpha", "beta")


def test_oversized_file_is_refused(qtbot, tmp_path: Path):
    source = tmp_path / "big.txt"
    source.write_bytes(b"a" * (MAX_IMPORT_BYTES + 1))
    editor = _editor(qtbot)
    assert editor.import_from(source) == 0
    assert editor.items() == ()
    assert editor.status_text.startswith("Could not read big.txt:")


def test_non_utf8_file_reports_status_without_raising(qtbot, tmp_path: Path):
    source = tmp_path / "bad.txt"
    source.write_bytes(b"\xff\xfe\xfa")
    editor = _editor(qtbot)
    assert editor.import_from(source) == 0
    assert editor.items() == ()
    assert editor.status_text.startswith("Could not read bad.txt:")


def test_missing_file_reports_status_without_raising(qtbot, tmp_path: Path):
    editor = _editor(qtbot)
    assert editor.import_from(tmp_path / "missing.txt") == 0
    assert editor.status_text.startswith("Could not read missing.txt:")


def test_failed_export_reports_status_without_raising(qtbot, tmp_path: Path):
    editor = _editor(qtbot)
    editor.add_item("alpha")
    assert editor.export_to(tmp_path / "no-such-folder" / "out.txt") is False
    assert editor.status_text.startswith("Could not write out.txt:")


def test_cancelled_dialogs_change_nothing(qtbot, tmp_path: Path):
    editor = _editor(qtbot)
    editor.add_item("alpha")
    editor.choose_import_path = lambda: None
    editor.choose_export_path = lambda: None
    _button(editor, "Import...").click()
    _button(editor, "Export...").click()
    assert editor.items() == ("alpha",)
    assert editor.status_text == ""
    assert list(tmp_path.iterdir()) == []


def test_editor_without_file_name_has_no_import_or_export_button(qtbot):
    editor = StringListEditor("Words", "Add a word")
    qtbot.addWidget(editor)
    texts = {button.text() for button in editor.findChildren(QPushButton)}
    assert "Import..." not in texts
    assert "Export..." not in texts
    assert "Remove" in texts
