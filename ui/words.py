"""Norwegian for the few words Qt puts in by itself. It has no translation to Bokmål of its own."""

from __future__ import annotations

from PySide6.QtCore import QTranslator

WORDS = {
    "Cancel": "Avbryt", "&Cancel": "&Avbryt", "Show Details...": "Vis detaljer …", "Hide Details...": "Skjul detaljer",
    "&Undo": "&Angre", "&Redo": "&Gjør om", "Cu&t": "Klipp &ut", "&Copy": "&Kopier", "&Paste": "&Lim inn",
    "Delete": "Slett", "Select All": "Merk alt",
    "&Step up": "&Opp", "Step &down": "&Ned", "&Select All": "&Merk alt",
    "Scroll here": "Rull hit", "Top": "Øverst", "Bottom": "Nederst", "Left edge": "Helt til venstre", "Right edge": "Helt til høyre",
    "Page up": "Side opp", "Page down": "Side ned", "Page left": "Side til venstre", "Page right": "Side til høyre",
    "Scroll up": "Rull opp", "Scroll down": "Rull ned", "Scroll left": "Rull til venstre", "Scroll right": "Rull til høyre",
}
KEYS = {                                        # as they are written on a Norwegian keyboard, or said
    "Space": "Mellomrom", "Left": "Venstre", "Right": "Høyre", "Up": "Opp", "Down": "Ned", "Return": "Enter", "Backspace": "Tilbake",
}


class Words(QTranslator):
    def translate(self, context: str, source: str, _comment: str | None = None, _n: int = -1) -> str | None:
        return (KEYS if context == "QShortcut" else WORDS).get(source)

    def isEmpty(self) -> bool:
        return False
