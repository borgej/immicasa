"""The settings window. Only the brightness of the display is shown live; the rest applies on Lagre."""

from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from core import opener, parts
from core.language import CHOICES, decimal, many, number, tr
from core import config as C
from core.library import file_size
from core.config import FIELD_NAMES, GAMMA_SHOWN, SETTINGS_INDEX, SETTINGS_ROW, SETTINGS_WIDTH, TUNER_WORDS
from ui.backup_page import BackupPage
from ui.debug import KEYS, DebugPage
from ui.dialogs import show_rights
from ui.glass import Dialog
from ui.faces import DONE, OFF, words as faces_words
from ui.folders import ContactLine
from ui.reading import words as text_words
from ui.seeing import words as content_words
from ui.storage_page import StoragePage
from ui.theme import MODES, Button, Check, Choice, Slider, Toggle, icon, signed, theme

AREAS = (("middle", tr("Dra med musehjulet trykket inn")), ("right", tr("Dra med høyre museknapp")), ("off", tr("Av")))
FITS = (("whole", tr("Hele bildet i vinduet")), ("own", tr("Hele bildet, ikke forstørret")),
        ("actual", tr("Faktisk størrelse (100 %)")), ("width", tr("Hele bredden")),
        ("height", tr("Hele høyden")), ("fill", tr("Fyll hele vinduet")))
TAKEN = {"Left", "Right", "PgUp", "PgDown", "Esc", "Space", "Del", "Return", "Enter", "Tab", "Shift+Tab", "Home", "End",
         "Up", "Down", "I", "E", "T", "M", "F11", "Ctrl+A", "Ctrl+R", "Ctrl+Shift+R", "Ctrl+Z", "Ctrl+Y", "F5", "Ctrl+F", "Ctrl+H", "Ctrl+D",
         "Ctrl+M", "Ctrl+Shift+M", "Ctrl+V", "F2", "Ctrl+E", "Ctrl+Shift+C", "Ctrl+Shift+F", "Ctrl+Shift+S", "Ctrl+P", "Ctrl+4", "Ctrl+,", "Ctrl+Shift+D"}


class KeyField(QKeySequenceEdit):
    """Esc and Enter belong to the window, not to the field."""

    def keyPressEvent(self, e) -> None:
        K = Qt.Key
        if e.key() in (K.Key_Escape, K.Key_Return, K.Key_Enter) and not (
                e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier):
            e.ignore()
        else:
            super().keyPressEvent(e)


class SearchField(QLineEdit):
    """Esc clears the search first; only an empty field lets Esc through to the window."""

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
            e.accept()
            return
        super().keyPressEvent(e)


class Tuner(QWidget):
    """A slider with its value in words."""

    def __init__(self, name: str, hint: str, span: tuple[int, int], words, usual, value):
        super().__init__()
        self._words, self._usual, self._part = words, usual, isinstance(usual, float)       # a part of one is shown in hundredths
        self.slider = Slider(Qt.Orientation.Horizontal, minimum=span[0], maximum=span[1])
        self.slider.setAccessibleName(name.replace("&", ""))
        self.slider.setAccessibleDescription(hint)
        self.said = QLabel()
        self.said.setMinimumWidth(TUNER_WORDS)
        self.setToolTip(hint)
        self.setFocusProxy(self.slider)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.said)
        self.slider.valueChanged.connect(lambda n: self.said.setText(words(n)))
        self._put(value)

    def _put(self, value) -> None:
        self.slider.setValue(round(value * 100) if self._part else value)
        self.said.setText(self._words(self.slider.value()))

    def reset(self) -> None:
        self._put(self._usual)

    @property
    def value(self):
        return self.slider.value() / 100 if self._part else self.slider.value()


percent = lambda n: tr("{n} %", n=n)
SURE = tr("Lavere finner flere ansikter, også utydelige og fra siden, men tar oftere feil av andre ting.")
SMALL = tr("Hvor bredt et ansikt må være når bildet er 1440 punkter på den lengste siden. Lavere finner flere i bakgrunnen.")
TUNED = {
    "faces_sure": (tr("Hvor sikkert det må være"), SURE, C.FACE_SURE_RANGE, percent, C.FACE_SURE),
    "faces_small": (tr("Minste ansikt"), SMALL, C.FACE_SMALL_RANGE, lambda n: tr("{n} punkter", n=n), C.FACE_SMALL),
    "faces_film_sure": (tr("Hvor sikkert det må være"), SURE, C.FACE_SURE_RANGE, percent, C.FACE_SURE),
    "faces_film_small": (tr("Minste ansikt"), SMALL, C.FACE_SMALL_RANGE, lambda n: tr("{n} punkter", n=n), C.FACE_SMALL),
    "faces_film_every": (tr("Se på videoen hvert"), tr("Oftere finner flere av dem som bare er med et øyeblikk, men tar lengre tid."), C.FACE_GAP_RANGE,
                         lambda n: many(n, "sekund", "{n}. sekund"), C.FACE_FILM_GAP_S),
    "faces_film_most": (tr("Høyst så mange steder"), tr("I lange videoer blir det lengre mellom stedene, så det ikke blir flere enn dette."), C.FACE_PLACES_RANGE,
                        str, C.FACE_FILM_MOST),
    "faces_same": (tr("Likhet for samme person"), tr("Høyere blander sjeldnere to personer, men lar flere ansikter stå uten navn."), C.FACE_SAME_RANGE,
                   percent, C.FACE_SAME),
    "faces_group": (tr("Bilder før en ny person"), tr("Så mange like ansikter må til før noen uten navn vises blant personene."), C.FACE_GROUP_RANGE, str, C.FACE_GROUP)}
READ_TUNED = {
    "text_film_sure": (tr("Hvor sikkert det må være"), tr("Lavere finner mer, men gir flere treff på ting som ikke er tekst. Ingenting må leses på nytt."), C.READ_SHOW_RANGE, percent, C.READ_FILM_SHOW),
    "text_film_every": (tr("Se på videoen hvert"), tr("Oftere finner mer av teksten som bare vises et øyeblikk, men tar lengre tid."), C.READ_GAP_RANGE,
                        lambda n: many(n, "sekund", "{n}. sekund"), C.READ_FILM_GAP_S),
    "text_film_most": (tr("Høyst så mange steder"), tr("I lange videoer blir det lengre mellom stedene, så det ikke blir flere enn dette."), C.READ_PLACES_RANGE, str, C.READ_FILM_MOST)}
SEARCH_TUNED = {
    "content_near": (tr("Hvor godt det må passe"), tr("Høyere gir færre og sikrere treff. Lavere finner mer, men også bilder som ikke passer så godt."), C.LOOK_NEAR_RANGE, percent, C.LOOK_NEAR),
    "content_most": (tr("Høyst så mange treff"), tr("De som passer best, blir med."), C.LOOK_MOST_RANGE, lambda n: number(n * 100), C.LOOK_MOST),
    "content_like": (tr("Likhet for like bilder"), tr("Gjelder «Finn like bilder». Høyere finner færre, og de ligner mer."), C.LOOK_LIKE_RANGE, percent, C.LOOK_LIKE)}
PAGES = (("general", "settings", tr("Generelt")), ("show", "photos", tr("Visning")), ("people", "people", tr("Personer")), ("content", "search", tr("Innhold i bilder")), ("text", "text", tr("Tekst i bilder")),
         ("shots", "crop", tr("Skjermbilder")), ("files", "file", tr("Filer og Utforsker")), ("data", "pc", tr("Lokale data")), ("backup", "save", tr("Sikkerhetskopi")),
         ("immich", "server", "Immich"))
GLASSES = (("auto", tr("Som Windows")), ("on", tr("På")), ("off", tr("Av")))


class SettingsDialog(Dialog):
    gamma_moved = Signal(float)

    def __init__(self, parent, conf: dict, first_folder: str = ""):
        """first_folder: where to begin when a folder is to be chosen."""
        super().__init__(parent)
        self.setWindowTitle(tr("Innstillinger"))
        self._was = {name: conf[name] for name in TUNED}
        self.over = False                       # closed: answers that come now are too late
        self.wish = ""                          # what to do about the Immich server when the rest is saved: "connect" or "forget"
        server = conf["server"]
        self.b_server = signed(QPushButton(tr("Bytt Immi&ch-server …") if server else tr("Legg til Immi&ch-server …")), "server")
        self.b_server.clicked.connect(lambda: self._about_server("connect"))
        self.b_forget = signed(QPushButton(tr("Fjern server …")), "trash")
        self.b_forget.clicked.connect(lambda: self._about_server("forget"))
        self.b_forget.setVisible(bool(server))
        self.contact = ContactLine(tr("Kobler til {server} …", server=server))
        servers = QHBoxLayout()
        servers.setSpacing(8)
        servers.addWidget(self.b_server)
        servers.addWidget(self.b_forget)
        self.b_rights = signed(QPushButton(tr("Re&ttigheter …")), "info")
        self.b_rights.setToolTip(tr("Hva API-nøkkelen må ha lov til i Immich"))
        self.b_rights.clicked.connect(lambda: show_rights(self))
        servers.addWidget(self.b_rights)
        servers.addStretch()
        self.setMinimumWidth(SETTINGS_WIDTH)
        self.previous_key, self.next_key = self._key(conf["key_previous"]), self._key(conf["key_next"])
        self.previous_key.setAccessibleName(tr("Ekstra tast for forrige bilde"))
        self.next_key.setAccessibleName(tr("Ekstra tast for neste bilde"))
        self.area = self._choice(AREAS, conf["zoom_area"])
        self.fit = self._choice(FITS, conf["fit"])
        self.fit.set_glyphs("whole", "own_size", "actual", "width", "height", "fill")
        self.fit.setAccessibleName(tr("Størrelsen bildene vises i"))
        self.keep_zoom = Check(tr("&Behold zoom og utsnitt når du blar"), checked=conf["keep_zoom"])
        self.even = Check(tr("Alle miniatyrene li&ke store"), checked=conf["even"])
        self.thumb_text = Check(tr("Tekst &under miniatyrene"), checked=conf["thumb_text"])
        self.thumb_text.setToolTip(tr("Filnavnet under hvert bilde"))
        self.crisp = Check(tr("Skarpe piksler ved &høy zoom"), checked=conf["crisp"])
        self.crisp.setToolTip(tr("Viser hvert punkt i bildet som en firkant i stedet for å glatte det ut"))
        self.autoplay = Check(tr("&Start videoer automatisk"), checked=conf["autoplay"])
        self.loop = Check(tr("Spill &om igjen til jeg blar videre"), checked=conf["loop"])
        self.hide_names = QLineEdit(conf["hide_names"], placeholderText="Screenshot*")
        self.shots = Toggle(tr("Sett etikett på skjermbilder"), checked=conf["shots"])
        self.shots_state = QLabel(wordWrap=True)
        self.shots_state.setProperty("muted", True)
        self.shots_state.hide()
        self.shots_folders = QListWidget()
        self.shots_folders.setProperty("framed", True)
        self.shots_folders.setFixedHeight(C.SHOT_FOLDERS)
        self.shots_folders.setIconSize(QSize(16, 16))
        self.shots_folders.setAccessibleName(tr("Mapper med skjermbilder"))
        self.shots_folders.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.shots_folders.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._first_folder = first_folder
        add = Button("folder", tr("Legg til &mappe …"), slot=self._choose_folder, kind="plain")
        self.b_drop = Button("close", tr("&Fjern fra listen"), slot=self._drop_folder, kind="plain")
        self.b_drop.setEnabled(False)
        self.shots_folders.currentItemChanged.connect(lambda now, _was: self.b_drop.setEnabled(now is not None))
        for folder in conf["shots_folders"]:
            self._add_folder(folder)
        self.b_folders = QWidget()
        folders = QHBoxLayout(self.b_folders)
        folders.setContentsMargins(0, 0, 0, 0)
        folders.setSpacing(8)
        folders.addWidget(add)
        folders.addWidget(self.b_drop)
        folders.addStretch()
        self.shots_label = QLineEdit(conf["shots_label"], placeholderText=tr("Skjermbilde"))
        self.hide_on = Check(tr("Skjul skjermbilder i visningene og i søk"), checked=conf["hide"] and bool(conf["shots"] or (server and conf["hide_immich"])))
        self.hide_immich = Check(tr("Skjul dem i Immich også, ut fra filnavnet"), checked=conf["hide_immich"])
        self.hide_immich.setVisible(bool(server))
        self.hide_immich.setEnabled(self.hide_on.isChecked())
        self.hide_on.toggled.connect(self.hide_immich.setEnabled)
        self.hide_on.toggled.connect(lambda on: on and self.shots.setChecked(True))         # it is the label that is hidden
        self.shots.toggled.connect(lambda on: on or self.hide_on.setChecked(False))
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
        self.faces = Toggle(tr("Kjenn igjen ans&ikter"), checked=bool(conf["faces"]))
        self.tuned = {name: Tuner(*about, conf[name]) for name, about in TUNED.items()}
        self.again = Check(tr("Let gjennom alt &på nytt når jeg lagrer"))
        usual = Button("reset", tr("Vanlige &verdier"), kind="plain")
        usual.clicked.connect(lambda: [t.reset() for t in self.tuned.values()])
        by_name = lambda *names: tuple((TUNED[n][0], self.tuned[n]) for n in names)
        for w in (*self.tuned.values(), self.again, usual):
            w.setEnabled(self.faces.isChecked())
            self.faces.toggled.connect(w.setEnabled)
        last = QHBoxLayout()
        last.addWidget(self.again)
        last.addStretch()
        last.addWidget(usual)
        self.faces_immich = Check(tr("Kjenn igjen dem so&m har navn i Immich"), checked=conf["faces_immich"])
        self.faces_immich.setVisible(bool(server))
        self.content = Toggle(tr("Finn bilder ut fra innholdet"), checked=conf["content"])
        self.eye = Choice()
        for name, said in (("siglip2-l16", tr("Størst og tregest")), (C.LOOK_USUAL, tr("Vanlig")), ("siglip2-b32", tr("Raskest, litt mindre treffsikker"))):
            self.eye.addItem(f"{said} (SigLIP2 {name[8:].upper().replace('L', 'L-').replace('B', 'B-')}, {file_size(parts.size(parts.LOOKERS[name]))})", name)
        self.eye.setCurrentIndex(max(0, self.eye.findData(conf["content_model"] if conf["content_model"] in parts.LOOKERS else C.LOOK_USUAL)))
        self.eye.setAccessibleName(tr("Modell"))
        self._eye = self.eye.currentData()
        self.search_tuned = {name: Tuner(*about, conf[name]) for name, about in SEARCH_TUNED.items()}
        usual_search = Button("reset", tr("Vanlige verdier"), kind="plain")
        usual_search.clicked.connect(lambda: [t.reset() for t in self.search_tuned.values()])
        for w in (self.eye, *self.search_tuned.values(), usual_search):
            w.setEnabled(self.content.isChecked())
            self.content.toggled.connect(w.setEnabled)
        search_last = QHBoxLayout()
        search_last.addStretch()
        search_last.addWidget(usual_search)
        self.text = Toggle(tr("Finn bilder ut fra det som står i dem"), checked=conf["text"])
        self.reader = Choice()
        for name, said in (("medium", tr("Størst og tregest")), ("small", tr("Vanlig")), ("tiny", tr("Raskest, flere feil"))):
            self.reader.addItem(f"{said} (PP-OCRv6 {name}, {file_size(parts.size(parts.reader(name)) - parts.size(parts.LIBS))})", name)
        self.reader.setCurrentIndex(max(0, self.reader.findData(conf["text_model"] if conf["text_model"] in parts.READERS else "small")))
        self.reader.setAccessibleName(tr("Modell"))
        self._reader = self.reader.currentData()
        self.text_sure = Tuner(tr("Hvor sikkert det må være"), tr("Lavere finner mer, også utydelig håndskrift, men gir flere treff på ting som ikke er tekst. Ingenting må leses på nytt."),
                               C.READ_SHOW_RANGE, percent, C.READ_SHOW, conf["text_sure"])
        for w in (self.reader, self.text_sure):
            w.setEnabled(self.text.isChecked())
            self.text.toggled.connect(w.setEnabled)
        self.text_film = Toggle(tr("Se også etter tekst i videoer"), checked=conf["text_film"])
        self.read_tuned = {name: Tuner(*about, conf[name]) for name, about in READ_TUNED.items()}
        self.films_again = Check(tr("Les videoene på nytt når jeg lagrer"))
        usual_read = Button("reset", tr("Vanlige verdier"), kind="plain")
        usual_read.clicked.connect(lambda: [t.reset() for t in (self.text_sure, *self.read_tuned.values())])
        films_last = QHBoxLayout()
        films_last.addWidget(self.films_again)
        films_last.addStretch()
        films_last.addWidget(usual_read)

        def reads_films() -> None:
            self.text_film.setEnabled(self.text.isChecked())
            usual_read.setEnabled(self.text.isChecked())        # it is for the whole page
            for w in (*self.read_tuned.values(), self.films_again):
                w.setEnabled(self.text.isChecked() and self.text_film.isChecked())
        self.text.toggled.connect(reads_films)
        self.text_film.toggled.connect(reads_films)
        reads_films()
        self._works = {}                        # what is known about the work behind the three
        self.faces_state, self.content_state, self.text_state = (QLabel(wordWrap=True) for _ in range(3))
        for state, switch in ((self.faces_state, self.faces), (self.content_state, self.content), (self.text_state, self.text)):
            state.setProperty("muted", True)
            state.hide()
            switch.toggled.connect(self._tell_works)
        self.model = Choice()
        for name, said in (("antelopev2", tr("Mest nøyaktig, størst")), ("buffalo_l", tr("Vanlig")), ("buffalo_m", tr("Raskere, overser flere små ansikter")),
                           ("buffalo_s", tr("Raskest, kjenner igjen færre"))):
            self.model.addItem(f"{said} ({name}, {file_size(parts.size(parts.of(name)) - parts.size(parts.LIBS))})", name)
        self.model.setCurrentIndex(max(0, self.model.findData(conf["faces_model"] if conf["faces_model"] in parts.MODELS else parts.USUAL)))
        self._model = self.model.currentData()
        self.model.setAccessibleName(tr("Modell"))
        self.model.setEnabled(self.faces.isChecked())
        self.faces.toggled.connect(self.model.setEnabled)
        self.faces_immich.setEnabled(self.faces.isChecked() and bool(conf["server"]))
        self.faces.toggled.connect(lambda on: self.faces_immich.setEnabled(on and bool(conf["server"])))
        self.glass = self._choice(GLASSES, conf["glass"])
        self.glass.set_glyphs("pc", "album", "close")
        self.glass.setAccessibleName(tr("Glass"))
        self.theme = self._choice(zip(MODES, (tr("Som Windows"), tr("Lyst"), tr("Mørkt"))), conf["theme"])
        self.theme.set_glyphs("pc", "sun", "moon")
        self.theme.setAccessibleName(tr("Farger"))
        self.keep_searches = Check(tr("&Husk tidligere søk"), checked=conf["keep_searches"])
        self.second_screen = Check(tr("Bruk den an&dre skjermen"), checked=conf["second_screen"])
        self.area.set_glyphs("zoom_in", "zoom_in", "close")
        self.area.setAccessibleName(tr("Zoom til område"))
        least, most = GAMMA_SHOWN
        self.gamma = Slider(Qt.Orientation.Horizontal, minimum=round(least * 100), maximum=round(most * 100))
        self.gamma.setPageStep(10)
        self.gamma.setAccessibleName(tr("Lysstyrke på bildene"))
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
        self.storage, self.backup = StoragePage(parent), BackupPage(parent)
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("problem", True)
        self.ok = QPushButton(tr("&Lagre"), default=True)
        self.ok.setProperty("kind", "primary")
        signed(self.ok, "save")
        self.ok.clicked.connect(self.accept)
        cancel = signed(QPushButton(tr("&Avbryt")), "close")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(*C.DIALOG_MARGINS)
        lay.setSpacing(10)
        self.pages = QStackedWidget()
        self.find = SearchField(placeholderText=tr("Søk i innstillinger"), clearButtonEnabled=True)
        self.find.setAccessibleName(tr("Søk i innstillinger"))
        self.index = QListWidget()              # what the settings are about, at the left
        self.index.setAccessibleName(tr("Innstillinger"))
        self.index.setFixedWidth(SETTINGS_INDEX)
        self.index.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.index.setProperty("index", True)
        self._titles = {name: words for name, _, words in PAGES}
        self._names = [name for name, *_ in PAGES]
        self._groups: dict = {}                 # page -> its headings, so the search can find them
        self._asked = ""
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(self.find)
        left.addWidget(self.index)
        columns = QHBoxLayout()
        columns.setSpacing(28)
        columns.addLayout(left)
        columns.addWidget(self.pages, 1)
        lay.addLayout(columns, 1)
        sides = {}
        for name, glyph, words in PAGES:
            page = QWidget()
            sides[name] = side = QVBoxLayout(page)
            side.setContentsMargins(0, 0, 0, 0)
            side.setSpacing(8)
            self.pages.addWidget(page)
            self.index.addItem(QListWidgetItem(icon(glyph), words))
            self.index.item(self.index.count() - 1).setSizeHint(QSize(0, SETTINGS_ROW))
        self.index.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.index.setCurrentRow(0)
        for column, title, note, rows in (
                ("show", tr("Miniatyrer"), tr("Like store miniatyrer skjuler det som ikke får plass i ruten. Filene endres ikke."), (("", self.even), ("", self.thumb_text))),
                ("show", tr("Bla mellom bilder"), tr("Piltastene og Page Up/Page Down virker alltid. Her kan du velge én tast til for hver."),
                 ((tr("&Forrige bilde"), self.previous_key), (tr("N&este bilde"), self.next_key))),
                ("show", tr("Visning og zoom"), tr("Klikk med samme museknapp for å gå tilbake til vanlig størrelse. Ctrl og hjulet "
                 "zoomer alltid."),
                 ((tr("&Vis bildene"), self.fit), ("", self.keep_zoom), ("", self.crisp), (tr("&Zoom til område"), self.area))),
                ("general", tr("Utseende"), tr("Med glass skimtes bildene gjennom knappene og panelene oppå dem."), ((tr("Fa&rger"), self.theme), (tr("&Glass"), self.glass))),
                ("general", tr("Språk (Language)"), tr("Språket gjelder fra neste gang du åpner appen."), ((tr("S&pråk"), self.language),)),
                ("general", tr("Søk"), tr("De siste søkene vises når du klikker i søkefeltet. Slår du det av, fjernes også de som er lagret."), (("", self.keep_searches),)),
                ("general", tr("Oppdateringer"), tr("Hentes fra GitHub, som bare får vite hvilken versjon du har."), (("", self.updates), ("", self.updates_auto))),
                ("people", tr("Ansiktsgjenkjenning"), tr("Ansiktene i lokale filer finnes på denne PC-en, uten at noe sendes til andre."),
                 ((None, self.faces), (None, self.faces_state), (None, self.faces_immich), (tr("Rekkef&ølge"), self.people_by))),
                ("people", tr("Modell"), tr("Velger du en annen, lastes den ned, og alle bilder og videoer ses gjennom på nytt. Navnene blir stående. Modellene er bare for ikke-kommersiell bruk."),
                 (("", self.model),)),
                ("people", tr("Bilder"), "", by_name("faces_sure", "faces_small")),
                ("people", tr("Videoer"), "", by_name("faces_film_sure", "faces_film_small", "faces_film_every", "faces_film_most")),
                ("people", tr("Hvem er hvem"), tr("Navn du har gitt, blir stående uansett hva du velger her."),
                 (*by_name("faces_same", "faces_group"), ("", last))),
                ("files", tr("Bildetekst og etiketter på PC-en"), tr("Slår du på dette, finner andre programmer dem også. Selve bildet endres ikke. JPEG og PNG får dem i filen, og "
                 "andre typer i en .xmp-fil ved siden av.") + (" " + tr("Immich ser på en endret fil som et nytt bilde hvis du laster den opp en gang til.") if server else ""),
                 (("", self.in_files),)),
                ("immich", "Immich", "" if server else tr("Har du en Immich-server, kan du se og ordne bildene der også."),
                 (*([(None, self.contact)] if server else []), (None, servers))),
                ("shots", tr("Skjermbilder i lokale filer"), tr("De kjennes på navnet til filen eller mappen. * står for hva som helst, og ; skiller navnene. "
                 "Tar du etiketten av et bilde, blir den av. Den lagres bare i ImmiCasa, ikke i filene."),
                 ((None, self.shots), (None, self.shots_state), (tr("Navn"), self.hide_names), (tr("Etikett"), self.shots_label))),
                ("shots", tr("Mapper med skjermbilder"), tr("Alt i disse mappene, og i mappene under dem, regnes som skjermbilder, uansett hva filene heter."),
                 ((None, self.shots_folders), (None, self.b_folders))),
                ("shots", tr("Visning"), tr("Skjulte skjermbilder vises fortsatt i mapper og album, og når du velger etiketten. I et søk i lokale filer tar du dem med under «Filtre»."), ((None, self.hide_on), (None, self.hide_immich))),
                ("data", tr("Lokale data"), tr("Alt appen lagrer på denne PC-en. Bildene dine er ikke regnet med, og heller ikke originalene av dem du har redigert: "
                 "de ligger i en skjult mappe ved siden av bildet."), ((None, self.storage),)),
                ("backup", tr("Sikkerhetskopi"), tr("Ta vare på det du har gjort med lokale filer, til du starter på nytt eller får ny PC. Bildene og innstillingene er ikke med. "
                 "Filen viser hvem som er på bildene dine, så legg den et trygt sted."), ((None, self.backup),)),
                ("show", tr("Lysstyrke"), tr("Gjør alle bilder lysere eller mørkere mens du ser på dem. Selve bildene endres ikke."),
                 ((tr("Lyss&tyrke på bildene"), light),)),
                ("show", tr("Video"), "", (("", self.autoplay), ("", self.loop))),
                ("content", tr("Innhold i bilder i lokale filer"), tr("Skriv for eksempel strand eller fjell i søkefeltet, eller velg «Innhold i bildet» ved siden av det. Alt skjer på denne PC-en."),
                 ((None, self.content), (None, self.content_state))),
                ("content", tr("Modell"), tr("Velger du en annen, lastes den ned, og alle bilder ses på nytt. Så lenge det pågår, finner søket bare i dem som er sett. Den største bruker rundt fire ganger så lang tid som den vanlige, den raskeste under halvparten."), (("", self.eye),)),
                ("content", tr("Treff"), tr("Virker med en gang. Ingen bilder må ses på nytt."),
                 (*((SEARCH_TUNED[n][0], t) for n, t in self.search_tuned.items()), (None, search_last))),
                ("text", tr("Tekst i bilder i lokale filer"), tr("Søk som vanlig, eller velg «Tekst i bildet» ved siden av søkefeltet: da finnes også ord der en bokstav er lest feil. Teksten står under «Om bildet». Alt skjer på denne PC-en."),
                 ((None, self.text), (None, self.text_state))),
                ("text", tr("Modell"), tr("Velger du en annen, lastes den ned, og alle bilder leses på nytt. Trykt tekst leses best. Håndskrift leses også, men med flere feil."), (("", self.reader),)),
                ("text", tr("Treff i bilder"), "", ((tr("Hvor sikkert det må være"), self.text_sure),)),
                ("text", tr("Videoer"), tr("Videoene leses etter bildene, og det tar lengre tid. Teksten står under «Om bildet», og et klikk på den går dit i videoen. Hvor ofte det ses gjelder videoer som ikke er lest."),
                 ((None, self.text_film), *((READ_TUNED[n][0], t) for n, t in self.read_tuned.items()), (None, films_last))),
                ("files", tr("Utforsker"), tr("Dobbeltklikk viser bildet i et eget vindu, og du kan bla i resten av mappen. Du velger selv i Windows hvilke filtyper det gjelder."),
                 (("", self.opener),)),
                *([("show", tr("Fullskjerm"), tr("F11 viser bare bildet. Flytt musen til kanten for å få fram knappene."),
                    (("", self.second_screen),))] if len(QGuiApplication.screens()) > 1 else [])):
            lay_in = sides[column]
            head = QLabel(title)
            head.setProperty("heading", True)
            self._groups.setdefault(column, []).append((head, title))
            text = QLabel(note, wordWrap=True)
            text.setProperty("muted", True)
            form = QFormLayout()
            form.setHorizontalSpacing(20)
            form.setVerticalSpacing(8)
            for label, field in rows:
                if label is None:
                    form.addRow(field)
                    continue
                if not label:
                    form.addRow("", field) if len(rows) > 2 else form.addRow(field)
                    continue
                name = QLabel(label)
                name.setFixedWidth(FIELD_NAMES[column in ("people", "text", "content")])         # the fields line up across the groups
                name.setBuddy(self.gamma if field is light else field)
                form.addRow(name, field)
                if isinstance(field, Tuner):
                    name.setToolTip(field.toolTip())
            lay_in.addWidget(head)
            if note:
                lay_in.addWidget(text)
            lay_in.addLayout(form)
            lay_in.addSpacing(4)
        for side in sides.values():
            side.addStretch()
        self.debug: DebugPage | None = None
        QShortcut(QKeySequence(KEYS), self, lambda: self.show_debug(parent))
        lay.addWidget(self.problem)
        lay.addLayout(buttons)
        self.gamma.setValue(round(conf["gamma"] * 100))
        self._gamma_changed(self.gamma.value())
        for key in (self.previous_key, self.next_key):
            key.keySequenceChanged.connect(lambda _s: self._check())
        self.find.textChanged.connect(self._filter)
        self.index.currentRowChanged.connect(self._mark)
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
        for b in (self.ok, self.b_server, self.b_forget):       # they save the rest as well
            b.setEnabled(not self.problem.text())

    def follow(self, recognition, seeing, reading) -> None:
        """Say below the three switches how it goes."""
        self._works = {"faces": (recognition, faces_words, recognition.wanted), "content": (seeing, content_words, seeing.wanted), "text": (reading, text_words, reading.wanted)}
        reading.changed.connect(self._tell_works)
        recognition.changed.connect(self._tell_works)
        seeing.changed.connect(self._tell_works)
        self._tell_works()

    def _add_folder(self, path: str) -> None:
        item = QListWidgetItem(icon("folder", theme().muted), path, self.shots_folders)
        item.setToolTip(path)

    def _folders(self) -> list[str]:
        return [self.shots_folders.item(i).text() for i in range(self.shots_folders.count())]

    def _choose_folder(self) -> None:
        there = self._folders()
        path = QFileDialog.getExistingDirectory(self, tr("Velg en mappe med skjermbilder"), there[-1] if there else self._first_folder)
        if not path:
            return
        path = os.path.normpath(path)
        same = next((i for i, p in enumerate(there) if p.casefold() == path.casefold()), None)
        if same is None:
            self._add_folder(path)
            self.shots.setChecked(True)         # or it would do nothing
        self.shots_folders.setCurrentRow(len(there) if same is None else same)

    def _drop_folder(self) -> None:
        self.shots_folders.takeItem(self.shots_folders.currentRow())

    def tell_shots(self, n: int) -> None:
        self.shots_state.setText(many(n, "1 fil har etiketten nå.", "{n} filer har etiketten nå."))
        self.shots_state.show()

    def _tell_works(self) -> None:
        for name, (work, told, wanted) in self._works.items():
            switch, state = getattr(self, name), getattr(self, name + "_state")
            on, was = switch.isChecked(), bool(work.conf[name])
            if on and not was:
                text = tr("Starter når du lagrer.") if work.ready else tr("Når du lagrer, ser du hva som lastes ned, før noe starter.")
            elif was and not on:
                text = tr("Stopper når du lagrer.")
            elif not on:
                text = tr("Av.") if work.ready else tr("Av. Første gang lastes det ned {size}.", size=file_size(parts.size(wanted)))
            elif work.state == DONE:
                text = tr("På. Alle bildene er sett gjennom.")
            elif work.state == OFF:             # Immich is showing, and the library on the PC has not been opened
                text = tr("På. Fortsetter når du åpner lokale filer.")
            else:
                text = ": ".join(filter(None, told(work))) + "."
            state.setText(text)
            state.show()

    @property
    def retuned(self) -> set[str]:
        """Those that are not as they were."""
        return {n for n, t in self.tuned.items() if t.value != self._was[n]}

    def _about_server(self, wish: str) -> None:
        self.wish = wish
        self.accept()

    def _filter(self, words: str) -> None:
        """Only the pages the search fits stay in the list, and the first of them is shown."""
        words = words.strip().casefold()
        self._asked = words
        for i in range(self.index.count()):
            page = self._names[i]
            hit = (not words
                   or words in self._titles[page].casefold()
                   or any(words in title.casefold() for _head, title in self._groups.get(page, ())))
            self.index.item(i).setHidden(not hit)
        row = self.index.currentRow()
        if words and (row < 0 or self.index.item(row).isHidden()):
            for i in range(self.index.count()):
                if not self.index.item(i).isHidden():
                    self.index.setCurrentRow(i)
                    break
        self._mark()

    def _mark(self) -> None:
        """The heading the search fits gets the accent colour."""
        for heads in self._groups.values():
            for head, _title in heads:
                if head.property("found"):
                    head.setProperty("found", False)
                    head.style().unpolish(head)
                    head.style().polish(head)
        row = self.index.currentRow()
        if self._asked and 0 <= row < len(self._names):
            for head, title in self._groups.get(self._names[row], ()):
                if self._asked in title.casefold():
                    head.setProperty("found", True)
                    head.style().unpolish(head)
                    head.style().polish(head)
                    break

    @property
    def other_model(self) -> bool:
        return self.model.currentData() != self._model

    def show_debug(self, window) -> None:
        """A page that is not there until it is asked for."""
        if self.debug is None:
            self.debug = DebugPage(window)
            self.pages.addWidget(self.debug)
            self.index.addItem(QListWidgetItem(icon("tools"), tr("Verktøy")))
            self.index.item(self.index.count() - 1).setSizeHint(QSize(0, SETTINGS_ROW))
            self._names.append("debug")
            self._titles["debug"] = tr("Verktøy")
        self.index.setCurrentRow(self.index.count() - 1)

    def values(self) -> dict:
        text = lambda k: k.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        return {"key_previous": text(self.previous_key), "key_next": text(self.next_key),
                "zoom_area": self.area.currentData(), "fit": self.fit.currentData(), "in_files": self.in_files.isChecked(), "hide": self.hide_on.isChecked(), "hide_immich": self.hide_immich.isChecked(), "shots": self.shots.isChecked(), "shots_folders": self._folders(), "shots_label": self.shots_label.text().strip().strip("/"), "hide_names": self.hide_names.text().strip(), "keep_zoom": self.keep_zoom.isChecked(), "crisp": self.crisp.isChecked(), "even": self.even.isChecked(), "thumb_text": self.thumb_text.isChecked(),
                "glass": self.glass.currentData(), "theme": self.theme.currentData(), "keep_searches": self.keep_searches.isChecked(), "language": self.language.currentData(), "autoplay": self.autoplay.isChecked(), "loop": self.loop.isChecked(),
                "people_by": self.people_by.currentData(), "faces_immich": self.faces_immich.isChecked(), "faces_model": self.model.currentData() if self.faces.isChecked() else self._model, **{n: t.value for n, t in self.tuned.items()}, "second_screen": self.second_screen.isChecked(),
                "content_model": self.eye.currentData() if self.content.isChecked() else self._eye, **{n: t.value for n, t in self.search_tuned.items()},
                "text_model": self.reader.currentData() if self.text.isChecked() else self._reader, "text_sure": self.text_sure.value, "text_film": self.text_film.isChecked(), **{n: t.value for n, t in self.read_tuned.items()}, "gamma": self.gamma.value() / 100, "updates": self.updates.isChecked(), "updates_auto": self.updates_auto.isChecked()}
