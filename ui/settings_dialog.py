"""The settings window. Only the brightness of the display is shown live; the rest applies on Lagre."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QFormLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QPushButton, 
                               QVBoxLayout)

from core import opener
from core.language import CHOICES, decimal, tr
from core.config import GAMMA_SHOWN
from ui.glass import Dialog
from ui.theme import Button, Check, Choice, Slider

AREAS = (("middle", tr("Dra med musehjulet trykket inn")), ("right", tr("Dra med høyre museknapp")), ("off", tr("Av")))
WHEELS = (("step", tr("Blar mellom bilder")), ("zoom", tr("Zoomer inn og ut")))
FITS = (("whole", tr("Hele bildet i vinduet")), ("own", tr("Hele bildet, ikke forstørret")),
        ("actual", tr("Faktisk størrelse (100 %)")), ("width", tr("Hele bredden")),
        ("height", tr("Hele høyden")), ("fill", tr("Fyll hele vinduet")))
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


GLASSES = (("auto", tr("Som Windows")), ("on", tr("På")), ("off", tr("Av")))


class SettingsDialog(Dialog):
    gamma_moved = Signal(float)

    def __init__(self, parent, conf: dict):
        super().__init__(parent)
        self.setWindowTitle(tr("Innstillinger"))
        self.setMinimumWidth(960)
        self.previous_key, self.next_key = self._key(conf["key_previous"]), self._key(conf["key_next"])
        self.previous_key.setAccessibleName(tr("Ekstra tast for forrige bilde"))
        self.next_key.setAccessibleName(tr("Ekstra tast for neste bilde"))
        self.area, self.wheel = self._choice(AREAS, conf["zoom_area"]), self._choice(WHEELS, conf["wheel"])
        self.fit = self._choice(FITS, conf["fit"])
        self.fit.set_glyphs("whole", "own_size", "actual", "width", "height", "fill")
        self.fit.setAccessibleName(tr("Størrelsen bildene vises i"))
        self.keep_zoom = Check(tr("&Behold zoom og utsnitt når du blar"), checked=conf["keep_zoom"])
        self.crisp = Check(tr("Skarpe piksler ved &høy zoom"), checked=conf["crisp"])
        self.crisp.setToolTip(tr("Viser hvert punkt i bildet som en firkant i stedet for å glatte det ut"))
        self.autoplay = Check(tr("&Start videoer automatisk"), checked=conf["autoplay"])
        self.loop = Check(tr("Spill &om igjen til jeg blar videre"), checked=conf["loop"])
        self.in_files = Check(tr("Lagre også i bil&defilene"), checked=conf["in_files"])
        self.updates = Check(tr("Se etter n&y versjon når appen starter"), checked=conf["updates"])
        self.updates_auto = Check(tr("Oppdater uten &å spørre"), checked=conf["updates_auto"])
        self.updates_auto.setEnabled(conf["updates"])
        self.updates.toggled.connect(self.updates_auto.setEnabled)
        self.offered = opener.registered()
        self.opener = Check(tr("Tilby ImmiCasa når &jeg åpner bilder i Utforsker"), checked=self.offered)
        self.opener.setEnabled(opener.packed() or self.offered)        # there is no program to offer when it runs from the source
        self.people_by = self._choice((("count", tr("Flest bilder")), ("name", tr("Navn"))), conf["people_by"])
        self.people_by.set_glyphs("photos", "letters")
        self.people_by.setAccessibleName(tr("Rekkefølgen på personer"))
        self.faces = Check(tr("F&inn ansikter i bildene"), checked=bool(conf["faces"]))
        self.faces_closely = Check(tr("Let mer gr&undig i videoer (tar lengre tid)"), checked=conf["faces_closely"])
        self.faces_closely.setToolTip(tr("Ser på et bilde i sekundet i stedet for hvert tredje, og finner flere av dem som bare er med et øyeblikk. Gjelder videoer på PC-en."))
        self.faces_closely.setEnabled(self.faces.isChecked())
        self.faces.toggled.connect(self.faces_closely.setEnabled)
        self.faces_immich = Check(tr("Kjenn igjen dem so&m har navn i Immich"), checked=conf["faces_immich"])
        self.faces_immich.setEnabled(self.faces.isChecked() and bool(conf["server"]))
        self.faces.toggled.connect(lambda on: self.faces_immich.setEnabled(on and bool(conf["server"])))
        self.glass = self._choice(GLASSES, conf["glass"])
        self.glass.set_glyphs("pc", "album", "close")
        self.glass.setAccessibleName(tr("Glass"))
        self.second_screen = Check(tr("Bruk den andre s&kjermen"), checked=conf["second_screen"])
        self.area.set_glyphs("zoom_in", "zoom_in", "close")
        self.wheel.set_glyphs("slides", "zoom_in")
        self.area.setAccessibleName(tr("Zoom til område"))
        self.wheel.setAccessibleName(tr("Rulling med musehjulet"))
        least, most = GAMMA_SHOWN
        self.gamma = Slider(Qt.Orientation.Horizontal, minimum=round(least * 100), maximum=round(most * 100))
        self.gamma.setPageStep(10)
        self.gamma.setAccessibleName(tr("Standardgamma"))
        self.gamma_value = QLabel()
        self.gamma_value.setMinimumWidth(36)
        self.gamma.valueChanged.connect(self._gamma_changed)
        reset = Button("reset", tr("&Nullstill"), kind="plain")
        reset.clicked.connect(lambda: self.gamma.setValue(100))
        light = QHBoxLayout()
        light.setSpacing(12)
        light.addWidget(self.gamma, 1)
        light.addWidget(self.gamma_value)
        light.addWidget(reset)
        self.language = self._choice(((k, tr("Som Windows") if k == "system" else name) for k, name in CHOICES.items()), conf["language"])
        self.language.set_glyphs("pc", "globe", "globe")
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("problem", True)
        self.ok = QPushButton(tr("&Lagre"), default=True)
        self.ok.setProperty("kind", "primary")
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton(tr("&Avbryt"))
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
            side.setSpacing(8)
            columns.addLayout(side, 1)
        lay.addLayout(columns)
        for column, title, note, rows in (
                (0, tr("Bla mellom bilder"), tr("Piltastene og Page Up/Page Down virker alltid. Her kan du velge én tast til for hver."),
                 ((tr("&Forrige bilde"), self.previous_key), (tr("N&este bilde"), self.next_key))),
                (1, tr("Visning og zoom"), tr("Klikk med samme museknapp for å gå tilbake til vanlig størrelse. Ctrl og hjulet "
                 "zoomer alltid."),
                 ((tr("&Vis bildene"), self.fit), ("", self.keep_zoom), ("", self.crisp), (tr("&Zoom til område"), self.area), (tr("&Rulling med hjulet"), self.wheel))),
                (0, tr("Lysstyrke på skjermen"), tr("Gjør alle bilder lysere eller mørkere mens du ser på dem. Selve bildene endres ikke."),
                 ((tr("S&tandardgamma"), light),)),
                (0, tr("Språk (Language)"), tr("Språket gjelder fra neste gang du åpner appen."), ((tr("S&pråk"), self.language),)),
                (0, tr("Oppdateringer"), tr("Hentes fra GitHub, som bare får vite hvilken versjon du har."), (("", self.updates), ("", self.updates_auto))),
                (0, tr("Personer"), tr("Ansiktene i lokale filer finnes på denne PC-en, uten at noe sendes til andre."),
                 ((tr("Rekkef&ølge"), self.people_by), ("", self.faces), ("", self.faces_closely), ("", self.faces_immich))),
                (1, tr("Bildetekst og etiketter på PC-en"), tr("Slår du på dette, finner andre programmer dem også. Selve bildet endres ikke. JPEG og PNG får dem i filen, og "
                 "andre typer i en .xmp-fil ved siden av. Immich ser på en endret fil som et nytt bilde hvis du laster den opp en gang til."),
                 (("", self.in_files),)),
                (1, tr("Video"), "", (("", self.autoplay), ("", self.loop))),
                (1, tr("Glass"), tr("Knapper og paneler ligger oppå bildene, som skimtes gjennom dem."), ((tr("&Gjennomsiktig"), self.glass),)),
                (1, tr("Utforsker"), tr("Dobbeltklikk viser bildet i et eget vindu, og du kan bla i resten av mappen. Du velger selv i Windows hvilke filtyper det gjelder."),
                 (("", self.opener),)),
                *([(0, tr("Fullskjerm"), tr("F11 viser bare bildet. Flytt musen til kanten for å få fram knappene."),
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
            lay_in.addSpacing(4)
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
        inner.setPlaceholderText(tr("Klikk og trykk en tast"))
        inner.setAccessibleName(tr("Tast"))
        return edit

    @staticmethod
    def _choice(options, value: str) -> Choice:
        box = Choice()
        for key, label in options:
            box.addItem(label, key)
        box.setCurrentIndex(max(0, box.findData(value)))
        return box

    def _gamma_changed(self, value: int) -> None:
        self.gamma_value.setText(decimal(f"{value / 100:.2f}"))
        self.gamma_moved.emit(value / 100)

    def _check(self) -> None:
        keys = [k.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                for k in (self.previous_key, self.next_key)]
        taken = [QKeySequence(k).toString(QKeySequence.SequenceFormat.NativeText) for k in keys if k in TAKEN]
        self.problem.setText(tr("«{key}» er allerede i bruk i appen. Velg en annen tast.", key=taken[0]) if taken else
                             tr("Forrige og neste kan ikke ha samme tast.") if keys[0] and keys[0] == keys[1] else "")
        self.problem.setVisible(bool(self.problem.text()))
        self.ok.setEnabled(not self.problem.text())

    def values(self) -> dict:
        text = lambda k: k.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return {"key_previous": text(self.previous_key), "key_next": text(self.next_key),
                "zoom_area": self.area.currentData(), "wheel": self.wheel.currentData(), "fit": self.fit.currentData(), "in_files": self.in_files.isChecked(), "keep_zoom": self.keep_zoom.isChecked(), "crisp": self.crisp.isChecked(),
                "glass": self.glass.currentData(), "language": self.language.currentData(), "autoplay": self.autoplay.isChecked(), "loop": self.loop.isChecked(),
                "people_by": self.people_by.currentData(), "faces_immich": self.faces_immich.isChecked(), "faces_closely": self.faces_closely.isChecked(), "second_screen": self.second_screen.isChecked(),
                "gamma": self.gamma.value() / 100, "updates": self.updates.isChecked(), "updates_auto": self.updates_auto.isChecked()}
