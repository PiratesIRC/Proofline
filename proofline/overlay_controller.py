"""Keeps the badge and popup in sync with the focused field and the latest check results."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from PyQt6.QtCore import QObject, QPoint, QRect, pyqtSignal

from proofline.ai_jobs import AI_CATEGORY, AI_RULE_ID, is_ai_match
from proofline.ai_merge import PendingEdit, merge_with_ai, moved_matches
from proofline.app_names import display_name
from proofline.badge import BADGE_SIZE, BadgeState, BadgeWidget
from proofline.badge_placement import (
    area_for,
    clamp,
    field_key,
    lookup,
    place,
    spot_for,
    with_spot,
    without_spot,
)
from proofline.badge_secret import load_secret
from proofline.combined_fix import (
    FIX_ALL_CATEGORY,
    FIX_ALL_RULE_ID,
    Fix,
    combined_match,
    first_suggestions,
    non_overlapping,
)
from proofline.config import Config
from proofline.dictionary import (
    filter_matches,
    ignore_entry,
    ignore_key,
    saved_ignore_keys,
)
from proofline.issue_card import IssueCard
from proofline.lt_client import Match
from proofline.overlay_widgets import (
    MAX_LISTED_MATCHES,
    IssuesPopup,
    offered_replacements,
)
from proofline.rephrase import RephraseTarget
from proofline.replace_request import ReplaceRequest
from proofline.screen_coords import (
    ScreenInfo,
    current_screens,
    screen_for,
    to_logical_rect,
)
from proofline.sentences import sentence_span
from proofline.text_snapshot import FieldSnapshot, ScreenRect, word_count
from proofline.underline_overlay import UnderlineOverlay
from proofline.underlines import (
    Underlines,
    UnderlineTarget,
    span_at,
    target_for,
    underlined_matches,
)

log = logging.getLogger(__name__)

BADGE_MARGIN = 4
SINGLE_LINE_MAX_HEIGHT = 56  # taller fields are treated as multi-line
SILENT_STATES = frozenset({BadgeState.CHECKING, BadgeState.CLEAN})
CARD_FALLBACK_MARGIN = 400  # around the anchor when no screen holds it
CHECKING_STATUS = "Checking…"
TOO_SHORT_STATUS = "Nothing to check yet. Keep typing."
NO_FIELD_STATUS = "Click in a text box to check it."

AppNameProvider = Callable[[FieldSnapshot], str]


def friendly_app_name(snapshot: FieldSnapshot) -> str:
    return display_name(snapshot.process_id, snapshot.process_name)


class OverlayController(QObject):
    replace_requested = pyqtSignal(object)  # ReplaceRequest
    disable_app_requested = pyqtSignal(str)  # process name
    disable_window_requested = pyqtSignal(str)  # window title
    settings_requested = pyqtSignal()
    add_word_requested = pyqtSignal(str)  # word for the personal dictionary
    ignore_saved = pyqtSignal(str)  # a Config.ignored_matches entry to add
    disable_rule_requested = pyqtSignal(str, str)  # LanguageTool rule id, its name
    undo_requested = pyqtSignal(str, str)  # config field, value to remove again
    underline_target_changed = pyqtSignal(object)  # UnderlineTarget | None, for the monitor
    rephrase_requested = pyqtSignal(object)  # RephraseTarget, from the card's Rephrase link
    find_more_requested = pyqtSignal(object)  # FieldSnapshot, from the popup's Find more issues
    rewrite_requested = pyqtSignal(object, str)  # FieldSnapshot, ai_rewrite style id
    badge_positions_changed = pyqtSignal(tuple)  # the whole new Config.badge_positions, to save

    def __init__(
        self,
        config_provider: Callable[[], Config],
        badge: BadgeWidget | None = None,
        popup: IssuesPopup | None = None,
        screens_provider: Callable[[], Sequence[ScreenInfo]] = current_screens,
        app_name_provider: AppNameProvider = friendly_app_name,
        underlines: UnderlineOverlay | None = None,
        card: IssueCard | None = None,
        ai_available: Callable[[], bool] = lambda: False,
        position_secret: Callable[[], str] | None = None,  # None: badge_secret.load_secret
    ) -> None:
        super().__init__()
        self._config_provider = config_provider
        self._app_name_provider = app_name_provider
        self._badge = badge or BadgeWidget()
        self._popup = popup or IssuesPopup()
        self._underlines = underlines or UnderlineOverlay()
        self._target: UnderlineTarget | None = None
        self._measured: Underlines | None = None  # the latest rectangles for self._target
        self._card = card or IssueCard()
        self._card_held = False  # a rephrase owns the card
        self._card_word: tuple[QRect, QRect] | None = None  # logical word rect and bounds of the card
        self._ai_available = ai_available
        self._position_secret = position_secret
        self._secret: str | None = None  # read from Credential Manager on first use
        self._screens_provider = screens_provider
        self._snapshot: FieldSnapshot | None = None
        self._server_matches: tuple[Match, ...] = ()  # as returned by the server
        self._matches: tuple[Match, ...] = ()  # after dictionary/ignore/rule filters
        self._ignored: set[tuple[str, str]] = set()  # 'Ignore' clicks, this session only
        self._ai_key: tuple[tuple[int, ...], str] | None = None  # (field_id, text) the AI findings belong to
        self._ai_matches: tuple[Match, ...] = ()
        self._pending_edit: PendingEdit | None = None  # the last correction sent, for moving AI findings
        self._state = BadgeState.CHECKING
        self._message = ""
        self._typed = False  # the text changed while this field had focus; until then no gray badge
        self._drag_field: tuple[int, ...] | None = None  # field_id the badge drag started on
        self._moving = False  # the field's text is scrolling: badge, lines and card stay hidden

        self._badge.clicked.connect(self._toggle_popup)
        self._badge.drag_started.connect(self._on_drag_started)
        self._badge.moved.connect(self._on_badge_moved)
        self._popup.reset_position_requested.connect(self._on_reset_position)
        self._popup.replacement_chosen.connect(self._on_replacement_chosen)
        self._popup.disable_app_requested.connect(self._on_disable_app)
        self._popup.disable_window_requested.connect(self._on_disable_window)
        self._popup.settings_requested.connect(self._on_settings)
        self._popup.ignore_requested.connect(self._on_ignore)
        self._popup.add_word_requested.connect(self._on_add_word)
        self._popup.disable_rule_requested.connect(self._on_disable_rule)
        self._popup.undo_requested.connect(self.undo_requested.emit)
        self._card.replacement_chosen.connect(self._on_replacement_chosen)
        self._card.ignore_requested.connect(self._on_ignore)
        self._card.add_word_requested.connect(self._on_add_word)
        self._card.all_issues_requested.connect(self._show_popup)
        self._card.rephrase_requested.connect(self._on_rephrase_link)
        self._popup.find_more_requested.connect(self._on_find_more)
        self._popup.rewrite_requested.connect(self._on_rewrite)
        self._popup.accept_all_requested.connect(self.accept_all_ai)
        self._popup.fix_all_requested.connect(self.fix_all)

    @property
    def card(self) -> IssueCard:
        return self._card

    @property
    def popup(self) -> IssuesPopup:
        return self._popup

    def set_ai_matches(self, snapshot: FieldSnapshot, matches: tuple[Match, ...]) -> None:
        """The AI's findings for snapshot's exact text; they replace earlier ones and show with LanguageTool's."""
        current = self._snapshot
        if current is None or (current.field_id, current.text) != (snapshot.field_id, snapshot.text):
            return
        self._ai_key = (snapshot.field_id, snapshot.text)
        self._ai_matches = tuple(matches)
        if self._state in (BadgeState.ISSUES, BadgeState.CLEAN):  # otherwise on_checked merges them
            self._apply_filters()

    def _on_find_more(self) -> None:
        if self._snapshot is not None:
            self.find_more_requested.emit(self._snapshot)

    def _on_rewrite(self, style_id: str) -> None:
        if self._snapshot is not None:
            self.rewrite_requested.emit(self._snapshot, style_id)

    def accept_all_ai(self) -> bool:
        """Apply every listed AI suggestion that has a fix as one verified replacement; False if none."""
        # Only the rows the popup lists: a change the user was never shown is not applied.
        fixes = non_overlapping((m, offered_replacements(m)[0]) for m in self._matches[:MAX_LISTED_MATCHES]
                                if is_ai_match(m) and offered_replacements(m))
        if not self._apply_combined(fixes, AI_RULE_ID, AI_CATEGORY):
            return False
        log.info("Accepting %d AI suggestion(s) at once", len(fixes))
        return True

    def fix_all(self) -> bool:
        """Apply the first suggestion of every LanguageTool issue as one verified replacement; False if none."""
        fixes = first_suggestions(self._matches)
        if not self._apply_combined(fixes, FIX_ALL_RULE_ID, FIX_ALL_CATEGORY):
            return False
        log.info("Fixing %d issue(s) at once", len(fixes))
        return True

    def _apply_combined(self, fixes: tuple[Fix, ...], rule_id: str, category: str) -> bool:
        snapshot = self._snapshot
        if snapshot is None:
            return False
        combined = combined_match(snapshot.text, fixes, rule_id, category)
        if combined is None:
            return False
        self.request_replace(ReplaceRequest.build(snapshot, *combined))
        return True

    def _current_ai_matches(self) -> tuple[Match, ...]:
        snapshot = self._snapshot
        if snapshot is None or self._ai_key != (snapshot.field_id, snapshot.text):
            return ()
        return self._ai_matches

    def _carry_ai_matches(self, snapshot: FieldSnapshot) -> None:
        """The text changed: move AI findings across Proofline's own fix, otherwise drop them."""
        edit, self._pending_edit = self._pending_edit, None  # used once
        if self._ai_key is None:
            return
        if (edit is not None and edit.field_id == snapshot.field_id and snapshot.text == edit.new_text
                and self._ai_key == (edit.field_id, edit.old_text)):
            self._ai_matches = moved_matches(self._ai_matches, edit, snapshot.text)
            self._ai_key = (snapshot.field_id, snapshot.text)
        else:
            self._ai_key, self._ai_matches = None, ()

    def hold_card(self, held: bool) -> None:
        """While held, nothing here hides or replaces the card; releasing it refreshes."""
        self._card_held = held
        if not held:
            self.refresh()

    def _hide_card(self) -> None:
        if not self._card_held:
            self._card.hide()

    def on_field_changed(self, snapshot: FieldSnapshot | None) -> None:
        previous = self._snapshot
        self._snapshot = snapshot
        if snapshot is None:
            self._server_matches = ()
            self._matches = ()
            self._sync_underlines()
            self._hide_badge()
            self._release_popup(NO_FIELD_STATUS)
            return
        if previous is None or previous.field_id != snapshot.field_id:
            self._typed = False
        elif previous.text != snapshot.text:
            self._typed = True
        if previous is None or (previous.field_id, previous.text) != (snapshot.field_id, snapshot.text):
            if self._ai_key != (snapshot.field_id, snapshot.text):
                self._carry_ai_matches(snapshot)
            self._server_matches = ()
            self._matches = ()
            self._set_state(BadgeState.CHECKING)
            self._release_popup(CHECKING_STATUS if self._will_check(snapshot) else TOO_SHORT_STATUS)
        self.refresh()

    def _will_check(self, snapshot: FieldSnapshot) -> bool:
        """The monitor checks a field only once it holds config.min_words words."""
        return word_count(snapshot.text) >= max(1, self._config_provider().min_words)

    def _release_popup(self, status: str) -> None:
        """The listed issues no longer apply: close the popup, or show status if it was dragged."""
        if self._popup.is_notice_only:  # keep Undo reachable after turning off an app
            return
        if self._popup.is_pinned:
            self._popup.show_status(status)
        else:
            self._popup.hide()

    def on_checked(self, snapshot: FieldSnapshot, matches: tuple[Match, ...]) -> None:
        current = self._snapshot
        if current is None or (current.field_id, current.text) != (snapshot.field_id, snapshot.text):
            log.debug("Ignoring results for text that is no longer displayed")
            return
        self._server_matches = tuple(matches)
        self._apply_filters()

    def on_config_changed(self) -> None:
        """Settings changed (dictionary, disabled rules, badge visibility): re-filter and redraw."""
        if self._state in (BadgeState.ISSUES, BadgeState.CLEAN):
            self._apply_filters()
        else:
            self.refresh()

    def _apply_filters(self) -> None:
        config = self._config_provider()
        ignored = self._ignored | saved_ignore_keys(config.ignored_matches)
        kept = filter_matches(self._server_matches, config.personal_dictionary, ignored)
        disabled = set(config.disabled_rules)
        languagetool = tuple(m for m in kept if m.rule_id not in disabled)
        ai = filter_matches(self._current_ai_matches(), (), ignored)  # disabled rules never hide AI
        self._matches = merge_with_ai(languagetool, ai, config.personal_dictionary)
        self._set_state(BadgeState.ISSUES if self._matches else BadgeState.CLEAN)
        self.refresh()
        if self._popup.isVisible() and not self._popup.is_notice_only:
            self._show_popup()

    def _on_ignore(self, match: Match) -> None:
        """Saved entries hide the issue after a restart too, and Undo can bring it back; flagged
        text too long to save is hidden for this session only."""
        entry = ignore_entry(match)
        if entry is None:
            self._ignored.add(ignore_key(match))
            self._apply_filters()
            return
        self.ignore_saved.emit(entry)  # the app saves it; on_config_changed then re-filters
        if self._popup.isVisible():
            self._popup.show_notice(f"Ignored “{match.error_text}”.", "ignored_matches", entry)

    def on_check_failed(self, message: str) -> None:
        if self._snapshot is not None:
            self._set_state(BadgeState.ERROR, message)
            self.refresh()

    def on_moving(self, moving: bool) -> None:
        """The field's text started or stopped moving on screen (the monitor's `moving` signal).

        Browsers report new positions only a few times a second while a page scrolls, so the
        badge and lines would trail the text and jump; they hide instead and come back where
        the text settled.
        """
        self._moving = moving
        if moving:
            self._underlines.hide()
            self._hide_card()
            if not self._badge.is_held:
                self._hide_badge()
        else:
            self.refresh()
            snapshot = self._snapshot
            log.debug("Badge back after moving: visible=%s at %s for field %s", self._badge.isVisible(),
                     self._badge.pos(), snapshot.field_rect if snapshot else None)

    def refresh(self) -> None:
        """Re-place and redraw the badge, e.g. after the caret moved or settings changed."""
        self._sync_underlines()
        if self._moving and not self._badge.is_held:  # on_moving(False) refreshes again
            return
        self._update_card()
        snapshot = self._snapshot
        if self._badge.is_dragging:  # placed and shown or hidden again when the drag ends
            self._badge.set_state(self._state, len(self._matches), self._message)
            return
        show_silent = self._config_provider().badge_always_visible
        if snapshot is None or snapshot.off_page or (self._state in SILENT_STATES and not show_silent):
            self._badge.hide()
            return
        if self._state is BadgeState.CHECKING and not (self._typed and self._will_check(snapshot)):
            # Short text: no check will run, so a spinner would never stop (chat input). Just
            # focused: nothing typed yet, so wait quietly for the result.
            self._badge.hide()
            return
        self._badge.set_state(self._state, len(self._matches), self._message)
        if not self._badge.is_held:  # a pressed badge stays under the mouse until it is released
            self._badge.move(self._badge_target(snapshot, self._screens_provider()))
        self._badge.show()
        self._badge.raise_()

    def _hide_badge(self) -> None:
        if not self._badge.is_dragging:
            self._badge.hide()

    def _saved_spot(self, snapshot: FieldSnapshot):
        return lookup(self._config_provider().badge_positions, self._key(snapshot))

    def _key(self, snapshot: FieldSnapshot) -> str:
        if self._secret is None:
            # Looked up here, not bound as a default, so tests can replace it module-wide.
            self._secret = (self._position_secret or load_secret)()
        return field_key(snapshot, self._secret)

    def _badge_target(self, snapshot: FieldSnapshot, screens: Sequence[ScreenInfo]) -> QPoint:
        """Where the user dragged the badge for this box, else the automatic position."""
        spot = self._saved_spot(snapshot)
        if spot is not None:
            visible, screen = visible_field(snapshot, screens)
            if screen is not None and not visible.isEmpty():  # any visible part, even a tiny field
                return place(spot, visible, [s.available for s in screens], screen.available)
        return badge_position(snapshot, screens)

    def _on_drag_started(self) -> None:
        self._drag_field = self._snapshot.field_id if self._snapshot is not None else None
        if not self._popup.is_pinned:
            self._popup.hide()

    def _on_badge_moved(self, point: QPoint) -> None:
        """Save the drop for the box the drag started on; drop it if focus moved meanwhile."""
        started_on, self._drag_field = self._drag_field, None
        snapshot = self._snapshot
        if snapshot is not None and started_on == snapshot.field_id:
            screens = self._screens_provider()
            visible, screen = visible_field(snapshot, screens)
            if screen is not None and not visible.isEmpty():
                area = area_for(point, [s.available for s in screens], screen.available)  # may be another monitor
                spot = spot_for(clamp(point, area), visible)
                self.badge_positions_changed.emit(
                    with_spot(self._config_provider().badge_positions, self._key(snapshot), spot))
        self.refresh()

    def _on_reset_position(self) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            return
        self._popup.hide()
        self.badge_positions_changed.emit(without_spot(self._config_provider().badge_positions, self._key(snapshot)))
        self.refresh()

    def _sync_underlines(self) -> None:
        """Tell the monitor which spans to measure; hide the lines when there are none."""
        wanted = self._state is BadgeState.ISSUES and self._config_provider().show_underlines
        target = target_for(self._snapshot, self._matches) if wanted else None
        if target == self._target:
            return
        previous = self._measured
        self._target = target
        self._measured = None
        if target is None:
            self._underlines.hide()
            self._hide_card()
        self.underline_target_changed.emit(target)
        kept = previous.narrowed_to(target) if previous is not None and target is not None else None
        if kept is not None:  # only lines went away (dictionary, ignore): redraw now, not on the next poll
            self.on_underlines(kept)

    def on_underlines(self, underlines: Underlines | None) -> None:
        """Draw what the monitor measured, if it still belongs to the current target."""
        if underlines is None or not underlines.matches(self._target):
            self._measured = None
            self._underlines.hide()
            self._hide_card()
            return
        self._measured = underlines
        screens = self._screens_provider()
        words = [to_logical_rect(rect, screens) for rects in underlines.rects for rect in rects]
        # One flag per rectangle: a span that wraps onto two lines has two.
        ai_flags = [is_ai_match(match) for match, rects in zip(underlined_matches(self._matches), underlines.rects)
                    for _ in rects]
        self._underlines.show_underlines(to_logical_rect(underlines.field_rect, screens), words, ai_flags)
        if self._popup.isVisible():
            self._popup.raise_()  # the lines must not draw over the list of issues
        self._badge.raise_()
        self._update_card()

    def _update_card(self) -> None:
        """Show the card for the flagged word holding the caret; hide it otherwise."""
        if self._card_held:
            return
        found = self._match_at_caret()
        if found is None or self._popup.isVisible():
            self._card.hide()
            return
        match, word = found
        logical, bounds = self._logical_and_bounds(word)
        self._card_word = (logical, bounds)
        self._card.show_for(match, logical, bounds, self._config_provider().tray_color, self._ai_available())

    def _logical_and_bounds(self, rect: ScreenRect) -> tuple[QRect, QRect]:
        """rect in logical coordinates, and the available area of the screen holding it."""
        screens = self._screens_provider()
        screen = screen_for(rect.left, rect.top, screens)
        logical = to_logical_rect(rect, screens)
        m = CARD_FALLBACK_MARGIN
        return logical, screen.available if screen else logical.adjusted(-m, -m, m, m)

    def _on_rephrase_link(self, match: Match) -> None:
        snapshot, placed = self._snapshot, self._card_word
        if snapshot is None or placed is None:
            return
        target = self._target_at(snapshot, match.offset, *placed)
        if target is not None:
            self.rephrase_requested.emit(target)

    def rephrase_target(
        self, snapshot: FieldSnapshot, offset: int, anchor: ScreenRect | None
    ) -> RephraseTarget | None:
        """The sentence at offset, with the card under anchor (or the field's corner); None if blank."""
        if anchor is not None:
            logical, bounds = self._logical_and_bounds(anchor)
        else:
            logical, bounds, _accent = self.field_anchor(snapshot)
        return self._target_at(snapshot, offset, logical, bounds)

    def _target_at(
        self, snapshot: FieldSnapshot, offset: int, anchor: QRect, bounds: QRect
    ) -> RephraseTarget | None:
        span = sentence_span(snapshot.text, offset)
        if span is None:
            return None
        return RephraseTarget(snapshot, span[0], span[1], anchor, bounds, self._config_provider().tray_color)

    def field_anchor(self, snapshot: FieldSnapshot) -> tuple[QRect, QRect, str]:
        """A zero-size anchor at the field's top-left corner, its screen's bounds, the accent."""
        corner = ScreenRect(snapshot.field_rect.left, snapshot.field_rect.top,
                            snapshot.field_rect.left, snapshot.field_rect.top)
        logical, bounds = self._logical_and_bounds(corner)
        return logical, bounds, self._config_provider().tray_color

    def _match_at_caret(self) -> tuple[Match, ScreenRect] | None:
        snapshot, measured = self._snapshot, self._measured
        if snapshot is None or snapshot.caret_rect is None or measured is None:
            return None
        if not measured.matches(self._target) or not self._target.applies_to(snapshot):
            return None
        found = span_at(measured, snapshot.caret_rect)
        if found is None:
            return None
        index, word = found
        return underlined_matches(self._matches)[index], word

    def _set_state(self, state: BadgeState, message: str = "") -> None:
        self._state = state
        self._message = message

    def _toggle_popup(self) -> None:
        if self._popup.isVisible() and not self._popup.is_pinned:
            self._popup.hide()
        elif self._card_held:  # a rephrase owns the card; the list would sit beside it
            log.debug("Badge click ignored while the card is held")
        elif self._snapshot is not None:
            self._show_popup()

    def _show_popup(self) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            return
        self._hide_card()
        screen = screen_for(snapshot.field_rect.left, snapshot.field_rect.top, self._screens_provider())
        bounds = screen.available if screen else self._badge.geometry()
        self._popup.show_issues(
            self._matches, self._app_name_provider(snapshot), self._badge.geometry(), bounds,
            text=snapshot.text, accent=self._config_provider().tray_color,
            # No AI while the server is unreachable: findings would wait for a recheck that never comes.
            ai_available=self._ai_available() and self._state is not BadgeState.ERROR,
            has_saved_position=self._saved_spot(snapshot) is not None,
        )
        if self._state is BadgeState.CHECKING:  # no result yet: the list would say "No issues found."
            self._popup.show_status(CHECKING_STATUS if self._will_check(snapshot) else TOO_SHORT_STATUS)

    def _on_replacement_chosen(self, match: Match, replacement: str) -> None:
        if self._snapshot is None:
            return
        self.request_replace(ReplaceRequest.build(self._snapshot, match, replacement))

    def request_replace(self, request: ReplaceRequest) -> None:
        """Hand a correction to the monitor's checked replace path, as the card and popup do."""
        self._pending_edit = PendingEdit.from_request(request)
        self._typed = True  # a correction is an edit: show that it is being checked
        self._release_popup(CHECKING_STATUS)
        self._set_state(BadgeState.CHECKING)
        self.refresh()
        self.replace_requested.emit(request)

    def apply_first_suggestion(self) -> bool:
        """Keyboard alternative to the popup: apply the first LanguageTool suggestion, never an AI one."""
        if self._snapshot is None:
            return False
        for match in self._matches:
            if match.replacements and not is_ai_match(match):  # AI findings are unverified: never applied blind
                self._on_replacement_chosen(match, match.replacements[0])
                return True
        return False

    def _on_add_word(self, match: Match) -> None:
        word = match.error_text.strip()
        self.add_word_requested.emit(word)
        if not self._popup.isVisible():  # added from the card: a notice would wait in the hidden popup
            return
        self._popup.show_notice(f"Added “{word}” to your dictionary.", "personal_dictionary", word)

    def _on_disable_rule(self, match: Match) -> None:
        label = match.short_message or match.category or match.rule_id
        self.disable_rule_requested.emit(match.rule_id, label)
        self._popup.show_notice(f"Turned off “{label}” checks.", "disabled_rules", match.rule_id)

    def _on_disable_app(self) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            return
        self.disable_app_requested.emit(snapshot.process_name)
        name = self._app_name_provider(snapshot)
        self._turned_off(f"Checking is off in {name}.", "disabled_apps", snapshot.process_name)

    def _on_disable_window(self) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            return
        self.disable_window_requested.emit(snapshot.window_title)
        self._turned_off("Checking is off in this window.", "disabled_windows", snapshot.window_title)

    def _turned_off(self, message: str, field: str, value: str) -> None:
        """Forget the field and leave only the Undo notice on screen."""
        self._snapshot = None
        self._server_matches = ()
        self._matches = ()
        self._ai_key, self._ai_matches = None, ()
        self._set_state(BadgeState.CHECKING)
        self._sync_underlines()
        self._hide_badge()
        self._popup.show_notice_only(message, field, value)

    def _on_settings(self) -> None:
        if not self._popup.is_pinned:
            self._popup.hide()
        self.settings_requested.emit()


def visible_field(snapshot: FieldSnapshot, screens: Sequence[ScreenInfo]) -> tuple[QRect, ScreenInfo | None]:
    """The field in logical coordinates, cut to its screen's available area, and that screen."""
    field = to_logical_rect(snapshot.field_rect, screens)
    screen = screen_for(snapshot.field_rect.left, snapshot.field_rect.top, screens)
    return (field.intersected(screen.available) if screen else field), screen


def badge_position(snapshot: FieldSnapshot, screens: Sequence[ScreenInfo]) -> QPoint:
    """Where to put the badge, in logical coordinates.

    - Single-line fields (search boxes, inputs): just outside the right edge, vertically
      centred, because sites put their own icons (clear, search) inside the right end.
    - Taller fields: inside the bottom-right corner of the visible part.
    - Fields too small or off screen: next to the caret.
    """
    field = to_logical_rect(snapshot.field_rect, screens)
    screen = screen_for(snapshot.field_rect.left, snapshot.field_rect.top, screens)
    visible = field.intersected(screen.available) if screen else field
    if visible.width() >= 2 * BADGE_SIZE and visible.height() > 0:
        centred_y = visible.center().y() - BADGE_SIZE // 2
        if visible.height() <= SINGLE_LINE_MAX_HEIGHT:
            outside_x = visible.right() + BADGE_MARGIN
            if screen is None or outside_x + BADGE_SIZE <= screen.available.right():
                return QPoint(outside_x, centred_y)
            return QPoint(visible.right() - BADGE_SIZE - BADGE_MARGIN, centred_y)
        return QPoint(
            visible.right() - BADGE_SIZE - BADGE_MARGIN,
            visible.bottom() - BADGE_SIZE - BADGE_MARGIN,
        )
    if snapshot.caret_rect is not None:
        caret = to_logical_rect(snapshot.caret_rect, screens)
        return QPoint(caret.right() + BADGE_MARGIN, caret.bottom() - BADGE_SIZE)
    return QPoint(field.right() - BADGE_SIZE, field.bottom() - BADGE_SIZE)
