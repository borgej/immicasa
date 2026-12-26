"""The settings window. Only the brightness of the display is shown live; the rest applies on Lagre."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QPushButton, QSlider,
                               QVBoxLayout)

from core.config import GAMMA_SHOWN
from ui.glass import Dialog
from ui.theme import Button, Check, Choice

AREAS = (("middle", "Dra med musehjulet trykket inn"), ("right", "Dra med høyre museknapp"), ("off", "Av"))
WHEELS = (("step", "Blar mellom bilder"), ("zoom", "Zoomer inn og ut"))
FITS = (("whole", "Hele bildet i vinduet"), ("own", "Hele bildet, ikke forstørret"),
        ("actual", "Faktisk størrelse (100 %)"), ("width", "Hele bredden"),
        ("height", "Hele høyden"), ("fill", "Fyll hele vinduet"))
TAKEN = {"Left", "Right", "PgUp", "PgDown", "Esc", "Space", "Del", "Return", "Enter", "Tab", "Shift+Tab", "Home", "End",
         "Up", "Down", "I", "E", "T", "M", "F11", "Ctrl+A", "Ctrl+R", "Ctrl+Shift+R", "Ctrl+Z", "Ctrl+Y", "F5", "Ctrl+F", "Ctrl+H", "Ctrl+D",
         "Ctrl+M", "Ctrl+Shift+M", "Ctrl+V", "F2", "Ctrl+E", "Ctrl+Shift+C", "Ctrl+Shift+F", "Ctrl+Shift+S", "Ctrl+4", "Ctrl+,"}


class KeyField(QKeySequenceEdit):
    """Esc and Enter belong to the window, not to the field."""

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        if e.key() in (K.Key_Escape, K.Key_Return, K.Key_Enter) and not (
                e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier):
            e.ignore()
        else:
            super().keyPressEvent(e)


GLASSES = (("auto", "Som Windows"), ("on", "På"), ("off", "Av"))


class SettingsDialog(Dialog):
    gamma_moved = Signal(float)

    def __init__(self, parent, conf: dict):
        super().__init__(parent)
        self.setWindowTitle("Innstillinger")
        self.setMinimumWidth(960)
        self.previous_key, self.next_key = self._key(conf["key_previous"]), self._key(conf["key_next"])
        self.previous_key.setAccessibleName("Ekstra tast for forrige bilde")
        self.next_key.setAccessibleName("Ekstra tast for neste bilde")
        self.area, self.wheel = self._choice(AREAS, conf["zoom_area"]), self._choice(WHEELS, conf["wheel"])
        self.fit = self._choice(FITS, conf["fit"])
        self.fit.set_glyphs("whole", "own_size", "actual", "width", "height", "fill")
        self.fit.setAccessibleName("Størrelsen bildene vises i")
        self.keep_zoom = Check("&Behold zoom og utsnitt når du blar", checked=conf["keep_zoom"])
        self.autoplay = Check("&Start videoer automatisk", checked=conf["autoplay"])
        self.loop = Check("Spill &om igjen til jeg blar videre", checked=conf["loop"])
        self.glass = self._choice(GLASSES, conf["glass"])
        self.glass.set_glyphs("pc", "album", "close")
        self.glass.setAccessibleName("Glass")
        self.second_screen = Check("Bruk den andre s&kjermen", checked=conf["second_screen"])
        self.area.set_glyphs("zoom_in", "zoom_in", "close")
        self.wheel.set_glyphs("slides", "zoom_in")
        self.area.setAccessibleName("Zoom til område")
        self.wheel.setAccessibleName("Rulling med musehjulet")
        least, most = GAMMA_SHOWN
        self.gamma = QSlider(Qt.Orientation.Horizontal, minimum=round(least * 100), maximum=round(most * 100))
        self.gamma.setPageStep(10)
        self.gamma.setAccessibleName("Standardgamma")
        self.gamma_value = QLabel()
        self.gamma_value.setMinimumWidth(36)
        self.gamma.valueChanged.connect(self._gamma_changed)
        reset = Button("reset", "&Nullstill", kind="plain")
        reset.clicked.connect(lambda: self.gamma.setValue(100))
        light = QHBoxLayout()
        light.setSpacing(12)
        light.addWidget(self.gamma, 1)
        light.addWidget(self.gamma_value)
        light.addWidget(reset)
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("problem", True)
        self.ok = QPushButton("&Lagre", default=True)
        self.ok.setProperty("kind", "primary")
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton("&Avbryt")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(10)
        columns = QHBoxLayout()                 # side by side, or it would be too tall for a small screen
        columns.setSpacing(40)
        sides = [QVBoxLayout(), QVBoxLayout()]
        for side in sides:
            side.setSpacing(10)
            columns.addLayout(side, 1)
        lay.addLayout(columns)
        for column, title, note, rows in (
                (0, "Bla mellom bilder", "Piltastene og Page Up/Page Down virker alltid. Her kan du velge én tast til for hver.",
                 (("&Forrige bilde", self.previous_key), ("N&este bilde", self.next_key))),
                (1, "Visning og zoom", "Klikk med samme museknapp for å gå tilbake til vanlig størrelse. Ctrl og hjulet "
                 "zoomer alltid.",
                 (("&Vis bildene", self.fit), ("", self.keep_zoom), ("&Zoom til område", self.area), ("&Rulling med hjulet", self.wheel))),
                (0, "Lysstyrke på skjermen", "Gjør alle bilder lysere eller mørkere mens du ser på dem. Selve bildene endres ikke.",
                 (("S&tandardgamma", light),)),
                (1, "Video", "", (("", self.autoplay), ("", self.loop))),
                (1, "Glass", "Knapper og paneler ligger oppå bildene, som skimtes gjennom dem.", (("&Gjennomsiktig", self.glass),)),
                *([(0, "Fullskjerm", "F11 viser bare bildet. Flytt musen til kanten for å få fram knappene.",
                    (("", self.second_screen),))] if len(QGuiApplication.screens()) > 1 else [])):
            lay_in = sides[column]
            head = QLabel(title)
            head.setProperty("heading", True)
            text = QLabel(note, wordWrap=True)
            text.setProperty("muted", True)
            form = QFormLayout()
            form.setHorizontalSpacing(20)
            form.setVerticalSpacing(8)
            for label, field in rows:
                if not label:
                    form.addRow("", field) if len(rows) > 2 else form.addRow(field)
                    continue
                name = QLabel(label)
                name.setFixedWidth(130)         # the fields line up across the groups
                name.setBuddy(self.gamma if field is light else field)
                form.addRow(name, field)
            lay_in.addWidget(head)
            if note:
                lay_in.addWidget(text)
            lay_in.addLayout(form)
            lay_in.addSpacing(12)
        for side in sides:
            side.addStretch()
        lay.addWidget(self.problem)
        lay.addLayout(buttons)
        self.gamma.setValue(round(conf["gamma"] * 100))
        self._gamma_changed(self.gamma.value())
        for key in (self.previous_key, self.next_key):
            key.keySequenceChanged.connect(lambda _s: self._check())
        self._check()
        self.ok.setFocus()

    def _key(self, text: str) -> QKeySequenceEdit:
        edit = KeyField(QKeySequence(text, QKeySequence.SequenceFormat.PortableText))
        edit.setMaximumSequenceLength(1)
        edit.setClearButtonEnabled(True)
        inner = edit.findChild(QLineEdit)
        inner.setPlaceholderText("Klikk og trykk en tast")
        inner.setAccessibleName("Tast")
        return edit

    @staticmethod
    def _choice(options, value: str) -> Choice:
        box = Choice()
        for key, label in options:
            box.addItem(label, key)
        box.setCurrentIndex(max(0, box.findData(value)))
        return box

    def _gamma_changed(self, value: int) -> None:
        self.gamma_value.setText(f"{value / 100:.2f}".replace(".", ","))
        self.gamma_moved.emit(value / 100)

    def _check(self) -> None:
        keys = [k.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                for k in (self.previous_key, self.next_key)]
        taken = [QKeySequence(k).toString(QKeySequence.SequenceFormat.NativeText) for k in keys if k in TAKEN]
        self.problem.setText(f"«{taken[0]}» er allerede i bruk i appen. Velg en annen tast." if taken else
                             "Forrige og neste kan ikke ha samme tast." if keys[0] and keys[0] == keys[1] else "")
        self.problem.setVisible(bool(self.problem.text()))
        self.ok.setEnabled(not self.problem.text())

    def values(self) -> dict:
        text = lambda k: k.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return {"key_previous": text(self.previous_key), "key_next": text(self.next_key),
                "zoom_area": self.area.currentData(), "wheel": self.wheel.currentData(), "fit": self.fit.currentData(), "keep_zoom": self.keep_zoom.isChecked(),
                "glass": self.glass.currentData(), "autoplay": self.autoplay.isChecked(), "loop": self.loop.isChecked(),
                "second_screen": self.second_screen.isChecked(),
                "gamma": self.gamma.value() / 100}
