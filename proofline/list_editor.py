"""Small widget for editing a list of strings (used for the exclusion lists).

With a file_name, Import and Export buttons read and write one entry per line in a UTF-8 text file.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from proofline.ui_kit import plain_tooltip

LIST_MIN_HEIGHT = 60
LIST_PREFERRED_HEIGHT = 100  # about five rows; the list still grows with the window
MAX_IMPORT_BYTES = 1_000_000
FILE_FILTER = "Text files (*.txt);;All files (*)"
IMPORT_BUTTON_TEXT = "Import..."
EXPORT_BUTTON_TEXT = "Export..."
COMMENT_PREFIX = "#"
IMPORT_ENCODING = "utf-8-sig"  # accepts an optional byte order mark
EXPORT_ENCODING = "utf-8"
LINE_END = "\n"


def parse_entries(text: str) -> tuple[str, ...]:
    """Stripped, non-empty lines of a list file. Lines starting with '#' are comments."""
    stripped = (line.strip() for line in text.splitlines())
    return tuple(entry for entry in stripped if entry and not entry.startswith(COMMENT_PREFIX))


def format_entries(items: Iterable[str]) -> str:
    """One entry per line with a trailing newline, the layout parse_entries reads back."""
    return "".join(item + LINE_END for item in items)


def _entry_count(count: int) -> str:
    if count == 1:
        return "1 entry"
    return f"{count} entries"


def _already_listed(count: int) -> str:
    if count == 1:
        return "1 was already listed"
    return f"{count} were already listed"


def _error_reason(error: Exception) -> str:
    if isinstance(error, UnicodeDecodeError):
        return "not UTF-8 text"
    return getattr(error, "strerror", None) or str(error)


class _CompactList(QListWidget):
    """QListWidget asks for ~190 px by default, which makes multi-list tabs very tall."""

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), LIST_PREFERRED_HEIGHT)


class StringListEditor(QWidget):
    """A titled list with an input box, Add, and Remove. Duplicates (ignoring case) are skipped.

    items_changed fires when the user adds or removes entries (not on set_items). label, if
    given, turns a stored value into the text shown; items() always returns the values.
    file_name, if given, adds Import and Export buttons; choose_import_path and
    choose_export_path decide the file (None means cancelled).
    """

    items_changed = pyqtSignal()

    def __init__(
        self,
        title: str,
        placeholder: str,
        label: Callable[[str], str] | None = None,
        *,
        file_name: str = "",
    ) -> None:
        super().__init__()
        self._label = label or (lambda value: value)
        self._file_name = file_name
        self._status_text = ""
        self._list = _CompactList()
        self._list.setMinimumHeight(LIST_MIN_HEIGHT)
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._input = QLineEdit()
        self._input.setPlaceholderText(placeholder)
        self._input.returnPressed.connect(self._add_from_input)
        add_button = QPushButton("Add")
        add_button.clicked.connect(self._add_from_input)
        self._remove_button = QPushButton("Remove")
        self._remove_button.clicked.connect(self._remove_selected)
        self._remove_button.setEnabled(False)
        self._list.itemSelectionChanged.connect(
            lambda: self._remove_button.setEnabled(bool(self._list.selectedItems()))
        )
        self.choose_import_path: Callable[[], Path | None] = self._ask_import_path
        self.choose_export_path: Callable[[], Path | None] = self._ask_export_path

        row = QHBoxLayout()
        row.addWidget(self._input, stretch=1)
        row.addWidget(add_button)
        row.addWidget(self._remove_button)
        if file_name:
            self._add_file_buttons(row)

        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.PlainText)  # shows file names and OS error text
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if title:
            layout.addWidget(QLabel(title))
        layout.addWidget(self._list)
        layout.addLayout(row)
        layout.addWidget(self._status)
        self._status.setVisible(False)

    def items(self) -> tuple[str, ...]:
        return tuple(self._list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self._list.count()))

    def set_items(self, items: tuple[str, ...]) -> None:
        self._list.clear()
        for value in items:
            self._append(value)

    def set_label(self, label: Callable[[str], str]) -> None:
        """Change how values are shown (e.g. when the names they map to changed)."""
        self._label = label
        self.set_items(self.items())

    @property
    def status_text(self) -> str:
        """The last message shown under the buttons; empty until an import or export ran."""
        return self._status_text

    def import_from(self, path: Path) -> int:
        """Add the entries of a list file. Returns how many were added; bad files are reported."""
        try:
            if path.stat().st_size > MAX_IMPORT_BYTES:
                self._show_status(f"Could not read {path.name}: file is larger than {MAX_IMPORT_BYTES} bytes")
                return 0
            text = path.read_text(encoding=IMPORT_ENCODING)
        except (OSError, UnicodeDecodeError) as error:
            self._show_status(f"Could not read {path.name}: {_error_reason(error)}")
            return 0
        known = {item.casefold() for item in self.items()}
        fresh: list[str] = []
        skipped = 0
        for entry in parse_entries(text):
            key = entry.casefold()
            if key in known:
                skipped += 1
            else:
                known.add(key)
                fresh.append(entry)
        for entry in fresh:
            self._append(entry)
        if fresh:
            self.items_changed.emit()
        added = f"Added {_entry_count(len(fresh))}"
        self._show_status(f"{added}; {_already_listed(skipped)}." if skipped else f"{added}.")
        return len(fresh)

    def export_to(self, path: Path) -> bool:
        """Write the stored values, one per line. Returns False and reports the error on failure."""
        items = self.items()
        try:
            path.write_text(format_entries(items), encoding=EXPORT_ENCODING, newline=LINE_END)
        except OSError as error:
            self._show_status(f"Could not write {path.name}: {_error_reason(error)}")
            return False
        self._show_status(f"Exported {_entry_count(len(items))}.")
        return True

    def _add_file_buttons(self, row: QHBoxLayout) -> None:
        import_button = QPushButton(IMPORT_BUTTON_TEXT)
        import_button.clicked.connect(self._import_clicked)
        export_button = QPushButton(EXPORT_BUTTON_TEXT)
        export_button.clicked.connect(self._export_clicked)
        row.addWidget(import_button)
        row.addWidget(export_button)

    def _ask_import_path(self) -> Path | None:
        name, _ = QFileDialog.getOpenFileName(self, "Import list", "", FILE_FILTER)
        return Path(name) if name else None

    def _ask_export_path(self) -> Path | None:
        name, _ = QFileDialog.getSaveFileName(self, "Export list", self._file_name, FILE_FILTER)
        return Path(name) if name else None

    def _import_clicked(self) -> None:
        path = self.choose_import_path()
        if path is not None:
            self.import_from(path)

    def _export_clicked(self) -> None:
        path = self.choose_export_path()
        if path is not None:
            self.export_to(path)

    def _show_status(self, text: str) -> None:
        self._status_text = text
        self._status.setText(text)
        self._status.setVisible(True)

    def _append(self, value: str) -> None:
        item = QListWidgetItem(self._label(value))
        item.setData(Qt.ItemDataRole.UserRole, value)
        item.setToolTip(plain_tooltip(value))
        self._list.addItem(item)

    def add_item(self, text: str) -> bool:
        """Add a stripped, non-empty, not-yet-listed entry. Returns whether it was added."""
        entry = text.strip()
        if not entry or entry.casefold() in {item.casefold() for item in self.items()}:
            return False
        self._append(entry)
        self.items_changed.emit()
        return True

    def _add_from_input(self) -> None:
        if self.add_item(self._input.text()):
            self._input.clear()
        self._input.setFocus(Qt.FocusReason.OtherFocusReason)

    def _remove_selected(self) -> None:
        selected = self._list.selectedItems()
        for item in selected:
            self._list.takeItem(self._list.row(item))
        if selected:
            self.items_changed.emit()
