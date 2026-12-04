"""Filtering of LanguageTool matches by personal dictionary words and ignored issues.

An ignored issue is a (rule id, flagged text) pair. Ignore saves it in Config.ignored_matches as
"RULE_ID|flagged text", so it stays hidden after a restart; flagged text longer than
MAX_SAVED_IGNORE_CHARS is ignored for this session only, to keep long passages of typed text
out of config.json.
"""

from __future__ import annotations

from collections.abc import Iterable

from proofline.config import IGNORE_SEPARATOR
from proofline.lt_client import Match

MAX_SAVED_IGNORE_CHARS = 100

SPELLING_CATEGORY_IDS = frozenset({"TYPOS"})
SPELLING_RULE_MARKERS = ("MORFOLOGIK", "HUNSPELL", "SPELLER")


def is_spelling_match(match: Match) -> bool:
    """Return True when the match is a spelling issue, by category or by rule id."""
    if match.category_id in SPELLING_CATEGORY_IDS:
        return True
    rule_id = match.rule_id.upper()
    return any(marker in rule_id for marker in SPELLING_RULE_MARKERS)


def ignore_key(match: Match) -> tuple[str, str]:
    """Return the key used to ignore a match: its rule id and flagged text."""
    return (match.rule_id, match.error_text)


def ignore_entry(match: Match) -> str | None:
    """The Config.ignored_matches entry for match, or None when it may only be ignored for now."""
    rule_id, text = ignore_key(match)
    if not rule_id or IGNORE_SEPARATOR in rule_id or not text.strip() or len(text) > MAX_SAVED_IGNORE_CHARS:
        return None
    return f"{rule_id}{IGNORE_SEPARATOR}{text}"


def saved_ignore_keys(entries: Iterable[str]) -> frozenset[tuple[str, str]]:
    """The ignore keys of Config.ignored_matches entries; malformed entries are skipped."""
    keys = set()
    for entry in entries:
        rule_id, separator, text = entry.partition(IGNORE_SEPARATOR)
        if rule_id and separator and text:
            keys.add((rule_id, text))
    return frozenset(keys)


def ignore_entry_label(entry: str) -> str:
    """How an entry is shown in Settings: the flagged text, then the rule id."""
    rule_id, _separator, text = entry.partition(IGNORE_SEPARATOR)
    return f"“{text}” ({rule_id})" if text else entry


def _normalise_word(word: str) -> str:
    return word.strip().casefold()


def _is_dictionary_word(match: Match, folded_words: frozenset[str]) -> bool:
    return is_spelling_match(match) and _normalise_word(match.error_text) in folded_words


def filter_matches(
    matches: tuple[Match, ...],
    dictionary: Iterable[str] = (),
    ignored: Iterable[tuple[str, str]] = (),
) -> tuple[Match, ...]:
    """Drop spelling matches whose text is in the dictionary and matches whose key is ignored.

    Dictionary comparison is case-insensitive. Order is preserved and the inputs are not modified.
    """
    folded_words = frozenset(word for word in map(_normalise_word, dictionary) if word)
    ignored_keys = frozenset(ignored)
    return tuple(
        match
        for match in matches
        if not _is_dictionary_word(match, folded_words) and ignore_key(match) not in ignored_keys
    )
