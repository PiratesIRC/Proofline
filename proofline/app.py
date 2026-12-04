"""Wires the tray, settings window, and checker components together."""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QObject, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from proofline import __version__, ai_keys
from proofline import tray as tray_menu
from proofline.ai_find import IssueFinder
from proofline.ai_service import AiService
from proofline.ai_setup import AiSetup
from proofline.app_identity import DISPLAY_NAME
from proofline.checker import GrammarChecker
from proofline.config import (
    CONFIG_PATH,
    Config,
    load_config,
    save_config,
    with_rule_label,
)
from proofline.field_picker import FieldPickerDialog
from proofline.health import OutageNotices, ServerHealth
from proofline.integration import DesktopIntegration
from proofline.logging_setup import set_debug_mode
from proofline.overlay_controller import OverlayController
from proofline.quick_settings import QuickSettings, connected_message
from proofline.quoted_text import checked_part, quoted_ranges
from proofline.rephrase import CARET_UNKNOWN_MESSAGE, Rephraser
from proofline.replace_request import ReplaceRequest
from proofline.restart import start_new_copy
from proofline.settings_pages import CHANGELOG_URL
from proofline.settings_window import SettingsWindow
from proofline.setup_hints import SetupHint, unseen
from proofline.text_monitor import TextMonitor
from proofline.text_snapshot import FieldSnapshot, logged_title
from proofline.tray import TrayIcon
from proofline.tray_flyout import PAUSE_HOUR, PAUSE_TODAY
from proofline.update_check import (
    OUTDATED,
    RELEASES_PAGE_URL,
    UpdateChecker,
    VersionInfo,
)
from proofline.usage import UsageReporting
from proofline.welcome import WelcomeWindow, should_show_welcome

log = logging.getLogger(__name__)

APP_NAME = DISPLAY_NAME
NOTIFICATION_MS = 5000
HINT_NOTIFICATION_MS = 15000
UPDATE_HINT_PREFIX = "update-"  # shown_hints entry recording that a release was announced
CLICK_FOR_DETAILS = " Click for details."


class LanguageToolApp(QObject):
    def __init__(
        self,
        qt_app: QApplication,
        config_path: Path = CONFIG_PATH,
        monitor: TextMonitor | None = None,
        overlay: OverlayController | None = None,
        integration: DesktopIntegration | None = None,
        health: ServerHealth | None = None,
        quick: QuickSettings | None = None,
        updates: UpdateChecker | None = None,
        usage: UsageReporting | None = None,
        ai: AiService | None = None,
        start_copy: Callable[[], bool] = start_new_copy,
    ) -> None:
        super().__init__()
        self._start_new_copy = start_copy
        self._qt_app = qt_app
        self._config_path = config_path
        self._config_existed = config_path.exists()  # no settings file yet: a fresh install
        self._config = load_config(config_path)
        self._welcome: WelcomeWindow | None = None
        self._notification_url = ""  # opened if the latest notification is clicked
        self._outage_notices = OutageNotices()
        # Set by any failed check, also one below server_failures_before_alert; the recovery then
        # rechecks the field, since the text typed meanwhile was never checked.
        self._server_down = False
        log.info("Loaded config: %r", self._config)
        set_debug_mode(self._config.debug_mode)

        self._settings = SettingsWindow(lambda: self._config, self._save)

        self._tray = TrayIcon(self._config.enabled, self._config.tray_color)
        self._tray.settings_requested.connect(self._settings.show_settings)
        self._tray.enabled_toggled.connect(self._on_enabled_toggled)
        self._tray.quit_requested.connect(self._quit)
        self._tray.messageClicked.connect(self._on_notification_clicked)

        self._checker = GrammarChecker(lambda: self._config)
        self._health = health or ServerHealth(lambda: self._config)
        self._health.healthy.connect(self._on_server_healthy)
        self._health.unhealthy.connect(self._on_server_unhealthy)
        self._checker.checked.connect(lambda *_: self._health.report_success())
        self._checker.failed.connect(self._on_grammar_check_failed)

        self._monitor = monitor or TextMonitor(self._config)
        self._monitor.text_ready.connect(self._checker.check)
        self._monitor.replace_finished.connect(self._on_replace_finished)
        self._monitor.hint_available.connect(self._on_setup_hint)

        self._ai = ai or AiService(lambda: self._config)
        self._overlay = overlay or OverlayController(lambda: self._config, ai_available=self._ai.available)
        self._rephraser = Rephraser(self._ai, self._overlay.card, self._overlay.hold_card, self._apply_rephrase)
        self._rephrase_to_send: object | None = None  # the next replace request is this rewording
        self._replace_kinds: deque[bool] = deque()  # per queued replace, oldest first: is it a rewording
        self._overlay.rephrase_requested.connect(self._rephraser.start)
        self._monitor.field_changed.connect(self._rephraser.on_field_changed)
        self._monitor.caret_offset_ready.connect(self._on_caret_offset)
        self._finder = IssueFinder(self._ai, self._overlay.popup, self._overlay.set_ai_matches, self._own_text)
        self._overlay.find_more_requested.connect(self._finder.start)
        self._overlay.rewrite_requested.connect(self._finder.start_rewrite)
        self._monitor.field_changed.connect(self._finder.on_field_changed)
        self._monitor.field_changed.connect(self._overlay.on_field_changed)
        self._checker.checked.connect(self._overlay.on_checked)
        self._checker.failed.connect(self._overlay.on_check_failed)
        self._overlay.replace_requested.connect(self._on_replace_requested)
        self._overlay.disable_app_requested.connect(self._disable_app)
        self._overlay.disable_window_requested.connect(self._disable_window)
        self._overlay.settings_requested.connect(self._settings.show_settings)
        self._overlay.add_word_requested.connect(self._add_word)
        self._overlay.ignore_saved.connect(self._ignore_issue)
        self._overlay.disable_rule_requested.connect(self._disable_rule)
        self._overlay.undo_requested.connect(self._undo)
        self._overlay.badge_positions_changed.connect(self._on_badge_positions)
        self._overlay.underline_target_changed.connect(self._monitor.set_underline_target)
        self._monitor.underlines_changed.connect(self._overlay.on_underlines)
        self._monitor.moving.connect(self._overlay.on_moving)

        self._picker = FieldPickerDialog(lambda: self._config)
        self._picker.capture_started.connect(self._monitor.start_capture)
        self._picker.capture_stopped.connect(self._monitor.stop_capture)
        self._monitor.captured.connect(self._picker.on_captured)
        self._picker.add_field_requested.connect(self._add_custom_field)
        self._picker.add_app_requested.connect(self._always_check_app)
        self._tray.pick_field_requested.connect(self._picker.open_picker)
        self._settings.pick_field_requested.connect(self._picker.open_picker)

        self._quick = quick or QuickSettings(lambda: self._config, self._save_quietly, self._tray)
        self._quick.settings_requested.connect(self._settings.show_settings)
        self._quick.pick_field_requested.connect(self._picker.open_picker)
        self._quick.quit_requested.connect(self._quit)
        self._monitor.focus_changed.connect(self._quick.on_focus_changed)

        self._integration = integration or DesktopIntegration(qt_app, self._tray, self._notify)
        self._integration.hotkey_triggered.connect(self._on_hotkey)
        self._settings.shortcut_recording.connect(self._integration.set_hotkeys_suspended)

        self._updates = updates or UpdateChecker(lambda: self._config.check_for_updates)
        self._report_next_check = False  # the tray menu's "Check for updates" shows its result once
        self._updates.checked.connect(self._on_update_checked)
        self._updates.newer_version.connect(self._on_newer_version)
        self._settings.update_check_requested.connect(lambda: self._updates.check_now(force=True))
        self._show_update_status()

        self._usage = usage or UsageReporting(lambda: self._config)
        self._ai_setup = AiSetup(self._settings.ai, self._ai, lambda: self._config, ai_keys.KeyStore())
        self._ai.status_changed.connect(self._show_ai_state)
        self._show_ai_state()
        self._tray.menu_action.connect(self._on_menu_action)

    @property
    def config(self) -> Config:
        return self._config

    def start(self) -> None:
        self._integration.apply(self._config)
        self._tray.show()
        self._quick.restore_pause()
        self._health.check_now()
        self._monitor.start()
        self._updates.start()
        self._usage.start()
        if should_show_welcome(self._config, self._config_existed):
            self._welcome = WelcomeWindow(lambda: self._config, self._save,
                                          open_ai_settings=lambda: self._settings.show_page(self._settings.ai.title))
            self._welcome.show()
        log.info("%s started", APP_NAME)

    def _save(self, config: Config) -> Config:
        saved = save_config(config, self._config_path)
        self._set_config(saved)
        log.info("Config updated: %r", saved)
        return saved

    def _set_config(self, config: Config) -> None:
        previous, self._config = self._config, config
        set_debug_mode(config.debug_mode)
        self._monitor.set_config(config)
        self._integration.apply(config, previous)
        self._overlay.on_config_changed()
        self._ai_setup.config_changed(previous)
        self._settings.config_changed()
        self._quick.refresh()
        self._show_ai_state()
        if (config.server_url, config.language) != (previous.server_url, previous.language):
            self._health.check_now()
        if config.check_for_updates != previous.check_for_updates:
            self._updates.check_now()  # does nothing when turned off
            self._show_update_status()
        if config.share_usage_counts != previous.share_usage_counts:
            self._usage.on_setting_changed()

    def _on_hotkey(self, action: str) -> None:
        log.info("Shortcut pressed: %s", action)
        if action == "toggle":
            self._tray.toggle_enabled()
        elif action == "check_now":
            self._monitor.request_check_now()
        elif action == "fix_first":
            self._overlay.apply_first_suggestion()
        elif action == "ai_rephrase" and self._ai.available():
            self._monitor.request_caret_offset()

    def _own_text(self, text: str) -> str:
        """The text the AI actions get: without the earlier messages of an email reply or forward
        when those run to the end of the text (the same rule the LanguageTool check uses)."""
        if not self._config.skip_quoted_replies:
            return text
        return checked_part(text, quoted_ranges(text))

    def _on_caret_offset(self, snapshot: FieldSnapshot, offset: int | None) -> None:
        """The AI shortcut's answer from the monitor: rephrase the sentence at the caret."""
        if offset is None:
            self._rephraser.show_message_at(*self._overlay.field_anchor(snapshot), CARET_UNKNOWN_MESSAGE, snapshot)
            return
        target = self._overlay.rephrase_target(snapshot, offset, snapshot.caret_rect)
        if target is not None:  # a blank line has no sentence
            self._rephraser.start(target)

    def _on_enabled_toggled(self, enabled: bool) -> None:
        log.info("Checking %s", "enabled" if enabled else "paused")
        self._quick.on_enabled_changed(enabled)
        try:
            self._save(replace(self._config, enabled=enabled))
        except OSError:
            log.exception("Could not persist enabled state")
            self._set_config(replace(self._config, enabled=enabled))

    def _on_server_healthy(self) -> None:
        if self._server_down:
            self._server_down = False
            self._monitor.request_check_now()  # text typed during the outage was never checked
        self._tray.set_error(None)
        self._outage_notices.recovered()
        self._quick.on_server_status(True, connected_message(self._config.server_url))

    def _on_grammar_check_failed(self, message: str) -> None:
        self._server_down = True
        self._health.report_failure(message)

    def _on_server_unhealthy(self, message: str) -> None:
        self._server_down = True
        self._tray.set_error(message)
        self._quick.on_server_status(False, message)
        self._on_check_failed(message)

    def _disable_app(self, process_name: str) -> None:
        log.info("Disabling checking in %s", process_name)
        self._save_quietly(
            replace(self._config, disabled_apps=(*self._config.disabled_apps, process_name))
        )

    def _disable_window(self, window_title: str) -> None:
        log.info("Disabling checking in window %s", logged_title(window_title))
        self._save_quietly(
            replace(self._config, disabled_windows=(*self._config.disabled_windows, window_title))
        )

    def _add_word(self, word: str) -> None:
        log.info("Adding a word to the personal dictionary")
        self._save_quietly(
            replace(self._config, personal_dictionary=(*self._config.personal_dictionary, word))
        )

    def _ignore_issue(self, entry: str) -> None:
        log.info("Ignoring an issue of rule %s", entry.partition("|")[0])  # never the flagged text
        if entry not in self._config.ignored_matches:
            self._save_quietly(replace(self._config, ignored_matches=(*self._config.ignored_matches, entry)))

    def _disable_rule(self, rule_id: str, label: str = "") -> None:
        log.info("Turning off rule %s", rule_id)
        config = replace(self._config, disabled_rules=(*self._config.disabled_rules, rule_id))
        self._save_quietly(with_rule_label(config, rule_id, label) if label else config)

    def _undo(self, field: str, value: str) -> None:
        """Undo a popup action: remove value from the config list it was added to."""
        log.info("Undoing a change to %s", field)
        values = list(getattr(self._config, field))
        if value in values:
            del values[len(values) - 1 - values[::-1].index(value)]  # the most recent addition
        self._save_quietly(replace(self._config, **{field: tuple(values)}))

    def _on_setup_hint(self, hint: SetupHint) -> None:
        if unseen(hint, self._config.shown_hints) is None:
            return
        log.info("Showing setup tip %s", hint.key)
        self._show_message(hint.title, hint.message, QSystemTrayIcon.MessageIcon.Information,
                           HINT_NOTIFICATION_MS, hint.url)
        self._save_quietly(replace(self._config, shown_hints=(*self._config.shown_hints, hint.key)))

    def _add_custom_field(self, signature: str) -> None:
        log.info("Always checking custom field %s", signature)
        self._save_quietly(replace(self._config, custom_fields=(*self._config.custom_fields, signature)))

    def _always_check_app(self, process_name: str) -> None:
        log.info("Always checking app %s", process_name)
        name = process_name.casefold()
        self._save_quietly(
            replace(
                self._config,
                always_check_apps=(*self._config.always_check_apps, process_name),
                disabled_apps=tuple(a for a in self._config.disabled_apps if a.casefold() != name),
            )
        )

    def _save_quietly(self, config: Config) -> None:
        """Apply a change made from the overlay; still apply it in memory if saving fails."""
        try:
            self._save(config)
        except OSError as exc:
            log.exception("Could not save settings")
            self._set_config(config)
            self._notify(f"Could not save settings: {exc}")

    def _on_badge_positions(self, positions: tuple[str, ...]) -> None:
        """The badge was dragged or reset in a field: save where it goes from now on."""
        self._save_quietly(replace(self._config, badge_positions=positions))

    def _apply_rephrase(self, request: ReplaceRequest) -> None:
        """A chosen AI rewording: the same checked replace path, counted as an AI rephrase."""
        self._rephrase_to_send = request
        self._overlay.request_replace(request)

    def _on_replace_requested(self, request: ReplaceRequest) -> None:
        self._replace_kinds.append(request is self._rephrase_to_send or getattr(request, "from_ai", False))
        self._rephrase_to_send = None
        self._monitor.request_replace(request)

    def _on_replace_finished(self, ok: bool, message: str) -> None:
        rephrase = self._replace_kinds.popleft() if self._replace_kinds else False
        if ok and rephrase:
            self._usage.on_ai_rephrase_applied()
        elif ok:
            self._usage.on_correction_applied()
        else:
            self._notify(message)

    def _notify(self, message: str) -> None:
        self._show_message(APP_NAME, message, QSystemTrayIcon.MessageIcon.Warning, NOTIFICATION_MS)

    def _show_message(self, title: str, message: str, icon: QSystemTrayIcon.MessageIcon, ms: int,
                      url: str = "") -> None:
        """A tray notification; with url, clicking it opens that page."""
        self._notification_url = url
        self._tray.showMessage(title, message + (CLICK_FOR_DETAILS if url else ""), icon, ms)

    def _on_notification_clicked(self) -> None:
        if self._notification_url:
            QDesktopServices.openUrl(QUrl(self._notification_url))

    def _on_check_failed(self, message: str) -> None:
        if self._outage_notices.should_notify():
            self._notify(message)

    def _show_update_status(self) -> None:
        """Settings and the tray follow the cached check result: the status line, the release
        notes, and the tray's dot, tooltip line and menu item while a newer release waits."""
        info = self._updates.current_info()
        waiting = info if info is not None and info.status == OUTDATED else None
        self._tray.set_update(waiting.latest if waiting else None)
        self._settings.set_release(waiting)
        if not self._config.check_for_updates and info is None:
            self._settings.set_update_status("Update checks are off")
            return
        self._settings.set_update_status(info.message if info else "")

    def _on_update_checked(self, info: VersionInfo) -> None:
        self._show_update_status()
        if not self._report_next_check:
            return
        self._report_next_check = False  # asked for from the tray menu: say what the check found
        if info.status == OUTDATED:
            self._announce_release(info.latest)
        else:
            self._show_message(APP_NAME, info.message, QSystemTrayIcon.MessageIcon.Information, NOTIFICATION_MS)

    def _on_newer_version(self, version: str) -> None:
        """Tell the user about a new release once, even across restarts."""
        if UPDATE_HINT_PREFIX + version not in self._config.shown_hints:
            self._announce_release(version)

    def _announce_release(self, version: str) -> None:
        """The Windows notification for a new release; clicking it opens that release's page."""
        log.info("Announcing Proofline %s", version)
        self._show_message(APP_NAME, f"Proofline {version} is available. You have {__version__}.",
                           QSystemTrayIcon.MessageIcon.Information, HINT_NOTIFICATION_MS, self._release_url())
        key = UPDATE_HINT_PREFIX + version
        if key not in self._config.shown_hints:
            self._save_quietly(replace(self._config, shown_hints=(*self._config.shown_hints, key)))

    def _release_url(self) -> str:
        info = self._updates.current_info()
        return (info.url if info else "") or RELEASES_PAGE_URL

    def _show_ai_state(self) -> None:
        """Amber tray icon while AI is on but its key or server fails."""
        self._tray.set_ai_problem(self._ai.problem())

    def _on_menu_action(self, name: str) -> None:
        """An item of the tray's right-click menu (see tray.py for the names)."""
        handlers = {
            tray_menu.PAUSE_HOUR: lambda: self._quick.set_checking_mode(PAUSE_HOUR),
            tray_menu.PAUSE_TODAY: lambda: self._quick.set_checking_mode(PAUSE_TODAY),
            tray_menu.CHECK_FIELD: self._monitor.request_check_now,
            tray_menu.TOGGLE_APP: self._quick.toggle_current_app,
            tray_menu.OPEN_UPDATE: lambda: QDesktopServices.openUrl(QUrl(self._release_url())),
            tray_menu.CHECK_UPDATES: self._check_updates_from_menu,
            tray_menu.WHATS_NEW: lambda: QDesktopServices.openUrl(QUrl(CHANGELOG_URL)),
            tray_menu.OPEN_LOGS: self._settings.advanced.open_log_folder,
            tray_menu.COPY_REPORT: self._copy_report,
            tray_menu.RESTART: self._restart,
        }
        log.info("Tray menu: %s", name)
        handlers[name]()

    def _check_updates_from_menu(self) -> None:
        self._report_next_check = True
        self._updates.check_now(force=True)

    def _copy_report(self) -> None:
        self._settings.advanced.copy_report()
        self._show_message(APP_NAME, "Diagnostic report copied. Paste it into your issue report.",
                           QSystemTrayIcon.MessageIcon.Information, NOTIFICATION_MS)

    def _restart(self) -> None:
        """Start a new copy that waits for this one, then quit; keep running if it cannot start."""
        if self._start_new_copy():
            self._quit()
        else:
            self._notify("Proofline could not restart itself. Quit it and start it again.")

    def _quit(self) -> None:
        log.info("Quit requested")
        self._updates.stop()
        self._usage.stop()
        self._monitor.stop()
        self._integration.shutdown()
        self._tray.hide()
        self._qt_app.quit()
