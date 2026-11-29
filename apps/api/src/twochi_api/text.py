"""The one rule for what a person writes: a trait, a style sample and a chat message.

Each is trimmed, holds nothing hidden and has something to read. Hidden are:

- the controls (Cc), the format characters (Cf) and the line and paragraph separators
  (Zl, Zp), but what each use keeps: a message its line breaks, a sample the zero-width
  joiner inside emoji;
- the variation selectors, but one emoji or text selector (U+FE0F, U+FE0E) right after
  a base, as emoji need it; the combining grapheme joiner (U+034F);
- more than MAX_MARKS combining marks on one base, or a mark with no base;
- tag characters, but a whole subdivision flag: U+1F3F4, its tags and the cancel tag;
- unassigned code points that no Unicode will ever draw: the unassigned default
  ignorables and the noncharacters.

Something to read is a letter, a digit, a punctuation mark or a symbol other than the
fillers that look blank, or any other code point this side's Unicode does not know yet
(Cn): the browser may run a newer Unicode than Python, and the front counts it the same,
so an emoji newer than ours is text on both sides. The front applies the same rule
before sending, dropping what it would refuse (shared/lib/text.ts).
"""

import unicodedata
from collections.abc import Callable

from pydantic import AfterValidator

LINE_BREAK = "\n"
JOINER = "\u200d"

# Enough for the accents of any language; Zalgo text and hidden payloads stack more.
MAX_MARKS = 4

_HIDDEN = frozenset({"Cc", "Cf", "Zl", "Zp"})
_MARKS = frozenset({"Mn", "Me"})
_READABLE = frozenset({"L", "N", "P", "S"})
_FILLERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")
_EMOJI_SELECTORS = frozenset("\ufe0e\ufe0f")
_GRAPHEME_JOINER = "\u034f"
_BLACK_FLAG = "\U0001f3f4"
_CANCEL_TAG = "\U000e007f"


def _is_tag_spec(character: str) -> bool:
    return 0xE0020 <= ord(character) <= 0xE007E


def _is_tag(character: str) -> bool:
    return 0xE0000 <= ord(character) <= 0xE007F


def _never_shows(character: str) -> bool:
    """Unassigned code points no Unicode will ever draw: the unassigned default
    ignorables (U+2065, U+FFF0 to U+FFF8, the rest of U+E0000 to U+E0FFF) and the
    noncharacters (U+FDD0 to U+FDEF and the last two of every plane)."""
    code = ord(character)
    return (
        code == 0x2065
        or 0xFFF0 <= code <= 0xFFF8
        or 0xE0000 <= code <= 0xE0FFF
        or 0xFDD0 <= code <= 0xFDEF
        or code & 0xFFFE == 0xFFFE
    )


def _is_variation_selector(character: str) -> bool:
    code = ord(character)
    return 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def hidden_in(text: str, keep: str = "") -> str | None:
    """What `text` hides, in words, or None if nothing."""
    after = "start"  # base, selector, mark or other
    marks = 0
    i = 0
    while i < len(text):
        character = text[i]
        if character == _BLACK_FLAG:
            end = i + 1
            while end < len(text) and _is_tag_spec(text[end]):
                end += 1
            if end > i + 1:
                if end == len(text) or text[end] != _CANCEL_TAG:
                    return "a flag cut short"
                end += 1
            i, after, marks = end, "base", 0
            continue
        category = unicodedata.category(character)
        if character in keep:
            after, marks = "other", 0
        elif _is_tag(character):
            return "tag characters"
        elif character in _EMOJI_SELECTORS:
            if after != "base":
                return "a variation selector out of place"
            after = "selector"
        elif _is_variation_selector(character) or character == _GRAPHEME_JOINER:
            return "a variation selector"
        elif _never_shows(character):
            return "code points that never show"
        elif category in _HIDDEN:
            return "invisible characters"
        elif category in _MARKS:
            if after == "start" or after == "other" or marks == MAX_MARKS:
                return "combining marks out of place"
            after, marks = "mark", marks + 1
        else:
            after, marks = "base", 0
        i += 1
    return None


def has_something_to_read(text: str) -> bool:
    """Whether `text` holds a letter, digit, punctuation mark or symbol that is not a
    blank filler, or a code point our Unicode does not know yet."""
    return any(
        character not in _FILLERS
        and (
            unicodedata.category(character)[0] in _READABLE
            or unicodedata.category(character) == "Cn"
        )
        for character in text
    )


def _readable(keep: str) -> Callable[[str], str]:
    def check(text: str) -> str:
        if (hidden := hidden_in(text, keep)) is not None:
            raise ValueError(f"the text holds {hidden}")
        if not has_something_to_read(text):
            raise ValueError("the text has nothing to read")
        return text

    return check


# A trait: one line, nothing hidden.
Readable = AfterValidator(_readable(""))
# A chat message: its line breaks stay.
ReadableLines = AfterValidator(_readable(LINE_BREAK))
# A style sample: the joiner inside emoji stays (decided 2026-11-29).
ReadableWithJoiners = AfterValidator(_readable(JOINER))
