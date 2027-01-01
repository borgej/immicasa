"""The language of the app. The texts in the code are Norwegian; core/english.py has the English ones.

Many texts are read when a module is loaded, so main.py calls use() before it loads any of them. Another choice in the settings
holds from the next start."""

from __future__ import annotations

import ctypes

CHOICES = {"system": "", "no": "Norsk", "en": "English"}       # each by its own name, for those who do not read the other
NORWEGIAN = {0x14, 0x3B}                        # Windows' numbers for Norwegian (both kinds) and Sami

english = False
_words: dict[str, str] = {}


def use(choice: str) -> None:
    """system: Norwegian when Windows is, and English for everybody else."""
    global english, _words
    english = choice == "en" or (choice != "no" and _windows() & 0x3FF not in NORWEGIAN)
    if english:
        from core.english import WORDS
        _words = WORDS
    else:
        _words = {}


def current() -> str:
    return "en" if english else "no"


def _windows() -> int:
    return ctypes.windll.kernel32.GetUserDefaultUILanguage()


def tr(text: str, **parts) -> str:
    """The text in the language of the app. tr("Søk: {what}", what=query): the parts are put in afterwards, so they may contain anything."""
    text = _words.get(text, text)
    return text.format(**parts) if parts else text


def many(n: int, one: str, more: str, **parts) -> str:
    """One of two texts: many(n, "1 fil", "{n} filer"). {n} is the number as people write it."""
    return tr(one if n == 1 else more, n=number(n), **parts)


def number(n: int) -> str:
    return f"{n:,}" if english else f"{n:,}".replace(",", "\u00a0")


def decimal(number: str) -> str:
    """'1.5' as it is written in the language."""
    return number if english else number.replace(".", ",")


def speed(per_second: float) -> str:
    """How fast: '12,4 MiB/s'. The same units as room(), with per second on top."""
    for limit, unit in ((2**30, "GiB"), (2**20, "MiB"), (2**10, "KiB")):
        if per_second >= limit:
            return decimal(f"{per_second / limit:.1f} {unit}/s")
    return decimal(f"{per_second:.0f} B/s")
