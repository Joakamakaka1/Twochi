"""The scoped function that gives the caretaker their partner's sensitive topics has
one caller (ADR 0018): the turn's render. A grep, as an import contract cannot see a
method call."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCES = [ROOT / "packages", ROOT / "apps"]


def calls_of(needle: str) -> set[str]:
    found: set[str] = set()
    for base in SOURCES:
        for path in base.rglob("*.py"):
            parts = path.relative_to(ROOT).parts
            if "tests" in parts or ".venv" in parts:
                continue
            if needle in path.read_text(encoding="utf-8"):
                found.add("/".join(parts))
    return found


def test_only_the_turn_reads_the_ficha_through_the_scoped_function() -> None:
    assert calls_of("traits.for_turn(") == {
        "packages/application/src/twochi_application/chat.py"
    }
    assert calls_of("persona_traits_for_turn") == {
        "packages/data/src/twochi_data/persona.py"
    }


def test_only_the_turn_reads_style_samples_through_the_scoped_function() -> None:
    assert calls_of("style_samples.for_turn(") == {
        "packages/application/src/twochi_application/chat.py"
    }
    assert calls_of("style_samples_for_turn") == {
        "packages/data/src/twochi_data/style_samples.py"
    }
