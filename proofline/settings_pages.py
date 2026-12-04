"""The pages of the Settings window.

Each page loads its controls from a Config and emits `changed(dict)` with only the
fields the user just changed; the window saves them immediately. Loading never emits.
The server URL and shortcuts are the exceptions: they apply with an explicit button
so a half-typed value never takes effect.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from proofline import __version__
from proofline.config import (
    DEFAULT_DISABLED_APPS,
    DEFAULT_DISABLED_WINDOWS,
    DEFAULT_SERVER_URL,
    ENGLISH_VARIANTS,
    FAILURES_BEFORE_ALERT_RANGE,
    IS_PORTABLE,
    LANGUAGES,
    MIN_WORDS_RANGE,
    SERVER_TIMEOUT_RANGE,
    Config,
    ConfigError,
    is_insecure_remote,
    normalize_server_url,
    rule_label,
)
from proofline.diagnostics import build_report, clear_logs
from proofline.dictionary import ignore_entry_label
from proofline.hotkeys import HotkeyError, display_hotkey, parse_hotkey
from proofline.list_editor import StringListEditor
from proofline.server_test import ServerStatus, StatusLevel, run_server_test
from proofline.settings_widgets import (
    CATEGORIES_URL,
    CategoryChecklist,
    HotkeyRecorder,
    ServerStatusLabel,
    custom_field_label,
    rule_browser_url,
    running_app_button,
)
from proofline.tray import TRAY_COLORS
from proofline.ui_kit import (
    ExpanderCard,
    InfoBar,
    SettingCard,
    ToggleSwitch,
    set_link_text,
)
from proofline.update_check import RELEASES_PAGE_URL, VersionInfo
from proofline.workers import run_in_background

log = logging.getLogger(__name__)

URL_WIDTH = 260
COMBO_WIDTH = 190
SWATCH_PX = 14
DELAY_CHOICES_MS = (500, 1000, 1500, 2000, 3000, 5000)
DICTIONARY_FILE_NAME = "proofline-dictionary.txt"  # suggested name for Export
RULES_FILE_NAME = "proofline-turned-off-rules.txt"
IGNORES_FILE_NAME = "proofline-ignored-issues.txt"
RESET_RULES_TEXT = "Reset to defaults"
RESET_RULES_QUESTION = (
    "Turn every rule and category back on and turn picky mode off? Your personal dictionary and "
    "ignored issues are kept."
)
THEME_CHOICES = (("Follow Windows", "auto"), ("Light", "light"), ("Dark", "dark"))
HOTKEY_FIELDS = (
    ("hotkey_toggle", "Pause or resume checking"),
    ("hotkey_check_now", "Check the current field now"),
    ("hotkey_fix_first", "Apply the first suggestion"),
    ("hotkey_ai_rephrase", "AI Rephrase the sentence at the caret"),
)
HOTKEY_DESCRIPTIONS = {"hotkey_ai_rephrase": "Needs AI turned on in Settings, AI"}
HELP_URL = "https://github.com/PiratesIRC/Proofline/blob/main/docs/TROUBLESHOOTING.md"
CHANGELOG_URL = "https://github.com/PiratesIRC/Proofline/blob/main/CHANGELOG.md"
INSECURE_TITLE = "Unencrypted connection."
INSECURE_MESSAGE = (
    "This server uses http:// on another computer, so what you type travels over the "
    "network unencrypted. Use https:// if the server supports it."
)
RULES_LINK_TEXT = "Browse LanguageTool's rules (ids and what they check)"
CATEGORIES_LINK_TEXT = "List of LanguageTool categories"
SERVER_DESCRIPTION = "Where your text is checked"
UNDERLINE_DESCRIPTION = "Wavy lines under flagged words, in apps that report where the words are"
LANGUAGETOOL_URL = "https://languagetool.org"
UPDATES_DESCRIPTION = "Asks GitHub once a day whether a newer Proofline release exists. Sends none of your text."
UPDATES_OFF_TEXT = "Update checks are off"
CHECKING_UPDATES_TEXT = "Checking for updates…"
QUOTED_DESCRIPTION = ("In a reply or forward, check only what you write, not the earlier messages under it "
                      "(found by their From and Sent lines or an \"On ... wrote:\" line)")
RELEASE_TITLE ="What's new in {version}"
RELEASE_NO_NOTES_TEXT = "This release has no notes."
RELEASE_DOWNLOAD_TEXT = "Download this release"
RELEASE_KEYWORDS = "update version release download what's new notes"
SHARE_USAGE_DESCRIPTION = (
    "Sends the number of corrections and AI changes you applied, with random ids for this install, "
    "to the author's counter at plugin-stats.dpas.workers.dev, at most once an hour, for the Active "
    "Installs, Corrections Applied and AI Rephrases badges. No text you type is sent. Turning this off deletes this install's "
    "figures from the server."
)
ATTRIBUTION_TEXT = (
    "Checking is done by the LanguageTool server you choose. Proofline is an independent "
    "project, not made by or affiliated with LanguageTooler GmbH."
)


class Page(QWidget):
    changed = pyqtSignal(dict)
    title = ""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[QWidget] = []
        self._loading = False
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(4)
        heading = QLabel(self.title)
        heading.setObjectName("pageTitle")
        self._layout.addWidget(heading)

    def load(self, config: Config) -> None:
        self._loading = True
        try:
            self._load(config)
        finally:
            self._loading = False

    def filter(self, query: str) -> bool:
        """Show only cards matching query ('' shows all); True if any card matches."""
        any_match = False
        for card in self.cards:
            match = not query or card.matches(query)
            card.setVisible(match)
            any_match = any_match or match
        return any_match

    def _load(self, config: Config) -> None:
        raise NotImplementedError

    def _emit(self, **changes: object) -> None:
        if not self._loading:
            self.changed.emit(changes)

    def _group(self, text: str) -> None:
        label = QLabel(text)
        label.setObjectName("groupTitle")
        self._layout.addWidget(label)

    def _card(self, card: QWidget) -> QWidget:
        self.cards.append(card)
        self._layout.addWidget(card)
        return card

    def _finish(self) -> None:
        self._layout.addStretch()


def _accent_button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("accentButton")
    return button


def _switch(name: str, handler: Callable[[bool], None]) -> ToggleSwitch:
    switch = ToggleSwitch(name)
    switch.toggled.connect(handler)
    return switch


def _spin_box(value_range: tuple[int, int], suffix: str, handler: Callable[[int], None]) -> QSpinBox:
    box = QSpinBox()
    box.setRange(*value_range)
    box.setSuffix(suffix)
    box.valueChanged.connect(handler)
    return box


def _link_label(url: str, text: str) -> QLabel:
    """A plain link that opens in the default browser."""
    label = QLabel(f'<a href="{url}">{text}</a>')
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setOpenExternalLinks(True)
    return label


def _set_combo_data(combo: QComboBox, value: object, label: str) -> None:
    index = combo.findData(value)
    if index < 0:
        combo.addItem(label, value)
        index = combo.count() - 1
    combo.setCurrentIndex(index)


class GeneralPage(Page):
    title = "General"
    server_save_requested = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._test_generation = 0
        self._url = QLineEdit()
        self._url.setPlaceholderText(DEFAULT_SERVER_URL)
        self._url.setMinimumWidth(URL_WIDTH)
        self._url.textChanged.connect(self._on_url_edited)
        self._test_button = QPushButton("Test")
        self._test_button.clicked.connect(self.test_connection)
        self._save_button = _accent_button("Save")
        self._save_button.clicked.connect(lambda: self.server_save_requested.emit(self._url.text()))
        self._language = QComboBox()
        self._language.setMinimumWidth(COMBO_WIDTH)
        for code, name in LANGUAGES.items():
            self._language.addItem(name, code)
        self._language.currentIndexChanged.connect(self._on_language_changed)
        self._variant = QComboBox()
        self._variant.setMinimumWidth(COMBO_WIDTH)
        for code, name in ENGLISH_VARIANTS.items():
            self._variant.addItem(name, code)
        self._variant.currentIndexChanged.connect(lambda: self._emit(english_variant=self._variant.currentData()))
        self._autostart = _switch("Start when I sign in to Windows", lambda on: self._emit(start_with_windows=on))
        self._timeout = _spin_box(SERVER_TIMEOUT_RANGE, " seconds", lambda v: self._emit(server_timeout_s=v))
        self._failures = _spin_box(FAILURES_BEFORE_ALERT_RANGE, "", self._on_failures_changed)
        self._saved_url = ""

        self._group("Server")
        self._server_card = self._card(
            SettingCard("LanguageTool server", SERVER_DESCRIPTION,
                        self._url, self._test_button, self._save_button, keywords="url connection http test")
        )
        self.status_label = ServerStatusLabel()
        self._layout.addWidget(self.status_label)
        self.insecure_bar = InfoBar("warning", INSECURE_TITLE, INSECURE_MESSAGE)
        self._layout.addWidget(self.insecure_bar)
        self._card(SettingCard("Wait for the server to answer for",
                               "A check that gets no answer in this time counts as failed",
                               self._timeout, keywords="timeout connection slow"))
        self._card(SettingCard("Show the server as unreachable after",
                               "Failed checks in a row before the tray icon turns red and a notification appears",
                               self._failures, keywords="timeout alert notification failures offline"))
        self._group("Language and startup")
        self._card(SettingCard("Language", "Auto-detect works for most text", self._language, keywords="english"))
        self._card(SettingCard("English spelling when auto-detecting",
                               "Which spelling counts as correct, such as colour or color",
                               self._variant, keywords="british american uk us canadian australian variant"))
        self._card(SettingCard("Start when I sign in to Windows", "", self._autostart, keywords="startup boot"))
        self._finish()

    def _load(self, config: Config) -> None:
        self._saved_url = config.server_url
        self._url.setText(config.server_url)
        _set_combo_data(self._language, config.language, config.language)
        _set_combo_data(self._variant, config.english_variant, config.english_variant)
        self._variant.setEnabled(config.language == "auto")
        self._autostart.setChecked(config.start_with_windows)
        self._timeout.setValue(config.server_timeout_s)
        self._failures.setValue(config.server_failures_before_alert)
        self._sync_failures_suffix(config.server_failures_before_alert)

    def _on_language_changed(self) -> None:
        language = self._language.currentData()
        self._variant.setEnabled(language == "auto")  # the server uses the variant only with auto
        self._emit(language=language)

    def _on_failures_changed(self, value: int) -> None:
        self._sync_failures_suffix(value)
        self._emit(server_failures_before_alert=value)

    def _sync_failures_suffix(self, value: int) -> None:
        self._failures.setSuffix(" failed check" if value == 1 else " failed checks")

    @property
    def url_text(self) -> str:
        return self._url.text()

    def _on_url_edited(self, text: str) -> None:
        self._test_generation += 1  # any running test no longer matches the field
        self._test_button.setEnabled(True)
        try:
            insecure = is_insecure_remote(normalize_server_url(text))
        except ConfigError:
            insecure = False
        self.insecure_bar.setVisible(insecure)
        self._save_button.setEnabled(text.strip() != self._saved_url)
        self.status_label.hide()  # the last result was for another address

    def test_connection(self) -> None:
        """Check the test sentence against the address in the box; the result shows in status_label."""
        self._test_generation += 1
        generation = self._test_generation
        url_text, language = self._url.text(), self._language.currentData()
        self._test_button.setEnabled(False)
        self.status_label.show_testing()
        run_in_background(
            lambda: run_server_test(url_text, language),
            lambda result: self._on_test_done(generation, result),
            lambda exc: self._on_test_done(generation, ServerStatus(StatusLevel.UNREACHABLE, "Test failed", str(exc))),
        )

    def _on_test_done(self, generation: int, result: ServerStatus) -> None:
        if generation != self._test_generation:
            log.debug("Discarding stale connection-test result")
            return
        self._test_button.setEnabled(True)
        self.show_test_result(result)

    def show_test_result(self, result: ServerStatus) -> None:
        self.status_label.show_result(result)


class CheckingPage(Page):
    title = "Checking"

    def __init__(self) -> None:
        super().__init__()
        self._delay = QComboBox()
        self._delay.setMinimumWidth(COMBO_WIDTH)
        for ms in DELAY_CHOICES_MS:
            self._delay.addItem(_seconds(ms), ms)
        self._delay.currentIndexChanged.connect(lambda: self._emit(debounce_ms=self._delay.currentData()))
        self._min_words = QSpinBox()
        self._min_words.setRange(*MIN_WORDS_RANGE)
        self._min_words.valueChanged.connect(self._sync_words_suffix)
        self._min_words.valueChanged.connect(lambda value: self._emit(min_words=value))
        self._picky = _switch("Picky mode", lambda on: self._emit(picky=on))
        self._hidden = _switch("Flag hidden characters", lambda on: self._emit(flag_hidden_characters=on))
        self._quoted = _switch("Skip quoted email text", lambda on: self._emit(skip_quoted_replies=on))
        self._words = StringListEditor("", "e.g. Dispatcharr", file_name=DICTIONARY_FILE_NAME)
        self._words.items_changed.connect(lambda: self._emit(personal_dictionary=self._words.items()))
        self._rules = StringListEditor("Turned-off rules", "Rule id, e.g. WHITESPACE_RULE",
                                       file_name=RULES_FILE_NAME)
        self._rules.items_changed.connect(lambda: self._emit(disabled_rules=self._rules.items()))
        self._ignores = StringListEditor("", "RULE_ID|flagged text", label=ignore_entry_label,
                                         file_name=IGNORES_FILE_NAME)
        self._ignores.items_changed.connect(lambda: self._emit(ignored_matches=self._ignores.items()))
        self._categories = CategoryChecklist()
        self._categories.changed.connect(lambda: self._emit(disabled_categories=self._categories.disabled()))

        self._group("When to check")
        self._card(SettingCard("Check after I stop typing for", "", self._delay, keywords="delay pause debounce"))
        self._min_words_card = SettingCard("Only check text with at least", "", self._min_words,
                                           keywords="minimum words length")
        self._card(self._min_words_card)
        self._card(SettingCard("Skip quoted email text", QUOTED_DESCRIPTION, self._quoted,
                               keywords="reply forward conversation thread outlook thunderbird gmail mail quote"))
        self._group("Suggestions")
        self._card(SettingCard("Picky mode", "Also suggest style and punctuation improvements",
                               self._picky, keywords="strict style"))
        self._card(SettingCard("Flag hidden characters",
                               "Invisible characters such as zero-width spaces, and unusual spaces",
                               self._hidden, keywords="invisible zero width unicode space"))
        self._dictionary = self._card(ExpanderCard("Personal dictionary", "Words never flagged as misspelled",
                                                   keywords="spelling words ignore"))
        self._dictionary.body_layout.addWidget(self._words)
        self._ignores_card = self._card(ExpanderCard("Ignored issues", "Hidden with Ignore in the issues list",
                                                     keywords="ignore ignored hidden skip"))
        self._ignores_card.body_layout.addWidget(self._ignores)
        self._rules_card = self._card(ExpanderCard("Turned-off rules and categories",
                                                   "Rules can also be turned off from the issues popup",
                                                   keywords="rules categories disable"))
        self.rules_link = _link_label(rule_browser_url("auto"), RULES_LINK_TEXT)
        self.categories_link = _link_label(CATEGORIES_URL, CATEGORIES_LINK_TEXT)
        for widget in (self._rules, self.rules_link, QLabel("Turned-off categories"), self._categories,
                       self.categories_link):
            self._rules_card.body_layout.addWidget(widget)
        self._reset_rules = QPushButton(RESET_RULES_TEXT)
        self._reset_rules.clicked.connect(self.reset_rules)
        self._rules_card.body_layout.addWidget(self._reset_rules, alignment=Qt.AlignmentFlag.AlignLeft)
        self._finish()

    def _load(self, config: Config) -> None:
        _set_combo_data(self._delay, config.debounce_ms, _seconds(config.debounce_ms))
        self._min_words.setValue(config.min_words)
        shortcut = config.hotkey_check_now
        self._min_words_card.set_description(
            f"{display_hotkey(shortcut)} checks any text right away" if shortcut else "")
        self._picky.setChecked(config.picky)
        self._hidden.setChecked(config.flag_hidden_characters)
        self._quoted.setChecked(config.skip_quoted_replies)
        self._words.set_items(config.personal_dictionary)
        self._rules.set_label(lambda rule_id: rule_label(config, rule_id))
        set_link_text(self.rules_link, f'<a href="{rule_browser_url(config.language)}">{RULES_LINK_TEXT}</a>')
        self._rules.set_items(config.disabled_rules)
        self._categories.set_disabled(config.disabled_categories)
        self._reset_rules.setEnabled(bool(config.disabled_rules or config.disabled_categories or config.picky))
        self._ignores.set_items(config.ignored_matches)
        self._ignores_card.set_summary(_count(len(config.ignored_matches), "issue"))
        self._dictionary.set_summary(_count(len(config.personal_dictionary), "word"))
        self._rules_card.set_summary(
            f"{_count(len(config.disabled_rules), 'rule')} · {_count(len(config.disabled_categories), 'category')}"
        )


    def reset_rules(self) -> None:
        """Turn every rule and category back on and picky mode off, the settings of a new install."""
        if not self.confirm_reset_rules():
            return
        self._emit(disabled_rules=(), rule_labels=(), disabled_categories=(), picky=False)

    def confirm_reset_rules(self) -> bool:
        answer = QMessageBox.question(
            self, RESET_RULES_TEXT, RESET_RULES_QUESTION,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _sync_words_suffix(self, value: int) -> None:
        self._min_words.setSuffix(" word" if value == 1 else " words")


class AppsPage(Page):
    title = "Apps & fields"
    pick_field_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        pick = _accent_button("Add a text field…")
        pick.clicked.connect(self.pick_field_requested.emit)
        self._card(SettingCard("Add a text field", "Click any text box to see why it is or isn’t checked, and turn it on",
                               pick, keywords="picker custom diagnose"))
        self._group("Don’t check in")
        self._lists: dict[str, tuple[ExpanderCard, StringListEditor, str]] = {}
        apps = self._list_card("disabled_apps", "Apps", "Password managers, terminals, remote desktops and code editors",
                               "e.g. KeePass.exe", "app", "exclude exclusions")
        recommended = QPushButton("Add recommended exclusions")
        recommended.clicked.connect(self._add_recommended)
        apps.body_layout.addWidget(running_app_button(self._lists["disabled_apps"][1].add_item))
        apps.body_layout.addWidget(recommended)
        self._list_card("disabled_windows", "Window titles containing", "Sign-in, password and remote desktop windows",
                        "e.g. Remote Desktop", "title", "exclude exclusions login")
        self._group("Always check")
        always = self._list_card("always_check_apps", "Apps", "Checked even if an exclusion matches", "e.g. erp.exe",
                                 "app", "always include")
        always.body_layout.addWidget(running_app_button(self._lists["always_check_apps"][1].add_item))
        self._list_card("custom_fields", "Custom text fields", "Added with “Add a text field…”",
                        "Advanced: app.exe|ControlType|ClassName", "field", "custom signature",
                        label=custom_field_label)
        self._finish()

    def _list_card(self, field: str, title: str, description: str, placeholder: str, noun: str,
                   keywords: str, label: Callable[[str], str] | None = None) -> ExpanderCard:
        card = self._card(ExpanderCard(title, description, keywords=keywords))
        editor = StringListEditor("", placeholder, label=label)
        editor.items_changed.connect(lambda: self._emit(**{field: editor.items()}))
        card.body_layout.addWidget(editor)
        self._lists[field] = (card, editor, noun)
        return card

    def _load(self, config: Config) -> None:
        for field, (card, editor, noun) in self._lists.items():
            values = getattr(config, field)
            editor.set_items(values)
            card.set_summary(_count(len(values), noun))

    def _add_recommended(self) -> None:
        _card, apps, _noun = self._lists["disabled_apps"]
        _card, windows, _noun = self._lists["disabled_windows"]
        for editor, defaults in ((apps, DEFAULT_DISABLED_APPS), (windows, DEFAULT_DISABLED_WINDOWS)):
            for value in defaults:
                editor.add_item(value)


class AppearancePage(Page):
    title = "Appearance"

    def __init__(self) -> None:
        super().__init__()
        self._theme = QComboBox()
        self._theme.setMinimumWidth(COMBO_WIDTH)
        for label, value in THEME_CHOICES:
            self._theme.addItem(label, value)
        self._theme.currentIndexChanged.connect(lambda: self._emit(theme=self._theme.currentData()))
        self._tray_color = QComboBox()
        self._tray_color.setMinimumWidth(COMBO_WIDTH)
        for name, color in TRAY_COLORS.items():
            self._tray_color.addItem(_swatch(color), name, color)
        self._tray_color.currentIndexChanged.connect(lambda: self._emit(tray_color=self._tray_color.currentData()))
        self._badge = _switch("Show the badge in every text field", lambda on: self._emit(badge_always_visible=on))
        self._underlines = _switch("Underline issues in the text", lambda on: self._emit(show_underlines=on))
        self._reset_badges = QPushButton("Reset all")
        self._reset_badges.clicked.connect(lambda: self._emit(badge_positions=()))

        self._card(SettingCard("Theme", "Light, dark, or the same as Windows", self._theme, keywords="dark light mode"))
        self._card(SettingCard("Accent and tray icon colour", "", self._tray_color, keywords="color colour tray"))
        self._card(SettingCard("Show the badge in every text field", "When off, it appears only when there are issues",
                               self._badge, keywords="badge icon"))
        self._card(SettingCard("Badge positions", "Drag the badge to move it in a text field; it returns there next time",
                               self._reset_badges, keywords="badge move drag position reset"))
        self._card(SettingCard("Underline issues in the text", UNDERLINE_DESCRIPTION, self._underlines,
                               keywords="underline squiggle wavy line red"))
        self._finish()

    def _load(self, config: Config) -> None:
        _set_combo_data(self._theme, config.theme, config.theme)
        _set_combo_data(self._tray_color, config.tray_color, f"Custom ({config.tray_color})")
        self._badge.setChecked(config.badge_always_visible)
        self._underlines.setChecked(config.show_underlines)
        self._reset_badges.setEnabled(bool(config.badge_positions))


class ShortcutsPage(Page):
    title = "Shortcuts"
    recording_changed = pyqtSignal(bool)  # from whichever shortcut box gained or lost focus

    def __init__(self) -> None:
        super().__init__()
        self._edits: dict[str, HotkeyRecorder] = {}
        self._loaded: dict[str, str] = {}  # the shortcuts as last loaded, to tell typed edits apart
        for field, label in HOTKEY_FIELDS:
            edit = HotkeyRecorder()
            edit.recording_changed.connect(self.recording_changed.emit)
            edit.setMinimumWidth(COMBO_WIDTH)
            self._edits[field] = edit
            self._card(SettingCard(label, HOTKEY_DESCRIPTIONS.get(field, ""), edit, keywords="hotkey keyboard"))
        self.error_bar = InfoBar("error")
        self.error_bar.hide()
        self._layout.addWidget(self.error_bar)
        apply_button = _accent_button("Apply")
        apply_button.clicked.connect(self.apply_shortcuts)
        self._card(SettingCard("Apply shortcuts", "Click a box and press the keys, e.g. CTRL+ALT+P. Backspace clears "
                               "a box, which turns that shortcut off.",
                               apply_button, keywords="hotkey"))
        self._finish()

    def _load(self, config: Config) -> None:
        for field, edit in self._edits.items():
            edit.set_hotkey(getattr(config, field))
            self._loaded[field] = edit.hotkey()
        self.error_bar.hide()

    def has_unapplied_edits(self, config: Config) -> bool:
        """True when a box holds keys that were typed but not applied: different from what was
        loaded and from config (after Apply, the boxes equal the saved config)."""
        return any(edit.hotkey() not in (self._loaded.get(field), getattr(config, field))
                   for field, edit in self._edits.items())

    def apply_shortcuts(self) -> None:
        try:
            values = validate_hotkeys({field: edit.hotkey() for field, edit in self._edits.items()})
        except ConfigError as exc:
            self.error_bar.show_message("error", "Shortcut not applied.", str(exc))
            self.error_bar.show()
            return
        self.error_bar.hide()
        self._emit(**values)


def validate_hotkeys(values: dict[str, str]) -> dict[str, str]:
    """Normalise and validate hotkey strings; raises ConfigError with a friendly message."""
    cleaned = {field: value.strip().lower() for field, value in values.items()}
    labels = dict(HOTKEY_FIELDS)
    for field, value in cleaned.items():
        if not value:
            continue
        try:
            parse_hotkey(value)
        except HotkeyError as exc:
            raise ConfigError(f"{labels.get(field, field)}: {exc}") from exc
    used = [v for v in cleaned.values() if v]
    if len(used) != len(set(used)):
        raise ConfigError("Each shortcut must be different.")
    return cleaned


class ReleaseCard(QFrame):
    """What a waiting release changes, then the link to download it. Hidden while up to date.

    The notes come from the network, so the label is plain text: no markup in them is rendered.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("card")
        self._has_release = False
        self.title_label = QLabel()
        self.title_label.setObjectName("cardTitle")
        self.notes_label = QLabel()
        self.notes_label.setObjectName("cardDescription")
        self.notes_label.setTextFormat(Qt.TextFormat.PlainText)
        self.notes_label.setWordWrap(True)
        self.notes_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.download_link = _link_label(RELEASES_PAGE_URL, RELEASE_DOWNLOAD_TEXT)
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 10, 16, 12)
        column.setSpacing(6)
        for widget in (self.title_label, self.notes_label, self.download_link):
            column.addWidget(widget)
        self.hide()

    def show_release(self, info: VersionInfo | None) -> None:
        self._has_release = info is not None
        if info is not None:
            self.title_label.setText(RELEASE_TITLE.format(version=info.latest))
            self.notes_label.setText(info.notes or RELEASE_NO_NOTES_TEXT)
            url = info.url or RELEASES_PAGE_URL
            self.download_link.setText(f'<a href="{url}">{RELEASE_DOWNLOAD_TEXT}</a>')
        self.setVisible(self._has_release)

    def apply_filter(self, query: str) -> bool:
        """Follow the page's search box; True when this card is showing and matches."""
        text = f"{RELEASE_KEYWORDS} {self.title_label.text()}".casefold()
        match = self._has_release and (not query or query.casefold() in text)
        self.setVisible(match)
        return match


class AdvancedPage(Page):
    title = "Advanced"
    update_check_requested = pyqtSignal()

    def __init__(self, config_provider: Callable[[], Config], log_dir: Path) -> None:
        super().__init__()
        self._config_provider = config_provider
        self._log_dir = log_dir
        self._debug = _switch("Debug mode", lambda on: self._emit(debug_mode=on))
        self.result_bar = InfoBar("success")
        self.result_bar.hide()
        buttons = {
            "Copy diagnostic report": self.copy_report,
            "Open log folder": self.open_log_folder,
            "Clear logs": self.clear_logs,
        }
        self._card(SettingCard("Debug mode", "Adds short samples of what you type to the log. Turn it off and clear the "
                               "logs when you are done.", self._debug, keywords="log diagnostics"))
        diagnostics = self._card(SettingCard("Diagnostics", "For reporting a problem", keywords="report log support"))
        for label, handler in buttons.items():
            button = QPushButton(label)
            button.clicked.connect(handler)
            diagnostics.add_control(button)
        self._layout.addWidget(self.result_bar)
        self._updates = _switch("Check for updates", lambda on: self._emit(check_for_updates=on))
        self.check_now_button = QPushButton("Check now")
        self.check_now_button.clicked.connect(self._on_check_now)
        self._card(SettingCard("Check for updates", UPDATES_DESCRIPTION, self.check_now_button, self._updates,
                               keywords="update version release github"))
        self._share_usage = _switch("Share anonymous usage counts", lambda on: self._emit(share_usage_counts=on))
        self._card(SettingCard("Share anonymous usage counts", SHARE_USAGE_DESCRIPTION, self._share_usage,
                               keywords="usage statistics telemetry privacy badge"))
        self.release_card = ReleaseCard()
        self._layout.addWidget(self.release_card)  # not in self.cards: shown only while a release waits
        self._storage_text = f"Settings and logs are stored in {log_dir.parent}"
        self.help_link = _link_label(HELP_URL, "Help")
        self.changelog_link = _link_label(CHANGELOG_URL, "What's new")
        self.about_card = self._card(SettingCard("About", "", self.help_link, self.changelog_link,
                                                 _link_label(RELEASES_PAGE_URL, "Releases"),
                                                 keywords="version folder update help troubleshooting changelog"))
        self.show_update_status("")
        self.attribution_link = _link_label(LANGUAGETOOL_URL, "languagetool.org")
        self._card(SettingCard("Powered by LanguageTool", ATTRIBUTION_TEXT, self.attribution_link,
                               keywords="about credits attribution affiliated"))
        self._finish()

    def _load(self, config: Config) -> None:
        self._debug.setChecked(config.debug_mode)
        self._updates.setChecked(config.check_for_updates)
        self._share_usage.setChecked(config.share_usage_counts)
        self.result_bar.hide()

    def _on_check_now(self) -> None:
        self.show_update_status(CHECKING_UPDATES_TEXT)
        self.update_check_requested.emit()

    def show_release(self, info: VersionInfo | None) -> None:
        """The waiting release's notes, then its download link; None (up to date) hides the card."""
        self.release_card.show_release(info)

    def filter(self, query: str) -> bool:
        matched = super().filter(query)
        return self.release_card.apply_filter(query) or matched

    def show_update_status(self, status: str) -> None:
        """status: the update check's one-line result ('' while none is known yet)."""
        edition = " (portable)" if IS_PORTABLE else ""
        version = f"Proofline {__version__}{edition}" + (f". {status}" if status else "")
        self.about_card.set_description(f"{version}\n{self._storage_text}")

    def copy_report(self) -> None:
        QGuiApplication.clipboard().setText(build_report(self._config_provider(), self._log_dir))
        self._result("success", "Report copied. Paste it into your issue report.")

    def open_log_folder(self) -> None:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_dir))):
            self._result("error", f"Could not open {self._log_dir}")

    def clear_logs(self) -> None:
        if not self.confirm_clear_logs():
            return
        try:
            cleared = clear_logs(self._log_dir)
        except OSError as exc:
            log.exception("Failed to clear logs")
            self._result("error", f"Could not clear logs: {exc}")
            return
        self._result("success", f"Cleared {cleared} log file(s).")

    def confirm_clear_logs(self) -> bool:
        answer = QMessageBox.question(
            self, "Clear logs", "Delete all log files? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _result(self, severity: str, message: str) -> None:
        self.result_bar.show_message(severity, "", message)
        self.result_bar.show()


def _seconds(ms: int) -> str:
    seconds = ms / 1000
    return f"{seconds:g} second" + ("" if seconds == 1 else "s")


def _count(n: int, noun: str) -> str:
    plural = "categories" if noun == "category" else f"{noun}s"
    return f"{n} {noun if n == 1 else plural}"


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(SWATCH_PX, SWATCH_PX)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)
