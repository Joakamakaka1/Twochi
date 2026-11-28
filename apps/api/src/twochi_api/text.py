"""The one rule for what a person writes: a trait, a style sample and a chat message.

Each is trimmed, holds no invisible character and has something to read. Invisible are
the controls (Cc), the format characters (Cf) and the line and paragraph separators (Zl,
Zp): they would make a text look empty, split or reversed, or carry what nobody sees,
such as the tag characters. Each use keeps only what it needs: a message its line
breaks, a sample the zero-width joiner inside emoji. Something to read is a letter, a
digit, a punctuation mark or a symbol, so a lone variation selector or combining mark is
not.
The front applies the same rule before sending (shared/lib/text.ts).
"""

import unicodedata
from collections.abc import Callable

from pydantic import AfterValidator

_INVISIBLE = frozenset({"Cc", "Cf", "Zl", "Zp"})
_READABLE = frozenset({"L", "N", "P", "S"})

LINE_BREAK = "\n"
JOINER = "\u200d"


def _readable(keep: str) -> Callable[[str], str]:
    def check(text: str) -> str:
        if any(c not in keep and unicodedata.category(c) in _INVISIBLE for c in text):
            raise ValueError("the text holds invisible characters")
        if not any(unicodedata.category(c)[0] in _READABLE for c in text):
            raise ValueError("the text has nothing to read")
        return text

    return check


# A trait: one line, nothing invisible.
Readable = AfterValidator(_readable(""))
# A chat message: its line breaks stay.
ReadableLines = AfterValidator(_readable(LINE_BREAK))
# A style sample: the joiner inside emoji stays (decided 2026-11-29).
ReadableWithJoiners = AfterValidator(_readable(JOINER))
