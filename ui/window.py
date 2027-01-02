"""Main window: sources, the lightbox with its timeline, and the photo tray."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import threading
import time
from dataclasses import asdict, replace
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from PySide6.QtCore import QPoint, QByteArray, QEvent, QEventLoop, QMimeData, QObject, QRect, QRectF, QSize, Qt, QStandardPaths, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QWindow
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressDialog, QPushButton,
                               QSplitter, QStackedWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from shiboken6 import isValid

from core.language import many, tr, number, speed
from core.atlas import Atlas
from core import alike, colours, config, credentials, loose, opener, parts, present, settings, transfer
from core.config import (FACE_CUT_MS, NAME_FIELD, WAYS_BACK, SAVE_SOON_MS, TITLE_ROOM, TOP_TIGHT, FIELD_LEAST, FIELD_USUAL, HINT_ROOM, MENU_WIDTH, CONTACT_MS, INSIDE, INSIDE_PAUSE_MS, FACES_WAIT_MS, SCAN_REST_S, SCAN_SHOW_MS, CELL_MAX, CELL_MIN, CLOSE_WAIT_MS, HEAD, PICKED, REDRAW_MS, REGRET_MS, TILES_MS, TOAST_MS, TRAY_GUARD_MS, TRAY_AIR, TRASH_TOLD, TYPING_PAUSE_MS, SEARCHES_KEPT,
                         UPLOAD_EDGE, UPLOAD_VIEWER, MIDDLE_LEAST, OPENING_MS, WINDOW, WINDOW_FRAME)
from core.catalog import IN_CLOUD, Catalog, Halted, Refused
from core.api import ImmichClient, ImmichError, NoAnswer, ReadOnlyError, answers, is_key, normalize_server
from core.library import (chosen_view, MONTHS, NAME, NAME_DOWN, NEWEST, OLDEST, SIZE, Asset, Section, View, count_colours, day_view, filter_view, file_size, leave_out, one_view, only_colour, pictures, search_view, timeline_view, whole, videos_view, yearly_view)
from core.people import together, find, in_order
from core.problems import explain
from core.rename import Folders, Halfway, moved, plain, plan
from core.scanner import covers
from core.video import VideoRelay
from ui.activity import ActivityLine
from ui.colour_bar import AtHand, ColourChoice, Counting
from ui.faces import ASKING, DONE, FETCHING, OFF, PAUSED, WAITING, WORKING, FaceStrip, Recognition, StartDialog, part_done
from ui.convert import Maker, Shape
from ui.info import LOCKED, Headline, NameField, Portrait
from ui.export import ExportDialog
from ui.dialogs import LabelDialog, JoinDialog, PersonDialog, ask, ask_save, pick, show_keys, show_rights
from ui.duplicates import DuplicatesPage, small_print
from ui.first import CONTENT as BY_CONTENT, FACES as BY_FACES, TEXT as BY_TEXT, FirstDialog
from ui.folders import FolderDialog, Search, SearchStrip, Switch, Welcome
from ui.lightbox import Lightbox, Place
from ui.map import MapPage
from ui.debug import KEYS
from ui.moment import MomentDialog, shifted
from ui.about import AboutDialog
from ui import anim, batch, collage, dragging, facefilm, film, paperscan, prefs, printing, render, shell
from ui.settings_dialog import SettingsDialog
from ui.sidebar import COUNT, SPEC as ROLE, PeoplePage, Sidebar
from ui.chosen import Chosen, Sizes, in_words
from ui.slideshow import Slideshow
from ui.tasks import Tasks, Thumbnails
from ui import glass
from ui.glass import EDGE, SHADOW, Backdrop, Dialog, Glass, Menu, Message, Over, Under
from ui.theme import (signed, Button, Choice, Slider, icon, mark, paint_icon, paint_title_bar, refresh_scale, set_mode, stylesheet,
                      theme)
from ui.timeline import Timeline
from ui.busy import JobDialog
from ui.trashbin import TrashDialog
from core.wanted import ANY, CAPTION, CONTENT, FOLDER, LABEL, NAME as NAME_ONLY, PERSON, WRITTEN as IN_IT, asks, count, describes, heading, left_out, local_fields, patterns, scope
from ui.taskbar import TaskbarProgress
from ui.workbar import WorkBar
from ui.reading import Reading, TextDialog, words as text_words
from ui.seeing import ContentDialog, Seeing, and_inside, words as content_words
from ui.search_dialog import LocalSearch, SearchDialog
from ui.storage import Storage
from ui.suggest import Known, Suggestions, legal, without
from core.locked import Locked
from ui.locked import Door, LockedWindow
from ui.updates import FETCHING as UPDATE_FETCHING, READY, UpdateDialog, Updates
from ui.uploads import SENDING, STEPS, Uploads
from ui.viewer import Viewer, trash_tip
from version import __version__


NAMED = f"ImmiCasa {__version__}"
CALM, ASKED = 1, 2                          # why the pictures are fetched anew, see `reload`
COLOUR_WORDS = "farge", "farger", "colour", "colours", "color", "colors"          # with Enter these open the list of colours
PLAIN = {"by": NEWEST, "kind": "", "colour": ""}
NO_HITS = tr("Fant ingen bilder. Prøv andre ord.")
NONE_TODAY = tr("Ingen bilder er tatt på denne dagen. Høyreklikk på et bilde for å se en annen dag.")
ORDERS = ((tr("Nyeste først"), NEWEST, "falling"), (tr("Eldste først"), OLDEST, "up"), (tr("Filnavn A–Å"), NAME, "letters"),
          (tr("Filnavn Å–A"), NAME_DOWN, "letters"), (tr("Største først"), SIZE, "sort"))

BEST = tr("Passer best"), "best", "search"      # for what was found by what is in the pictures


MODE_GLYPHS = "photos", "file", "letters", "text"
DESCRIBED, WRITTEN = 2, 3                                     # among the choices beside the search field; the last when Immich can


class Comparing:
    """Makes a view that takes a while. Each time it is fetched it can be stopped by itself.
    words: what is said meanwhile. sent: it is about what Immich has, so an upload makes it another."""

    def __init__(self, make: Callable[[threading.Event], View], words: Callable[[str, str], str], sent: bool = False):
        self._make, self.words, self.sent = make, words, sent

    def anew(self) -> tuple[Callable[[], View], threading.Event]:
        cancel = threading.Event()
        return lambda: self._make(cancel), cancel


SEARCHES = "searches", "searches_immich"        # what was searched for lately, in the settings


class Hits:
    """What fetches the hits on the PC, and the words they were found with."""

    def __init__(self, words: str, make, where: str = "", wanted: dict | None = None, kind: str = ""):
        self.words, self._make, self.where, self.wanted, self.kind = words, make, where, wanted or {}, kind
        self.inside = None                      # finds those with this in them as well, a moment after those by name
        self.whole = False                      # and now it does
        self.failed: Exception | None = None    # why it could not

    @property
    def asked(self) -> tuple:
        return self.words, self.where, self.wanted, self.kind

    @property
    def coloured(self) -> bool:
        return not self.where and any(map(colours.word, self.words.split()))

    def __call__(self) -> View:
        view = self._make()
        if not self.whole:
            return view
        try:
            return and_inside(view, self.inside())
        except Exception as exc:                # those by name are as good as before
            self.failed = exc
            return view


class ConnectDialog(Dialog):
    def __init__(self, server: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Koble til Immich"))
        self.setMinimumWidth(460)
        self.server = QLineEdit(server, placeholderText="http://192.168.1.20:2283")
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.server.setAccessibleName(tr("Serveradresse"))
        self.key.setAccessibleName(tr("API-nøkkel"))
        logo = QLabel()
        logo.setPixmap(parent.windowIcon().pixmap(56, 56) if parent else QIcon().pixmap(56, 56))
        title = QLabel(tr("Koble til Immich"))
        title.setProperty("title", True)
        note = QLabel(tr("Du finner nøkkelen i Immich under Kontoinnstillinger, API-nøkler. "
                      "Den lagres trygt i Windows, ikke i en fil."), wordWrap=True)
        note.setProperty("muted", True)
        self.b_rights = signed(QPushButton(tr("Hvilke &rettigheter trenger nøkkelen?"), autoDefault=False), "info")
        self.b_rights.clicked.connect(lambda: show_rights(self))
        rights = QHBoxLayout()
        rights.addWidget(self.b_rights)
        rights.addStretch()
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("problem", True)
        self.problem.hide()
        ok = QPushButton(tr("&Koble til"), default=True)
        ok.setProperty("kind", "primary")
        signed(ok, "server")
        ok.clicked.connect(self._check)
        cancel = signed(QPushButton(tr("&Avbryt")), "close")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*config.DIALOG_MARGINS)
        lay.setSpacing(6)
        where, secret = QLabel(tr("&Serveradresse")), QLabel(tr("API-&nøkkel"))
        where.setBuddy(self.server)
        secret.setBuddy(self.key)
        for w in (logo, title, where, self.server, secret, self.key, note, rights, self.problem):
            if w in (where, secret):            # a label belongs to the field below it
                lay.addSpacing(10)
            if w is rights:
                lay.addSpacing(4)
                lay.addLayout(w)
            else:
                lay.addWidget(w)
        lay.addSpacing(12)
        lay.addLayout(row)

    def _check(self) -> None:
        key, wrong, where = self.key.text().strip(), "", self.key
        try:
            normalize_server(self.server.text())
        except ValueError as exc:
            wrong, where = str(exc), self.server
        else:
            if key and not is_key(key):
                wrong = tr("Nøkkelen har tegn som ikke hører hjemme der. Kopier hele nøkkelen på nytt.")
            elif key:
                return self.accept()
        self.problem.setText(wrong)
        self.problem.setVisible(bool(wrong))
        self.resize(self.width(), self.layout().totalHeightForWidth(self.width()))     # Qt does not grow for a text that wraps
        where.setFocus()


class TrayStrip(QWidget):
    """Small pictures of everything in the tray; held ones carry a dot."""
    SIZE = 48

    def __init__(self, thumbs: Thumbnails):
        super().__init__()
        self.thumbs = thumbs
        self.items: list[Asset] = []
        self.held: set[str] = set()
        self.setFixedHeight(self.SIZE + 8)
        # No minimum width: when the bar is tight the strip gives way, and the count beside it says how many there are
        thumbs.ready.connect(lambda _k: self.update())

    def sizeHint(self) -> QSize:
        return QSize(min(100, max(1, len(self.items))) * (self.SIZE + 4), self.SIZE + 8)

    def show_items(self, items: list[Asset], held: set[str]) -> None:
        self.items, self.held = items, held
        self.updateGeometry()
        self._ask()
        self.update()

    def _ask(self) -> None:
        room = max(1, self.width() // (self.SIZE + 4))
        self.thumbs.want([(a.cache_key, "asset", a.id) for a in self.items[:room]], replace=False)

    def resizeEvent(self, _e) -> None:
        if self.items:                            # the strip grew when the window was widened: ask for the new pictures too
            self._ask()

    def paintEvent(self, _e) -> None:
        t, p = theme(), QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        room = max(1, self.width() // (self.SIZE + 4))
        shown = self.items if len(self.items) <= room else self.items[:room - 1]
        for n, a in enumerate(shown):
            r = QRect(n * (self.SIZE + 4), 4, self.SIZE, self.SIZE)
            pm = self.thumbs.get(a.cache_key)
            path = QPainterPath()
            path.addRoundedRect(QRectF(r), 4, 4)
            p.setClipPath(path)
            if pm is None:
                p.fillRect(r, t.placeholder)
            else:
                side = min(pm.width(), pm.height())
                p.drawPixmap(r, pm, QRect((pm.width() - side) // 2, (pm.height() - side) // 2, side, side))
            p.setClipping(False)
            if a.id in self.held:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.accent)
                p.drawEllipse(r.right() - 17, r.top() + 2, 16, 16)
                paint_icon(p, "pin", QRectF(r.right() - 13, r.top() + 6, 8, 8), t.on_accent)
        if shown and len(shown) < len(self.items):     # the rest is counted beside the pictures, not on their own
            r = QRect(len(shown) * (self.SIZE + 4), 4, self.SIZE, self.SIZE)
            p.setPen(QPen(t.line, 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(r).adjusted(3, 3, -3, -3), 6, 6)
            p.setPen(t.muted)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"+{len(self.items) - len(shown)}")


class BackButton(QObject):
    """The button on the side of the mouse. Taken before the widgets, since many of them take every button for a click."""

    def __init__(self, parent: QObject, back: Callable[[], None]):
        super().__init__(parent)
        self._back = back

    def watch(self, window: QWindow) -> None:
        """Also what has a window of its own inside it: a video, and the bars over a full screen."""
        window.installEventFilter(self)         # once, however often it is said
        for inside in window.findChildren(QWindow, options=Qt.FindChildOption.FindDirectChildrenOnly):
            self.watch(inside)

    def eventFilter(self, _window, e) -> bool:
        kind = e.type()
        if kind == QEvent.Type.ChildAdded:
            if isinstance(e.child(), QWindow):
                self.watch(e.child())
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease):
            if e.button() == Qt.MouseButton.BackButton and not QApplication.activePopupWidget():
                if kind == QEvent.Type.MouseButtonPress:        # a double-click comes in addition to the second press
                    self._back()
                return True
        return False


class Window(QMainWindow):
    root = bar = None                           # before they are made, `eventFilter` is asked about others

    _progress = Signal(object, float, int, str, float)
    _compared = Signal(object, int, int)

    def __init__(self, icon: QIcon):
        super().__init__()
        self.setWindowTitle(NAMED)
        self.setWindowIcon(icon)
        self.conf = settings.load()
        self._take_place()
        self.client: ImmichClient | Catalog | None = None       # the library that is showing
        self._server = ("", "")                         # address and key of self.immich
        self.immich: ImmichClient | None = None         # kept while the PC's own pictures are showing
        self.alone = False                      # see look_at
        self.catalog: Catalog | None = None             # the same the other way round
        self._connecting = self._opening = False        # to the server, and the library on the PC
        self._one_library = threading.Lock()
        self._when_open: dict[str, Callable] = {}       # what to do when that library is open: "show" it, "ask" about folders
        self._retry = None                      # what F5 does when nothing could be opened
        self._online = False                    # False also while connecting, and after that failed
        self._quit_asked = False
        self._arriving = None                   # what to do when the view being fetched is shown
        self._reopening = False                 # the way back leads to a picture that is still being found
        self._on_way = False                    # a view is being fetched, so what is on screen is not what was asked for
        self.tasks = Tasks(self)
        prefs.use(self.conf)
        self._gamma_due = QTimer(self, singleShot=True, interval=TILES_MS)
        self._gamma_due.timeout.connect(self._redraw_thumbs)
        self.thumbs = Thumbnails(settings.data_dir() / "thumbs", self)
        self.held: OrderedDict[str, Asset] = OrderedDict()
        self.albums: list[dict] = []
        self._labels: list[str] = []
        self._person_counts: dict[str, int] = {}        # how many pictures and videos there are of each
        self._cameras_known = False
        self._videos: tuple = (None, None)      # the client, and how many it has
        self._sources: tuple = (None, [], [])   # the client, its towns and its cameras
        self._kind_counts: dict[str, dict[str, int]] = {}       # only pictures, or only videos
        self._counts_due = False
        self._recent_labels: list[str] = []
        self.relay: VideoRelay | None = None
        self.show_window: Slideshow | None = None
        self._spec: tuple | None = None         # the source on screen, if it came from the list
        self._back = None                       # where the arrow by the title leads, if anywhere
        self._trail: list = []                  # ways back to the sources chosen before this one, for the mouse
        self._mouse = BackButton(self, self.go_back)
        self._copied = False                    # a new picture is waiting to be shown
        self._all: View | None = None
        self._make = None                       # refetches the shown view; None for Alle bilder
        self._selecting: tuple[View] | None = None      # being fetched whole, to be selected
        self._as_shown = dict(PLAIN)            # the order, kind and colour of what is on screen
        self._entire = None                     # (a view of Immich, the same with every picture loaded)
        self.counting = Counting(self)
        self.recognition = Recognition(self.conf, self)
        self.recognition.changed.connect(self._faces_changed)
        self.recognition.found.connect(self._persons_changed)
        self.recognition.failed.connect(self._faces_stopped)
        self.seeing = Seeing(self.conf, self)
        self.seeing.changed.connect(lambda: self.content_strip.tell(self.local))
        self.seeing.first.connect(self._content_first)
        self.seeing.changed.connect(lambda: QTimer.singleShot(0, lambda: self._others_on(self.seeing)))        # not in the middle of what it is doing
        self.seeing.failed.connect(lambda exc: self.toast(tr("Innholdssøket stoppet: {why}", why=explain(exc))))
        self.reading = Reading(self.conf, self)
        self.reading.changed.connect(lambda: self.text_strip.tell(self.local))
        self.reading.changed.connect(lambda: QTimer.singleShot(0, lambda: self._others_on(self.reading)))
        self.reading.first.connect(self._text_first)
        self.reading.failed.connect(lambda exc: self.toast(tr("Tekstlesingen stoppet: {why}", why=explain(exc))))
        self._writing_words = self._more_words = False
        self._words_told: set[str] = set()      # pictures the user knows about, so that it is not said again and again
        self._closing = threading.Event()
        self.counting.left.connect(self._colours_left)
        self.counting.failed.connect(self._colours_stopped)
        self._stale = False                     # _all no longer matches the server
        self._edition = 0                       # goes up each time pictures are changed, so that old views can be told from new ones
        self._gone: dict[str, int] = {}         # pictures that were deleted, and in which edition
        self._starred: dict[str, tuple[int, bool]] = {}         # and those that got a star or lost it
        self._fresh = 0                         # the pictures are being fetched too: ASKED for by the user, or CALM
        self._due = False                       # the pictures shown are to be fetched again when that disturbs nobody
        self._comparing: threading.Event | None = None      # stops the search for the same picture
        self._compared.connect(self._tell_compared)
        self._seeking = False                   # colours are being looked for
        self._unseen = False                    # that stopped before all the pictures had been looked at
        self._regret, self._regret_ends = None, False       # undoes the last change to many files; ends: another was made since
        self._carried: tuple | None = None      # name and Tone copied from a picture
        self._connects = self._reloads = self._counts = self._counted = 0
        self._ticket = 0                        # only the newest view request may be shown
        self.finder = Search(self)
        self.finder.found.connect(self._searching)
        self.finder.ended.connect(self._searched)
        self._search_began = self._search_ended = 0.0
        self._search_changed = 0
        self._news = QTimer(self, singleShot=True, interval=SCAN_SHOW_MS)
        self._news.timeout.connect(self._show_found)
        self._faces_soon = QTimer(self, singleShot=True, interval=FACES_WAIT_MS)
        # While only some are tried, the search waits until it is known how many there are
        self._faces_soon.timeout.connect(lambda: self.conf["faces"] == "on" and self._look_for_faces())
        self._faces_soon.timeout.connect(self._look_for_content)
        self.activity = ActivityLine(self)
        self.tasks.busy.connect(self.activity.set_busy)
        self._build()
        self._shortcuts()
        self._progress.connect(self._show_progress)
        self._moving, self._update_part = (None, 0, 0), 0.0     # the files that are being copied, and the new version
        self.restyle()

    # ---- layout
    def _take_place(self) -> None:
        """Where the window was the last time, or a size that fits the screen."""
        if self.conf["window"] and self.restoreGeometry(QByteArray.fromBase64(self.conf["window"].encode())):
            return
        wanted, room = QSize(*WINDOW), self.screen().availableGeometry().size() - QSize(*WINDOW_FRAME)
        self.resize(wanted.boundedTo(room))
        if wanted != wanted.boundedTo(room):
            self.setWindowState(Qt.WindowState.WindowMaximized)

    def _build(self) -> None:
        self.search = QLineEdit(placeholderText=tr("Søk etter motiv, for eksempel barn på stranden"), clearButtonEnabled=True)
        self.search.setAccessibleName(tr("Søk"))
        self.search.setMinimumWidth(FIELD_USUAL)
        self.search.setMaximumWidth(560)
        self.search.returnPressed.connect(self._search)
        self.search.textEdited.connect(self._typed)
        self._pause = QTimer(self, singleShot=True, interval=TYPING_PAUSE_MS)
        self._pause.timeout.connect(self._look_up)
        self._inside = QTimer(self, singleShot=True, interval=INSIDE_PAUSE_MS)
        self._inside.timeout.connect(self._look_inside)
        self.mode = Choice()
        self.mode.addItems([tr("Innhold i bildet"), tr("Filnavn"), tr("Bildetekst")])
        self.mode.set_glyphs(*MODE_GLYPHS[:WRITTEN])
        self.mode.setMinimumWidth(136)
        self.mode.setAccessibleName(tr("Søk etter"))
        self.mode.currentIndexChanged.connect(lambda _i: hasattr(self, "b_filters") and self._set_hint())
        self.where = Choice()                   # the same for the pictures on the PC
        for said, place in ((tr("Alt"), ANY), (tr("Innhold i bildet"), CONTENT), (tr("Tekst i bildet"), IN_IT), (tr("Filnavn"), NAME_ONLY), (tr("Mappe"), FOLDER), (tr("Etikett"), LABEL), (tr("Bildetekst"), CAPTION), (tr("Person"), PERSON)):
            self.where.addItem(said, place)
        self.where.set_glyphs("search", "photos", "text", "file", "folder", "tag", "letters", "people")
        self.where.setMinimumWidth(136)
        self.where.setAccessibleName(tr("Søk i"))
        self.where.activated.connect(lambda _i: self._look_where())
        self.act_ro = QAction(tr("Skrivebeskyttet"), self, checkable=True, checked=self.conf["read_only"])
        self.act_ro.triggered.connect(self._toggle_read_only)
        self.b_lock = Button("lock", tr("Skrivebeskyttet"), slot=self.act_ro.trigger)
        self.b_import = Button("upload", tr("&Importer"), tr("Last opp bilder til Immich. Du kan også dra dem hit fra Utforsker"),
                               kind="plain")
        sources = Menu(self.b_import)
        sources.setMinimumWidth(MENU_WIDTH)      # air between the words and the keys
        mark(sources.addAction(tr("&Bilder …\tCtrl+M"), self.import_files), "photos")
        mark(sources.addAction(tr("&Mappe …\tCtrl+Shift+M"), self.import_folder), "folder")
        self.b_import.clicked.connect(lambda: self._drop_menu(sources, self.b_import))
        more = Button("more", tip=tr("Flere valg"))
        menu = Menu(more)
        menu.setMinimumWidth(MENU_WIDTH)
        mark(menu.addAction(tr("&Oppdater\tF5"), self.refresh), "refresh")
        menu.addSeparator()
        mark(menu.addAction(tr("&Mapper på PC-en …"), self.choose_folders), "folder")
        mark(menu.addAction(tr("&Fotoskanning …"), self.paper_scan), "crop")
        menu.addSeparator()
        mark(menu.addAction(tr("Om Immi&Casa"), self.show_about), "info")
        more.clicked.connect(lambda: self._drop_menu(menu, more))
        self.b_settings = Button("settings", tip=tr("Innstillinger (Ctrl+,)"), slot=self.open_settings)
        self.switch = Switch()                  # the name of the app is in the title bar
        self.switch.setFixedWidth(240)
        self.switch.wanted.connect(self.open_source)
        top = self.top = QHBoxLayout()
        top.setContentsMargins(8, 8, 12, 10)       # above the list of sources
        top.setSpacing(8)
        top.addWidget(self.switch)
        top.addWidget(self.search, 4)         # the empty space gives way first
        top.addWidget(self.mode)
        top.addWidget(self.where)
        self.wanted: dict = {}                  # who, where, when and so on, beside the words
        self.b_filters = Button("filter", tr("Fil&tre"), "", self.ask_wanted, "plain")
        top.addWidget(self.b_filters)
        self.face_strip = FaceStrip(self.recognition)
        self.content_strip = FaceStrip(self.seeing, content_words, "content")
        self.text_strip = FaceStrip(self.reading, text_words, "text")
        self.works = WorkBar(self.face_strip, self.content_strip, self.text_strip)
        self.works.placed.connect(lambda: QTimer.singleShot(0, self, self._fit_top))        # the search field may be narrower now
        top.addWidget(self.works, 3)
        self.b_update = Button("download", tr("Ny &versjon"), slot=self._update, kind="plain")
        self.b_update.hide()
        self.updates = Updates(self)
        self.updates.changed.connect(self._show_update)
        self.updates.told.connect(lambda part: setattr(self, "_update_part", part))
        self.updates.said.connect(self.toast)
        self._contact = QTimer(self, interval=CONTACT_MS)
        self._contact.timeout.connect(self._ask_contact)
        self._key_refused = False
        self.locked_client: Locked | None = None        # the login to the locked folder, until the app is closed
        self.again = self._restart = False      # the app is to start once more when it has closed
        for w in (self.b_update, self.b_lock, self.b_import, self.b_settings, more):
            top.addWidget(w)

        self.tree = Sidebar()
        self.search_strip = SearchStrip(self._stop_search)
        self.side = QWidget()
        column = QVBoxLayout(self.side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.tree, 1)
        column.addWidget(self.search_strip)
        self.storage = Storage()
        column.addWidget(self.storage)
        self.tree.currentItemChanged.connect(lambda item, _old: item and self._open_item(item))
        self.tree.menu_wanted.connect(self._source_menu)
        self.tree.itemClicked.connect(self._clicked_again)
        self.box = Lightbox(self.thumbs)
        self.box.even = self.conf["even"]
        self.box.text = self.conf["thumb_text"]
        self.box.set_cell(max(CELL_MIN, min(CELL_MAX, self.conf["cell"])))
        self.box.selection_changed.connect(self._selection)
        self.box.section_wanted.connect(self._load_section)
        self.box.opened.connect(lambda _a: self._open_viewer())
        self.box.memories.chosen.connect(self._show_memory)
        self.box.menu_wanted.connect(self._context_menu)
        self.box.drag_wanted.connect(self.drag_out)
        self._fetching = False
        self.box.notice.connect(self.toast)
        self.timeline = Timeline()
        self.timeline.travelled.connect(self.box.scroll_to_bucket)
        self.box.section_shown.connect(self.timeline.set_current)

        self.b_back = Button("back", tip=tr("Tilbake"), slot=lambda: self._back and self._back())
        self.b_back.hide()
        self.view_title = Headline()
        self.view_title.setProperty("title", True)
        self.view_title.clicked.connect(self._edit_name)
        self.name_field = NameField()
        self.name_field.over.connect(self._name_edited)
        self.name_field.kept.connect(self._name_typed)
        self._editing: str | None = None        # whose name is in the field
        self._joined: dict[tuple, str] = {}     # (library, person) -> who they are now
        self.b_person = Button("more", tip=tr("Valg for personen"))
        self.b_person.clicked.connect(lambda: self._person_menu(self.b_person.mapToGlobal(QPoint(0, self.b_person.height() + 4))))
        self.b_person.hide()
        self.view_count = QLabel("")
        self.view_count.setProperty("muted", True)
        self.view_count.linkActivated.connect(lambda bucket: self.box.scroll_to_bucket(bucket))
        self.view_count.setContentsMargins(0, 7, 0, 0)          # on the title's baseline
        self.zoom = Slider(Qt.Orientation.Horizontal, minimum=CELL_MIN, maximum=CELL_MAX, value=self.box.cell)
        self.zoom.setFixedWidth(120)
        self.zoom.setToolTip(tr("Størrelse på bildene"))
        self.zoom.setAccessibleName(tr("Størrelse på bildene"))
        self.zoom.valueChanged.connect(self.box.set_cell)
        self.b_even = Button("grid", tip=tr("Alle miniatyrene like store"), slot=lambda: self._use_even(self.b_even.isChecked()))
        self.b_even.setCheckable(True)
        self.b_even.setChecked(self.conf["even"])
        self.b_show = Button("slides", tr("&Lysbilder"), tr("Lysbildefremvisning (Ctrl+4)"), self.slideshow)
        self.b_newest = Button("up", tr("Til &nyeste"), tr("Gå til de nyeste bildene (Home)"), self.box.go_newest)
        self.box.verticalScrollBar().valueChanged.connect(self._at_newest)
        self.box.verticalScrollBar().rangeChanged.connect(self._at_newest)
        self.b_all = Button("select_all", tr("&Velg alle"), slot=self.select_all)
        self.order = Choice()
        self.order.setAccessibleName(tr("Rekkefølge"))
        self.order.setToolTip(tr("Rekkefølgen bildene vises i"))
        self.order.activated.connect(lambda _i: self._arrange())
        self.kind = Choice()
        for label, kind in ((tr("Alle typer"), ""), (tr("Bare bilder"), "image"), (tr("Bare video"), "video")):
            self.kind.addItem(label, kind)
        self.kind.set_glyphs("album", "photos", "video")
        self.kind.setAccessibleName(tr("Bilder eller video"))
        self.kind.setToolTip(tr("Vis bilder, video eller begge deler"))
        self.kind.activated.connect(lambda _i: self._arrange())
        self.colours = ColourChoice()
        self.colours.opened.connect(self._colours_opened)
        self.colours.chosen.connect(self._colour_chosen)
        self.colours.left.connect(lambda: self.box.setFocus())
        self.head = head = QHBoxLayout()
        head.setContentsMargins(20, 5, 12, 5)
        head.addStrut(HEAD)
        head.setSpacing(10)
        self.portrait = Portrait(self.thumbs)
        head.addWidget(self.b_back)
        head.addWidget(self.portrait)
        head.addWidget(self.view_title)
        head.addWidget(self.name_field)
        head.addWidget(self.b_person)
        for w in (self.portrait, self.view_title):
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda at, w=w: self._person_shown() and self._person_menu(w.mapToGlobal(at)))
        head.addWidget(self.view_count)
        head.addStretch()
        head.addWidget(self.order)
        head.addWidget(self.kind)
        head.addWidget(self.colours)
        head.addWidget(self.b_all)
        head.addWidget(self.b_newest)
        head.addSpacing(6)
        head.addWidget(self.zoom)
        head.addWidget(self.b_even)
        head.addSpacing(6)
        self.b_film = Button("movie", tip=tr("Lag en film der ansiktet står stille mens bildene glir over i hverandre"), slot=self._film_this)
        self.b_film.setAccessibleName(tr("Lag ansiktsfilm"))
        self.b_film.hide()
        head.addWidget(self.b_film)
        self.b_missing = Button("upload", tr("Last &opp de som mangler"), tr("Last opp til Immich alle som mangler der"),
                                lambda: self.upload_tray(self._missing()))
        self.b_missing.setAccessibleName(tr("Last opp de som mangler"))
        self.b_missing.hide()
        head.addWidget(self.b_missing)
        head.addWidget(self.b_show)
        self.beside = QVBoxLayout()             # the timeline, down to the tray
        self.beside.addWidget(self.timeline)

        self.strip = TrayStrip(self.thumbs)
        self.count, self.sizes = Chosen(), Sizes(self)
        self.sizes.changed.connect(self._tell_chosen)
        self.b_hold = Button("pin", tr("&Hold"), tr("Behold bildene i skuffen mens du leter videre (Ctrl+H)"), self.hold)
        self.b_star = Button("star", tr("&Stjerne"), tr("Legg til eller fjern stjerne (Shift+mellomrom)"), self.star)
        self.b_label = Button("tag", tr("&Etiketter"), tr("Legg til eller fjern etiketter (T)"), self.label)
        self.b_album = Button("album", tr("Legg i &album"), tr("Legg bildene i et album"), self.add_to_album)
        self.b_many = Button("edit", tr("Redi&ger"), tr("Endre de valgte bildene på en gang (Ctrl+E)"), self.edit_many)
        self.b_collage = Button("collage", tr("Ko&llasj"), tr("Sett de valgte bildene sammen til ett"), self.make_collage)
        self.b_anim = Button("movie", tr("&Bildefilm"), tr("Sett de valgte bildene sammen til en film"), self.make_anim)
        self.b_place = Button("place", tr("Ste&d"), tr("Velg på kartet hvor bildene er tatt"), self.place_pictures)
        self.b_export = Button("export", tr("E&ksporter"), tr("Lagre kopier i en mappe (Ctrl+Shift+S)"), self.export)
        self.b_print = Button("print", tr("Skriv &ut"), tr("Skriv ut de valgte bildene (Ctrl+P)"), self.print_pictures)
        self.b_upload = Button("upload", tr("&Til Immich"), tr("Last opp bildene til Immich"), self.upload_tray)
        self.b_upload.hide()
        self.b_trash = Button("trash", tr("&Papirkurv"), tr("Flytt til papirkurven i Immich (Delete)"), self.trash)
        self.b_clear = Button("close", tip=tr("Tøm bildeskuffen"), slot=self.clear_tray)
        self.tray_bar = Glass(None, lambda area: self._page().behind(area))
        self.tray_bar.hide()
        # The bar slides in under the mouse, so it waits until a double-click is over and then
        # ignores the mouse for a moment. Otherwise a click meant for a picture hits "Stjerne".
        self._tray_in = QTimer(self, singleShot=True, interval=QApplication.doubleClickInterval())
        self._tray_in.timeout.connect(self._show_tray)
        self._tray_live = QTimer(self, singleShot=True, interval=TRAY_GUARD_MS)
        self._tray_live.timeout.connect(
            lambda: self.tray_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False))
        bottom = QHBoxLayout(self.tray_bar)
        bottom.setContentsMargins(*(SHADOW + n for n in (16, 6, 12, 6)))
        bottom.setSpacing(4)
        bottom.addWidget(self.strip)
        bottom.addSpacing(8)
        bottom.addWidget(self.count)
        bottom.addStretch(1)
        bottom.addSpacing(10)
        self._tray_words = {b: b.text() for b in (
            self.b_hold, self.b_star, self.b_label, self.b_album, self.b_many, self.b_collage, self.b_anim, self.b_place, self.b_export, self.b_print, self.b_upload, self.b_trash)}
        self._tray_tips = {b: b.toolTip() for b in self._tray_words}
        self._gauge, self._tray_known = Button("star", "x"), {}      # see _tray_needs
        self._gauge.setParent(self.tray_bar)
        self._gauge.hide()
        for w in (*self._tray_words, self.b_clear):
            bottom.addWidget(w)

        library = QWidget()
        library.setProperty("canvas", True)
        library.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        ll = QHBoxLayout(library)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        ll.addWidget(self.box, 1)
        ll.addLayout(self.beside)
        self.bar = bar = Glass(library, self.box.behind)
        self._unordered = False
        self._tight, self._needs, self._holds = 0, {}, None        # see _fit_head
        bar.installEventFilter(self)
        bl = QVBoxLayout(bar)
        bl.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        bl.setSpacing(0)
        bl.addLayout(head)
        self.over = Over(library, self.box, bar)
        self.people = PeoplePage(self.thumbs, self.conf["people_by"])
        self.people.counts_wanted.connect(self._count_people)
        self.people.sorted_by.connect(self._sort_people)
        self.people.chosen.connect(self._open_person)
        self.people.naming.connect(self._name_person)
        self.people.hiding.connect(self._hide_persons)
        self.people.filming.connect(self.make_face_film)
        self.people.joining.connect(self._join_persons)
        self.people.together.connect(self._open_persons)
        self.people.pressed.connect(self._faces_pressed)
        self.middle = QStackedWidget()
        self.middle.setMinimumWidth(MIDDLE_LEAST)
        self.library = library
        self.middle.addWidget(library)
        self.middle.addWidget(self.people)
        self.twins = {}                         # local or not: what was approved in one is carried out while the other is shown
        for local in (False, True):
            page = self.twins[local] = DuplicatesPage(self.thumbs, self.tasks)
            page.notice.connect(self.toast)
            page.trashed.connect(lambda ids, local=local: self._duplicates_gone(ids) if local == self.local else None)
            page.settled.connect(lambda local=local: self.reload(tree_only=True) if local == self.local else None)
            self.middle.addWidget(page)
        self.atlas = Atlas(settings.data_dir() / "map", self.conf["map_tiles"], self.conf["map_search"])
        self.map = MapPage(self.thumbs, self.tasks, self.atlas)
        self.map.notice.connect(self.toast)
        self.map.opened.connect(self._open_places)
        self.map.placed.connect(self._set_place)
        self.middle.addWidget(self.map)
        self._mapped: tuple = None, 0, {}       # what has been read about the pictures on it
        self.side_glass = Glass(None, lambda _area: self._glow)
        self._glow = None                       # the colours of the pictures that are showing
        inside = QVBoxLayout(self.side_glass)
        inside.setContentsMargins(SHADOW + 4, SHADOW + 8, SHADOW + 4, SHADOW + 6)
        inside.addWidget(self.side)
        left = QWidget()
        self.left = QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 0, 0)
        self.left.addWidget(self.side_glass)
        split = QSplitter()
        split.setHandleWidth(1)
        split.addWidget(left)
        split.addWidget(self.middle)
        split.setSizes([272, 1088])
        split.setStretchFactor(1, 1)
        split.setCollapsible(0, False)
        split.setCollapsible(1, False)
        root = QWidget()
        root.setProperty("canvas", True)
        self.root = root
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        self.tray_bar.setParent(root)
        self.tray_bar.float_over(self._page)
        root.installEventFilter(self)
        self.viewer = Viewer(self.box, self.thumbs, self.tasks, self.atlas)
        self.viewer.closed.connect(self._close_viewer)
        self.viewer.named.connect(self._name_window)
        self.viewer.volume.restore(self.conf["volume"], self.conf["muted"])
        self._save_soon = QTimer(self, singleShot=True, interval=SAVE_SOON_MS)
        self._save_soon.timeout.connect(lambda: settings.save(self.conf))
        self.viewer.volume.changed.connect(self._volume_changed)
        self.viewer.shapes_changed.connect(self._shapes_changed)
        self.viewer.setup_changed.connect(self._setup_changed)
        self.viewer.star_wanted.connect(lambda a: self.star([a]))
        self.viewer.labels_wanted.connect(lambda a: self.label([a]))
        self.viewer.trash_wanted.connect(lambda a: self.trash([a]))
        self.viewer.slideshow_wanted.connect(self.slideshow)
        self.viewer.chosen.connect(self._from_menu)
        self._clips = 0                         # how often something was copied, by anyone
        QApplication.clipboard().dataChanged.connect(self._clip_changed)
        self.viewer.file_wanted.connect(self.show_in_explorer)
        self.viewer.changed.connect(self._picture_changed)
        self.viewer.linked.connect(self._follow)
        self.viewer.notice.connect(self.toast)
        self.viewer.stored.connect(self._something_else)
        self.viewer.stored.connect(self.write_words)
        self.viewer.people_changed.connect(self._faces_edited)
        self.viewer.cover_changed.connect(self._persons_changed)
        self.viewer.likeness = lambda image, box, but="": self.recognition.hint(self.catalog, image, box, but)
        self.viewer.carried.connect(self._carry)
        self.viewer.replaced.connect(lambda result: self._replaced(self.client, [result]))
        self.viewer.copied.connect(lambda: QTimer.singleShot(REDRAW_MS, self._copy_arrived))
        self.pages = QStackedWidget()
        self.pages.addWidget(root)
        self.pages.addWidget(self.viewer)
        self.setCentralWidget(self.pages)
        self.box.rested.connect(self._take_colours)
        self.setMinimumSize(940, 600)

        self.uploads = Uploads(self)
        self.taskbar = TaskbarProgress(self, self._part_done)
        self.uploads.changed.connect(self._place_uploads)
        self.uploads.opened.connect(self._show_uploaded)
        self.uploads.finished.connect(self._sent)
        self.uploads.finished.connect(lambda new: new and QTimer.singleShot(REDRAW_MS, self._copy_arrived))
        self.pages.currentChanged.connect(lambda _n: (self._place_uploads(), self._name_window("")))
        self.setAcceptDrops(True)
        self.search.setAcceptDrops(False)       # a file dropped on it is a picture, not words
        self.suggestions = Suggestions(self.search, self._searches, self._names_here, self._said_where)
        self.suggestions.again.connect(self._search_again)
        self.suggestions.opened.connect(self._open_named)
        self.suggestions.dropped.connect(self._forget_search)
        self.suggestions.emptied.connect(self._forget_searches)
        self.suggestions.passed.connect(self.box.setFocus)
        self.search.installEventFilter(self)
        self.viewer.caption.setAcceptDrops(False)       # and what is inside it, see there
        self._drop = QLabel("", self, objectName="drop", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self._drop.setTextFormat(Qt.TextFormat.PlainText)
        self._drop.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._drop.hide()
        self._toast = QLabel("", self, objectName="toast", wordWrap=False)
        self._toast.setTextFormat(Qt.TextFormat.PlainText)
        self._toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._toast.hide()
        self._floats = [Under(w, self._behind, r) for w, r in ((self._toast, 10), (self.uploads, 12), (self._drop, 16))]
        self.thumbs.ready.connect(self._glass_refresh)          # the pictures under the bars have changed
        self._toast_off = QTimer(self, singleShot=True, interval=TOAST_MS)
        self._b_regret = QPushButton(tr("Angre"), self, objectName="regret")
        self._b_regret.setFocusPolicy(Qt.FocusPolicy.TabFocus)      # a click leaves the keyboard where it is
        self._b_regret.clicked.connect(self.regret)
        self._b_regret.hide()
        self._toast_off.timeout.connect(self._end_toast)
        self._refresh_actions()

    def toast(self, text: str, regret=None) -> None:
        """A short message that goes away by itself. regret: what "Angre" and Ctrl+Z do."""
        self._end_toast()
        if regret:
            self._regret, self._regret_ends = regret, False
        self._b_regret.setVisible(bool(regret))
        self._toast.setProperty("whole", text)
        self._place_toast()
        self._toast.show()
        self._toast.raise_()
        self._b_regret.raise_()
        self._toast_off.start(REGRET_MS if regret else TOAST_MS)

    def _place_toast(self) -> None:
        beside = 0 if self._b_regret.isHidden() else self._b_regret.sizeHint().width()
        room = self.width() - 80 - beside
        text = self._toast.property("whole") or ""
        self._toast.setText(self._toast.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room - 40))
        self._toast.adjustSize()
        self._toast.resize(self._toast.width() + beside, self._toast.height())
        self._toast.move((self.width() - self._toast.width()) // 2, self.height() - self._toast.height() - 96)
        box = self._toast.geometry()
        self._b_regret.setGeometry(box.right() - beside - 4, box.top() + 8, beside, box.height() - 16)

    def _end_toast(self) -> None:
        self._toast_off.stop()
        if self._b_regret.hasFocus():
            (self.viewer if self.pages.currentWidget() is self.viewer else self.box).setFocus()
        self._toast.hide()
        self._b_regret.hide()
        if self._regret_ends:
            self._regret, self._regret_ends = None, False

    def _something_else(self) -> None:
        """Another change was made. The last one can be undone as long as its button is there, but not after that."""
        if self._b_regret.isHidden():
            self._regret = None
        self._regret_ends = self._regret is not None

    def regret(self) -> None:
        """Undo the last change to many files. It gives itself back to `toast` if it fails."""
        undo, self._regret, self._regret_ends = self._regret, None, False
        self._end_toast()
        if undo:
            undo()

    def restyle(self) -> None:
        refresh_scale()                                 # the Windows text size may have changed since last time
        glass.choose(self.conf["glass"])
        self.setStyleSheet(stylesheet())
        for b in self.findChildren(Button):
            b.restyle()
        for box in (*self.findChildren(Choice), *(d for d in self.findChildren(QDialog) if hasattr(d, "restyle"))):
            box.restyle()
        for a in self.findChildren(QAction):
            if a.property("glyph"):
                mark(a, a.property("glyph"))
        paint_title_bar(self, theme().canvas)
        if hasattr(self, "side_glass"):
            self._take_colours()
        if hasattr(self, "view_count") and self.box.view_data and "<a" in self.view_count.text():
            self._headline()
        if hasattr(self, "_tray_known"):
            self._tray_known.clear()                    # the words may have another size now
            self._fit_tray()

    def _clicked_again(self, item: QTreeWidgetItem) -> None:
        """A click on the source already chosen: go back to it if something else is showing."""
        spec = item.data(0, ROLE)
        if spec and self.tree.pressed_current:
            if spec[0] in ("jump", "people") or self._spec != tuple(spec) or self.box.view_data is None:
                self._open_item(item)

    def _show_people(self) -> None:
        self._turn_page()
        self.box.clear_selection()
        self.middle.setCurrentWidget(self.people)

    def _show_duplicates(self) -> None:
        self._turn_page()
        self.box.clear_selection()
        self.middle.setCurrentWidget(self.duplicates)
        self.duplicates.open()

    def _show_map(self, at: tuple[float, float] | None = None, leave=None, choose: list[str] = ()) -> None:
        self._turn_page()
        self.box.clear_selection()
        self.middle.setCurrentWidget(self.map)
        self.map.open(at, leave, choose)

    def place_pictures(self, items: list[Asset] | None = None, at: tuple[float, float] | None = None) -> None:
        """Choose on the map where these were taken. at: where they are now."""
        opened, items = items[0] if items else None, items or self.tray()
        if not items or not self.client:
            return
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."))
        way, chosen = self._way_back(opened), OrderedDict(self.box.selected)

        def go_back() -> None:
            way()
            if not opened:                      # to go on with the same pictures
                self.box.selected = chosen
                self.box._changed()
                self.box.setFocus()
        if opened:
            self.viewer.stop()
        self.pages.setCurrentIndex(0)
        self._select_source(("map",))
        self._show_map(at, go_back, [a.id for a in items])

    def _set_place(self, ids: list[str], at: tuple[float, float]) -> None:
        c, go_back = self.client, self.map.leave

        def put() -> dict:
            before = c.places_of(ids)
            c.put_places(dict.fromkeys(ids, at))
            return before

        def done(before: dict) -> None:
            self.map.set_busy(False)
            if c is not self.client:
                return
            if self.middle.currentWidget() is self.map and self.map.leave is go_back:       # nothing else has been opened
                go_back()
            back = before if c.is_local else {i: spot for i, spot in before.items() if spot}
            said = tr("Stedet er satt på {pictures}.", pictures=pictures(len(ids)))
            if len(back) < len(ids):
                said += " " + (tr("Immich kan ikke fjerne det igjen, bare flytte det.") if not back else
                               tr("Angre gjelder bare de {n} som hadde et sted fra før.", n=number(len(back))))
            self.toast(said, (lambda: self._places_back(c, back)) if back else None)
        self.map.set_busy(True)
        self._change(put, done, lambda _exc: self.map.set_busy(False))

    def _places_back(self, c, before: dict) -> None:
        def done(_result) -> None:
            if self._is_open(set(before)):
                self.viewer._show()
            elif self.middle.currentWidget() is self.map and not self.map.wall.choosing:
                self.map.open(leave=self.map.leave)
            self.toast(tr("Stedet er som før."))
        if c is self.client:
            self._change(lambda: c.put_places(before), done)

    def show_about(self) -> None:
        dialog = AboutDialog(self, self.updates)
        answer = dialog.exec()
        dialog.deleteLater()
        if answer == AboutDialog.UPDATE:
            self._update()

    def look_for_update(self) -> None:
        """When the app starts, unless the user has turned it off."""
        if self.conf["updates"]:
            self.updates.look(auto=self.conf["updates_auto"])

    def _show_update(self) -> None:
        found = self.updates.release
        self.b_update.setVisible(bool(found))
        QTimer.singleShot(0, self, self._fit_top)
        if found:
            self.b_update.setToolTip(tr("ImmiCasa {version} er hentet. Start på nytt for å bruke den", version=found.version) if self.updates.state == READY else
                                     tr("ImmiCasa {version} er kommet", version=found.version))

    def _update(self) -> None:
        dialog = UpdateDialog(self, self.updates)
        again = dialog.exec()
        dialog.deleteLater()
        if again:
            self._restart = True
            self.close()                        # this may be refused, or wait until something is saved

    # ---- when pictures were taken
    def change_moment(self, items: list[Asset] | None = None) -> None:
        """Ask when these were taken."""
        if self._only_looking():
            return
        items, c = items or self.tray(), self.client
        if not items or not c:
            return
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."))
        ids, first = [a.id for a in items], min(items, key=lambda a: a.taken).id

        def ask(found: tuple[str, bool]) -> None:
            if c is not self.client or QApplication.activeModalWidget():
                return
            dialog = MomentDialog(self, found[0], len(ids), c.is_local, found[1])
            yes = dialog.exec() and dialog.changed
            to, same, own = dialog.moment, dialog.same, dialog.own
            dialog.deleteLater()
            if yes and c is self.client:
                self._set_moment(ids, first, to, same, own)
        self.tasks.run(lambda: (c.asset(first)["localDateTime"], c.is_local and any(c.moments_given(ids).values())), ask, self._failed)

    def _set_moment(self, ids: list[str], first: str, to, same: bool, own: bool) -> None:
        c, before = self.client, {}

        def put() -> dict:
            now = c.moments_of(ids)
            if first not in now:
                raise ValueError(tr("Bildet er flyttet eller slettet i mellomtiden. Velg det på nytt og prøv igjen."))
            new = dict.fromkeys(now) if own else shifted(now, first, to, same)
            before.update(c.moments_given(list(now)) if c.is_local else now)
            c.put_moments(new)
            return c.moments_of(list(now)) if c.is_local else new

        def done(now: dict) -> None:
            self._moments_changed(c, now)
            said = tr("Datoen er endret på {pictures}.", pictures=pictures(len(now)))
            if gone := len(ids) - len(now):
                said += " " + tr("{pictures} var flyttet eller slettet i mellomtiden.", pictures=pictures(gone))
            self.toast(said, lambda: self._moments_back(c, before))

        def failed(exc: Exception) -> None:
            if before:                          # some of them may have got their new date
                self._moments_changed(c, {})
                self.toast(tr("Noen av bildene fikk kanskje ikke ny dato: {why}", why=explain(exc)), lambda: self._moments_back(c, before))
        if not c.is_local:
            self.toast(tr("Endrer datoen i Immich …"))
        self._change(put, done, failed)

    def _moments_back(self, c, before: dict) -> None:
        again = lambda: self._moments_back(c, before)

        def put() -> dict:
            c.put_moments(before)
            return c.moments_of(list(before)) if c.is_local else before

        def done(now: dict) -> None:
            self._moments_changed(c, now)
            self.toast(tr("Datoen er som før."))

        def failed(exc: Exception) -> None:
            self._moments_changed(c, {})
            self.toast(tr("Noen av bildene fikk kanskje ikke tilbake datoen: {why}", why=explain(exc)), again)
        if c is not self.client:
            return
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."), again)
        self._change(put, done, failed)

    def _moments_changed(self, c, now: dict[str, str]) -> None:
        """now: the new times, as far as they are known."""
        if c is not self.client:
            return
        for some in (self.held, self.box.selected):
            for i in now.keys() & some.keys():
                some[i] = replace(some[i], taken=now[i][:19])
        self.box.moved |= now.keys()            # they stay chosen in another month
        if self.pages.currentWidget() is self.viewer and self.viewer.asset and self._is_open({self.viewer.asset.id}):
            self.viewer._show()
        self.reload()

    def _open_places(self, ids: list[str]) -> None:
        c, title = self.client, tr("Bilder på kartet")
        if self._mapped[:2] != (c, self._edition):
            self._mapped = c, self._edition, {}
        known = self._mapped[2]
        self._visit(title, lambda: chosen_view(c, title, ids, known), None)

    def _duplicates_gone(self, ids: set[str]) -> None:
        self._something_else()
        self._stale = True
        self._edition += 1
        for i in ids:
            self.held.pop(i, None)
        self._selection()

    def _open_person(self, ident: str, name: str) -> None:
        c, self._spec = self.client, None
        self._pause.stop()
        make = lambda: timeline_view(c, self._called(self._now(ident), name), personId=self._now(ident), **self._as_shown)
        make.about = name, {"personId": ident}
        self._fetch_view(make, name)
        self._back = self._show_people
        self.b_back.show()

    def _open_persons(self, idents: list[str], names: list[str]) -> None:
        """The pictures with all of them."""
        c, self._spec, title = self.client, None, together(names)
        self._pause.stop()
        make = lambda: timeline_view(c, title, personIds=idents, **self._as_shown)
        make.about = title, {"personIds": idents}
        self._fetch_view(make, title, tr("Ingen bilder har med alle disse personene."))
        self._back = self._show_people
        self.b_back.show()

    def _follow(self, link: tuple) -> None:
        """A date, person, place, camera or tag was clicked beside a picture."""
        kind, value, title = link
        if kind == "spot":
            return self.place_pictures([self.viewer.asset], value)
        if kind == "moment":
            return self.change_moment([self.viewer.asset])
        if kind == "map":
            go_back = self._way_back(self.viewer.asset)
            self.pages.setCurrentIndex(0)
            self._select_source(("map",))
            return self._show_map(value, go_back)
        if kind in ("alike", "yearly"):
            return self.find_alike(value) if kind == "alike" else self.same_day(value)
        c = self.client
        order = lambda: self._as_shown          # not the boxes themselves: this runs on another thread
        jobs = {"day": lambda: day_view(c, value, of=asset.id, **order()), "person": lambda: timeline_view(c, title, personId=value, **order()),
                "folder": lambda: timeline_view(c, title, folder=value, **order()),
                "tag": lambda: timeline_view(c, title, tagId=value, **order()),
                "filter": lambda: filter_view(c, title, of=asset.id, **value, **order())}
        asset, searched = self.viewer.asset, self._on_hits() or bool(self.search.text().strip())
        leaves = kind == "day" and self._make is not None and not searched
        jobs[kind].about = title, value if kind == "filter" else {{"person": "personId", "tag": "tagId"}.get(kind, kind): value}
        self._visit(title, jobs[kind], asset)
        if leaves:                              # a date is not about the person or the album one came from
            self._back = lambda: self._among_all(asset)

    def same_day(self, opened: Asset | None = None) -> None:
        """The day of the chosen picture, in every year."""
        (asset,), c = [opened] if opened else self.box.selected.values(), self.client
        make = lambda: yearly_view(c, c.asset(asset.id)["localDateTime"], of=asset.id, **self._as_shown)
        if c.is_local:                          # Immich cannot look for a day in every year
            make.about = tr("Samme dag hvert år"), {"yearly": asset.taken[5:10]}
        self._visit(tr("Samme dag hvert år"), make, opened or None)

    def find_alike(self, opened: Asset | None = None) -> None:
        """The same picture elsewhere in what is open: the PC, or Immich."""
        (asset,), c, thumbs = [opened] if opened else self.box.selected.values(), self.client, self.thumbs
        at_hand, catalog = AtHand(c) if c.is_local else c, self.catalog
        none = tr("Fant ingen andre som ligner.") + (
            tr(" Slå på innholdssøk i innstillingene for å finne lignende innhold også.") if c is catalog and not self.conf["content"] else "")

        blind: list[int] = []                   # smart search has not come to this picture

        def make(cancel: threading.Event) -> View:
            def see(a: Asset) -> bytes | None:
                return small_print(thumbs, at_hand, a, cancel)

            def tell(n: int, whole: int) -> None:
                with contextlib.suppress(RuntimeError):     # the window closed meanwhile
                    self._compared.emit(cancel, n, whole)
            if not c.is_local:
                return alike.and_content(alike.on_server(c, asset, title, see, tell, cancel), alike.content_on_server(c, asset.id), tr("Nærmest i innhold"))
            view, found = alike.in_library(c, asset.id, title, see, tell, cancel), []
            if c is catalog:
                with contextlib.suppress(OSError, ValueError, RuntimeError):    # the ones that look the same are found all the same
                    found = self.seeing.like(c, asset.id)
                    blind[:] = [1] if self.conf["content"] and not (self.seeing.ready and c.has_sight(asset.id, self.seeing.model)) else []
            return alike.and_content(view, found)
        title = tr("Like bilder")
        self._visit(title, Comparing(make, lambda n, whole: tr("Sammenligner bilder … {n} av {whole}", n=n, whole=whole)), opened or None,
                    lambda view: None if len(view.sections) > 1 else self.toast(none + (tr(" Innholdssøket har ikke sett på dette bildet ennå.") if blind else "")))

    def _tell_compared(self, cancel: threading.Event, n: int, whole: int) -> None:
        if cancel is self._comparing and self._on_way and not self.box.view_data:       # it stays when it is only fetched again
            self.box.set_view(None, self._make.words(number(n), number(whole)))

    def find_present(self, folder: str = "") -> None:
        """Which of the chosen pictures, or of those in and below a folder on the PC, Immich has already."""
        wanted, catalog, server = folder or [a.id for a in self.tray()], self.client, self.conf["server"]
        if not wanted or not self.local:
            return
        key = credentials.load_key(server) if server and not self.immich else None
        if not self.immich and not key:
            return self.toast(tr("Koble til Immich først: velg Immich øverst til venstre."))

        def make(cancel: threading.Event) -> View:
            def tell(n: int, whole: int) -> None:
                with contextlib.suppress(RuntimeError):     # the window closed meanwhile
                    self._compared.emit(cancel, n, whole)
            if self.immich:
                return present.in_immich(catalog, self.immich, wanted, title, tell, cancel)
            client = ImmichClient(server, key, True)
            try:
                return present.in_immich(catalog, client, wanted, title, tell, cancel)
            finally:
                client.close()

        def shown(view: View) -> None:
            if [s.bucket for s in view.sections] == [config.ELSE + "there"]:
                self.toast(tr("Alt finnes i Immich."))
        title = tr("Finnes det i Immich?")
        self._visit(title, Comparing(make, lambda n, whole: tr("Leser filene … {n} av {whole}", n=n, whole=whole), sent=True), None, shown)

    def _missing(self) -> list[Asset]:
        view = self.box.view_data
        view = view and (view.base or view)     # also those that are left out because of their colour
        return [a for s in view.sections if s.bucket.startswith(config.MISSING) for a in s.assets or ()] if view and self.local else []

    def _sent(self, _new: bool) -> None:
        """Everything is uploaded, so some of what was missing is there now."""
        if isinstance(self._make, Comparing) and self._make.sent:
            self._due = True
            self._catch_up()

    def _source_menu(self, spec: tuple, at: QPoint) -> None:
        """For a folder on the PC."""
        folder = spec[2].get("folder") if self.local and spec[0] == "timeline" else None
        if not folder:
            return
        menu = Menu(self)
        if self.has_immich:
            mark(menu.addAction(tr("Finnes det i Immi&ch?"), lambda: self.find_present(folder)), "server")
        mark(menu.addAction(tr("Vis i &Utforsker"), lambda: self.tasks.run(lambda: os.startfile(folder), None, self._failed)), "folder")
        menu.exec(at)
        menu.deleteLater()

    def _among_all(self, asset: Asset) -> None:
        """Alle bilder, where this picture is."""
        self._pause.stop()
        self.search.clear()
        self._select_source(("timeline", tr("Alle bilder"), {}))
        self._open_all(then=lambda: self._reopen(asset, asset.taken[:7], look=False))

    def _way_back(self, asset: Asset | None = None):
        """What brings back that which is shown now. asset: the picture that was open."""
        page, view = self.middle.currentWidget(), None if self._on_way else self.box.view_data
        place, was_all = self.box.place(), view is not None and view is self._all
        title = view.title if view else self.view_title.text()
        spec, old, back, arranged, edition = self._spec, self._make, self._back, self._as_shown, self._edition
        words, where = getattr(old, "words", ""), getattr(old, "where", self.where.currentData())

        def reopen(_view=None) -> None:
            if asset:
                self._reopen(asset, next((month for month, i in place.points.values() if i == asset.id), asset.taken[:7]))

        leave = self.map.leave

        def go_back():
            self._pause.stop()
            self.search.setText(words)
            self.where.setCurrentIndex(self.where.findData(where))
            self._want(getattr(old, "wanted", {}))
            if page is not self.library:
                self._select_source(spec)
                self._back = None
                return {self.people: self._show_people, self.map: lambda: self._show_map(leave=leave)}.get(page, self._show_duplicates)()
            outdated = view is None or self._copied or arranged != self._as_shown       # or it had not come yet
            if old and (outdated or edition != self._edition):
                self._fetch_view(old, title, place=place, shown=reopen, calm=True)
            elif not old and (outdated or self._stale):
                self._fetch_all(reopen, place, calm=True)
            else:
                self._make = old
                self.middle.setCurrentWidget(self.library)
                self._show(self._all if was_all else view)      # it may have been fetched again meanwhile
                self.box.return_to(place)
            self._select_source(spec)
            self._back = back
            self.b_back.setVisible(back is not None)
            if isinstance(old, Hits) and old.inside and not (view and view.sections and view.sections[-1].bucket == INSIDE):
                old.whole = False               # the user left before those had come
                self._inside.start()
            if self._on_way:
                self._reopening = bool(asset)
            else:
                reopen()
        return go_back

    def _reopen(self, asset: Asset, bucket: str, look: bool = True) -> None:
        """Open it where it lies now, also when its part of the library has not been fetched yet. look=False: only go there."""
        view, ticket = self.box.view_data, self._ticket
        self._reopening = False

        def found() -> bool:
            pos = self.box.find(asset.id)
            if ticket == self._ticket:
                self._reopening = False
                if pos and not self.box.selected and self.pages.currentIndex() == 0:
                    self.box.go_to(pos)
                    if look:
                        self._open_viewer()
            return bool(pos)
        if not found():
            month = next((s for s in view.sections if s.assets is None and s.bucket.startswith(bucket)), None)
            if month:
                self._reopening = True
                self._load_section(month, found)

    def _visit(self, title: str, make, asset: Asset | None, shown=None) -> None:
        """Show something beside the list of sources, with a way back. asset: the picture that was open."""
        go_back = self._way_back(asset)
        self._pause.stop()
        self.search.clear()                     # the words are not about this
        self._want({})
        self.pages.setCurrentIndex(0)           # new copies can wait until the way back
        self.box.setFocus()
        self._select_source(None)
        self._fetch_view(make, title, shown=shown)
        self._back = go_back
        self.b_back.show()

    def _select_source(self, spec: tuple | None) -> None:
        """Mark a source in the list without opening it."""
        self._spec = spec
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(self._item_for(self.tree.invisibleRootItem(), spec) if spec else None)
        self.tree.blockSignals(False)

    def _count_people(self, ids: list[str]) -> None:
        c = self.client

        def work():
            with ThreadPoolExecutor(4) as pool:
                return dict(zip(ids, pool.map(c.person_count, ids)))

        def done(counts) -> None:
            if c is self.client:
                self._person_counts = self._person_counts | counts         # those who are hidden are not always asked about
                self.people.set_counts(self._person_counts)
                if any(p["id"] in counts for p in self.viewer.people):      # not for those who are hidden: they are not in the list of sources
                    self._order_people()
        self._counts_due = False
        self.tasks.run(work, done, self._failed, quiet=True)

    def _shown_counts(self) -> dict[str, int]:
        """The numbers behind the persons in the list of sources: of what is chosen above the pictures."""
        return self._kind_counts.get(self._as_shown["kind"], self._person_counts)

    def _count_kind(self) -> None:
        """Only pictures or only videos was chosen, or neither. The old numbers stay until the new ones are here."""
        c, kind, ids = self.client, self._as_shown["kind"], [p["id"] for p in self.viewer.people]
        if not c or not kind or kind in self._kind_counts or not ids:
            return self._order_people()
        asked = self._kind_counts               # another one when the library has been read again

        def done(counts) -> None:
            asked[kind] = counts
            if c is self.client and asked is self._kind_counts:
                self._order_people()
        self.tasks.run(lambda: c.kind_counts(ids, kind), done, self._failed, quiet=True)

    def _order_people(self) -> None:
        """The persons in the list of sources, with their numbers. What is unfolded and chosen there stays."""
        node = self._item_for(self.tree.invisibleRootItem(), ("people",))
        if node is None:
            return
        chosen, bar, counts = self.tree.currentItem(), self.tree.verticalScrollBar(), self._shown_counts()
        place = bar.value()
        self.tree.blockSignals(True)
        items = {i.data(0, ROLE)[1]: i for i in node.takeChildren()}
        for ident, item in items.items():
            item.setData(0, COUNT, counts.get(ident))
        people = [p for p in self.viewer.people if p["id"] in items]
        node.addChildren([items[p["id"]] for p in in_order(people, self.conf["people_by"], counts)])
        self.tree.setCurrentItem(chosen)
        self.tree.blockSignals(False)
        bar.setValue(place)

    # ---- persons on the PC
    def _look_for_faces(self) -> None:
        if self.local:
            if self.conf["faces_after"] and not self.conf["text" if self.conf["faces_after"] == "text" else "content"]:
                self.conf.update(faces_paused=False, faces_after="")        # there is nothing to wait for any more
            self.recognition.start(self.catalog, self._friends)

    def _content_first(self) -> None:
        if self.recognition.state in (FETCHING, WORKING) or self.conf["faces_after"]:
            self.recognition.pause(after="content")
        self._look_for_content()                # the text waits by itself

    def _text_first(self) -> None:
        """What is going on, or waits for the same, gives way until the text has been read."""
        if self.recognition.state in (FETCHING, WORKING) or self.conf["faces_after"]:
            self.recognition.pause(after="text")
        if self.conf["content"] and self.seeing.state in (FETCHING, WORKING, WAITING):
            self.seeing.pause(after=True)
        self._look_for_text()

    def _others_on(self, work: Seeing) -> None:
        """If it is done now, or was stopped: those that gave way to it go on, and then the next in line."""
        if not self.catalog or work.state not in (DONE, PAUSED, OFF):
            return
        read, after = work is self.reading, self.conf["faces_after"]
        again = read and self.conf["content_after"]
        if again:
            self.conf.update(content_paused=False, content_after=False)
        if after and (after == "text") == read:
            self.recognition.go_on()            # and the rest waits for them
        elif again:
            self._look_for_content()
        elif not read:
            self._look_for_text()

    def _look_for_text(self) -> None:
        """The last in the line."""
        after = self.conf["faces_after"]
        busy = self.recognition.state in (FETCHING, WORKING) or self.seeing.state in (FETCHING, WORKING) or after and after != "text" and self.conf["content"]
        if busy and self.local and self.catalog:
            self.reading.wait(self.catalog, self.thumbs)
        elif not busy and not self.local:
            self.reading.rest()
        if self.local and self.catalog and self.conf["text"] and not busy and not self.reading.running:
            self.reading.start(self.catalog, self.thumbs)
        self.text_strip.tell(self.local)

    def _look_for_content(self) -> None:
        """One at a time: while faces are being found, this waits."""
        busy = self.recognition.state in (FETCHING, WORKING)
        if busy and self.local and self.catalog:
            self.seeing.wait(self.catalog, self.thumbs)         # it goes on by itself afterwards
        elif not busy and not self.local:
            self.seeing.rest()
        if self.local and self.catalog and self.conf["content"] and not busy and not self.seeing.running:
            if self.conf["content_after"] and not self.conf["text"]:
                self.conf.update(content_paused=False, content_after=False)
            self.seeing.start(self.catalog, self.thumbs)
        self.content_strip.tell(self.local)
        self._look_for_text()

    def start_text(self) -> bool:
        if not parts.usable():
            self.toast(tr("Tekstlesing virker bare i den ferdige appen, eller med Python 3.13."))
            return False
        dialog = TextDialog(self, self.reading)
        if yes := bool(dialog.exec()):
            self.conf.update(text=True, text_paused=False)
            settings.save(self.conf)
            self._look_for_text()
            if not self.catalog:
                self.toast(tr("Tekstlesingen starter når du åpner lokale filer."))
        dialog.deleteLater()
        return yes

    def _use_text(self, before: dict, on: bool, films_again: bool) -> None:
        """The page in the settings. before: what was chosen until now."""
        other = lambda *names: any(self.conf[n] != before[n] for n in names)
        films_again = films_again and on and self.conf["text_film"]
        if films_again or other("text_sure", "text_film_sure"):
            def again() -> None:
                self.reading._counted = 0       # there is more to do than a moment ago
                self._look_for_text()
            catalog, sure = self._library(), (self.conf["text_sure"], self.conf["text_film_sure"])

            def change() -> None:
                catalog.sure_of_written(*sure)
                if films_again:
                    catalog.read_films_again()
            self.tasks.run(change, lambda _r: films_again and again(), self._failed, quiet=True)
        if on and not self.conf["text"]:
            self.start_text()
        elif not on and self.conf["text"]:
            self.reading.turn_off(self.reading.ready and ask(
                self, tr("Fjerne det som ble lastet ned?"), tr("Modellen og bibliotekene tar {size} på disken, og kan lastes ned igjen. "
                "Teksten som er lest, blir liggende, og kan søkes i.", size=file_size(parts.room(self.reading.wanted))), tr("Fjern"), tr("&Behold"), "trash"))
        elif on and other("text_model", "text_film"):
            if other("text_model"):
                self.reading.another_model()
            self.reading._counted = 0
            self._look_for_text()

    def start_content(self) -> bool:
        if not parts.usable():
            self.toast(tr("Innholdssøk virker bare i den ferdige appen, eller med Python 3.13."))
            return False
        dialog = ContentDialog(self, self.seeing.ready, parts.size(self.seeing.wanted))
        if yes := bool(dialog.exec()):
            self.seeing._catalog, self.seeing._thumbs = self.catalog, self.thumbs
            self.seeing.turn_on()
            if not self.catalog:
                self.toast(tr("Innholdssøket starter når du åpner lokale filer."))
        dialog.deleteLater()
        return yes

    def _use_content(self, before: dict, on: bool) -> None:
        """The page in the settings. before: what was chosen until now."""
        other = lambda *names: any(self.conf[n] != before[n] for n in names)
        if on and not self.conf["content"]:
            self.start_content()
        elif not on and self.conf["content"]:
            self.seeing.turn_off(self.seeing.ready and ask(
                self, tr("Fjerne det som ble lastet ned?"), tr("Modellen og bibliotekene tar {size} på disken, og kan lastes ned igjen. "
                "Det som er sett i bildene, blir liggende.", size=file_size(parts.room(self.seeing.wanted))), tr("Fjern"), tr("&Behold"), "trash"))
            if self.where.currentData() == CONTENT:
                if self._on_hits():
                    self._drop_search()
                self.where.setCurrentIndex(0)
                self._set_hint()
        elif on and other("content_model"):
            self.seeing.another_model()
            self.seeing._counted = 0
            self.seeing.go_on()                 # before the faces, or there would be nothing to search with
        elif on and other("content_near", "content_most") and self._found_inside():
            self._again()

    def _found_inside(self) -> bool:
        """Whether what is shown was found by what is in the pictures."""
        return self._on_hits() and (self._make.where == CONTENT and bool(self._make.words) or self._make.whole)

    def _look_where(self) -> None:
        """Another place to search in was chosen."""
        if self.where.currentData() == CONTENT:
            if not self.conf["content"] and not self.start_content():
                self.where.setCurrentIndex(0)
            elif self.seeing.ready:
                self.tasks.run(self.seeing.warm, lambda _r: None, lambda _e: None, quiet=True)
        elif self.where.currentData() == IN_IT and not self.conf["text"] and not self.start_text() and not (self.catalog and self.catalog.has_written()):
            self.where.setCurrentIndex(0)
        self._set_hint()
        self._look_up()

    def _one_place(self) -> str:
        """What to type when only one kind of thing is looked in."""
        if not self.local:
            return {DESCRIBED: tr("Søk etter bildetekst"), WRITTEN: tr("Søk etter tekst i bildet")}.get(
                self.mode.currentIndex(), tr("Søk etter filnavn") if self.mode.currentIndex() else "")
        return {NAME_ONLY: tr("Søk etter filnavn"), FOLDER: tr("Søk etter mappe"), LABEL: tr("Søk etter etikett"), PERSON: tr("Søk etter person"),
                CAPTION: tr("Søk etter bildetekst"), IN_IT: tr("Søk etter tekst i bildet")}.get(self.where.currentData(), "")

    def _hint(self) -> str:
        if one := self._one_place():
            return one
        if not self.local or self.where.currentData() == CONTENT:
            return tr("Søk etter motiv, for eksempel barn på stranden")
        if self.where.currentData() == ANY and self._sees():
            return tr("Søk etter motiv, filnavn, mappe eller person")
        return tr("Søk etter filnavn, mappe, etikett eller person")

    def _short_hint(self) -> str:
        """The same invitation in fewer words, so it fits the narrowest search field."""
        if one := self._one_place():
            return one
        if not self.local or self.where.currentData() == CONTENT:
            return tr("Søk etter motiv")
        if self.where.currentData() == ANY and self._sees():
            return tr("Søk etter motiv eller filnavn")
        return tr("Søk etter filnavn eller mappe")

    def _set_hint(self) -> None:
        """The longest invitation that fits the field, so no words are cut off; the full one stays in the tip."""
        full, short = self._hint(), self._short_hint()
        self.search.setToolTip(full + ("\n" + tr("* står for hva som helst, og ? for ett tegn, som i IMG_2024*. Da må hele navnet passe.") if self.local else ""))
        room = self.search.width() - HINT_ROOM             # frame and margins around the words
        words = self.search.fontMetrics()
        hint = full if room <= 0 or room >= words.horizontalAdvance(full) \
            else short if room >= words.horizontalAdvance(short) else tr("Søk")
        if self.search.placeholderText() != hint:
            self.search.setPlaceholderText(hint)

    def _sees(self) -> bool:
        """Whether what is in the pictures on the PC can be searched for."""
        return bool(self.conf["content"] and self.seeing.ready and self.catalog and self.client is self.catalog)

    def _friends(self) -> ImmichClient | None:
        """For reading who has a name in Immich. Runs in the background, also when only the pictures on the PC are in use."""
        server = self.conf["server"]
        key = credentials.load_key(server) if server and self.conf["faces_immich"] else None
        return ImmichClient(server, key, True) if key else None

    def _faces_changed(self) -> None:
        work = self.recognition
        self.face_strip.tell(self.local)
        if work.state in (FETCHING, WORKING) and self.conf["content_after"]:
            self.conf.update(content_paused=False, content_after=False)     # in the usual order again
        self._look_for_content()
        text = tr("ImmiCasa kan finne ansiktene i bildene dine og samle dem person for person. Alt skjer på denne PC-en.")
        self.people.tell(*{
            OFF: (text, tr("Slå på …"), tr("Hvem er på bildene?")),
            FETCHING: (tr("Laster ned det som trengs. Det skjer bare én gang."), "", tr("Gjør klar")),
            WORKING: ("", "", ""),
            ASKING: (many(work.facts["left"], "Slik ble de første bildene. 1 bilde gjenstår.", "Slik ble de første bildene. {n} bilder gjenstår."),
                     tr("Ta resten"), tr("Fant ingen som er med på flere bilder")),
            PAUSED: (tr("Ansiktsgjenkjenningen fortsetter når det andre arbeidet er ferdig."), tr("Fortsett nå"), tr("Venter")) if self.conf["faces_after"] else
                    (tr("Ansiktsgjenkjenning er satt på pause."), tr("Fortsett"), tr("Satt på pause")),
            DONE: ("", "", "")}[work.state])
        if not self.people.people and work.state in (WORKING, DONE):
            self.people.tell(tr("Ansiktene dukker opp her etter hvert. De som er med på minst tre bilder, blir samlet.") if work.state == WORKING else
                             tr("Den som er med på minst tre bilder, dukker opp her. Du kan også åpne et bilde og velge «Legg til person»."), "",
                             tr("Finner ansikter") if work.state == WORKING else tr("Ingen personer ennå"))

    def _faces_pressed(self) -> None:
        self.start_faces() if self.recognition.state == OFF else self.recognition.go_on()

    def start_faces(self) -> bool:
        work = self.recognition
        if not parts.usable():
            self.toast(tr("Ansiktsgjenkjenning virker bare i den ferdige appen, eller med Python 3.13."))
            return False
        dialog = StartDialog(self, bool(self.conf["server"]), work.ready, self.conf)
        yes = bool(dialog.exec())
        if yes:
            if self.conf["server"]:
                self.conf["faces_immich"] = dialog.immich.isChecked()
            work.turn_on()
            self._look_for_faces()
        dialog.deleteLater()
        return yes

    def _faces_stopped(self, exc: Exception) -> None:
        self.toast(tr("Ansiktsgjenkjenningen stoppet: {why}", why=explain(exc)))

    def _persons_changed(self) -> None:
        """More faces have a person, or the persons other names."""
        if self.local:
            self.thumbs.forget_faces()
            self.viewer.faces.fetch_thumbs()
            self.reload(tree_only=True)

    def backup_came(self) -> None:
        """From a file: see core/backup.py."""
        self._persons_named()
        if self.local:
            self.reload()                       # albums, stars and labels too
        if self.conf["faces"]:
            self._look_for_faces()

    def _faces_edited(self) -> None:
        """Somebody was added to the picture that is looked at, or taken from it. It may not belong among those behind it any more."""
        filters = self.box.view_data and self.box.view_data.filters or {}
        if filters.get("personId") or filters.get("personIds") or self._on_hits() and (self.local or self.wanted.get("people")):
            self._due = True
            self._catch_up()
        self._persons_named()

    def _persons_named(self) -> None:
        """By the user: strangers may be known now."""
        if self.local:
            self.recognition.named()
            self._persons_changed()
        else:
            self._counts_due = True
            self.reload(tree_only=True)

    def _name_person(self, ident: str, name: str) -> None:
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."))
        c, everyone = self.client, [p for p in self.viewer.people if p["id"] != ident]
        dialog = PersonDialog(self, everyone, self.thumbs)
        if name:
            dialog.name.setText(name)
            dialog.name.selectAll()
        else:
            self.tasks.run(lambda: self.recognition.hint_person(self.catalog, ident, None if c.is_local else c),
                           lambda near: near and isValid(dialog) and dialog.suggest(near), lambda _exc: None, quiet=True)      # it is only a hint
        dialog.exec()
        choice = dialog.choice
        dialog.deleteLater()
        if choice and c is self.client:
            self._rename_person(ident, name, *choice)

    def _rename_person(self, ident: str, name: str, other: str | None, new: str) -> None:
        """other: the one who is chosen, when it is somebody who is known."""
        c = self.client
        if other is None:
            other = self._namesake(ident, new)
        if other and (name or not self.local) and not ask(self, tr("Er de samme person?"), tr("Alle bildene av {name} blir bilder av {other}. Det kan ikke angres.",
                                                                          name=name or tr("Uten navn"), other=new), tr("Slå sammen"), glyph="people"):
            return
        if c is not self.client:                # changed while the question was there
            return
        if not other and self._person_shown() == ident:
            self.view_title.setText(new)        # if it fails, the old one comes back with the list of people
        self._change_persons(lambda here: self._join_all(c, here, {ident: name}, other, new) if other else self._give_name(c, here, ident, name, new),
                             lambda: c is self.client and (self._became(ident, other, new) if other else self._got_name(ident, new)))

    def _got_name(self, ident: str, name: str) -> None:
        """Until the list of people has been fetched again."""
        for p in (*self.people.people, *self.viewer.people):
            if p["id"] == ident:
                p["name"] = name
        self._show_name()

    def _namesake(self, ident: str, name: str) -> str | None:
        """Somebody else with this name. They may be hidden, and not in the list."""
        same = find([p for p in (self.client.everyone() if self.local else self.people.people) if p["id"] != ident], name)
        return same and same["id"]

    def _now(self, ident: str | None) -> str | None:
        """Who this is, if they have been joined with somebody."""
        while (self.client, ident) in self._joined:
            ident = self._joined[self.client, ident]
        return ident

    def _became(self, was: str, now: str, name: str) -> None:
        """This person has been joined with another, and does not exist any more."""
        shown = self._person_shown() == was
        self._joined.pop((self.client, now), None)
        self._joined[self.client, was] = now
        if not shown:
            looked_for = self.wanted if self._on_hits() or hasattr(self._make, "wanted") else {}
            if was in (looked_for.get("people") or {}) or was in (scope(looked_for).get("personId"), *scope(looked_for).get("personIds", ())):
                self._new_pictures()
            return
        if self.middle.currentWidget() is not self.library or self.pages.currentWidget() is self.viewer:
            self._copied = True                 # fetched when the user comes back to them
            return
        spec, back = self._spec, self._back
        self._open_person(now, name)
        self._back = back
        self.b_back.setVisible(back is not None)
        if spec and spec[0] == "person":
            self._select_source(("person", now))

    def _change_persons(self, call, then=None) -> None:
        """call(the library on this PC, when it is Immich that is changed)"""
        here = None if self.local else self.catalog

        def failed(exc) -> None:                # some of it may be done
            self._failed(exc)
            self._persons_named()
        self.people._choose_nobody()

        def done(_) -> None:
            if then:
                then()
            self._persons_named()
        self.tasks.run(lambda: call(here), done, failed)

    @staticmethod
    def _give_name(c, here, ident: str, was: str, name: str) -> None:
        c.name_person(ident, name)
        if here:
            here.named_in_immich(ident, was, name)

    @staticmethod
    def _join_all(c, here, others: dict[str, str], stays: str, name: str) -> None:
        """others: id -> name"""
        for ident, was in others.items():
            c.join(ident, stays)
            if here:
                here.joined_in_immich(ident, stays, was, name)

    def _join_persons(self, idents: list[str]) -> None:
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."))
        c, names = self.client, {p["id"]: p["name"] for p in self.people.people if p["id"] in idents}
        dialog = JoinDialog(self, [p for p in self.people.people if p["id"] in names], self.people.counts, self.thumbs)
        dialog.exec()
        stays = dialog.stays
        dialog.deleteLater()
        if stays and c is self.client:
            self._change_persons(lambda here: self._join_all(c, here, {i: n for i, n in names.items() if i != stays}, stays, names[stays]),
                                 lambda: c is self.client and [self._became(i, stays, names[stays]) for i in names if i != stays])

    def _hide_persons(self, idents: list[str], hidden: bool) -> None:
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."))
        c = self.client

        def again() -> None:
            self.reload(tree_only=True)         # nobody has another face for it
            if self.local:
                self.viewer.faces.fetch_thumbs()

        def failed(exc) -> None:                # some of them may be done
            self._failed(exc)
            again()

        def done(_) -> None:
            again()
            if hidden and c is self.client:
                self.toast(many(len(idents), "1 person er skjult.", "{n} personer er skjult."), lambda: c is self.client and self._hide_persons(idents, False))
        self.tasks.run(lambda: c.hide_persons(idents, hidden), done, failed)

    def _use_faces(self, on: bool) -> None:
        """The switch in the settings."""
        if on and not self.conf["faces"]:
            self.start_faces()
        elif not on and self.conf["faces"]:
            self.recognition.turn_off(self.recognition.ready and ask(
                self, tr("Fjerne det som ble lastet ned?"), tr("Modellen og bibliotekene tar {size} på disken, og kan lastes ned igjen. "
                "Navnene, og hvem som er på bildene, blir liggende.", size=file_size(parts.room(self.recognition.wanted))), tr("Fjern"), tr("&Behold"), "trash"))

    def _sort_people(self, by: str) -> None:
        self.conf["people_by"] = by
        settings.save(self.conf)
        self._order_people()

    def open_settings(self, debug: bool = False) -> None:
        first = next((p for p, mode in self.catalog.modes().items() if mode != "never"), "") if self.catalog else ""
        dialog, before, hidden = SettingsDialog(self, self.conf, first), self.conf["gamma"], self._hides()
        before_glass = self.conf["glass"], self.conf["theme"], glass.on()
        dialog.gamma_moved.connect(self._show_gamma)
        dialog.follow(self.recognition, self.seeing, self.reading)
        self._try_server(dialog)
        if debug:
            dialog.show_debug(self)
        if self.catalog and self.conf["shots"]:
            dialog.tell_shots(self.catalog.labelled(self._shots()[1]))
        if dialog.exec():
            was = dict(self.conf)
            self.conf.update(dialog.values())
            settings.save(self.conf)
            if not self.conf["keep_searches"]:
                self._empty_searches()
            prefs.use(self.conf)
            if (self.conf["glass"], self.conf["theme"], glass.on()) != before_glass:
                set_mode(self.conf["theme"])
                self.restyle()
            if self.pages.currentWidget() is self.viewer:
                self.viewer.canvas.zoom(0)
            if self.catalog and self.catalog.in_files != self.conf["in_files"]:
                self._words_in_files(self.conf["in_files"])
            self.people.sort_by(self.conf["people_by"])
            self._use_even(self.conf["even"])
            self.box.set_text(self.conf["thumb_text"])
            self._use_shots(hidden)
            self._use_faces(dialog.faces.isChecked())
            self._use_content(was, dialog.content.isChecked())
            self._use_text(was, dialog.text.isChecked(), dialog.films_again.isChecked())
            if self.conf["faces"] and dialog.other_model:
                self.recognition.another_model()
            if self.catalog and self.conf["faces"] and dialog.faces.isChecked() and (dialog.again.isChecked() or dialog.retuned & {"faces_same", "faces_group"}):
                catalog, again = self.catalog, dialog.again.isChecked()
                self.recognition.compare_again()
                self.tasks.run((lambda: self.recognition.renew(catalog)) if again else lambda: None, lambda _n: self.recognition.start(catalog, self._friends), self._failed, quiet=True)
            if dialog.opener.isChecked() != dialog.offered:
                self._offer(dialog.opener.isChecked())
            if dialog.wish:
                QTimer.singleShot(0, self, self.ask_connection if dialog.wish == "connect" else self.forget_server)
        else:
            self._show_gamma(before)
        dialog.over = True
        dialog.deleteLater()

    def _try_server(self, dialog: SettingsDialog) -> None:
        """Say in the settings whether Immich can be used now: it has to answer, and to take the key."""
        server = self.conf["server"]
        if not server:
            return

        def work() -> None:
            key = self._server[1] if self.immich and self._server[0] == server else credentials.load_key(server)
            if not key:
                raise ImmichError(tr("API-nøkkelen mangler på denne PC-en."))
            ImmichClient(server, key, True).me()

        def failed(exc) -> None:
            if not dialog.over:
                dialog.contact.tell(False, tr("Ikke koblet til {server}: {why}", server=server, why=explain(exc)))
        self.tasks.run(work, lambda _r: dialog.over or dialog.contact.tell(True, tr("Koblet til {server}.", server=server)), failed, quiet=True)

    def _offer(self, on: bool) -> None:
        """Whether Windows is to know ImmiCasa as an app for pictures. Which one it uses, only the user can choose, and only there."""
        def done(_) -> None:
            if on:
                os.startfile("ms-settings:defaultapps?registeredAppUser=ImmiCasa")
                self.toast(tr("Klart. Velg ImmiCasa for bilder og video i vinduet fra Windows."))
            else:
                self.toast(tr("Windows tilbyr ikke lenger ImmiCasa for bilder og video."))
        if on:
            self.toast(tr("Gjør klar …"))
        self.tasks.run(opener.turn_on if on else opener.unregister, done, self._failed)

    def _words_in_files(self, on: bool) -> None:
        """The user has said whether captions and labels are to be put in the files."""
        c = self.catalog
        c.in_files = on
        earlier = c.only_here() if on else []
        if earlier and not ask(self, tr("Ta med det du har skrevet før?"), many(
                len(earlier), "1 bilde har bildetekst eller etiketter som bare er lagret i ImmiCasa.",
                "{n} bilder har bildetekst eller etiketter som bare er lagret i ImmiCasa."), tr("Skriv i filene"), tr("&Bare nye"), "save"):
            earlier = []
        self.tasks.run(lambda: c.write_later(earlier if on else None), lambda _: self.write_words(), self._failed)

    def write_words(self, quiet: bool = False) -> None:
        """Captions and labels into the files, one at a time while the user goes on. quiet: nobody has just asked for it."""
        c = self.catalog
        if not c or not c.in_files:
            return
        if self._writing_words:
            self._more_words = True
            return
        self._writing_words, self._more_words = True, False

        def work() -> list[tuple[str, str]]:
            failed = []
            for i in c.unwritten():
                if self._closing.is_set() or not c.in_files:
                    break
                try:
                    c.write_words(i)
                except Exception as exc:        # one bad file must not stop the others
                    failed.append((i, f"{c.name_of(i)}: {explain(exc)}"))
            return failed

        def done(failed: list[tuple[str, str]]) -> None:
            self._writing_words = False
            new = [] if quiet else [text for i, text in failed if i not in self._words_told]
            self._words_told.update(i for i, _ in failed if not quiet)
            if self._more_words:
                self.write_words(quiet)
            if len(new) == 1:
                self.toast(tr("Ikke lagret i filen. {why}", why=new[0]))
            elif new:
                self._report(tr("Bildetekst og etiketter"), tr("Alt er lagret i ImmiCasa, men ikke i alle filene."), new)

        def stopped(exc: Exception) -> None:
            self._writing_words = False
            if not quiet:
                self._failed(exc)
        self.tasks.run(work, done, stopped, quiet=True)

    def _show_gamma(self, gamma: float) -> None:
        if gamma == prefs.gamma:
            return
        prefs.set_gamma(gamma)
        if self.pages.currentWidget() is self.viewer:
            self.viewer.display_changed()
        self._gamma_due.start()                 # the many small pictures wait until the slider rests

    def _redraw_thumbs(self) -> None:
        self.thumbs.redraw()
        if self.pages.currentWidget() is self.viewer:
            self.viewer.redraw_thumbs()
        if self.middle.currentWidget() is self.people:
            self.people.fetch_faces()
        self.duplicates.wall._fetch()
        self.strip.show_items(self.tray(), set(self.held))
        self.box.refresh_thumbs()

    def _shortcuts(self) -> None:
        for keys, slot in (("F1", lambda: show_keys(self)), ("F5", self.refresh), ("Ctrl+F", self._to_search), ("Ctrl+H", self.hold),
                           ("Ctrl+D", self.box.clear_selection), ("Ctrl+M", self.import_files),
                           ("Ctrl+Shift+M", self.import_folder), ("Ctrl+V", self.paste),
                           ("Ctrl+Shift+S", self.export), ("Ctrl+P", self._print_seen), ("Ctrl+4", self.slideshow), ("Ctrl+Shift+F", self.filter_colours), ("Ctrl+,", self.open_settings), (KEYS, lambda: self.open_settings(debug=True))):
            a = QAction(self, shortcut=QKeySequence(keys))
            a.triggered.connect(lambda _c=False, s=slot: s())
            self.addAction(a)
        for keys, slot in (("Esc", self._drop_search), ("Down", self.box.setFocus)):
            a = QAction(self.search, shortcut=QKeySequence(keys), shortcutContext=Qt.ShortcutContext.WidgetShortcut)
            a.triggered.connect(lambda _c=False, s=slot: s())
            self.search.addAction(a)
        for keys, slot in (("Ctrl+A", self.select_all), ("F11", self.full_screen), ("Space", self.star), ("T", self.label), ("Delete", self.trash),
                           ("F2", self.rename_files), ("Ctrl+C", self.copy), ("Ctrl+E", self.edit_many), ("Ctrl+R", lambda: self.turn(90)), ("Ctrl+Shift+R", lambda: self.turn(270)), ("Ctrl+Z", self.regret),
                           ("Esc", self._leave_hits)):      # only while browsing
            a = QAction(self.box, shortcut=QKeySequence(keys),
                        shortcutContext=Qt.ShortcutContext.WidgetWithChildrenShortcut)
            a.triggered.connect(lambda _c=False, s=slot: s())
            self.box.addAction(a)

    # ---- connection
    def start(self) -> None:
        source = self.conf["source"] or ("immich" if self.conf["server"] else "")
        self._show_source()
        if not source:
            dialog = Welcome(self)
            dialog.exec()
            dialog.deleteLater()
            source = dialog.choice
        self._contact.start()
        self._ask_contact()
        self._blank("", tr("Velg øverst til venstre hvor bildene dine er."))
        try:
            if source:
                self.open_source(source)
            else:
                self._show_source()
        except Exception as exc:                # an empty window with a reason is better than none
            self._could_not(tr("Kunne ikke åpne bildene: {why}", why=explain(exc)), lambda: self.open_source(source))

    # ---- one picture, opened from Explorer
    def look_at(self, path: str) -> None:
        """Only this one, and the rest of its folder. There is no library behind it, and closing the picture closes the window."""
        path = os.path.abspath(path)
        self.alone, self._pages_on = True, threading.Event()
        self.viewer.stand_alone()
        self.pages.setCurrentWidget(self.viewer)
        self.setWindowTitle(f"{os.path.basename(path)} – ImmiCasa")

        def work():
            c = loose.open_for(path, settings.data_dir() / "library.db", shell.draw, shell.recycle)
            loose.tidy()
            return c, loose.folder_view(c, os.path.dirname(path)), c.at(path)

        def done(found) -> None:
            c, view, ident = found
            c.in_files = self.conf["in_files"]
            self.client, self._online = c, False
            if not c.is_loose:
                self.catalog = c
            for part in (self.thumbs, self.sizes):
                part.set_client(c)
            self.viewer.set_client(c, c)
            self._refresh_actions()
            self._place(view, ident)
            if c.is_loose:
                self._look_again()

        def failed(exc) -> None:
            Message.warning(self, "ImmiCasa", tr("Kan ikke vise {name}: {why}", name=os.path.basename(path), why=explain(exc)))
            self.close()
        self.tasks.run(work, done, failed)

    def _place(self, view: View, ident: str | None) -> None:
        self._show(view)
        pos = self.box.find(ident) if ident else None
        if pos:
            self.box.go_to(pos)
            self._open_viewer()

    def _look_again(self) -> None:
        """The folder as it is now, around the picture that is shown."""
        c, stop, began = self.client, self._pages_on, self._edition

        def work():
            if c.is_loose:
                c.read(stop)
            now = self.viewer.asset
            return loose.folder_view(c, c.folder if c.is_loose else os.path.dirname(c.path(now.id)))

        def done(view) -> None:
            if c is not self.client or stop.is_set():
                return
            self._up_to_date(view, began)
            shown = self.viewer.asset
            if shown and self.viewer.unsaved and not any(a.id == shown.id for s in view.sections for a in s.assets):
                return                          # it is gone, but what the user has done with it is not
            self._show(view)
            if shown and self.box.find(shown.id):
                self.box.go_to(self.box.find(shown.id))
                self.viewer.moved()
            elif view.total:
                self.viewer.open((0, 0))
            else:
                self.close()
        self.tasks.run(work, done, lambda _exc: None, quiet=True)

    def _could_not(self, why: str, again) -> None:
        """Nothing could be opened. again: what F5 does."""
        self._blank("", tr("{why}\nTrykk F5 for å prøve igjen.", why=why))
        self._retry = again
        self._show_source()

    def open_source(self, source: str) -> None:
        if source == "local":
            self.open_local()
        elif self.immich:
            self._connects += 1
            self._when_open.pop("show", None)
            self._remember_source("immich")
            self._use(self.immich)
        else:
            server = self.conf["server"]
            key = credentials.load_key(server) if server else None
            if key:
                self.connect_to(server, key)
            else:
                self.ask_connection()
        self._show_source()

    def _shapes_changed(self, shapes: list) -> None:
        self.conf["shapes"] = [list(s) for s in shapes]
        self._save_soon.start()

    def _setup_changed(self, name: str, made: dict | None) -> None:
        """Only this one: the others may be from another window, or from a newer version of the app."""
        others = [s for s in settings.stored_list("setups") if not (isinstance(s, dict) and s.get("name") == name)]
        self.conf["setups"] = ([{"name": name} | made] if made else []) + others
        settings.save(self.conf)
        prefs.use_setups(self.conf["setups"])

    def _volume_changed(self, level: int, muted: bool) -> None:
        self.conf["volume"], self.conf["muted"] = level, muted
        self._save_soon.start()                 # once, when the slider has come to rest

    def _remember_source(self, source: str) -> None:
        self.conf["source"] = source
        settings.save(self.conf)

    @property
    def duplicates(self) -> DuplicatesPage:
        return self.twins[self.local]

    @property
    def has_immich(self) -> bool:
        """Without a server, nothing in the app speaks of one until it is added in the settings."""
        return bool(self.conf["server"] or self.immich or self._connecting)

    def _ask_contact(self) -> None:
        """The mark on the button for Immich."""
        where = lambda: self.immich.server if self.immich else self.conf["server"]
        server = where()
        if not server:
            return self.switch.tell_contact(None)

        def told(there: bool) -> None:
            if server != where():
                return
            self.switch.tell_contact(there and not self._key_refused)
            waiting = self._retry and not self.client and not self._connecting and self.conf["source"] == "immich" and not self._key_refused
            if there and waiting:               # it is back
                self.refresh()
        self.tasks.run(lambda: answers(server), told, lambda _exc: None, quiet=True)

    # ---- the locked folder in Immich
    def open_locked(self) -> None:
        if self.local or not self.client:
            return
        if self.locked_client is None or self.locked_client.server != self.client.server:
            self._leave_locked()
            self.locked_client = Locked(self.client.server)
        c = self.locked_client
        door = Door(self, c, self.tasks)
        ok = door.exec()
        door.deleteLater()
        if not ok:
            return
        window = LockedWindow(self, c, self.tasks, self.zoom.value(), self.conf["read_only"], self.conf["even"])
        window.exec()
        changed, expired = window.changed, window.expired
        window.deleteLater()
        self.tasks.run(c.lock, None, lambda _exc: None, quiet=True)
        if changed:
            self.reload()
        if expired:
            self.toast(tr("Immich har låst mappen igjen."))

    def _leave_locked(self) -> None:
        c, self.locked_client = self.locked_client, None
        if c:
            self.tasks.run(c.leave, None, lambda _exc: None, quiet=True)

    def lock_away(self) -> None:
        self.trash(lock=True)

    def forget_server(self) -> None:
        """The app is for the pictures on the PC from now on. Nothing changes on the server."""
        if self.uploads.left:
            return self.toast(tr("Vent til opplastingen er ferdig."))
        server, showing = self.conf["server"], not self.local
        if showing and self.pages.currentWidget() is self.viewer:
            return self.toast(tr("Lukk bildet først."))
        if not ask(self, tr("Fjerne serveren?"), tr("ImmiCasa glemmer adressen og nøkkelen. Bildene på serveren blir ikke berørt."), tr("Fjern"), glyph="trash"):
            return
        try:
            credentials.delete_key(server)
        except OSError as exc:
            return self.toast(tr("Nøkkelen kunne ikke fjernes fra Windows: {why}", why=explain(exc)))
        self._leave_locked()
        self._key_refused = False
        self.switch.tell_contact(None)
        self._connects += 1                     # an answer on its way must not bring it back
        self._connecting = False
        if self.immich:
            self.immich.read_only = True
            self.uploads.forget_server()
            self.twins[False].set_client(None)
        if self.relay:
            self.relay.close()
        self.immich = self.relay = None
        self._server = ("", "")
        self.conf |= {"server": "", "source": "local", "read_only": True}
        self.act_ro.setChecked(True)
        settings.save(self.conf)
        if showing:
            self._leave("")
            self.open_local()
        else:
            self._show_source()
        self.toast(tr("Serveren er fjernet fra ImmiCasa."))

    @property
    def local(self) -> bool:
        return bool(self.client and self.client.is_local)

    @property
    def locked(self) -> bool:
        """The lock is about the Immich server. On this PC the app never changes a picture."""
        return self.conf["read_only"] and not self.local

    def _show_source(self) -> None:
        """Buttons and words that fit the library that is showing."""
        there = self.has_immich
        local = self.local or self.client is None and self._opening and not self._connecting or not there
        self.switch.offer_immich(there)
        self.switch.show_source("local" if local and self.client or local and self._opening else "immich" if self.client or self._connecting else "")
        for w in (self.b_lock, self.b_import, self.mode):
            w.setVisible(not local)
        self.where.setVisible(local)
        self.b_filters.setToolTip(tr("Vis bare noen av bildene: etter person, etikett, dato og mer") if local else tr("Vis bare noen av bildene: etter person, sted, dato og mer"))
        if local:
            self.storage.hide()
        self.b_upload.setVisible(local and there)
        self._fit_tray()
        self._show_orders()
        self._set_hint()
        if not local:
            self.search_strip.hide()
        self._faces_changed()
        self._refresh_actions()

    # ---- the order, and pictures or videos
    def _show_orders(self, fits: bool = False) -> None:
        """fits: how well they fit the words is one of them."""
        choices = (*([BEST] if fits else []), *(ORDERS if self.local else ORDERS[:2]))       # Immich only knows the dates
        if [self.order.itemData(i) for i in range(self.order.count())] != [by for _l, by, _g in choices]:
            self.order.clear()
            for label, by, _glyph in choices:
                self.order.addItem(label, by)
            self.order.set_glyphs(*(glyph for _l, _b, glyph in choices))
        self.order.setCurrentIndex(0 if fits and self.conf["content_best"] else max(0, self.order.findData(self.conf["sort"])))

    def _arranged(self) -> dict:
        by = self.order.currentData() or NEWEST
        return {"by": self.conf["sort"] if by == BEST[1] else by, "kind": self.kind.currentData() or "", "colour": self.colours.colour}

    def _arrange(self) -> None:
        """The same pictures in another order, or only some of them."""
        arranged, best = self._arranged(), self.order.currentData() == BEST[1]
        if self.order.findData(BEST[1]) >= 0 and best != self.conf["content_best"]:
            self.conf["content_best"] = best
            settings.save(self.conf)
            if arranged == self._as_shown:
                return self._again()
        if arranged == self._as_shown:
            return
        if self.conf["sort"] != arranged["by"]:
            self.conf["sort"] = arranged["by"]
            settings.save(self.conf)
        before, self._as_shown, self._stale = self._as_shown, arranged, True
        if before["kind"] != arranged["kind"]:
            self._count_kind()
        colour, view, make = arranged["colour"], self.box.view_data, None
        if view and arranged | {"colour": ""} == before | {"colour": ""}:       # only another colour
            if not self.local and not self._on_way and not self._copied:         # Immich has sent these pictures already
                known = self._entire[1] if self._entire and self._entire[0] is (view.base or view) else view
                make = lambda: only_colour(known, colour)
            self._again(make, calm=True)
        elif self._make:
            self._again()
        elif self.client:
            self._open_all()

    def _shots(self) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
        """The names of screenshots, the label they get, and the folders with nothing else. Nothing when they are to have no label."""
        return ((patterns(self.conf["hide_names"]), self.conf["shots_label"] or tr("Skjermbilde"), tuple(self.conf["shots_folders"]))
                if self.conf["shots"] else ((), "", ()))

    def _hidden(self, local: bool) -> tuple[str, ...]:
        """What is out of sight among all the others: a label on the PC, and names in Immich."""
        if not self.conf["hide"]:
            return ()
        if local:
            return (self._shots()[1],) if self.conf["shots"] else ()
        return patterns(self.conf["hide_names"]) if self.conf["hide_immich"] else ()

    def _hides(self) -> tuple:
        return self._hidden(True), self._hidden(False)

    def _use_shots(self, before: tuple) -> None:
        """The choices about screenshots have changed: first the labels, and then what is shown."""
        c = self.catalog
        if not c or c.shots == self._shots():
            return self._hide_as_chosen(before)
        renamed, same = c.shots[1] != self._shots()[1], self._hides() == before

        def done(n: int) -> None:
            self._hide_as_chosen(before)
            if not (n or renamed) or not self.local:
                return
            if self._spec == ("shots",) and not self.conf["shots"]:         # it leaves the list
                self._spec = "timeline", tr("Alle bilder"), {}
                self._select_source(self._spec)
                self._open_all()
            elif same:                          # other pictures are out of sight than before
                self._stale, self._entire = True, None
                self._edition += 1
            self.reload(tree_only=not same)     # the label is there, or gone
        self.tasks.run(lambda: c.label_shots(*self._shots()), done, self._failed)

    def _hide_as_chosen(self, before: tuple) -> None:
        if self._hides() == before:
            return
        if not self._hidden(True):              # nothing to include any more
            rest = {k: v for k, v in self.wanted.items() if k != "shots"}
            self._want(rest if asks(rest) else {})
        for c in (self.client, self.catalog, self.immich):
            if c and not getattr(c, "is_loose", False):
                c.hidden = self._hidden(c.is_local)
        self._stale, self._entire = True, None
        self._edition += 1                      # nor is what one can go back to as it was
        if not self.client or self.alone or self.middle.currentWidget() is not self.library:
            return
        if self._make:
            self._again(calm=True)
        else:
            self._open_all()

    def _again(self, make=None, place: Place | None = None, calm: bool = False, stay: bool = False) -> None:
        """What is shown now, fetched anew or made by `make`. The way back from it stays the same."""
        source, back, shown, c = self._make, self._back, self._arriving, self.client
        self._fetch_view(make or source or (lambda: timeline_view(c, tr("Alle bilder"), **self._as_shown)), self.view_title.text(),
                         place=place, shown=shown, calm=calm, stay=stay, every=source is None)
        self._make, self._back = source, back
        self.b_back.setVisible(back is not None)

    # ---- colours
    def filter_colours(self) -> None:
        """Opens the list of colours."""
        if self.alone or self.middle.currentWidget() is not self.library:
            return
        if self.pages.currentWidget() is self.viewer:
            if not self.viewer.may_close(self.filter_colours):
                return
            self.viewer.stop()
            self._close_viewer()
        self.colours.setFocus()
        self.colours.showPopup()

    def _colours_opened(self) -> None:
        self._want_colours()
        QTimer.singleShot(0, self, self._count_colours)         # once the list is there

    def _colour_chosen(self, colour: str) -> None:
        if colour and not self.conf["colours"]:     # it can be chosen with the wheel too, without the list
            self._want_colours()
        self._arrange()

    def _look_for_colours(self) -> None:
        if self.local and self.conf["colours"]:
            self._seeking, self._unseen = True, False
            self.counting.start(self.catalog, self.thumbs)

    def _colours_stopped(self, exc: Exception) -> None:
        """What is left stays in the row, and is tried again the next time the app looks for pictures."""
        self._seeking, self._unseen = False, True
        if self.local:
            self.toast(tr("Fant ikke fargene i alle bildene: {why}", why=explain(exc)))
            view = self.box.view_data
            if view and not view.total and self._by_colour():
                self._due = True
                self._catch_up()

    def _want_colours(self) -> None:
        """From now on, also for new pictures."""
        if not self.conf["colours"]:
            self.conf["colours"] = True
            settings.save(self.conf)
        self._look_for_colours()

    def _by_colour(self) -> bool:
        """Whether what is shown was chosen by colour, in the list or with a word in the search."""
        return bool(self.colours.colour or self.local and self._on_hits() and self._make.coloured)

    def _colours_left(self, left: int) -> None:
        self._seeking = left > 0
        self.colours.tell_left(left if self.local else 0)
        if not self.local:
            return
        self._edition += 1                      # what is chosen by colour elsewhere is not the same any more
        self._count_colours()
        if self._by_colour():
            view = self.box.view_data
            self._stale = True
            self._due = not left or bool(view and not view.total)       # the first ones come at once, the rest all together
            self._catch_up()

    def _catch_up(self) -> None:
        """Shows what is new when the user is not choosing pictures or looking at one, so that nothing moves under the mouse."""
        if not self.box.view_data or not self._undisturbed():
            return
        if self._copied:
            if not self._fresh:                 # it is not on its way already
                self.reload(calm=True)
        elif self._due and self.middle.currentWidget() is self.library:
            self._again(place=self.box.place(), calm=True, stay=True)

    def _undisturbed(self) -> bool:
        """One chosen picture is only where the user is, for example after looking at it. It stays chosen."""
        return len(self.box.selected) < 2 and not self._reopening and self.pages.currentWidget() is not self.viewer

    def _new_pictures(self) -> None:
        self._copied = True                     # until they are shown
        self.reload(calm=True)

    def _count_colours(self) -> None:
        view, c, began = self.box.view_data, self.client, self._edition
        kind = view and self._only(view) or self._as_shown["kind"]
        self._counts += 1
        turn = self._counts
        if not self.colours.in_use or not view or not c or view.sections and view.sections[-1].bucket == INSIDE:     # the library only counts those by name
            return self.colours.set_counts(None)

        def work():
            every = view if c.is_local else whole(view)
            return every, count_colours(c, every, kind)

        def done(found):
            now = self.box.view_data
            if turn < (self._counted if c.is_local else self._counts):
                return                          # pictures have left meanwhile, and a newer count is here or on its way
            self._counted = turn
            if now and (now is view or not c.is_local and (now.base or now) is (view.base or view)):
                if not c.is_local:
                    self._up_to_date(found[0], began)
                    self._entire = view.base or view, found[0]
                self.colours.set_counts(found[1])
        self.tasks.run(work, done, self._failed, quiet=c.is_local)

    # ---- pictures on this PC
    def _with_library(self, what: str, then) -> None:
        """then(catalog) when the library is open. That can take a while: another program may hold it, or the disk is asleep.
        what: see `_when_open`."""
        if self.catalog:
            return then(self.catalog)
        self._when_open[what] = then
        if self._opening:
            return
        self._opening = True
        QTimer.singleShot(OPENING_MS, lambda: self._opening and self.client and set(self._when_open) != {"faces"} and self.toast(tr("Åpner biblioteket …")))

        def opened(catalog):
            self._opening, jobs = False, self._when_open
            self._when_open = {}
            if catalog.damaged:
                self._tell_damaged(catalog)
            if "show" in jobs and not catalog.modes():
                jobs.pop("ask", None)           # it asks about the folders itself
            for what in ("show", "ask"):
                if what in jobs:
                    jobs[what](catalog)

        def failed(exc):
            jobs = self._when_open
            self._opening, self._when_open = False, {}
            if set(jobs) == {"faces"}:          # the user has not asked for it, and only misses the suggestions
                return
            if self.client or self._connecting:         # Immich was chosen meanwhile
                return self._failed(exc)
            self._could_not(tr("Kunne ikke åpne biblioteket: {why}", why=explain(exc)), self.open_local)
        self.tasks.run(self._library, opened, failed)

    def _tell_damaged(self, catalog: Catalog) -> None:
        path = catalog.damaged
        catalog.told_damaged()
        if ask(self, tr("Biblioteket var skadet"), tr("Appen har begynt på et nytt og tomt bibliotek. Bildene dine er ikke berørt, men stjerner, album, personer og etiketter "
                                                     "som bare sto i biblioteket, er ikke med. Det gamle er tatt vare på: {path}", path=path), tr("Vis filen"), tr("&Lukk"), glyph="pc"):
            try:
                shell.show_file(str(path))
            except (OSError, ValueError) as exc:
                self._failed(exc)

    def _library(self) -> Catalog:
        """On any thread."""
        with self._one_library:
            if self.catalog is None:
                catalog = Catalog(settings.data_dir() / "library.db", shell.draw, shell.recycle)
                catalog.in_files, catalog.sure, catalog.sure_film = self.conf["in_files"], self.conf["text_sure"], self.conf["text_film_sure"]
                catalog.label_shots(*self._shots())
                catalog.hidden = self._hidden(True)
                self.catalog = catalog
            return self.catalog

    def open_local(self) -> None:
        self._connects += 1                     # a server that is still answering must not take over
        self._connecting, turn = False, self._connects
        if not self.catalog and not self.client:
            self._leave(tr("Åpner biblioteket …"))
        self._with_library("show", lambda catalog: turn == self._connects and self._show_local(catalog))

    def _show_local(self, catalog: Catalog) -> None:
        if self.pages.currentWidget() is self.viewer:       # opened while the library was on its way, and maybe being edited
            self._show_source()
            return self.toast(tr("Biblioteket på PC-en er klart. Velg «Lokale filer» når du er ferdig med bildet."))
        if not catalog.modes():
            self._ask_folders(lambda some: some and self.open_source("local"))
            if not self.client and not self._connecting:
                self._blank("", tr("Velg øverst til venstre hvor bildene dine er."))
                self._show_source()
            return
        self._remember_source("local")
        self._use(catalog)
        self.find_pictures()

    def _ask_folders(self, then) -> None:
        """then(whether any folder is included) is called when the answer has been stored."""
        self._with_library("ask", lambda catalog: self._ask_about(catalog, then))

    def _ask_about(self, catalog: Catalog, then) -> None:
        before = catalog.modes()
        dialog = FolderDialog(self, before, self.tasks)
        ok = bool(dialog.exec())
        modes = dialog.modes
        dialog.deleteLater()
        if not ok:
            return
        some = any(m != "never" for m in modes.values())
        if modes == before:
            return then(some)
        self.finder.stop()
        self.search_strip.hide()                # taking out a large folder takes some seconds

        def done(_r) -> None:
            then(some)
            if some and not before:             # the first folders: the pictures are being found while the user answers
                self.offer_parts()
        self.tasks.run(lambda: catalog.set_modes(modes), done, self._failed)

    def offer_parts(self) -> None:
        """Once: whether faces, content and text are to be found in the pictures on the PC."""
        works = {name: work for name, work in ((BY_FACES, self.recognition), (BY_CONTENT, self.seeing), (BY_TEXT, self.reading)) if not self.conf[name]}
        if self.conf["offered"] or not works or not parts.usable():
            return
        self.conf["offered"] = True
        settings.save(self.conf)
        dialog = FirstDialog(self, works)
        chosen = dialog.chosen if dialog.exec() else []
        dialog.deleteLater()
        if not chosen:
            return
        for name in chosen:
            self.conf.update({name: "on" if name == BY_FACES else True, f"{name}_paused": False, **({} if name == BY_TEXT else {f"{name}_after": "" if name == BY_FACES else False})})
        settings.save(self.conf)
        if self.conf["faces"]:
            self._look_for_faces()              # one at a time: the others wait for them
        self._look_for_content()

    def choose_folders(self) -> None:
        def then(some: bool) -> None:
            if self.local:
                self.reload()
                self.find_pictures()
            elif some:
                self.open_source("local")
        self._ask_folders(then)

    def find_pictures(self, everything: bool = False) -> None:
        self._search_began, self._search_changed = time.monotonic(), 0
        self.finder.start(self.catalog, everything)
        self._faces_soon.start()                # looking through many folders takes a while, and most pictures are known already

    def refresh(self) -> None:
        if not self.client and self._retry:
            again = self._retry                 # it stays until something else is shown: the next try may fail as well
            try:
                return again()
            except Exception as exc:
                return self._could_not(tr("Kunne ikke åpne bildene: {why}", why=explain(exc)), again)
        self._cameras_known = False             # there may be a new one
        self._look_at_storage()
        self.reload()
        if self.local and not self.alone:
            self.find_pictures(everything=True)

    def _searching(self, seen: int, changed: int, folder: str) -> None:
        if self.local and time.monotonic() - self._search_began > 0.8:      # a quick look is not worth mentioning
            self.search_strip.tell(seen, folder)
        if changed != self._search_changed:
            self._search_changed = changed
            if not self._news.isActive():
                self._news.start(SCAN_SHOW_MS if self._all and self._all.total else 0)

    def _searched(self, changed: int, problem) -> None:
        self._search_ended = time.monotonic()
        self.search_strip.hide()
        self._news.stop()
        self._look_for_colours()
        self._look_for_faces()
        self.write_words(quiet=True)            # what was not done when the app was closed
        if problem:
            self._failed(problem)
        if self.local and (changed or not self.box.view_data):
            self._show_found()

    def _stop_search(self) -> None:
        self.finder.stop()
        self._searched(self._search_changed, None)
        self.toast(tr("Søket er stoppet. Trykk F5 for å fortsette."))

    def _show_found(self) -> None:
        if self.local:
            self._new_pictures()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if (e.type() == e.Type.ActivationChange and self.root and self.isActiveWindow() and self.conf["glass"] == "auto"
                and glass.wanted() != glass.on()):
            self.restyle()                      # the switch in Windows has been used
        if e.type() == e.Type.ActivationChange and self.isActiveWindow() and refresh_scale():
            self.restyle()                      # the Windows text size has been changed while the app was away
        if (e.type() == e.Type.ActivationChange and self.isActiveWindow() and self.local and not self.finder.running
                and self._search_ended and time.monotonic() - self._search_ended > SCAN_REST_S):
            self.find_pictures()                # the user has been away, perhaps to fetch pictures from the camera

    def upload_tray(self, items: list[Asset] | None = None) -> None:
        items, catalog = items or self.tray(), self.client
        if not items or not self.local:
            return
        server = self.conf["server"]
        key = credentials.load_key(server) if server and not self.immich else None
        if not self.immich and not key:
            return self.toast(tr("Koble til Immich først: velg Immich øverst til venstre."))
        if self.conf["read_only"]:
            return self.toast(tr("Immich er skrivebeskyttet. Velg Immich og klikk på hengelåsen først."))
        what = many(len(items), "Laste opp 1 fil?", "Laste opp {n} filer?")
        if not ask(self, what, tr("De lastes opp til Immich. Filene på PC-en blir ikke endret, og bilder som "
                   "finnes fra før lastes ikke opp på nytt."), tr("Last opp"), glyph="upload"):
            return
        client = self.immich or ImmichClient(server, key, False)

        def paths():
            client.me()                         # is it there, and does the key work?
            return [Path(catalog.path(a.id)) for a in items]

        def ready(files):
            if self.immich is None:
                self._adopt(client, server, key)
            elif self.immich is not client and self._server[0] != server:
                return self.toast(tr("Serveren ble byttet, så ingenting ble lastet opp. Prøv igjen."))
            if self.conf["read_only"]:
                return self.toast(tr("Immich er skrivebeskyttet, så ingenting ble lastet opp."))
            self.immich.read_only = False
            self.uploads.add(self.immich, files, None, [(catalog, a.id) for a in items])
        self.tasks.run(paths, ready, self._failed)

    def show_in_explorer(self, opened: Asset | None = None) -> None:
        items, c = [opened] if opened else self.tray(), self.client
        if items and self.local:
            self.tasks.run(lambda: shell.show_file(c.path(items[0].id)), None, self._failed)

    def ask_connection(self) -> None:
        dlg = ConnectDialog(self.conf["server"], self)
        said = dlg.exec()
        if said:
            server, key = normalize_server(dlg.server.text()), dlg.key.text().strip()
            self.connect_to(server, key, remember=True)
        dlg.deleteLater()
        if not said and not self.has_immich and not self.client:
            self._blank("", tr("Trykk «Lokale filer» for å velge mapper. En Immich-server kan legges til i innstillingene."))

    def connect_to(self, server: str, key: str, remember: bool = False) -> None:
        client = ImmichClient(server, key, self.conf["read_only"])
        client.hidden = self._hidden(False)
        self._connecting = True
        self._leave(tr("Kobler til …"))
        self._connects += 1
        self._when_open.pop("show", None)
        turn = self._connects

        def ok(_me):
            if turn != self._connects:
                return
            if remember:
                try:
                    credentials.save_key(server, key)
                except OSError as exc:          # it works for now, and is asked for the next time
                    self.toast(tr("Nøkkelen kunne ikke lagres i Windows: {why}", why=explain(exc)))
                self.conf["server"] = server
                settings.save(self.conf)
            client.read_only = self.conf["read_only"]      # may have been switched while connecting
            self._connecting = self._key_refused = False
            self.switch.tell_contact(True)
            if not self.immich or self._server != (server, key):
                self._adopt(client, server, key)
            self._remember_source("immich")
            self._use(self.immich)

        def failed(exc):
            if turn == self._connects:
                self._connecting = False
                self._key_refused = not isinstance(exc, NoAnswer)
                if server == self.conf["server"]:
                    self.switch.tell_contact(False)
                self._could_not(tr("Kunne ikke koble til {server}: {why}", server=server, why=explain(exc)), lambda: self.connect_to(server, key, remember))
        self.tasks.run(client.me, ok, failed)

    def _leave(self, message: str) -> None:
        """No library is showing until the next one has opened."""
        self._spec = self._retry = self._make = self._back = None
        self._trail.clear()
        self._online = False
        self.b_back.hide()
        self.finder.stop()
        self.search_strip.hide()
        self.suggestions.hide()                 # they are about the one before
        self.client = None
        self.box.clear_selection()
        self.held.clear()
        self.tree.clear()
        self._blank("", message)
        self._show_source()

    def _adopt(self, client: ImmichClient, server: str, key: str) -> None:
        """This is the Immich server from now on."""
        if self._server != (server, key):       # it may be somebody else
            self._leave_locked()
        if self.immich:
            self.immich.read_only = True        # the lock on screen now belongs to the new one
            self.uploads.forget_server()
        self.immich, self._server = client, (server, key)
        if self.relay:
            self.relay.close()
        self.relay = VideoRelay(client)
        self.twins[False].set_client(client)

    def _use(self, client) -> None:
        """Show this library."""
        self.suggestions.hide()                 # they are about the one before
        self.client, self._online = client, not client.is_local
        client.hidden = self._hidden(client.is_local)       # it may have been turned on or off while this one was connecting
        self.map.set_client(client)
        if client.is_local and self.duplicates.client is not client:
            self.duplicates.set_client(client)
        self._all = self._make = None
        if self.mode.count() > WRITTEN:         # this one may not read what is in the pictures
            if self.mode.currentIndex() == WRITTEN:
                self.mode.setCurrentIndex(1)     # the file name
            self.mode.removeItem(WRITTEN)
        self._back = None
        self._trail.clear()
        self._spec = self._retry = None
        self._stale = self._copied = False
        self._fresh = 0
        self.b_back.hide()
        self._pause.stop()
        if self._regret:                        # it was about the other library
            self._end_toast()
        self._regret, self._due, self._gone, self._starred = None, False, {}, {}
        self._person_counts, self._kind_counts = {}, {}
        self._want({})
        self._look_at_storage()
        self.kind.setCurrentIndex(0)
        self.colours.tell_left(0)
        self.search.clear()
        self.tree.blockSignals(True)
        self.tree.clear()                       # the new library opens on "Alle bilder"
        self.tree.blockSignals(False)
        self.thumbs.set_client(client)
        self.sizes.set_client(client)
        self.viewer.set_client(client, client if client.is_local else self.relay)
        self.held.clear()
        self._blank("", tr("Henter bilder …"))
        self._show_source()
        self._as_shown = self._arranged()
        self.reload()
        if self._online and self.conf["faces"]:         # the faces known on the PC are suggested for pictures in Immich too
            self._with_library("faces", lambda _catalog: None)

    def _toggle_read_only(self, on: bool) -> None:
        if not on:
            if not ask(self, tr("Tillate endringer?"), tr("Da kan du redigere, importere, sette stjerner, legge bilder i "
                       "album og flytte dem til papirkurven på Immich-serveren."), tr("Tillat endringer")):
                self.act_ro.setChecked(True)
                return
        self.conf["read_only"] = on
        if self.immich:
            self.immich.read_only = on
        if on:
            self.uploads.stop()
        self._refresh_actions()
        settings.save(self.conf)

    # ---- sources
    def reload(self, tree_only: bool = False, calm: bool = False) -> None:
        """Refresh the sources and, unless tree_only, the pictures being shown.
        calm: the user did not ask for it, so the pictures wait if some have been chosen when the answer comes."""
        c = self.client
        if not c:
            return
        self.thumbs.forget_failures()
        if self.alone:
            return None if tree_only else self._look_again()
        if not tree_only:
            self.sizes.forget()
            self._want_sizes()
        if not tree_only:
            self._fresh = max(self._fresh, CALM if calm else ASKED)
        self._reloads += 1
        turn, order, began = self._reloads, self._arranged(), self._edition

        def done(data):
            if c is self.client and turn == self._reloads:
                if order != self._arranged():   # chosen while this was fetched
                    return self.reload(tree_only=True)          # `_fresh` tells whether the pictures are wanted
                for view in filter(None, (data[0], data[-1])):
                    self._up_to_date(view, began)
                self._fill_tree(data)
                self._fetch_sources()
                fresh, self._fresh = self._fresh, 0
                self._refresh_view(data[-1] or data[0], fresh)

        def failed(exc):
            if c is self.client and turn == self._reloads:
                self._fresh = 0
            if c is self.client and turn == self._reloads and self._all is None:
                self._blank("", tr("Kunne ikke hente bildene: {why}\nTrykk F5 for å prøve igjen.", why=explain(exc)))
            else:
                self._failed(exc)

        def work():
            # The years in the list need the months, whatever is shown.
            plain = order == PLAIN
            people = c.people(hidden=True)
            if c.is_local:                      # also names without a picture
                seen = {p["id"] for p in people}
                people += [p | {"count": 0} for p in c.everyone() if p["id"] not in seen]
            return (timeline_view(c, tr("Alle bilder")), c.albums(), people, c.tags(), c.folder_tree(),
                    None if plain else timeline_view(c, tr("Alle bilder"), **order))
        self.tasks.run(work, done, failed)

    def _refresh_view(self, fresh: View, wanted: int) -> None:
        """wanted: 0 when only the list was, or CALM or ASKED."""
        shown, old = self.box.view_data, self._all
        empty = self._nothing()
        if self.local and not fresh.total and not self.kind.currentData():
            empty = tr("Leter etter bilder …") if self.finder.running else tr("Fant ingen bilder i mappene du har valgt.")
        if old is None:
            self._all, self._stale, arriving = fresh, False, self._arriving
            if self._make:                      # a search was typed before this arrived
                return
            self._show(fresh, empty)
            return arriving(fresh) if arriving else None
        if not wanted:
            return
        if self.pages.currentWidget() is self.viewer or wanted == CALM and not self._undisturbed():
            self._copied = True                 # never swap pictures under the user: `_catch_up` does it later
            return
        self._all, self._stale, self._copied = fresh, False, False
        self._edition += 1                      # anything may be new
        if self.middle.currentWidget() is not self.library:     # stay there; every source is fetched when it is opened
            return
        place = self.box.place()
        if not self._make and (shown is old or shown is None or not self._on_way):
            newest, arriving = self.box.by_date() and self.box.at_newest(), self._arriving
            self._show(fresh, empty, stay=True)
            self.box.return_to(place)
            if newest:
                self.box.go_newest()
            if arriving:                        # the same pictures were on their way for another reason too
                arriving(fresh)
        elif self._make:
            back = self._back
            self._fetch_view(self._make, self.view_title.text(), place=place, shown=self._arriving, calm=True, stay=True)
            self._back = back
            self.b_back.setVisible(back is not None)

    def _fill_tree(self, data) -> None:
        view, self.albums, people, tags, folders, _shown = data
        self._labels = [t["value"] for t in tags]
        current = self.tree.currentItem()
        wanted = current.data(0, ROLE) if current else None if self._all or self._make else ("timeline", tr("Alle bilder"), {})
        was_open, there = self.tree.open_paths(), {path for path, _i in self.tree._all(self.tree.invisibleRootItem())}
        first = [(tr("Album"),), (tr("Mapper"),), *((tr("Mapper"), f["name"]) for f in folders if f["parent"] is None)]
        was_open |= {path for path in first if path not in there}       # open until the user folds them
        self.tree.blockSignals(True)
        self.tree.clear()

        add = self.tree.add
        root = self.tree.invisibleRootItem()
        add(root, tr("Alle bilder"), ("timeline", tr("Alle bilder"), {}), view.total, "photos")
        self.tree.videos_item = add(root, tr("Alle videoer"), ("videos", tr("Alle videoer")),
                                    self._videos[1] if self._videos[0] is self.client else None, "movie")
        add(root, tr("Med stjerne"), ("timeline", tr("Med stjerne"), {"isFavorite": True}), None, "star", "red")
        add(root, tr("Denne dagen"), ("today",), None, "today", "yellow")
        self.viewer.people = [p for p in people if p["name"] and not p["isHidden"]]
        named = [p for p in self.viewer.people if p.get("count") != 0]
        self.people.fill([p for p in people if (p["count"] if self.local else p["name"] or p["isHidden"])], self.local)
        self._show_name()
        self._faces_changed()
        node = add(root, tr("Personer"), ("people",), len(named) or None, "people", "pink")
        if self.local:
            self._person_counts = {p["id"]: p["count"] for p in named}
        elif any(p["id"] not in self._person_counts for p in named) or self._counts_due:
            QTimer.singleShot(0, self, lambda: self._count_people([p["id"] for p in named]))
        self._kind_counts = {}                  # there may be new pictures
        for p in in_order(named, self.conf["people_by"], self._person_counts):
            add(node, p["name"], ("person", p["id"]), self._person_counts.get(p["id"]))
        if self.local and self.conf["shots"]:
            add(root, tr("Skjermbilder"), ("shots",), self.client.labelled(self._shots()[1]), "crop", "blue")
        self.tree.map_item = add(root, tr("Kart"), ("map",), None, "place", "green")
        if tags:
            self.tree.add_tags(add(root, tr("Etiketter"), glyph="tag", color="green"), tags)
        if folders:
            self.tree.add_folders(add(root, tr("Mapper"), glyph="folder", color="blue"), folders)
        if self._as_shown["kind"]:
            QTimer.singleShot(0, self, self._count_kind)
        if self.albums:
            node = add(root, tr("Album"), glyph="album", color="yellow")
            for a in sorted(self.albums, key=lambda a: a["albumName"].casefold()):
                add(node, a["albumName"] or tr("Uten navn"), ("album", a["albumName"], a["id"]), a["assetCount"])
        node = self.tree.years_item = add(root, tr("År"), glyph="year", color="blue")
        years: dict[str, list[Section]] = {}
        for s in view.sections:
            years.setdefault(s.bucket[:4], []).append(s)
        for year, months in years.items():
            y = add(node, year, ("jump", year), sum(m.count for m in months))
            for m in months:
                add(y, MONTHS[int(m.bucket[5:7]) - 1].capitalize(), ("jump", m.bucket[:7]), m.count)
        add(root, tr("Duplikater"), ("duplicates",), None, "duplicates", "blue")
        if not self.local:                      # deleted files are in the recycle bin in Windows
            add(root, tr("Låst mappe"), ("locked",), None, "lock", "muted")
            add(root, tr("Papirkurv"), ("trash", tr("Papirkurv")), None, "trash", "muted")
        self._add_sources()
        self.tree.setCurrentItem(self._item_for(root, wanted) if wanted else None)
        if wanted and not current:
            self._spec = tuple(wanted)          # so that the way back finds it again
        self.tree.unfold_only(was_open)         # last: choosing an item opens what it lies in
        self.tree.blockSignals(False)

    def _add_sources(self) -> None:
        """Places and cameras, in the list of sources, when they are known."""
        client, towns, cameras = self._sources
        if client is not self.client:
            return
        root, add = self.tree.invisibleRootItem(), self.tree.add

        def lay(title, glyph, color, before, groups) -> None:
            """groups: (name, how many, filter, [the same for each in it])"""
            if not groups:
                return
            node = add(root, title, glyph=glyph, color=color)
            most = lambda g: (-(g[1] or 0), g[0].casefold())
            for name, count, wanted, inner in sorted(groups, key=most):
                item = add(node, name, ("filter", name, wanted), count)
                for name, count, wanted, _none in sorted(inner, key=most):
                    add(item, name, ("filter", name, wanted), count)
            root.takeChild(root.indexOfChild(node))
            root.insertChild(root.indexOfChild(before[0]) + before[1], node)
        countries: dict[str, list] = {}
        for t in towns:
            about = {"city": t["city"]} | ({"country": t["country"]} if t["country"] else {})
            countries.setdefault(t["country"], []).append((t["city"], t["count"], about, ()))
        lay(tr("Steder"), "globe", "green", (self.tree.map_item, 1),
            [*((name, sum(g[1] for g in some), {"country": name}, some) for name, some in countries.items() if name), *countries.get("", ())])
        makes: dict[str, list] = {}
        for x in cameras:
            makes.setdefault(x["make"], []).append((x["model"] or tr("Ukjent modell"), x["count"], {"make": x["make"], "model": x["model"]}, ()))
        lay(tr("Kamera"), "camera", "blue", (self.tree.years_item, 0),
            [(name, sum(g[1] for g in some) if self.local else None, {"make": name}, some if len(some) > 1 or some[0][2].get("model") else ())
             for name, some in makes.items()])

    def _fetch_sources(self) -> None:
        """After the list is there: it does not wait for these."""
        c, (whose, towns, cameras) = self.client, self._sources
        known = (cameras or None) if whose is c and not c.is_local and self._cameras_known else None      # one question for each make, so only once

        def work():
            def asked(question, otherwise):     # one that is refused, such as the map, does not take the others along
                try:
                    return question()
                except ImmichError:
                    return otherwise
            before = (towns, cameras) if whose is c else ([], [])
            return (asked(c.towns, before[0]), asked(c.cameras, before[1]) if known is None else known,
                    not c.is_local and asked(lambda: bool(c.features().get("ocr")), False), asked(c.videos, None))

        def done(found) -> None:
            if c is not self.client:
                return
            *new, written, videos = found
            self._videos = c, videos
            self.tree.videos_item.setData(0, COUNT, videos)
            self._cameras_known = True
            if written and self.mode.count() == WRITTEN:
                self.mode.addItem(tr("Tekst i bildet"))
                self.mode.set_glyphs(*MODE_GLYPHS)
            if (whose, towns, cameras) == (c, *new) and self._sources[0] is c:
                return
            self._sources = c, *new
            root, chosen = self.tree.invisibleRootItem(), self.tree.currentItem()
            spec, was_open = chosen.data(0, ROLE) if chosen else None, self.tree.open_paths()
            self.tree.blockSignals(True)
            for n in reversed(range(root.childCount())):
                if root.child(n).text(0) in (tr("Steder"), tr("Kamera")) and root.child(n).data(0, ROLE) is None:
                    root.takeChild(n)
            self._add_sources()
            self.tree.setCurrentItem(self._item_for(root, spec) if spec else None)
            self.tree.unfold_only(was_open)
            self.tree.blockSignals(False)
        self.tasks.run(work, done, lambda _exc: None, quiet=True)       # without them the list is as before

    def _item_for(self, parent: QTreeWidgetItem, spec) -> QTreeWidgetItem | None:
        for i in range(parent.childCount()):
            child = parent.child(i)
            data = child.data(0, ROLE)
            if data is not None and tuple(data) == tuple(spec):
                return child
            found = self._item_for(child, spec)
            if found:
                return found
        return None

    def _open_item(self, item: QTreeWidgetItem) -> None:
        spec, c = item.data(0, ROLE), self.client
        if not spec or not c:
            return
        kind = spec[0]
        if kind == "locked":                    # a window of its own: what is shown here stays
            self._select_source(self._spec)
            return QTimer.singleShot(0, self, self.open_locked)
        if self._spec != tuple(spec):
            self._remember()
        self._spec = tuple(spec)
        self._pause.stop()
        self.search.clear()                     # the words are not about this
        self._want({})
        if kind == "people":
            self._show_people()
        elif kind == "person":
            name = item.text(0)
            self._fetch_view(lambda: timeline_view(c, self._called(self._now(spec[1]), name), personId=self._now(spec[1]), **self._as_shown), name)
        elif kind == "duplicates":
            self._show_duplicates()
        elif kind == "map":
            self._show_map()
        elif kind == "jump":
            self._open_all(spec[1])
        elif kind == "today":                   # the date is looked up each time: the window may be open past midnight
            self._fetch_view(lambda: yearly_view(c, date.today().isoformat(), ago=True, **self._as_shown), tr("Denne dagen"), NONE_TODAY)
        elif kind == "shots":                   # the label may get another name while they are shown
            self._fetch_view(lambda: timeline_view(c, tr("Skjermbilder"), tagId=self._shots()[1], **self._as_shown), tr("Skjermbilder"),
                             tr("Ingen skjermbilder her."))
        elif kind == "videos":
            self._fetch_view(lambda: videos_view(c, spec[1], **self._as_shown), spec[1], tr("Ingen videoer her."))
        elif kind == "timeline" and not spec[2]:
            self._open_all()
        elif kind == "timeline":
            self._fetch_view(lambda: timeline_view(c, spec[1], **spec[2], **self._as_shown), spec[1])
        elif kind == "filter":
            self._fetch_view(lambda: filter_view(c, spec[1], **spec[2], **self._as_shown), spec[1])
        elif kind == "album":
            self._fetch_view(lambda: timeline_view(c, spec[1], album_id=spec[2], **self._as_shown), spec[1])
        elif kind == "trash":
            self._fetch_view(lambda: timeline_view(c, spec[1], trash=True, **self._as_shown), spec[1])

    def _fetch_all(self, then, place: Place | None = None, calm: bool = False) -> None:
        c = self.client
        self._fetch_view(lambda: timeline_view(c, tr("Alle bilder"), **self._as_shown), tr("Alle bilder"), place=place, shown=then, calm=calm,
                         every=True)
        self._make = None

    def _open_all(self, bucket: str = "", then=None) -> None:
        if bucket and self._as_shown["by"] not in (NEWEST, OLDEST):     # a month, and there are none in this order
            self.order.setCurrentIndex(0)
            self.conf["sort"] = NEWEST
            self._as_shown, self._stale = self._arranged(), True
        if self._stale or self._copied or self._all is None:
            return self._fetch_all(lambda _view: then() if then else self._go_to_month(bucket))
        self.middle.setCurrentIndex(0)
        if self.box.view_data is not self._all or self._make:       # or hits that are still on their way
            self._make = None
            self._back = None
            self._show(self._all)
        then() if then else self._go_to_month(bucket)

    def _go_to_month(self, bucket: str) -> None:
        if not bucket or self.box.scroll_to_bucket(bucket):
            return
        if self.colours.colour:
            self.toast(tr("Ingen bilder fra da med denne fargen. Velg «Alle farger» for å se alt."))
        elif self.kind.currentData():
            self.toast(tr("Ingen videoer fra da. Velg «Alle typer» for å se alt." if self.kind.currentData() == "video" else
                          "Ingen bilder fra da. Velg «Alle typer» for å se alt."))

    def _search(self) -> None:
        """Enter. On the PC the hits are there already, and the keyboard moves on to them."""
        text, c, wanted = self.search.text().strip(), self.client, self.wanted
        if not c or not text and not asks(wanted):
            return
        self._keep_search(text)
        written, described = (not self.local and self.mode.currentIndex() == n for n in (WRITTEN, DESCRIBED))
        if text.casefold() in COLOUR_WORDS and not written and not described and not (self.local and self.where.currentData()):
            return self._open_colours()
        if self.local:
            self._look_up()
            return self.box.setFocus()
        words = text.split()
        named = [w for w in words if colours.word(w)] if not written and not described else []       # a sign may say «rød»
        if named:                               # Immich does not know the colours, so these words are for the app
            text = " ".join(w for w in words if w not in named)
            self.colours.choose(next(n for n, bit in colours.BITS.items() if bit == colours.word(named[0])))
            if len(set(map(colours.word, named))) > 1:
                self.toast(tr("I Immich kan du velge én farge om gangen. Viser {colour}.", colour=colours.NAMES[self.colours.colour]))
            if not text and not wanted:
                return self.search.clear()
        smart = self.mode.currentIndex() == 0 and bool(text)
        make = lambda: search_view(c, text, smart, written=written, described=described, wanted=self._alive(wanted), **self._shown_in(wanted))
        make.words, make.wanted = text, wanted
        if (getattr(self._make, "words", ""), getattr(self._make, "wanted", {})) != (text, wanted):
            self._remember()
        self._select_source(None)
        self._fetch_view(make, heading(text, wanted), NO_HITS)

    # ---- what was searched for lately, and what in the library has such a name
    def _to_search(self) -> None:
        if not self.search.isVisible():         # a picture is open
            return
        self.search.setFocus()
        self.search.selectAll()
        self.suggestions.offer(every=True)      # the words that are there go when the user types

    def _searches(self) -> list[list]:
        return legal(self.conf[self._searches_key])[:SEARCHES_KEPT] if self.client and self.conf["keep_searches"] else []

    def _said_where(self, where) -> str:
        """Nothing for the ordinary place."""
        box = self.where if self.local else self.mode
        at = box.findData(where) if self.local else where if isinstance(where, int) else 0
        return box.itemText(at) if at > 0 else ""

    @property
    def _searches_key(self) -> str:
        return "searches" if self.local else "searches_immich"

    def _store_searches(self, make) -> None:
        """Another window may have searched for something since this one started."""
        key = self._searches_key
        if not settings.stored_choice("keep_searches"):         # turned off in another window
            self.conf.update({"keep_searches": False} | {k: [] for k in SEARCHES})
            return
        self.conf[key] = make(legal(settings.stored_list(key)))[:SEARCHES_KEPT]
        settings.save(self.conf)

    def _keep_search(self, words: str) -> None:
        where = self.where.currentData() if self.local else self.mode.currentIndex()
        if words and self.conf["keep_searches"] and self._searches()[:1] != [[words, where]]:
            self._store_searches(lambda stored: [[words, where], *without(stored, words, where)])

    def _hits_used(self) -> None:
        """The hits on the PC come while the user types, and nobody has to press Enter. When the keyboard has gone on to
        something else, that was the search, if anything was found."""
        words, view = self.search.text().strip(), self.box.view_data
        if words and self.local and self._on_hits() and not self._on_way and self._make.words == words and view and view.total:
            self._keep_search(words)

    def _forget_search(self, words: str, where) -> None:
        self._store_searches(lambda stored: without(stored, words, where))

    def _forget_searches(self) -> None:
        """All of them, both for the PC and for Immich."""
        kept = {key: legal(settings.stored_list(key)) for key in SEARCHES}
        before = None if self._regret_ends else self._regret        # a change to many files can still be undone after this

        def back() -> None:
            self._regret = before
            if not self.conf["keep_searches"] or not settings.stored_choice("keep_searches"):
                return
            for key, old in kept.items():       # below what was searched for meanwhile
                now = legal(settings.stored_list(key))
                there = {(words.casefold(), where) for words, where in now}
                self.conf[key] = [*now, *(o for o in old if (o[0].casefold(), o[1]) not in there)][:SEARCHES_KEPT]
            settings.save(self.conf, SEARCHES)
        self._empty_searches()
        self.toast(tr("Alle tidligere søk er fjernet."), back)

    def _empty_searches(self) -> None:
        self.conf.update({key: [] for key in SEARCHES})
        settings.save(self.conf, SEARCHES)

    def _search_again(self, words: str, where) -> None:
        self._pause.stop()
        if self.local:
            self.where.setCurrentIndex(max(0, self.where.findData(where)))
        else:                                   # this server may not read what is in the pictures
            self.mode.setCurrentIndex(where if isinstance(where, int) and 0 <= where < self.mode.count() else 0)
        self._set_hint()
        self.search.setText(words)
        self._search()

    def _names_here(self) -> list[Known]:
        """Persons, albums, labels, folders, places, cameras and years, as they are in the list of sources."""
        if not self.client:
            return []
        only = {FOLDER: "folder", LABEL: "tagId", PERSON: "person", NAME_ONLY: "", CAPTION: ""}.get(self.where.currentData()) if self.local else None
        out = []
        for path, item in self.tree.everything():
            spec = item.data(0, ROLE)
            if not spec or len(path) < 2:       # the headings, and what is always there
                continue
            kind = spec[0]
            what = next((k for k in ("folder", "tagId") if k in spec[2]), "") if kind == "timeline" else kind
            glyph = {"person": "people", "album": "album", "folder": "folder", "tagId": "tag", "jump": "year"}.get(what)
            if kind == "filter":
                glyph = "camera" if "make" in spec[2] else "globe"
            if not glyph or kind == "jump" and len(path) > 2 or only is not None and what != only:
                continue
            out.append(Known(path[-1], path[-2], glyph, tuple(spec), item.data(0, COUNT) or 0))
        return out

    def _open_named(self, spec: tuple) -> None:
        item = self._item_for(self.tree.invisibleRootItem(), spec)
        if item is None:                        # gone since the list was made
            return
        self.search.clear()
        self.box.setFocus()
        self._open_item(item) if item is self.tree.currentItem() else self.tree.setCurrentItem(item)

    def _want(self, wanted: dict) -> None:
        self.wanted, n = wanted, count(wanted)
        self.b_filters.setText(tr("Fil&tre ({n})", n=n) if n else tr("Fil&tre"))
        self._fit_top()

    def _within(self) -> tuple[str, dict, tuple] | None:
        """What is shown now, with its name, as filters: the filters beside the search field are about that. Last, where it is in the list. None: all there is."""
        if self.middle.currentWidget() is not self.library:      # the people, the map or the duplicates, and not what was shown before them
            return None
        if about := getattr(self._make, "about", None):     # opened from somewhere else than the list
            return *self._alive({"within": (*about, self._make)})["within"][:2], self._make
        if self._spec is None:                  # hits, and they may have been looked for in one place
            return self._alive(self.wanted).get("within")
        kind, *rest = self._spec
        if kind in ("timeline", "filter") and rest[1]:
            return rest[0], dict(rest[1]), self._spec
        if kind == "album":
            return rest[0] or tr("Uten navn"), {"albumId": rest[1]}, self._spec
        if kind == "person":
            return self._called(self._now(rest[0]), self.view_title.text()), {"personId": self._now(rest[0])}, self._spec
        if kind == "shots":
            return tr("Skjermbilder"), {"tagId": self._shots()[1]}, self._spec
        if kind == "videos":
            return rest[0], {"kind": "video"}, self._spec
        if kind == "today" and self.local:
            return tr("Denne dagen"), {"yearly": date.today().isoformat()[5:]}, self._spec
        return None

    def _alive(self, wanted: dict) -> dict:
        """The same, with those who have been joined with somebody since."""
        if wanted.get("people"):
            wanted = wanted | {"people": {self._now(i): self._called(self._now(i), name) for i, name in wanted["people"].items()}}
        if within := wanted.get("within"):
            title, filters, where = within
            if ident := self._now(filters.get("personId")):
                title, filters = self._called(ident, title), filters | {"personId": ident}
            elif filters.get("personIds"):
                filters = filters | {"personIds": [self._now(i) for i in filters["personIds"]]}
            wanted = wanted | {"within": (title, filters, where)}
        return wanted

    def _only(self, view: View) -> str:
        """Whether only videos can be here, whatever is chosen above the pictures."""
        looked_for = self._spec is None and not getattr(self._make, "about", None)
        return view.filters.get("only") or looked_for and scope(self.wanted).get("kind") or ""

    def _shown_in(self, wanted: dict) -> dict:
        """The order and so on, and only videos if the filters were chosen among those."""
        return self._as_shown | {k: v for k, v in scope(wanted).items() if k == "kind"}

    def ask_wanted(self) -> None:
        """The filters, for what is shown now."""
        c, within = self.client, self._within()
        if not c:
            return
        about = within[0] if within else ""
        if self.local:
            hides = bool(left_out(local_fields({"within": within}), c.hidden))
            dialog = LocalSearch(self, c, self.tasks, self._alive(self.wanted), self.viewer.people, hides, about)
        else:
            dialog = SearchDialog(self, c, self.tasks, self._alive(self.wanted), self.viewer.people, about)
        if dialog.exec():
            wanted, before = dialog.wanted, self.wanted
            self._want(wanted | ({"within": within} if within and wanted else {}))
            if self.search.text().strip() or wanted:
                self._search()
            elif self.local:
                self._typed()                   # back to what was shown before them
            elif before:
                if within and callable(within[2]):
                    self._select_source(None)
                    self._fetch_view(within[2], about)
                else:
                    self._select_source(within[2] if within else ("timeline", tr("Alle bilder"), {}))
                    self._open_item(self.tree.currentItem()) if self.tree.currentItem() else self._open_all()
        dialog.deleteLater()

    def _look_at_storage(self) -> None:
        c = self.client
        if not c or c.is_local:
            return
        self.tasks.run(c.storage, lambda found: c is self.client and self.storage.tell(found), lambda _exc: None, quiet=True)

    def _open_colours(self) -> None:
        self.search.clear()
        self._typed()                           # the word was not meant as a search
        if self.middle.currentWidget() is not self.library:
            self._open_all()
        self.filter_colours()

    def _typed(self) -> None:
        """Pictures on the PC are found while the user types. Immich gets the words with Enter, since each search costs it work."""
        if not self.local or not self.client:
            return
        if self.search.text().strip() or asks(self.wanted):
            return None if self.where.currentData() == CONTENT else self._pause.start()     # half a word means something else
        self._pause.stop()
        self._leave_hits()

    def _on_hits(self) -> bool:
        return isinstance(self._make, Hits)

    def _look_up(self) -> None:
        """The first letters open the hits beside what was shown; the next ones only change them."""
        self._pause.stop()
        text, c, more = self.search.text().strip(), self.client, self._on_hits()
        where, wanted = self.where.currentData(), self.wanted
        if where == CONTENT and c is not self.catalog:         # some loose pictures, which nobody has looked at
            where = ANY
        if not (text or asks(wanted)) or not self.local or not c or (more and (text, where, wanted, self._as_shown["kind"]) == self._make.asked):
            return
        content = where == CONTENT and bool(text)
        if content and not self.conf["content"] and not self.start_content():
            return
        if content and not self.seeing.ready:
            return self.toast(tr("Innholdssøk lastes ned. Du kan søke når det er ferdig."))
        before = None if more and self._back else self._way_back()

        back = before or self._back             # it clears the words as well
        make = Hits(text, (lambda: self.seeing.view(c, text, self._alive(wanted), **self._shown_in(wanted))) if content else lambda: search_view(c, text, False, wanted=self._alive(wanted), where=where, **self._shown_in(wanted)), where, wanted, self._as_shown["kind"])
        if where == ANY and describes(text) and self._sees():
            make.inside = lambda: self.seeing.view(c, text, self._alive(wanted), besides=True, **self._shown_in(wanted))
        if make.coloured:
            self._want_colours()
        self.pages.setCurrentIndex(0)
        self._select_source(None)
        self._fetch_view(make, heading(text, wanted), calm=not content,
                         shown=lambda _view: self._hits_shown(make))
        self._back = back
        self.b_back.show()

    def _hits_shown(self, make: Hits) -> None:
        if make.inside and not make.whole:
            self._inside.start()
        if make.failed:
            self._failed(make.failed)
            make.failed = make.inside = None    # not again until the next search
            make.whole = False
        if self.focusWidget() is not self.search:
            self._hits_used()

    def _look_inside(self) -> None:
        """The words have been left alone for a moment. What is shown stays, and more comes below it."""
        make, back = self._make, self._back
        if not isinstance(make, Hits) or not make.inside or make.whole or self.middle.currentWidget() is not self.library:
            return
        if self._on_way or self._pause.isActive() or self.pages.currentWidget() is self.viewer:
            return self._inside.start()         # a little later
        make.whole = True
        self._fetch_view(make, heading(make.words, make.wanted), calm=True, stay=True, shown=lambda _view: self._hits_shown(make))
        self._back = back
        self.b_back.setVisible(back is not None)

    def _leave_hits(self) -> None:
        """Esc among the pictures."""
        if self._on_hits() and self._back:
            self._back()

    def _drop_search(self) -> None:
        """Esc: out of the search first, then out of the field."""
        if not self.search.text() and not (self.local and self.wanted):
            return self.box.setFocus()
        self.search.clear()
        if self.local:
            self._want({})
        self._typed()

    def _turn_page(self) -> None:
        """What is on its way must not take over from what is shown now."""
        self._ticket += 1
        if self._comparing is not None:
            self._comparing.set()
            self._comparing = None
        self._arriving, self._on_way, self._reopening = None, False, False

    def _blank(self, title: str, message: str) -> None:
        """Nothing to show yet, or nothing at all: say why, and drop everything about the last view."""
        self._turn_page()
        self.middle.setCurrentIndex(0)
        self.box.set_view(None, message)
        self.timeline.show_sections([])
        self.view_title.setText(title)
        self.portrait.show_person(None)
        self._show_name()
        self.view_count.setText("")

    def _seen_so_far(self) -> str:
        """For a search by what is in the pictures, while there are some nobody has looked at."""
        facts = (self.reading if getattr(self._make, "where", "") == IN_IT else self.seeing).facts
        if not facts["left"]:
            return ""
        return tr("{seen} av {all} er sett gjennom så langt.", seen=number(facts["seen"]), all=pictures(facts["seen"] + facts["left"]))

    def _no_hits(self) -> str:
        hides = self.client and self.local and left_out(local_fields(self.wanted), self.client.hidden)
        return NO_HITS + ("\n" + tr("Skjermbilder er ikke med. Du kan ta dem med under «Filtre».") if hides else "")

    def _nothing(self) -> str:
        if self._seeking and self.local and self._by_colour():
            return tr("Ser etter farger i bildene …")
        if self._on_hits():
            if self._make.where in (CONTENT, IN_IT) and self._make.words:
                return self._no_hits() + (f"\n{self._seen_so_far()}" if self._seen_so_far() else "")
            if self._make.inside:
                return (self._no_hits() + (f"\n{self._seen_so_far()}" if self._seen_so_far() else "")) if self._make.whole else tr("Ser etter det i bildene …")
            return self._no_hits()
        if self.colours.colour:
            return (tr("Ingen av bildene appen har sett på, har denne fargen.") if self._unseen and self.local else
                    tr("Ingen bilder her med denne fargen."))
        return {"image": tr("Ingen bilder her."), "video": tr("Ingen videoer her.")}.get(self._arranged()["kind"], tr("Ingen bilder her."))

    def _fetch_view(self, make, title: str, empty: str = "", place: Place | None = None,
                    shown=None, calm: bool = False, stay: bool = False, every: bool = False) -> None:
        """calm: what is on the screen stays there until the new pictures have come.
        stay: they are the same ones, so what is chosen stays chosen. every: this is Alle bilder."""
        self._make, self._due, self._back, self._reopening = make, False, None, False
        self.b_back.hide()
        if calm and self.middle.currentWidget() is self.library and self.box.view_data:
            self._turn_page()
        else:
            self._blank(title, tr("Henter bilder …"))
        self._arriving, self._on_way = shown, True
        ticket, began = self._ticket, self._edition
        if isinstance(make, Comparing):
            make, self._comparing = make.anew()

        def done(view):
            if ticket == self._ticket and calm and self.pages.currentWidget() is self.viewer:
                self._not_now()                 # never swap pictures under the viewer
            elif ticket == self._ticket:
                self._up_to_date(view, began)
                if every:
                    self._all, self._stale, self._copied = view, False, False
                now = self.box.place() if stay and self.box.view_data else place        # the user may have gone on meanwhile
                self._show(view, empty or self._nothing(), stay)
                if now:
                    self.box.return_to(now)
                if shown:
                    shown(view)

        def failed(exc):
            if ticket != self._ticket:
                return
            if stay and self.box.view_data:     # the same pictures as those on the screen, and nobody may have asked for them
                self._not_now()
                return self._failed(exc)
            self._blank(title, tr("Kunne ikke hente bildene: {why}", why=explain(exc)))
        self.tasks.run(make, done, failed)

    def _not_now(self) -> None:
        """What was fetched is not shown. `_catch_up` tries again later."""
        self._arriving, self._on_way, self._reopening, self._copied = None, False, False, True

    def _gone_since(self, began: int, view: View) -> set[str]:
        """Pictures that were deleted while something was on its way."""
        return set() if view.trash else {i for i, edition in self._gone.items() if edition > began}

    def _up_to_date(self, view: View, began: int) -> None:
        """What was done here while it was on its way is not in it."""
        gone = self._gone_since(began, view)
        for v in filter(None, (view, view.base)):
            if gone:
                leave_out(v, gone)
            self._put_stars(began, *(s.assets for s in v.sections if s.assets))

    def _put_stars(self, began: int, *lists: list[Asset]) -> None:
        stars = {i: on for i, (edition, on) in self._starred.items() if edition > began}
        for a in (a for assets in lists for a in assets if stars):
            a.favorite = stars.get(a.id, a.favorite)

    def _show(self, view: View, empty: str = tr("Ingen bilder her."), stay: bool = False) -> None:
        self._turn_page()
        self.box.set_view(view, empty, self.box.selected if stay else None)
        for s in view.sections:
            self._renew_held(s.assets or ())
        self.b_back.setVisible(self._back is not None)
        self._headline()
        self._at_newest()
        self._count_colours()

    def _renew_held(self, assets) -> None:
        """The pictures held in the tray as they are now."""
        new = {a.id: a for a in assets if a != self.held.get(a.id, a)} if self.held else None
        if new:
            self.held.update(new)
            self.strip.show_items(self.tray(), set(self.held))

    def _headline(self) -> None:
        view = self.box.view_data
        self.timeline.show_sections(view.sections)
        if view.sections:
            self.timeline.set_current(self.box.top_section() or view.sections[0])
        self.view_title.setText(view.title)
        self.portrait.show_person(self._person_shown())
        self.portrait.setHidden(self._tight >= 5 or not self._person_shown())
        self._show_name()
        fits = self._found_inside() and bool(view.sections) and (view.ranked or view.sections[-1].bucket == INSIDE)
        self._show_orders(fits)
        self.order.setEnabled(fits or not view.ranked)
        only = self._only(view)
        sent = isinstance(self._make, Comparing) and self._make.sent
        self._unordered = sent                  # they mean nothing there, and the button needs the room
        self.order.setHidden(sent)
        self.b_newest.setHidden(sent or self._tight >= 4)
        self.kind.setHidden(sent or bool(only))
        self.order.setToolTip(tr("De som ligner mest, står først") if view.ranked and not fits else tr("Rekkefølgen bildene vises i"))
        videos = only or self._as_shown.get("kind") == "video"
        inside = view.sections[-1].count if len(view.sections) > 1 and view.sections[-1].bucket == INSIDE else 0
        said = in_words(0, view.total) if videos and view.total else pictures(view.total)
        if inside:                              # they are below the others, perhaps far down
            said = f'<a href="{INSIDE}" style="color:{theme().accent.name()}">{tr("{n} med dette i bildet", n=number(inside))}</a>'
        self.view_count.setText(said)
        self.view_count.setVisible(self._tight < (3 if inside else 2))

    def _load_section(self, section: Section, then=None) -> None:
        view, began = self.box.view_data, self._edition

        def done(assets):
            if gone := self._gone_since(began, view):
                assets = [a for a in assets if a.id not in gone]
            self._put_stars(began, assets)
            if section.assets is None:          # not fetched by "Velg alle" meanwhile
                section.assets, section.count, section.loading = assets, len(assets), False
            if self.box.view_data is view:
                self.box.section_loaded(section)
            self._renew_held(assets)
            if then:
                then()

        def failed(exc):
            section.loading = False
            self._failed(exc)
            if then:
                then()
        self.tasks.run(lambda: view.load(section), done, failed)

    def select_all(self) -> None:
        """Everything in the view, also what has not been shown yet. Once more: nothing."""
        view, c = self.box.view_data, self.client
        if not view or not view.total or (self._selecting and self._selecting[0] is view):
            return
        if self.box.all_selected():
            return self.box.clear_selection()
        missing = [s for s in view.sections if s.assets is None]
        if not missing:
            return self.box.select_all()
        self._selecting = turn = (view,)        # its own for each time, so that one given up is never mistaken for the next

        def work():
            def load(section):
                return view.load(section) if self._selecting is turn else []
            if c.is_local:
                return [load(s) for s in missing]
            with ThreadPoolExecutor(4) as pool:
                return list(pool.map(load, missing))

        def done(found):
            if self._selecting is not turn:         # the user has chosen something else meanwhile
                return
            self._selecting = None
            for section, assets in zip(missing, found):
                if section.assets is None:
                    section.assets, section.count, section.loading = assets, len(assets), False
            self.box.section_loaded(Section("", 0))
            self.box.select_all()

        def failed(exc):
            if self._selecting is turn:
                self._selecting = None
            self._failed(exc)
        self.tasks.run(work, done, failed)

    # ---- tray
    def tray(self) -> list[Asset]:
        return list(OrderedDict([*self.held.items(), *self.box.selected.items()]).values())

    def _selection(self) -> None:
        self._selecting = None                  # what the user does now goes before what is still being fetched
        self._catch_up()
        self.strip.show_items(self.tray(), set(self.held))
        self._want_sizes()
        self._refresh_actions()

    def _want_sizes(self) -> None:
        if self.pages.currentWidget() is not self.viewer:       # nobody sees them there
            self.sizes.want(self.strip.items)

    def _tell_chosen(self) -> None:
        if self.strip.items:
            self.count.show_chosen(self.strip.items, len(self.held), self.sizes)

    def _refresh_actions(self) -> None:
        n = len(self.held.keys() | self.box.selected.keys())
        writable = not self.locked
        trash_view = bool(self.box.view_data and self.box.view_data.trash)
        self._tell_chosen()
        if not n:
            self._tray_in.stop()
            self.tray_bar.hide()
            self._place_uploads()
        elif self.tray_bar.isHidden() and not self._tray_in.isActive():
            self._tray_in.start()
        total = self.box.view_data.total if self.box.view_data else 0
        every = bool(total) and self.box.all_selected()
        if self.b_all.text():
            self.b_all.setText(tr("&Velg ingen") if every else tr("&Velg alle"))
        self.b_all.set_glyph("select_none" if every else "select_all")
        self.b_all.setToolTip(tr("Fjern alle valg (Ctrl+D)") if every else tr("Velg alle bildene i visningen (Ctrl+A)"))
        self.b_all.setAccessibleName(tr("Velg ingen") if every else tr("Velg alle"))
        self.b_all.setEnabled(bool(total))
        self.b_hold.setEnabled(bool(self.box.selected))
        self.b_clear.setEnabled(bool(n))
        self.b_upload.setEnabled(bool(n))
        for b in (self.b_star, self.b_label, self.b_album, self.b_many):
            b.setEnabled(bool(n) and writable and not trash_view)
        self.b_trash.setEnabled(bool(n) and writable)
        self.b_export.setEnabled(bool(n))
        self.b_collage.setEnabled(n > 1)
        self.b_anim.setEnabled(n > 1)
        self.b_print.setEnabled(bool(n))
        self.b_place.setEnabled(bool(n) and writable and not trash_view)
        for b in (self.b_star, self.b_label, self.b_album, self.b_many, self.b_place):
            b.setToolTip(self._tray_tips[b] if writable else LOCKED)
        self.b_show.setEnabled(bool(self.box.view_data and self.box.view_data.total))
        self.b_film.setVisible(bool(self._person_shown()) and self._tight < 4)      # it is among the choices for the person too
        self.b_missing.setVisible(bool(self._missing()))
        self.b_import.setEnabled(writable)
        self.b_trash.setAccessibleName(tr("Gjenopprett") if trash_view else tr("Papirkurv"))
        if self.b_trash.text():
            self.b_trash.setText(tr("&Gjenopprett") if trash_view else tr("&Papirkurv"))
        self.act_ro.setChecked(not writable)
        if self.people.locked == writable:
            self.people.lock(not writable)
            self._show_name()
        self.b_lock.setText(tr("Endringer tillatt") if writable else tr("Skrivebeskyttet"))
        self.b_lock.set_glyph("unlock" if writable else "lock")
        self.b_lock.setToolTip(tr("Klikk for å låse, så ingenting på Immich-serveren kan endres") if writable else
                               tr("Ingenting på Immich-serveren kan endres. Klikk for å tillate endringer"))
        self.b_trash.set_glyph("reset" if trash_view else "trash")
        self.b_trash.setToolTip(trash_tip(trash_view, self.local) if writable else LOCKED)

    def _show_tray(self) -> None:
        self.tray_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tray_bar.show()
        self._place_uploads()
        self._tray_live.start()

    def _at_newest(self, *_args) -> None:
        self.b_newest.setEnabled(not self.box.at_newest())

    def hold(self) -> None:
        self.held.update(self.box.selected)
        self._selection()

    def clear_tray(self) -> None:
        self.box.setFocus()                 # before the button is disabled, or focus lands in a text field
        self.held.clear()
        self.box.clear_selection()

    def _context_menu(self, pos) -> None:
        menu = Menu(self)
        for b, slot in ((self.b_hold, self.hold), (self.b_star, self.star), (self.b_label, self.label),
                        (self.b_album, self.add_to_album), (self.b_many, self.edit_many),
                        (self.b_collage, self.make_collage), (self.b_anim, self.make_anim), (self.b_place, self.place_pictures), (self.b_export, self.export), (self.b_trash, self.trash)):
            words = tr("&Gjenopprett") if b is self.b_trash and self.box.view_data and self.box.view_data.trash else self._tray_words[b]     # the buttons may be bare
            words += " …" if b in (self.b_label, self.b_album, self.b_many, self.b_collage, self.b_anim, self.b_place, self.b_export) else ""
            words += {self.b_hold: "\tCtrl+H", self.b_star: "\t" + tr("Mellomrom"), self.b_label: "\tT", self.b_many: "\tCtrl+E", self.b_export: "\tCtrl+Shift+S", self.b_trash: "\tDelete"}.get(b, "")
            menu.addAction(icon(b.glyph), words, slot).setEnabled(b.isEnabled())
            if b is self.b_export:
                menu.addAction(icon("print"), tr("Skriv u&t …\tCtrl+P"), self.print_pictures).setEnabled(self.b_print.isEnabled())
        menu.addSeparator()
        for glyph, text, degrees in (("turn_left", tr("Roter mot &venstre\tCtrl+Shift+R"), 270), ("turn", tr("Roter mot h&øyre\tCtrl+R"), 90)):
            menu.addAction(icon(glyph), text, lambda d=degrees: self.turn(d)).setEnabled(self.b_many.isEnabled() and any(a.is_image for a in self.tray()))
        menu.addAction(icon("duplicates"), tr("Kop&ier\tCtrl+C"), self.copy).setEnabled(self.local or len(self.tray()) == 1)
        menu.addAction(icon("year"), tr("End&re dato …"), self.change_moment).setEnabled(bool(self.tray()) and not self.locked and not (self.box.view_data and self.box.view_data.trash))
        menu.addAction(icon("today"), tr("Sa&mme dag hvert år"), self.same_day).setEnabled(len(self.box.selected) == 1)
        menu.addAction(icon("search"), tr("&Finn like bilder"), self.find_alike).setEnabled(len(self.box.selected) == 1)
        if not self.local and not (self.box.view_data and self.box.view_data.trash):
            menu.addAction(icon("lock"), tr("Flytt til låst mappe …"), self.lock_away).setEnabled(bool(self.tray()) and not self.locked)
        if whose := self._person_shown():
            name = next((p["name"] for p in self.viewer.people if p["id"] == whose), "").replace("&", "&&")
            menu.addAction(icon("people"), tr("&Bruk som hovedbilde for {name}", name=name) if name else tr("&Bruk som hovedbilde for personen"),
                           self.show_person_with).setEnabled(len(self.box.selected) == 1 and not self.locked)
            more = menu.addMenu(tr("G&jør mer med {name}", name=name) if name else tr("G&jør mer med personen"))
            more.setIcon(icon("more"))
            self._person_choices(more)
        if self.local:
            menu.addSeparator()
            if self.has_immich:
                menu.addAction(icon("upload"), tr("Last &opp til Immich …"), self.upload_tray)
                menu.addAction(icon("server"), tr("Finnes det i Immi&ch?"), self.find_present)
            menu.addAction(icon("folder"), tr("Fl&ytt til mappe …"), self.move_files)
            menu.addAction(icon("letters"), tr("Gi &nytt navn …\tF2"), self.rename_files)
            menu.addAction(icon("folder"), tr("Vis i &Utforsker"), self.show_in_explorer)
        menu.exec(pos)
        menu.deleteLater()

    # ---- changes on the server (all refused by the client in read-only mode)
    def _change(self, call, done, refused=None) -> None:
        """refused(exc): what to put right when it fails."""
        if self.locked:
            self.toast(tr("Skrivebeskyttet: ingenting ble endret."))
            return
        def failed(exc):
            self._failed(exc)
            if refused:
                refused(exc)
            elif self.local:                    # some of it may have been done
                self.reload()

        def changed(result):
            self._something_else()
            done(result)
        self.tasks.run(call, changed, failed)

    def _known(self) -> list[Asset]:
        """Every picture that is listed somewhere. The same one may be there several times."""
        now = self.box.view_data
        views = [v for v in (self._all, now, now and now.base, *(self._entire or ())) if v]
        listed = [a for v in views for s in v.sections for a in s.assets or ()]
        return list({id(a): a for a in (*listed, *self.held.values(), *self.box.selected.values(), *self.strip.items,
                                        self.viewer.asset) if a}.values())

    def _only_looking(self) -> bool:
        """This folder is not in the library, so there is nowhere to keep it."""
        if loose_one := bool(self.client and getattr(self.client, "is_loose", False)):
            self.toast(tr("Mappen er ikke med i biblioteket, så dette kan ikke huskes."))
        return loose_one

    def star(self, items: list[Asset] | None = None) -> None:
        if self._only_looking():
            return
        items, c = items or self.tray(), self.client
        if not items or not c or (self.box.view_data and self.box.view_data.trash):
            return
        on = not all(a.favorite for a in items)
        ids = {a.id for a in items}

        def done(_):
            for a in (*items, *self._known()):
                if a.id in ids:
                    a.favorite = on
            self._stale = True
            self._edition += 1
            self._starred |= dict.fromkeys(ids, (self._edition, on))
            self.box.viewport().update()
            self.viewer.refresh_star()
        self._change(lambda: c.update_assets([a.id for a in items], isFavorite=on), done)

    def label(self, items: list[Asset] | None = None) -> None:
        if self._only_looking():
            return
        items, c = items or self.tray(), self.client
        if not items or not c or (self.box.view_data and self.box.view_data.trash):
            return
        if self.locked:
            return self._change(None, None)
        ids = [a.id for a in items]
        few = self.local or len(ids) <= config.LABELS_LOOKED_UP
        dialog = LabelDialog(self, len(ids), self._labels, [x for x in self._recent_labels if x in self._labels], "" if few else
                             tr("Du har valgt mer enn {most} bilder. Da kan du legge til etiketter, men ikke se eller fjerne dem bildene har fra før.", most=config.LABELS_LOOKED_UP), waiting=few)
        if few:
            self.tasks.run(lambda: c.labels_of(ids), lambda had: isValid(dialog) and dialog.show_current(had), self._failed)
        saved = dialog.exec()
        add, remove = dialog.add, dialog.remove
        dialog.deleteLater()
        if not saved or not (add or remove) or c is not self.client:
            return

        def done(_):
            self._recent_labels = list(dict.fromkeys([*add, *self._recent_labels]))[:config.LABELS_RECENT]
            self._labels = list(dict.fromkeys([*self._labels, *add]))
            names = lambda labels: ", ".join(tr("«{name}»", name=x) for x in labels)
            n = len(ids)
            self.toast(" ".join(filter(None, (add and many(n, "La til {labels} på bildet.", "La til {labels} på {n} bilder.", labels=names(add)), 
                                         remove and many(n, "Fjernet {labels} fra bildet.", "Fjernet {labels} fra {n} bilder.", labels=names(remove))))))
            self.viewer.refresh_labels(set(ids))
            self._edition += 1
            self.reload(tree_only=True)
            self.write_words()
        self._change(lambda: c.change_labels(ids, add, remove), done)

    def add_to_album(self, items: list[Asset] | None = None) -> None:
        if self._only_looking():
            return
        items, c = items or self.tray(), self.client
        if not items or not c or self.locked:
            return
        choices: dict[str, dict] = {}
        for album in self.albums:
            label = name = album["albumName"] or tr("Uten navn")
            n = 2
            while label in choices:             # albums may share a name
                label, n = f"{name}  [{n}, {pictures(album['assetCount'])}]", n + 1
            choices[label] = album
        name, ok = pick(self, tr("Legg i album"), tr("Velg et album, eller skriv et nytt navn."), list(choices))
        name = name.strip()
        if not ok or not name:
            return
        ids, match = [a.id for a in items], choices.get(name)

        def done(result):
            if match:
                added = sum(r["success"] for r in result)
                known = sum(r.get("error") == "duplicate" for r in result)
                refused = len(result) - added - known
                text = tr("La {added} av {all} i «{name}».", added=added, all=in_words(len(ids), 0), name=name)
                text += tr(" {known} lå der fra før.", known=known) if known else ""
                text += tr(" {refused} ble avvist av serveren.", refused=refused) if refused else ""
            else:
                text = tr("Opprettet «{name}» med {all}.", name=name, all=in_words(len(ids), 0))
            self.toast(text)
            self._edition += 1                  # the album is not as it was, also where the way back leads
            self.reload(tree_only=True)
        self._change(lambda: c.add_to_album(match["id"], ids) if match else c.create_album(name, ids), done)

    def trash(self, items: list[Asset] | None = None, lock: bool = False) -> None:
        """lock: to the locked folder in Immich, and not to the trash."""
        items, c, view = items or self.tray(), self.client, self.box.view_data
        if not items or not c or self.locked:
            return self._change(None, None) if items else None
        ids = [a.id for a in items]
        restore = bool(view and view.trash) and not lock
        if lock and not ask(self, tr("Flytte til låst mappe?"), many(
                len(ids), "Bildet vises bare i den låste mappen etterpå, og Immich tar det ut av albumene.",
                "De {n} bildene vises bare i den låste mappen etterpå, og Immich tar dem ut av albumene.") + " " +
                tr("For å se dem trenger du innloggingen og PIN-koden din."), tr("Flytt"), glyph="lock"):
            return
        if not restore and not lock:
            n = len(ids)
            what = (many(n, "Dette flytter bildet til papirkurven i Windows.", "Dette flytter {n} bilder til papirkurven i Windows.") if self.local
                    else many(n, "Dette flytter bildet til papirkurven i Immich.", "Dette flytter {n} bilder til papirkurven i Immich."))
            held = sum(i in self.held for i in ids)
            extra = tr(" {held} av dem er holdt i bildeskuffen.", held=held) if held and len(ids) > 1 else ""
            if not ask(self, tr("Flytte til papirkurven?"), what + extra + " " + tr("Du kan gjenopprette derfra."), tr("Flytt til papirkurven"), glyph="trash"):
                return

        if self.pages.currentIndex() == 0:
            self.box.setFocus()

        def left(ids: list[str]) -> None:
            self.reload(tree_only=True)         # the counts in the list
            if not restore:
                self.duplicates.forget(set(ids))
            for i in ids:
                self.held.pop(i, None)
                self.box.selected.pop(i, None)
            away, now = set(ids), self.box.view_data
            self._edition += 1
            self._gone = {i: n for i, n in self._gone.items() if i not in away} | ({} if restore else dict.fromkeys(ids, self._edition))
            self._stale = self._stale or view is not self._all or now is not view       # months not fetched yet have the old count
            for other in {id(v): v for v in (self._all, now and now.base, *(self._entire or ())) if v and v is not now}.values():
                leave_out(other, away)          # what comes back when another colour is chosen
            # The user may have moved on, but not to where these pictures are now.
            if now is view or now and not restore and not now.trash and any(a.id in away for a in self.box.loaded_assets()):
                self.box.remove_assets(away)
                self._headline()
                if self.pages.currentWidget() is self.viewer:
                    self._viewer_after_removal(away)
            else:
                self._selection()
            self._count_colours()
        def refused(exc) -> None:
            if played:
                self.viewer.play_again(set(ids))
            went = [i for i in ids if i not in set(exc.ids)] if isinstance(exc, Refused) else []
            if went:
                self._something_else()
                left(went)
            elif c.is_local and not isinstance(exc, Refused):       # some of it may have been done
                self.reload()
        played = c.is_local and self.viewer.let_go(set(ids))
        def put() -> None:
            if lock:
                c.update_assets(ids, visibility="locked")
            else:
                c.restore_assets(ids) if restore else c.trash_assets(ids)

        def done(_) -> None:
            left(ids)
            if lock:
                self.thumbs.forget(ids)        # nor are they to be found on this PC
                self.tasks.run(lambda: self.thumbs.forget_files(ids), None, self._failed, quiet=True)
                self.toast(many(len(ids), "Bildet er i den låste mappen.", "{n} bilder er i den låste mappen."))
        if not c.is_local or len(ids) < TRASH_TOLD:
            return self._change(put, done, refused)

        def some(progress, cancel):
            try:
                c.trash_assets(ids, progress, cancel)
            except Exception as exc:
                return exc

        def over(exc) -> None:
            if exc is None:
                self._something_else()
                return done(None)
            self.toast(str(exc)) if isinstance(exc, Halted) else self._failed(exc)
            refused(exc)
        what = many(len(ids), "1 bilde", "{n} bilder")
        self._transfer(tr("Flytter {what} til papirkurven på PC-en …", what=what), some, over, trash=True)

    # ---- viewer and slideshow
    def _open_viewer(self) -> None:
        pos = self.box.position()
        if pos and self.client:
            self.pages.setCurrentWidget(self.viewer)
            self.viewer.open(pos)

    def full_screen(self) -> None:
        self._open_viewer()
        if self.pages.currentWidget() is self.viewer:
            self.viewer.toggle_full()

    def _name_window(self, name: str) -> None:
        looking = self.pages.currentWidget() is self.viewer
        self.setWindowTitle(f"{name} – ImmiCasa" if name and looking else NAMED)

    def _close_viewer(self) -> None:
        if self.alone:
            self.close()
            return
        self.pages.setCurrentIndex(0)
        self.box.setFocus()
        self._want_sizes()
        if self._copied:
            self.reload()
        else:
            self._catch_up()

    def _copy_arrived(self) -> None:
        """The server has had time to make thumbnails of a new copy."""
        self._new_pictures()

    def _viewer_after_removal(self, ids: set[str]) -> None:
        if self.viewer.asset and self.viewer.asset.id not in ids:
            return self.viewer.moved()
        pos = self.viewer.pos
        sections = self.box.view_data.sections if self.box.view_data else []
        if not sections:
            self.viewer.stop()
            return self._close_viewer()
        si = min(pos[0], len(sections) - 1)
        self.viewer.open((si, min(pos[1], sections[si].count - 1)))

    def _picture_changed(self, *assets: Asset) -> None:
        c = self.client

        def done(found):
            news = {asset.id: info for asset, info in zip(assets, found)}
            self._edition += 1
            for asset in (*assets, *self._known()):
                if info := news.get(asset.id):
                    asset.thumbhash = info.get("thumbhash")
                    if info.get("width") and info.get("height"):
                        asset.ratio = info["width"] / info["height"]
            self.box.section_loaded(Section("", 0))
            self.sizes.forget()                 # it may have another shape and size now
            self._want_sizes()

        def ask_for(asset):
            try:
                return c.asset(asset.id)
            except Exception:                   # the others are not to blame
                return None
        self.tasks.run(lambda: [ask_for(a) for a in assets], done, self._failed, quiet=True)

    def _replaced(self, c, results: list) -> None:
        """Pictures saved over (render.Over). In Immich they are new ones in the same places."""
        if c is not self.client:
            return
        news = {r.old: r for r in results}
        self._edition += 1
        moved = {r.old: r.new for r in results if r.old != r.new}
        for asset in self._known():
            if r := news.get(asset.id):
                asset.id, asset.thumbhash = r.new, r.info.get("thumbhash")
                if r.info.get("width") and r.info.get("height"):
                    asset.ratio = r.info["width"] / r.info["height"]
        if moved:
            self._gone |= dict.fromkeys(moved, self._edition)       # lists on their way still have the old ones
            self.duplicates.forget(set(moved))
            self.map.replaced(moved)
            self._copied = True                 # the counts, and the pictures from those lists
            for kept in (self.held, self.box.selected):
                now = {moved.get(i, i): a for i, a in kept.items()}
                kept.clear()
                kept.update(now)
        self.box.section_loaded(Section("", 0))
        self.sizes.forget()
        self._want_sizes()
        for r in results:
            self.viewer.swapped(r)
        if self.pages.currentWidget() is not self.viewer:
            self._catch_up()
        self._count_colours()

    # ---- the same change to many
    def _carry(self, name: str, tone) -> None:
        self._carried = name, tone
        self.toast(tr("Lys, farge og effekt er kopiert. Velg bilder i biblioteket og trykk «Rediger» for å bruke det på dem."))

    def edit_many(self) -> None:
        items, c = self.tray(), self.client
        if not items or not c or (self.box.view_data and self.box.view_data.trash):
            return
        if self.locked:
            return self._change(None, None)
        pos = self.box.find(items[0].id) if len(items) == 1 and items[0].is_image else None
        if pos:                                 # one picture has more tools where it can be seen
            self.box.go_to(pos)
            self._open_viewer()
            return self.viewer._set_editing(True)
        if not any(a.is_image for a in items):
            return self.toast(tr("Videoer kan ikke redigeres."))
        dialog = batch.BatchDialog(self, c, self.tasks, items, self._carried)
        yes, recipe, wanted, when = dialog.exec(), dialog.recipe, dialog.pictures, dialog.when
        dialog.deleteLater()
        self.box.setFocus()
        if when and c is self.client:
            return self.change_moment(items)
        if yes and c is self.client:
            self._carry_out(c, wanted, recipe)

    def turn(self, degrees: int) -> None:
        """Those that are chosen, a quarter to one side, without opening them."""
        items, c = self.tray(), self.client
        if not items or not c or (self.box.view_data and self.box.view_data.trash):
            return
        if self.locked:
            return self._change(None, None)
        if self._being_saved(items):
            return
        wanted, only = [a for a in items if a.is_image], ""
        if not wanted:
            return self.toast(tr("Videoer kan ikke redigeres."))
        some = ""
        if c.is_local:                          # Immich keeps the turn beside the file, whatever kind it is
            try:
                stuck = [why for _i, path, _taken in c.listed([a.id for a in wanted]) if (why := render.why_not_over(c, {"originalFileName": path}))]      # without looking at the files
            except Exception as exc:
                return self._failed(exc)
            if len(stuck) == len(wanted):
                only = stuck[0] if len(stuck) == 1 else tr("Disse bildene kan bare lagres som kopier.")
            elif stuck:
                some = many(len(stuck), "1 av dem kan bare lagres som kopi.", "{n} av dem kan bare lagres som kopier.")
        n, videos = len(wanted), len(items) - len(wanted)
        kept = (only or (many(n, " Lagrer du på bildet, tas originalen vare på.", " Lagrer du på bildene, tas originalene vare på.") if c.is_local else
                         many(n, " Originalen beholdes i Immich.", " Originalene beholdes i Immich."))).strip()
        text = " ".join(filter(None, ((many(n, "Rotere bildet mot høyre?", "Rotere {n} bilder mot høyre?") if degrees == 90 else
                                       many(n, "Rotere bildet mot venstre?", "Rotere {n} bilder mot venstre?")), kept,
                                      many(videos, "1 video hoppes over.", "{n} videoer hoppes over.") if videos else "", some)))
        answer = ask_save(self, tr("Roter"), text, not only, discard=False)
        self.box.setFocus()
        if answer in (QMessageBox.StandardButton.Save, QMessageBox.StandardButton.SaveAll) and c is self.client:
            self._carry_out(c, wanted, batch.Recipe(angle=degrees, over=answer == QMessageBox.StandardButton.Save))

    def _being_saved(self, items: list[Asset]) -> bool:
        """One that was changed and closed a moment ago is still being written. What is done to it now would be lost, or that would."""
        if not (busy := self.viewer.changing(items)):
            return False
        self.toast(many(busy, "Bildet lagres fortsatt. Prøv igjen om et øyeblikk.", "{n} av bildene lagres fortsatt. Prøv igjen om et øyeblikk."))
        return True

    def _carry_out(self, c, wanted: list[Asset], recipe: batch.Recipe) -> None:
        if self._being_saved(wanted):
            return
        turned = batch.on_the_picture(c, recipe)

        def done(result):
            if not result:
                return
            count = pictures(len(result.done))
            if turned:
                self._turned(c, result.done)
            elif recipe.over and result.done:
                self._something_else()
                self._replaced(c, result.over)
                if not c.is_local:              # it has had time to draw them, and the ones it was not done with show up
                    QTimer.singleShot(REDRAW_MS, lambda: self.reload(calm=True))
            elif result.done:
                self._something_else()
                chosen = set(self.box.selected)

                def show():                     # at once, unless the user is choosing others meanwhile
                    self._copied = True
                    self.reload(calm=chosen != set(self.box.selected))
                QTimer.singleShot(0 if c.is_local else REDRAW_MS, show)
            if turned and result.done:
                self.toast(tr("Roterte {count}.", count=count), lambda: self._turn_back(c, result.before))
            untried = tr(" {untried} ble ikke prøvd, fordi serveren ikke svarer.", untried=pictures(result.untried)) if result.untried else ""
            if result.errors or result.lacks:
                lacks = "" if recipe.over else (tr(" På noen av kopiene fulgte ikke album, stjerne, dato eller bildetekst med.") if result.lacks else "")
                self._report(tr("Rediger"), tr("Endret {done} av {pictures}.", done=len(result.done), pictures=pictures(len(wanted))) + untried + lacks, result.errors, result.lacks)
            elif not result.done:
                self.toast(tr("Avbrutt. Ingenting er endret."))
            elif not turned and recipe.over:
                self.toast((tr("Lagret. Originalen er tatt vare på.") if c.is_local else tr("Lagret. Det gamle bildet ligger i papirkurven i Immich.")) if len(result.over) == 1 else
                           many(len(result.over), "Lagret 1 bilde.", "Lagret {n} bilder.") + (
                    tr(" Originalene er tatt vare på.") if c.is_local else tr(" De gamle ligger i papirkurven i Immich.")))
            elif not turned:
                self.toast(self._copies(len(result.done) - result.known, result.known, result.stills))
        self._transfer(tr("Redigerer …"), lambda p, x: batch.carry_out(c, wanted, recipe, p, x), done, busy="write")

    @staticmethod
    def _copies(new: int, known: int, stills: int) -> str:
        """What the user is told about new copies."""
        if not new:
            return {1: tr("Den samme kopien fantes fra før."), 2: tr("Begge kopiene fantes fra før.")}.get(
                known, tr("Alle {known} kopiene fantes fra før.", known=number(known)))
        text = many(new, "Lagret 1 ny kopi", "Lagret {n} nye kopier")
        text += tr(", og {known} fantes fra før.", known=number(known)) if known else "."
        text += tr(" Originalen er urørt.") if new + known == 1 else tr(" Originalene er urørt.")
        return text + ("" if not stills else tr(" Animasjonen ble et stillbilde.") if new == 1 else tr(" Animasjoner ble stillbilder."))

    def _turned(self, c, assets: list[Asset]) -> None:
        def drawn():                            # the server has had time to draw them
            if c is self.client:
                for a in assets:
                    self.viewer.ahead.forget(a.id)
                self._picture_changed(*assets)
                if self._is_open({a.id for a in assets}):
                    self.viewer._show()
        QTimer.singleShot(REDRAW_MS, drawn)

    def _is_open(self, ids: set[str]) -> bool:
        """In the viewer, with nothing there that would be lost if it was shown anew."""
        v = self.viewer
        return self.pages.currentWidget() is v and v.asset is not None and v.asset.id in ids and not v.half_done

    def _turn_back(self, c, before: list) -> None:
        again = lambda: self._turn_back(c, before)

        def done(result):
            if not result:                      # `_failed` has told why
                self._regret = again
                return
            self._turned(c, result.done)
            left = len(result.before)
            if left:
                self.toast(tr("{left} er fortsatt rotert.", left=pictures(left)),
                           lambda: self._turn_back(c, result.before))
            else:
                self.toast(tr("Bildet er som før.") if len(before) == 1 else tr("Bildene er som før."))
            if result.errors:
                untried = tr(" {untried} ble ikke prøvd, fordi serveren ikke svarer.", untried=pictures(result.untried)) if result.untried else ""
                self._report(tr("Angre"), tr("Noen av bildene er fortsatt rotert.") + untried, result.errors)
        if c is not self.client:
            return
        if self.locked:
            return self.toast(tr("Skrivebeskyttet: ingenting ble endret."), again)
        self._transfer(tr("Angrer …"), lambda p, x: batch.take_back(c, before, p, x), done, busy="write")

    def _from_menu(self, what: str, asset: Asset) -> None:
        """Chosen in the menu of an open picture."""
        items, c = [asset], self.client
        about = {"open": shell.open_with, "properties": lambda path: shell.properties(path, int(self.winId()))}
        if what in about:
            try:                                # here, not in the background: the window that opens belongs to this thread
                about[what](c.path(asset.id))
            except (OSError, ValueError) as exc:        # it may be gone
                self._failed(exc)
            return
        {"copy": self.copy, "export": self.export, "print": lambda _items: self._print_seen(), "album": self.add_to_album, "lock": lambda items: self.trash(items, lock=True), "move": self.move_files, "rename": self.rename_files,
         "trash": self.trash, "show": lambda _items: self.show_in_explorer(asset)}[what](items)

    def _clip_changed(self) -> None:
        self._clips += 1

    def copy(self, items: list[Asset] | None = None) -> None:
        """To the clipboard: the files, and the picture itself when there is only one."""
        items, c = items or self.tray(), self.client
        if not items or not c:
            return
        if not self.local and len(items) > 1:
            return self.toast(tr("Ett bilde om gangen kan kopieres fra Immich. Bruk «Eksporter» for flere."))
        one = items[0] if len(items) == 1 and items[0].is_image else None
        if not self.local and not one:
            return self.toast(tr("Videoer i Immich kan ikke kopieres. Bruk «Eksporter»."))

        self._clips += 1
        ticket, local = self._clips, self.local

        def work():
            paths = [path for _i, path, _taken in c.listed([a.id for a in items])] if local else []
            if local and not paths:
                raise FileNotFoundError(errno.ENOENT, "")
            image = None
            if one and not (paths and os.stat(paths[0]).st_file_attributes & IN_CLOUD):     # reading it would download it
                try:
                    image = render.decode(c.original(one.id))
                except Exception:               # a format Qt does not know: as Immich or Windows shows it
                    image = render.decode(c.thumbnail(one.id, "preview"))
            return paths, image

        def done(result) -> None:
            if ticket != self._clips:           # something else was copied meanwhile, here or in another program
                return
            paths, image = result
            data = QMimeData()
            if paths:
                data.setUrls([QUrl.fromLocalFile(p) for p in paths])
            if image is not None and not image.isNull():
                data.setImageData(image)
            QApplication.clipboard().setMimeData(data)
            self.toast(many(len(items), "Kopiert. Lim inn med Ctrl+V i et annet program.", "{n} filer er kopiert. Lim inn med Ctrl+V i et annet program."))
        self.tasks.run(work, done, self._failed)

    def move_files(self, items: list[Asset] | None = None) -> None:
        """To another folder in the library, on the same disk. Stars, labels and people go with them."""
        items, c = items or self.tray(), self.client
        if not items or not c or not self.local:
            return
        ids = [a.id for a in items]
        there = [(i, path) for i, path, _taken in c.listed(ids)]
        if not there:
            return self.toast(tr("Filene finnes ikke lenger."))
        first = os.path.dirname(there[0][1])
        folder = QFileDialog.getExistingDirectory(self, tr("Velg mappen filene skal flyttes til"), first)
        if not folder or c is not self.client:
            return
        folder = os.path.normpath(folder)
        if not covers(c, folder):
            return self.toast(tr("Mappen er ikke med i biblioteket. Legg den til under «Mapper» først, eller bruk «Eksporter»."))
        same = {}                               # the same folder may have two addresses
        for at in {os.path.dirname(path) for _i, path in there}:
            try:
                same[at] = os.path.samefile(at, folder)
            except OSError:
                same[at] = False
        files = [(i, path) for i, path in there if not same[os.path.dirname(path)]]
        if not files:
            return self.toast(tr("Filene ligger i den mappen fra før."))

        def work():
            c.recover()
            now = [(i, plain(c.path(i))) for i, _path in files]
            return c.rename(list(zip((i for i, _p in now), moved([p for _i, p in now], folder))))
        name = os.path.basename(folder) or folder
        self._give_names(c, {i for i, _p in files}, work,
                         lambda: many(len(files), "Flyttet 1 fil til «{name}».", "Flyttet {n} filer til «{name}».", name=name), moving=True)

    def rename_files(self, items: list[Asset] | None = None) -> None:
        """New names for the chosen files. Only on this PC."""
        items, c = items or self.tray(), self.client
        if not items or not c or not self.local:
            return

        def look():
            c.recover()                         # files that waited for an older name have it now, if they can
            files = [(i, plain(path), taken) for i, path, taken in c.listed([a.id for a in items])]     # some may still wait
            return files, Folders([path for _i, path, _taken in files])

        def found(answer):
            files, folders = answer
            if c is not self.client or QApplication.activeModalWidget():       # F2 twice
                return
            if not files:
                return self.toast(tr("Filene finnes ikke lenger."))
            named = [(path, taken) for _i, path, taken in files]
            dialog = batch.RenameDialog(self, named, folders)
            yes, wish = dialog.exec(), dialog.wish
            dialog.deleteLater()
            (self.viewer if self.pages.currentWidget() is self.viewer else self.box).setFocus()
            if yes and c is self.client:
                count = many(len(files), "1 fil har fått nytt navn.", "{n} filer har fått nytt navn.")
                work = lambda: c.rename([(i, new) for (i, *_), (_old, new) in zip(files, plan(named, wish))])
                self._give_names(c, {i for i, *_ in files}, work, lambda: count)
        self.tasks.run(look, found, self._failed)

    def _names_back(self, c, undo: list[tuple[str, str]], moving: bool = False) -> None:
        """undo: (id, the name it had)"""
        there = undo

        def work():
            nonlocal there
            paths = {i: path for i, path, _taken in c.listed([i for i, _old in undo])}
            there = [(i, old) for i, old in undo if i in paths and os.path.exists(paths[i])]        # some may have been deleted since
            if not there:
                raise FileNotFoundError(errno.ENOENT, "", paths.get(undo[0][0], undo[0][1]))
            for folder in {os.path.dirname(old) for _i, old in there} if moving else ():
                os.makedirs(folder, exist_ok=True)      # it may have been taken away when it was empty
            return c.rename(there, back=True)

        def told() -> str:
            n, lost = len(there), len(undo) - len(there)
            return ((many(n, "Filen er tilbake der den var.", "{n} filer er tilbake der de var.") if moving else
                     many(n, "Filen har det gamle navnet igjen.", "{n} filer har de gamle navnene igjen."))
                    + (" " + many(lost, "1 fil finnes ikke lenger.", "{n} filer finnes ikke lenger.") if lost else ""))
        if c is self.client:
            self._give_names(c, {i for i, _old in undo}, work, told, lambda: self._names_back(c, undo, moving), moving)

    def _give_names(self, c, ids: set[str], work, told, undoing=None, moving: bool = False) -> None:
        """ids: the pictures it is about. told: what to say. undoing: this is an undo, and what to offer again if it fails."""
        played = self.viewer.let_go(ids)

        def after(renamed: bool) -> None:
            if c is not self.client:
                return
            if renamed and self._is_open(ids):  # its name is in the title and beside it
                self.viewer._show()
            elif played and self.viewer.asset:
                self.viewer.play_again({self.viewer.asset.id})
            if renamed:
                self.box.moved |= ids
                self._copied = True             # when the viewer is open, this waits until it is closed
                self.reload()

        def done(undo):
            after(True)
            self.toast(told(), None if undoing or not undo or c is not self.client else lambda: self._names_back(c, undo, moving))

        def failed(exc):
            halfway = isinstance(exc, Halfway)
            after(halfway)
            if halfway:
                self.find_pictures()            # tries to give back the last names as well
            still = ((tr("Filene ligger fortsatt i den nye mappen.") if undoing else tr("Ingen filer ble flyttet.")) if moving else
                     tr("Filene har fortsatt de nye navnene.") if undoing else tr("Ingen filer fikk nytt navn."))
            self.toast(str(exc) if halfway else f"{still} {explain(exc)}", undoing if c is self.client else None)
        self.tasks.run(work, done, failed)

    def slideshow(self) -> None:
        if not self.client or not self.box.view_data or not self.box.view_data.total:
            return
        self._play_from(self.viewer.pos if self.pages.currentWidget() is self.viewer else self.box.position())

    def _play_from(self, pos: tuple[int, int] | None) -> None:
        self.show_window = Slideshow(self.client, self.tasks, self.box, pos or (0, 0))
        self.show_window.start()

    def _show_memory(self, section: Section) -> None:
        """Slides from that year and on. Those skip videos, so a year with nothing else opens as one."""
        si = next(n for n, s in enumerate(self.box.view_data.sections) if s is section)
        first = next((i for i, a in enumerate(section.assets) if a.is_image), None)
        if first is not None:
            return self._play_from((si, first))
        self.box.go_to((si, 0))
        self._open_viewer()

    # ---- files in and out
    def _transfer(self, title: str, work, done, trash: bool = False, busy: str | None = None) -> None:
        """work(progress, cancel) runs in the background behind a dialog that can stop it.
        busy is "folder" when files land in a folder, or "write" when the pictures are worked on."""
        if trash:                                   # many files to the Recycle Bin: a bin where pictures fall, and what happens to them
            dlg = TrashDialog(title, self)
            dlg._hint = tr("Filene blir liggende i papirkurven, så du kan hente dem tilbake.")
        elif busy:                                 # the job has a little moving picture on top of the dialog
            dlg = JobDialog(title, folder=busy == "folder", parent=self)
        else:
            dlg = QProgressDialog(title, tr("Avbryt"), 0, 0, self)
            dlg.setMinimumDuration(0)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
        dlg._story = title
        Backdrop(dlg, lambda: self)
        dlg.setWindowTitle("ImmiCasa")
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumWidth(420)
        cancel = threading.Event()
        dlg.canceled.connect(lambda: cancel.set())      # not the method itself: Qt would let go of it on the worker's thread
        dlg.show()

        def finish(result):
            dlg.canceled.disconnect()
            dlg.close()
            dlg.deleteLater()
            done(result)

        def failed(exc):
            finish(None)
            self._failed(exc)
        self.tasks.run(lambda: work(lambda n, total, name, rate=0.0: self._progress.emit(dlg, n, total, name, rate), cancel),
                       finish, failed, quiet=True)

    def _part_done(self) -> float | None:
        """Of the work that is going on, for the taskbar. What the user is waiting for goes before what is done meanwhile."""
        dialog, n, total = self._moving
        if dialog is not None and isValid(dialog) and dialog.isVisible() and total:
            return n / total
        if self.uploads.left:
            files = self.uploads.files
            return (len(files) - self.uploads.left + sum(f.part for f in files if f.state == SENDING)) / len(files)
        for page in self.twins.values():
            if page.part is not None:
                return page.part
        if self.updates.state == UPDATE_FETCHING:
            return self._update_part
        for work in (self.recognition, self.seeing, self.reading):
            if work.state in (FETCHING, WORKING) and (work.state == FETCHING or work.facts["left"] or "again" in work.facts):
                return part_done(work)
        return None

    def _show_progress(self, dlg, n: float, total: int, name: str, rate: float = 0.0) -> None:
        self._moving = dlg, n, total
        if dlg.isVisible():
            dlg.setMaximum(total * STEPS)          # fine enough to move within one file
            dlg.setValue(round(n * STEPS))
            story = getattr(dlg, "_story", "")
            text = f"{story}<br>" if story else ""
            text += tr("{now} av {total}", now=int(n) + 1, total=total) + (f": {name}" if name else "")
            if rate > 0:
                text += f" · {speed(rate)}"        # how fast the bytes are coming, while a file is on its way
            if hint := getattr(dlg, "_hint", ""):
                text += f"<br><small>{hint}</small>"
            dlg.setLabelText(text)

    def _report(self, title: str, text: str, errors: list[str], notes: Sequence[str] = ()) -> None:
        """notes: about files that did not fail."""
        box = Message(QMessageBox.Icon.Warning if errors or notes else QMessageBox.Icon.Information, title, text,
                          QMessageBox.StandardButton.Ok, parent=self)
        if errors:
            box.setInformativeText(many(len(errors), "1 fil feilet.", "{n} filer feilet."))
        if errors or notes:
            box.setDetailedText("\n".join([*errors, *notes]))
        box.exec()
        box.deleteLater()

    def export(self, items: list[Asset] | None = None) -> None:
        ids, c = [a.id for a in items or self.tray()], self.client
        if not ids or not c:
            return
        shape = Shape()
        if any(a.is_image for a in items or self.tray()):       # videos are only copied
            dialog = ExportDialog(self, c, self.tasks, items or self.tray(), Shape.kept(self.conf["export"]))
            yes, shape = dialog.exec(), dialog.shape
            dialog.deleteLater()
            if not yes:
                return
            self.conf["export"] = asdict(shape)
            self._save_soon.start()
        folder = QFileDialog.getExistingDirectory(self, tr("Velg mappe for kopiene"))
        if folder:
            make, notes = Maker(c, shape) if shape.kind else None, []
            self._transfer(tr("Eksporterer …"), lambda p, x: transfer.export(c, ids, Path(folder), p, x, make, notes),
                           lambda r: r and self._report(tr("Eksport"), many(len(ids), "Lagret {done} av 1 fil i {folder}.", "Lagret {done} av {n} filer i {folder}.", done=r[0], folder=folder), r[1], notes), busy="folder")

    def _print_seen(self) -> None:
        """The open picture, or those that are chosen."""
        if self.pages.currentWidget() is not self.viewer:
            return self.print_pictures()
        if self.viewer.unsaved:
            return self.toast(tr("Lagre endringene først, så de kommer med på papiret."))
        if self.viewer.asset:
            self.print_pictures([self.viewer.asset])

    def print_pictures(self, items: list[Asset] | None = None) -> None:
        items, c = items or self.tray(), self.client
        found = [a for a in items if a.is_image]
        if not c or not items:
            return
        if not found:
            return self.toast(tr("Videoer kan ikke skrives ut."))
        dialog = printing.PrintDialog(self, self.tasks, [a.ratio for a in found], lambda n: render.decode(c.thumbnail(found[n].id, "preview")),
                                      printing.Layout.kept(self.conf["print"]))
        yes = dialog.exec()
        if yes:
            self._keep_print(dialog.layout_, dialog.layout_.each)
            poor: set[int] = set()

            def full(n, _cancel):
                image, small = printing.largest(c, found[n])
                if small:
                    poor.add(n)
                return image

            def shape(n: int) -> float:
                image = render.decode(c.thumbnail(found[n].id, "preview"))
                return image.width() / max(1, image.height())
            self._transfer(tr("Skriver ut …"), self._on_paper(dialog, full, shape), lambda r: self._was_printed(r, len(items) - len(found), len(poor)), busy="write")
        dialog.deleteLater()

    def _keep_print(self, layout: printing.Layout, each: int) -> None:
        self.conf["print"] = layout.stored | {"each": each}
        self._save_soon.start()

    @staticmethod
    def _on_paper(dialog: printing.PrintDialog, full, shape=None):
        printer, shapes, layout = dialog.printer, dialog.shapes, dialog.layout_
        name = Path(printer.outputFileName()).name or printer.printerName()

        def work(progress, cancel):
            try:
                return name, printing.printed(printer, shapes, layout, full, progress, cancel, shape), len(shapes), bool(printer.outputFileName())
            except InterruptedError:
                return None
        return work

    def _was_printed(self, result, videos: int = 0, poor: int = 0) -> None:
        """poor: how many in a collage that are not as sharp as they could have been."""
        if not result:
            return
        name, lost, count, saved = result
        text = tr("Ingen av bildene kunne skrives ut.") if lost == count else tr("Lagret som {name}.", name=name) if saved else tr("Sendt til {printer}.", printer=name)
        if 0 < lost < count:
            text += " " + tr("{pictures} kunne ikke hentes, og er ikke med.", pictures=pictures(lost))
        if poor:
            text += " " + tr("{pictures} er med i lav oppløsning.", pictures=pictures(poor))
        if videos:
            text += " " + many(videos, "1 video er ikke med.", "{n} videoer er ikke med.")
        self.toast(text)

    def drag_out(self) -> None:
        """The chosen pictures are pulled: copies of the files land where they are let go."""
        items, c, gone = self.tray(), self.client, 0
        if not items or not c or self._fetching:
            return
        if self.local:
            listed = [path for _i, path, _taken in c.listed([a.id for a in items])]
            # Asking about very many takes a while on a network drive, and Windows tells about those as well
            paths = [p for p in listed if os.path.exists(p)] if len(listed) <= config.DRAG_CHECKED else listed
            gone = len(items) - len(paths)
            if not paths:
                return self.toast(tr("Filene finnes ikke lenger."))
            data = dragging.at_hand(paths)
        else:
            data = dragging.Files(tr("bilde") + (".jpg" if items[0].is_image else ".mp4"), lambda: self._fetch_dropped(c, [a.id for a in items]))
        takes, shown = self.search.acceptDrops(), dragging.picture(self.box.grip(), len(items))
        self.search.setAcceptDrops(False)       # it would take the paths as words
        try:
            dragging.run(self.box, data, shown)
        finally:
            self.search.setAcceptDrops(takes)
        if gone:
            self.toast(many(gone, "1 fil finnes ikke lenger og ble ikke med.", "{n} filer finnes ikke lenger og ble ikke med."))

    def _fetch_dropped(self, c, ids: list[str]) -> list[Path]:
        """From Immich, when they have been let go. Whoever gets them waits for the answer, so this does not return before they are here."""
        loop, answer, notes = QEventLoop(), [], []
        ctypes.windll.user32.ReleaseCapture()   # Windows still has the mouse, and there is a button to press

        def done(result) -> None:
            answer.append(result)
            loop.quit()
        try:
            folder = dragging.new_folder()
        except OSError as exc:
            self._failed(exc)
            return []
        self._transfer(tr("Henter bildene …"), lambda p, x: transfer.export(c, ids, folder, p, x, None, notes), done, busy="folder")
        self._fetching = True                   # one at a time, also while a stopped one is on its way out
        if not answer:
            loop.exec()
        self._fetching = False
        got, errors = answer and answer[0] or (0, [])       # nothing at all when the app was closed meanwhile
        if got + len(errors) < len(ids) and not notes:      # stopped: then none of them
            return []
        if errors or notes:
            QTimer.singleShot(0, self, lambda: self._report(tr("Dra ut bilder"), many(len(ids), "Hentet {done} av 1 fil.", "Hentet {done} av {n} filer.", done=got), errors, notes))
        return sorted(folder.iterdir())

    def make_collage(self) -> None:
        items, c = [a for a in self.tray() if a.is_image], self.client
        if not c:
            return
        if len(items) < 2:
            return self.toast(tr("Velg minst to bilder til kollasjen."))
        if len(items) > config.COLLAGE_MOST:
            return self.toast(tr("En kollasj kan ha høyst {most} bilder.", most=config.COLLAGE_MOST))
        dialog = collage.CollageDialog(self, c, self.tasks, items, printing.Layout.kept(self.conf["print"]))
        yes, wall, what = dialog.exec(), dialog.wallpaper, (dialog.assets, dialog.shapes, dialog.names, dialog.look, dialog.back, dialog.images)
        if yes and (sheet := dialog.paper):
            self._keep_print(sheet.layout_, dialog.last.each)
            poor = 0

            def full(_n, cancel):
                nonlocal poor
                image, poor = collage.made(c, *what, None, cancel)
                return image

            self._transfer(tr("Skriver ut …"), self._on_paper(sheet, full), lambda r: self._was_printed(r, poor=poor), busy="write")
            dialog.deleteLater()
            return self.box.setFocus()
        dialog.deleteLater()
        self.box.setFocus()
        if not yes:
            return
        image, poor = None, 0

        def save(path: Path | None) -> None:
            if path is None:
                return

            def work(progress, cancel):
                nonlocal image, poor
                if image is None:
                    image, poor = collage.made(c, *what, progress, cancel)
                if image is None:
                    return None
                try:
                    collage.write(image, path)
                    if wall:
                        collage.set_wallpaper(path)
                except (OSError, ValueError) as exc:
                    return exc
                return True

            def done(result):
                if isinstance(result, Exception):
                    self._failed(result)
                    if not wall:                # it is made, so only the place has to be chosen again
                        save(where(path))
                elif result:
                    lacks = " " + tr("{pictures} er med i lav oppløsning.", pictures=pictures(poor)) if poor else ""
                    self.toast((tr("Kollasjen er bakgrunnsbilde på PC-en.") if wall else tr("Lagret «{name}» i {folder}.", name=path.name, folder=path.parent)) + lacks)
            self._transfer(tr("Lager kollasjen …"), work, done, busy="write")

        def where(start: Path) -> Path | None:
            name = QFileDialog.getSaveFileName(self, tr("Lagre kollasjen"), str(start), "JPG (*.jpg);;PNG (*.png)")[0]
            return Path(name) if name else None
        save(settings.data_dir() / "bakgrunn.jpg" if wall else
             where(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)) / (tr("Kollasj") + ".jpg")))

    def make_anim(self) -> None:
        """A GIF or MP4 where each picture stands still for a while, and the whole loops."""
        items, c = [a for a in self.tray() if a.is_image], self.client
        if not c:
            return
        if len(items) < 2:
            return self.toast(tr("Velg minst to bilder til filmen."))
        if len(items) > config.ANIM_MOST:
            return self.toast(tr("En film kan ha høyst {most} bilder.", most=config.ANIM_MOST))
        dialog = anim.AnimDialog(self, items, anim.Look.kept(self.conf["anim"]))
        yes, look = dialog.exec(), dialog.look
        dialog.deleteLater()
        if not yes:
            return self.box.setFocus()
        self.conf["anim"] = look.stored
        self._save_soon.start()
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation if not look.gif else QStandardPaths.StandardLocation.PicturesLocation)
        where = QFileDialog.getSaveFileName(self, tr("Lagre bildefilmen"), str(Path(folder) / (transfer.safe_name(tr("Bildefilm")) + (".mp4" if not look.gif else ".gif"))),
                                            "GIF (*.gif)" if look.gif else "MP4 (*.mp4)")[0]
        if not where:
            return self.box.setFocus()
        path = Path(where)

        def done(result) -> None:
            if result and result[0]:
                lacks = " " + tr("{pictures} er med i lav oppløsning.", pictures=pictures(result[1])) if result[1] else ""
                self.toast(tr("Lagret «{name}» i {folder}.", name=result[0].name, folder=path.parent) + lacks)
        self._transfer(tr("Lager filmen …"), lambda progress, cancel: anim.made(c, items, look, path, progress, cancel), done, busy="write")

    def show_person_with(self) -> None:
        """The person whose pictures these are gets the face in the chosen one."""
        c, whose, chosen = self.client, self._person_shown(), list(self.box.selected)
        if not whose or len(chosen) != 1:
            return
        name = next((p["name"] for p in self.viewer.people if p["id"] == whose), "")

        def done(_) -> None:
            if c is not self.client:
                return
            self.toast(tr("{name} vises nå med dette bildet.", name=name) if name else tr("Personen vises nå med dette bildet."))
            for wait in (0,) if c.is_local else FACE_CUT_MS:
                QTimer.singleShot(wait, self, lambda: c is self.client and self.thumbs.renew_face(whose))
        self._change(lambda: c.show_with(whose, chosen[0]), done, lambda _exc: None)

    def _film_this(self) -> None:
        ident = self._person_shown()
        if ident:
            self.make_face_film(ident, self._called(ident))

    def _person(self, ident: str) -> dict:
        """What is known about them, also when they are hidden."""
        return next((p for p in self.people.people if p["id"] == ident), {})

    def _called(self, ident: str, name: str = "") -> str:
        """name: when nobody has another one for them. It may be changed after the pictures were opened."""
        return self._person(ident).get("name") or name

    def _show_name(self) -> None:
        """Whose pictures these are, and what can be done with them from here."""
        ident, view = self._person_shown(), self.box.view_data
        if ident != self._editing:              # the field was about somebody else
            self.name_field.end(False)
        if ident and (name := self._called(ident)):
            view.title = name
            self.view_title.setText(name)
        self.view_title.offer("" if not ident else LOCKED if self.locked else tr("Klikk for å endre navnet") if self._called(ident) else tr("Klikk for å gi et navn"))
        self.b_person.setVisible(bool(ident) and self.name_field.isHidden())

    def _edit_name(self) -> None:
        """The name above the pictures was clicked."""
        ident = self._person_shown()
        if not ident:
            return
        name = self._called(ident)
        if self.locked or not name:             # someone new: with the likely ones first
            return self._name_person(ident, name)
        self._editing = ident
        self.view_title.hide()
        self.b_person.hide()
        self.name_field.begin(name, NAME_FIELD[0], min(NAME_FIELD[1], max(NAME_FIELD[0], self.view_title.sizeHint().width() + NAME_FIELD[2])))

    def _name_edited(self, inside: bool) -> None:
        self.view_title.show()
        self.b_person.setVisible(bool(self._person_shown()))
        if inside:
            self.box.setFocus()

    def _name_typed(self, new: str, enter: bool) -> None:
        ident, self._editing = self._editing, None
        name = self._called(ident) if ident else ""
        if ident and new and new != name:
            if not enter and self._namesake(ident, new):        # no question to somebody who is on the way to something else
                return self.toast(tr("«{name}» finnes fra før. Trykk Enter etter navnet for å slå dem sammen.", name=new))
            self._rename_person(ident, name, None, new)

    def _person_menu(self, at: QPoint) -> None:
        menu = Menu(self)
        self._person_choices(menu)
        menu.exec(at)
        menu.deleteLater()

    def _drop_menu(self, menu: Menu, button: Button) -> None:
        """The menu under its button with the right edges in line. The buttons sit at the right of the
        window, and a menu hanging from the left edge would run off the screen."""
        menu.adjustSize()
        menu.popup(button.mapToGlobal(QPoint(button.width() - menu.width(), button.height())))

    def _person_choices(self, menu: Menu) -> None:
        """The same as for a face among the people."""
        ident = self._person_shown()
        self.people._own_menu(menu, ident, self._called(ident), bool(self._person(ident).get("isHidden")))

    def _use_even(self, on: bool) -> None:
        self.b_even.setChecked(on)
        self.box.set_even(on)
        if self.conf["even"] != on:
            self.conf["even"] = on
            settings.save(self.conf)

    def _person_shown(self) -> str | None:
        """Whose pictures these are, whichever way the user came here. Hits among them are not all theirs."""
        view = self.box.view_data
        if self._on_hits():
            return None
        return self._now((view.filters or {}).get("personId")) if view else None

    def make_face_film(self, ident: str, name: str) -> None:
        c = self.client
        if not c:
            return
        dialog = facefilm.FaceFilmDialog(self, c, self.tasks, ident, name)
        yes, stills, look = dialog.exec(), dialog.stills, dialog.look
        dialog.deleteLater()
        if not yes:
            return
        start = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)) / (transfer.safe_name(name or tr("Ansiktsfilm")) + ".mp4")
        where = QFileDialog.getSaveFileName(self, tr("Lagre filmen"), str(start), "MP4 (*.mp4)")[0]
        if not where:
            return
        path = Path(where)

        def done(result) -> None:
            if result and result[0]:
                lacks = " " + tr("{pictures} er med i lav oppløsning.", pictures=pictures(result[1])) if result[1] else ""
                self.toast(tr("Lagret «{name}» i {folder}.", name=result[0].name, folder=path.parent) + lacks)
        self._transfer(tr("Lager filmen …"), lambda progress, cancel: facefilm.made(c, stills, look, path, progress, cancel), done, busy="write")

    def _may_upload(self) -> bool:
        if self._online and not self.conf["read_only"]:
            return True
        self.toast(tr("Skrivebeskyttet: klikk på hengelåsen for å laste opp bilder.") if self._online else
                   tr("Velg Immich øverst til venstre for å laste opp.") if self.local else tr("Koble til Immich først.")) if self.has_immich else None
        return False

    def _open_album(self) -> tuple[str, str] | None:
        return (self._spec[2], self._spec[1]) if self._spec and self._spec[0] == "album" else None

    def import_files(self) -> None:
        if self._may_upload():
            kinds = " ".join("*" + x for x in sorted(PICKED))
            files, _kind = QFileDialog.getOpenFileNames(self, tr("Velg bildene du vil laste opp"), "",
                                                        tr("Bilder og videoer ({kinds});;Alle filer (*)", kinds=kinds))
            self.send_files(files, self._open_album())

    def import_folder(self) -> None:
        if self._may_upload():
            folder = QFileDialog.getExistingDirectory(self, tr("Velg mappen du vil laste opp fra"))
            self.send_files([folder] if folder else [], self._open_album())

    def paper_scan(self) -> None:
        """Old paper photos on the scanner glass: choose the scanner and its settings, scan, find the
        pictures, straighten them and save each as its own file. Only copies are written; the scan
        itself is never changed. Batch follows batch until the wizard is closed."""
        dialog = paperscan.ScanDialog(self, None, paperscan.Look.kept(self.conf["scan"]))
        dialog.exec()
        saved, look = dialog.saved, dialog.look
        dialog.deleteLater()
        if not saved:
            return self.box.setFocus()
        self.conf["scan"] = look.stored
        self._save_soon.start()
        self.toast(many(saved, "1 kopi er lagret.", "{n} kopier er lagret."))

    def paste(self) -> None:
        paths = self._paths(QApplication.clipboard().mimeData())
        if paths and self._may_upload():
            self.send_files(paths, self._open_album())

    def send_files(self, paths: list[str], album: tuple[str, str] | None = None) -> None:
        """Single files are sent at once. A folder may hold thousands, so then the user is asked."""
        c = self.client
        if not paths or not self._may_upload():
            return

        def find():
            files = transfer.find_media(paths, c.media_types())
            return files, any(Path(p).is_dir() for p in paths)

        def found(result):
            files, folder = result
            if c is not self.client or not self._may_upload():
                return
            if not files:
                return self.toast(tr("Fant ingen bilder eller videoer som Immich støtter."))
            count = many(len(files), "Laste opp 1 fil?", "Laste opp {n} filer?")
            where = (tr("De lastes opp til Immich og legges i albumet «{album}».", album=album[1]) if album
                     else tr("De lastes opp til Immich."))
            if folder and not ask(self, count, where + " " + tr(
                                  "Filene på PC-en blir ikke endret, og bilder som finnes fra før lastes ikke opp på nytt."), tr("Last opp"), glyph="upload"):
                return
            if not folder and len(files) < len(set(paths)):
                self.toast(tr("{files} av filene er ikke bilder eller videoer som Immich støtter.", files=len(set(paths)) - len(files)))
            self.uploads.add(c, files, album)
        self.tasks.run(find, found, self._failed)

    @staticmethod
    def _paths(mime) -> list[str]:
        return [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] if mime and mime.hasUrls() else []

    def _album_at(self, pos) -> tuple[str, str] | None:
        """The album files dropped here should go in: the one under the mouse, or the one being shown."""
        spot = self.tree.viewport().mapFrom(self, pos)
        if self.tree.isVisible() and self.tree.viewport().rect().contains(spot):
            item = self.tree.itemAt(spot)
            spec = item.data(0, ROLE) if item else None
            return (spec[2], spec[1]) if spec and spec[0] == "album" else None
        return self._open_album()

    def dragEnterEvent(self, e) -> None:
        if e.source() is None and self._online and self._paths(e.mimeData()):     # not the ones that are pulled from here
            self._drag_over(e)

    def dragMoveEvent(self, e) -> None:
        self._drag_over(e)

    def _drag_over(self, e) -> None:
        e.setDropAction(Qt.DropAction.CopyAction)       # never "move": Utforsker would delete the files
        e.accept()
        album = self._album_at(e.position().toPoint())
        self._drop.setText(tr("Skrivebeskyttet. Klikk på hengelåsen først") if self.conf["read_only"] else
                           tr("Slipp for å legge bildene i «{album}»", album=album[1]) if album else tr("Slipp for å laste opp til Immich"))
        self._drop.setGeometry(self.width() // 2 - 260, self.height() // 2 - 70, 520, 140)
        self._drop.show()
        self._drop.raise_()

    def dragLeaveEvent(self, _e) -> None:
        self._drop.hide()

    def dropEvent(self, e) -> None:
        self._drop.hide()
        paths, album = self._paths(e.mimeData()), self._album_at(e.position().toPoint())
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        if self._may_upload():
            QTimer.singleShot(0, lambda: self.send_files(paths, album))      # Utforsker waits until this returns

    def _remember(self) -> None:
        """What is shown now becomes a step to go back to. Before anything about it changes."""
        if self._spec or self._make or self._on_way or self.box.view_data:
            self._trail.append(self._way_back())
            del self._trail[:-WAYS_BACK]

    def go_back(self) -> None:
        """The back button of the mouse: one step, as in a browser."""
        if self.pages.currentWidget() is self.viewer:
            self.viewer.go_back()
        elif self._back and self.middle.currentWidget() is self.library:
            self._back()
        elif self.map.leave and self.middle.currentWidget() is self.map:
            self.map.leave()
        elif self._trail:
            self._trail.pop()()

    def eventFilter(self, w, e) -> bool:
        if w is self.root and e.type() == QEvent.Type.Resize:
            self._place_tray()
        if w is self.bar and e.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._fit_head()
        if w is self.search and e.type() == QEvent.Type.FocusOut and e.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
            self._hits_used()
        return super().eventFilter(w, e)

    def _behind(self, area: QRect):
        return self.viewer.canvas.behind(area) if self.pages.currentWidget() is self.viewer else self._page().behind(area)

    def _glass_refresh(self) -> None:
        for w in (self.bar, self.tray_bar, self.side_glass, *self._floats):
            w.refresh()

    def _page(self) -> QWidget:
        """What the bars lie over."""
        return self.middle.currentWidget().wall if self.middle.currentWidget() is not self.library else self.box

    def _place_tray(self) -> int:
        """The tray lies over the lowest pictures. Gives the room it takes."""
        taken = 0
        if not self.tray_bar.isHidden():
            high = self.tray_bar.high(self.root.width())
            taken = high + EDGE
            self.tray_bar.place(QRect(EDGE, self.root.height() - taken, self.root.width() - 2 * EDGE, high))
            self.tray_bar.raise_()
        self.left.setContentsMargins(0, 0, 0, taken)
        self.beside.setContentsMargins(0, 0, 0, taken)
        for over in (self.over, self.people.over, self.map.over, *(page.over for page in self.twins.values())):
            if over.rest != taken:
                over.rest = taken
                over.arrange()
        return taken

    def _fit_head(self) -> None:
        """What gives way above the pictures when it is narrow: the words on the buttons, then the number, half the slider and
        the word for the colour, then the words in the boxes, then the buttons that are not the only way.
        The name of a person also gets the room of the face and of the button for choosing all. The title comes first."""
        room = self.bar.inside().width()
        if room <= 0:
            return
        holds = (self.view_title.sizeHint().width(), self.view_count.text(), self.b_back.isHidden(), bool(self._person_shown()), self.order.isHidden(),
                 self.kind.isHidden(), self._unordered, self.b_show.isHidden(),
                 self.b_missing.isHidden(), self.name_field.isHidden(), self.b_person.isHidden())
        if holds != self._holds:                # what was needed before says nothing about this
            self._holds = holds
            self._needs.clear()
        most = 5 if self._person_shown() else 4
        if self._tight > most:
            self._tighten(most)
        while self._tight < most and self._head_needs() > room:
            self._needs[self._tight] = self._head_needs()
            self._tighten(self._tight + 1)
        while self._tight and self._needs.get(self._tight - 1, 0) <= room:
            self._tighten(self._tight - 1)
            if self._head_needs() > room:       # the title has become longer since then
                self._needs[self._tight] = self._head_needs()
                self._tighten(self._tight + 1)
                break

    def _head_needs(self) -> int:
        title = self.view_title
        if title.isHidden():                    # the name is being changed
            return self.head.minimumSize().width() - self.name_field.minimumWidth() + self.name_field.maximumWidth()
        return self.head.minimumSize().width() - title.minimumSizeHint().width() + min(TITLE_ROOM, title.sizeHint().width())

    def _tighten(self, level: int) -> None:
        self._tight = level
        for b, text in ((self.b_show, tr("&Lysbilder")), (self.b_newest, tr("Til &nyeste")), (self.b_all, tr("&Velg alle"))):
            if bool(b.text()) != (level < 1):
                b.shorten("" if level else text)
        if bool(self.b_missing.text()) != (level < 3):         # what the user came for keeps its words the longest
            self.b_missing.shorten("" if level > 2 else tr("Last &opp de som mangler"))
        self.view_count.setVisible(level < (3 if "<a" in self.view_count.text() else 2))      # a way to more hits is kept longer
        self.zoom.setFixedWidth(120 if level < 2 else 60)
        self.head.setSpacing(10 if level < 2 else 6)
        self.colours.shorten(level >= 2)
        for box in (self.order, self.kind):
            box.shorten(level >= 3)
        self.b_newest.setHidden(self._unordered or level >= 4)       # the Home key does the same
        self.b_all.setHidden(level >= 5)        # and Ctrl+A
        self.portrait.setHidden(level >= 5 or not self._person_shown())
        self.head.invalidate()
        self._refresh_actions()

    def _take_colours(self) -> None:
        if glass.on():
            self._glow = self.people.list.glow = self.box.glow()
            self.side_glass.refresh()
            self.people.bar.refresh()

    def _place_uploads(self) -> None:
        under = UPLOAD_VIEWER if self.pages.currentWidget() is self.viewer else self._place_tray()
        box = self.uploads
        box.move(self.width() - box.width() - UPLOAD_EDGE, self.height() - box.height() - UPLOAD_EDGE - under)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if getattr(self, "search", None) is not None:      # the hint follows the field, so nothing is cut off
            self._fit_top()
        self._place_toast()
        self._fit_tray()
        self.activity.setGeometry(0, 0, self.width(), 3)
        self._place_uploads()

    def _fit_top(self) -> None:
        """Nothing in the row at the top may lie over anything else: the search field gives way when there is too little room."""
        tight = self.width() < TOP_TIGHT
        if tight == bool(self.b_update.text()):
            self.b_update.shorten("" if tight else tr("Ny &versjon"))
        self.top.setStretchFactor(self.works, 3 if self.works.minimumSizeHint().width() else 1)     # room for the words, when there are any
        rest = self.top.minimumSize().width() - self.search.minimumWidth()
        least = max(FIELD_LEAST, min(FIELD_USUAL, self.works.parentWidget().width() - rest))
        if least != self.search.minimumWidth():
            self.search.setMinimumWidth(least)
            QTimer.singleShot(0, self, self._set_hint)          # when it has got its new width
        self._set_hint()

    def _fit_tray(self) -> None:
        wide = self.width() >= self._tray_needs()
        if wide != bool(self.b_hold.text()):
            for b, text in self._tray_words.items():
                b.shorten(text if wide else "")
            self._refresh_actions()

    def _tray_needs(self) -> int:
        """How wide the window has to be for every button at the bottom to have its words. Measured, so it follows the language,
        the size of the text in Windows and the buttons there are."""
        gauge, upload = self._gauge, not self.b_upload.isHidden()
        gauge.ensurePolished()
        key = gauge.font().key(), upload
        if key not in self._tray_known:
            def wide(text: str) -> int:
                gauge.setText(text.replace("&", ""))             # no letter of its own, or Alt would have two to choose from
                return gauge.sizeHint().width()
            words = [max(wide(text), wide(tr("&Gjenopprett"))) if b is self.b_trash else wide(text)
                     for b, text in self._tray_words.items() if upload or b is not self.b_upload]
            lay = self.tray_bar.layout()
            edges = lay.contentsMargins()
            self._tray_known[key] = (sum(words) + self.b_clear.sizeHint().width() + edges.left() + edges.right() + lay.spacing() * lay.count()
                                     + self.strip.SIZE + self.count.minimumWidth() + TRAY_AIR)
        return self._tray_known[key]

    def _show_uploaded(self, ident: str, name: str) -> None:
        if self.local:
            return self.toast(tr("Velg Immich øverst til venstre for å se bildet."))
        c, asset = self.client, None
        if self.pages.currentWidget() is self.viewer:
            if not self.viewer.may_close(lambda: self._show_uploaded(ident, name)):
                return
            asset = self.viewer.asset
            self.viewer.stop()

        def shown(_view):
            self.box.go_to((0, 0))
            self._open_viewer()
        self._visit(name, lambda: one_view(c, name, ident), asset, shown)

    def _failed(self, exc: Exception) -> None:
        text = tr("Skrivebeskyttet: ingenting ble endret.") if isinstance(exc, ReadOnlyError) else tr("Noe gikk galt: {why}", why=explain(exc))
        self.toast(text)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._mouse.watch(self.windowHandle())
        paint_title_bar(self, theme().canvas)
        self.box.setFocus()

    def _close_again(self) -> None:
        self._quit_asked = True                 # about the uploads, before the picture was saved
        self.close()

    def closeEvent(self, e) -> None:
        asked, self._quit_asked = self._quit_asked, False
        if not asked:                           # or it goes on closing, after something was saved
            self.again, self._restart = self._restart, False
        e.ignore()
        if self.uploads.left and not asked and not ask(
                self, tr("Avslutte opplastingen?"), many(
                    self.uploads.left, "1 fil er ikke lastet opp ennå.", "{n} filer er ikke lastet opp ennå."), tr("Avslutt")):
            return
        if self.pages.currentWidget() is self.viewer and not self.viewer.may_close(self._close_again):
            return
        if self.viewer.busy(self._close_again):
            return self.toast(tr("Lagrer endringene. Appen lukkes når det er gjort."))
        self.twins[True].give_up()
        if self._comparing is not None:
            self._comparing.set()
        self.finder.stop(wait=2)
        self.counting.stop(wait=2)
        self._faces_soon.stop()
        self.recognition.stop()
        self.seeing.stop()
        self.reading.stop()
        if any([page.busy(self._close_again) for page in self.twins.values()]):
            return self.toast(tr("Rydder duplikater. Appen lukkes når det er gjort."))
        self.conf["cell"] = self.zoom.value()
        place = self.viewer.full.before if self.viewer.full.on else self.saveGeometry()
        if not self.alone:                      # that is where the library is
            self.conf["window"] = bytes(place.toBase64()).decode()
        self._when_open.clear()                 # no questions from a window that is gone
        self.updates.cancel()
        self.hide()                             # nobody has to look at it while the last ones finish
        self._connects += 1                     # and nothing more is opened
        if self.alone:
            self._pages_on.set()
        self._closing.set()                     # the rest of the words wait for the next time
        film.stop()
        try:
            self.updates.close(CLOSE_WAIT_MS)
            self._leave_locked()
            self.recognition.close()
            self.seeing.close()
            self.reading.close()
            self.sizes.set_client(None)
            self.uploads.abandon()
            self.uploads.tasks.pool.waitForDone(CLOSE_WAIT_MS)
            self.thumbs.halt()                  # or clearing them would go on
            idle = [tasks.pool.waitForDone(CLOSE_WAIT_MS) for tasks in (self.viewer.details, self.viewer.ahead._quiet, self.sizes.tasks,
                                                                        self.tasks)]       # the last: a change on its way must arrive
            settings.save(self.conf)
            self.viewer.stop()
            if self.relay:
                self.relay.close()
            idle.append(self.thumbs.stop())
            self.map.pieces.stop()
            self.atlas.close()
            if self.alone and self.client and self.client.is_loose and all(idle):      # or somebody reads it still, and `tidy` takes it
                self.client.end()
        finally:
            e.accept()                          # or the app would run on where nobody sees it
