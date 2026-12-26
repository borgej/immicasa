"""Norwegian for the few words Qt puts in by itself. It has no translation to Bokmål of its own."""

from __future__ import annotations

from pathlib import Path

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


PLACES = ("QPlatformTheme", "QMessageBox", "QDialogButtonBox", "QLineEdit", "QWidgetTextControl", "QAbstractSpinBox", "QScrollBar")    # who says them
READY = Path(__file__).with_name("norsk.qm")    # made by running this file


class Words(QTranslator):
    """Qt asks for words in the middle of its own work, on any thread, also while it holds the lock for reading pictures. If Python
    had to answer, that thread would wait for Python's lock, and whoever has that may be waiting for a picture: everything stops.
    So the words are in a file that Qt reads by itself, and there must be no methods here."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.load(str(READY))


def make() -> None:
    """Writes READY again after a change above."""
    import subprocess
    import tempfile
    from xml.etree import ElementTree

    import PySide6
    root = ElementTree.Element("TS", version="2.1", language="nb_NO")
    for place, words in (*((p, WORDS) for p in PLACES), ("QShortcut", KEYS)):
        context = ElementTree.SubElement(root, "context")
        ElementTree.SubElement(context, "name").text = place
        for source, word in words.items():
            message = ElementTree.SubElement(context, "message")
            ElementTree.SubElement(message, "source").text = source
            ElementTree.SubElement(message, "translation").text = word
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "norsk.ts"
        ElementTree.ElementTree(root).write(source, encoding="utf-8", xml_declaration=True)
        subprocess.check_call([Path(PySide6.__file__).with_name("lrelease.exe"), "-silent", source, "-qm", READY])


if __name__ == "__main__":
    make()
