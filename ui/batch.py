"""The same change to many pictures: how it looks on a few of them first, and then the work itself. New names too."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractSpinBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                               QSpinBox, QVBoxLayout, QWidget)

from core.language import many, tr, number
from core import config
from core.api import NoAnswer
from core.edits import Edits, original_size
from core.library import Asset, pictures
from core.problems import explain
from core.rename import Folders, Wish, plan, problem
from core.tone import Tone
from ui.glass import Dialog
from ui import render
from ui.dialogs import buttons
from ui.effects import EFFECTS
from ui.theme import Button, Check, Choice, Slider, font, signed, theme

AUTOS = ((tr("Ingen endring"), "", "close"), (tr("Forbedre"), "lucky", "enhance"), (tr("Autokontrast"), "contrast", "contrast"),
         (tr("Autofarge"), "colour", "colour"))
TURNS = {0: tr("Ingen"), 90: tr("90° mot høyre"), 180: tr("Opp ned"), 270: tr("90° mot venstre")}


@dataclass(frozen=True)
class Recipe:
    """What is done to each picture."""
    angle: int = 0
    tone: Tone = Tone()
    over: bool = True                           # on the pictures themselves, and not as copies


@dataclass(frozen=True)
class Turn:
    asset: Asset
    edits: list[dict]                           # what the picture had from before
    angle: int


@dataclass
class Result:
    done: list[Asset] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    untried: int = 0                                        # the server had stopped answering
    known: int = 0                                          # there was a copy just like it from before
    lacks: list[str] = field(default_factory=list)          # copies the album, star, date and caption did not follow, and why
    stills: int = 0                                         # animations that became a picture
    before: list[Turn] = field(default_factory=list)        # what undoes a turn in Immich
    over: list[render.Over] = field(default_factory=list)   # those that were saved over


class Room:
    """Lets pictures in as long as they are not too large together. One alone always gets in."""

    def __init__(self, most: int):
        self._most, self._used, self._change = most, 0, threading.Condition()

    @contextmanager
    def of(self, pixels: int):
        with self._change:
            self._change.wait_for(lambda: not self._used or self._used + pixels <= self._most)
            self._used += pixels
        try:
            yield
        finally:
            with self._change:
                self._used -= pixels
                self._change.notify_all()


def on_the_picture(client, recipe: Recipe) -> bool:
    """Immich keeps a turn on the picture itself, and it can be taken away again. Everything else becomes a new file."""
    return not client.is_local and recipe.over and recipe.tone == Tone()


def carry_out(client, assets: list[Asset], recipe: Recipe, progress, cancel) -> Result:
    result, kept_there, room = Result(), on_the_picture(client, recipe), Room(config.BATCH_PIXELS)
    names: dict[str, str] = {}
    away, silent = threading.Event(), 0         # the server has gone, and how many times in a row it has not answered

    over = lambda: cancel.is_set() or away.is_set()

    def one(asset: Asset):
        """The edits it had, and how it went with the copy. Nothing if it was not tried."""
        if over():
            return None
        info, before, size = _state(client, asset, names)
        if not all(size) and (kept_there or before):
            raise ValueError(tr("Immich vet ikke hvor stort bildet er ennå. Prøv igjen senere."))
        edits = Edits.from_api(before, *size).turned(recipe.angle)
        if kept_there:
            client.set_edits(asset.id, edits.to_api(*size))
            return before, None
        with room.of(size[0] * size[1]):
            if over():                          # it may have waited long
                return None
            return before, (render.save_over(client, info, edits, recipe.tone, show=False) if recipe.over else
                            render.save_copy(client, info, edits, recipe.tone))
    with ThreadPoolExecutor(config.BATCH_WORKERS) as pool:
        work = {pool.submit(one, a): a for a in assets}
        for n, job in enumerate(as_completed(work)):
            asset = work[job]
            try:
                found = job.result()
            except Exception as exc:            # one bad file must not stop the others
                result.errors.append(f"{names.get(asset.id) or day_of(asset)}: {explain(exc)}")
                silent = silent + 1 if isinstance(exc, NoAnswer) else 0
                if silent >= config.BATCH_GIVE_UP:
                    away.set()
            else:
                if found:
                    (before, copy), silent = found, 0
                    result.done.append(asset)
                    if kept_there:
                        result.before.append(Turn(asset, before, recipe.angle))
                    elif recipe.over:
                        result.over += [copy] if copy.new else []
                        result.lacks += [] if copy.new else [copy.text]
                    else:
                        result.known += copy.known
                        result.lacks += [f"{copy.name}: {copy.lacks}"] if copy.lacks else []
                        result.stills += not copy.known and names.get(asset.id, "").lower().endswith(".gif")
            progress(min(n + 1, len(assets) - 1), len(assets), "")
    if away.is_set() and not cancel.is_set():
        result.untried = len(assets) - len(result.done) - len(result.errors)
    return result


def _state(client, asset: Asset, names: dict[str, str]) -> tuple[dict, list[dict], tuple[int, int]]:
    """What the server knows about the picture now: everything, the edits, and the size without them."""
    info = client.asset(asset.id)
    names[asset.id] = info.get("originalFileName") or ""
    return info, client.edits(asset.id) if info.get("isEdited") else [], original_size(info)


def take_back(client, before: list[Turn], progress, cancel) -> Result:
    """result.before: those that are still turned, so that they can be taken back later."""
    result, names, silent = Result(), {}, 0
    for n, turn in enumerate(before):
        if cancel.is_set():
            result.before += before[n:]
            break
        progress(n, len(before), "")
        try:
            _info, now, size = _state(client, turn.asset, names)
            is_now, was = Edits.from_api(now, *size), Edits.from_api(turn.edits, *size)
            if is_now == was.turned(turn.angle):
                client.set_edits(turn.asset.id, turn.edits)
            elif is_now != was:                 # edited since: only the turn goes. If they are equal, it is gone already
                client.set_edits(turn.asset.id, is_now.turned(-turn.angle).to_api(*size))
            result.done.append(turn.asset)
            silent = 0
        except Exception as exc:
            result.errors.append(f"{names.get(turn.asset.id) or day_of(turn.asset)}: {explain(exc)}")
            result.before.append(turn)
            silent = silent + 1 if isinstance(exc, NoAnswer) else 0
            if silent >= config.BATCH_GIVE_UP:
                result.before += before[n + 1:]
                result.untried = len(before) - n - 1
                break
    return result


def day_of(asset: Asset) -> str:
    return tr("Bildet fra {when}", when=asset.taken[:16].replace('T', ' '))


def high(count: int) -> int:
    return QFontMetrics(font(14)).lineSpacing() * count + 2


def spread(items: list, most: int) -> list:
    """A few from all over the list."""
    if len(items) <= most:
        return items
    return [items[round(n * (len(items) - 1) / (most - 1))] for n in range(most)]


class Samples(QWidget):
    """Some of the pictures as they are, and below them as they will be."""

    def __init__(self, count: int):
        super().__init__()
        self.before: list[QPixmap | None] = [None] * count
        self.after: list[QPixmap | None] = [None] * count
        self.side = config.SAMPLE_SIDE
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(tr("Prøve på noen av bildene, før og etter"))

    def sizeHint(self) -> QSize:
        side, gap = self.side, config.SAMPLE_GAP
        return QSize(config.BATCH_WORDS + config.SAMPLES * (side + gap) - gap, 2 * side + gap)

    def paintEvent(self, _e) -> None:
        p, t, side, gap = QPainter(self), theme(), self.side, config.SAMPLE_GAP
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for row, (word, pictures) in enumerate(((tr("Før"), self.before), (tr("Etter"), self.after))):
            y = row * (side + gap)
            p.setPen(t.muted)
            p.drawText(QRectF(0, y, config.BATCH_WORDS, side), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, word)
            for n, pm in enumerate(pictures):
                box = QRectF(config.BATCH_WORDS + n * (side + gap), y, side, side)
                p.fillRect(box, t.hover)
                if pm is not None:
                    shown = QRectF(0, 0, pm.width(), pm.height())
                    part = min(side / pm.width(), side / pm.height())
                    shown.setSize(shown.size() * part)
                    shown.moveCenter(box.center())
                    p.drawPixmap(shown, pm, QRectF(pm.rect()))


class BatchDialog(Dialog):
    """The answer is in `recipe`."""

    def __init__(self, parent, client, tasks, assets: list[Asset], carried: tuple[str, Tone] | None = None):
        super().__init__(parent)
        self.client, self.recipe = client, Recipe()
        self.pictures = [a for a in assets if a.is_image]
        self._carried = carried
        videos, n = len(assets) - len(self.pictures), len(self.pictures)
        what = pictures(n)
        self.setWindowTitle(tr("Rediger {what}", what=what))
        title = QLabel(tr("Rediger {what}", what=what))
        title.setProperty("title", True)
        chosen = spread(self.pictures, config.SAMPLES)
        self.samples = Samples(len(chosen))
        self._raw: list[QImage | None] = [None] * len(chosen)

        self.b_left = Button("turn_left", tip=tr("Roter mot venstre"), slot=lambda: self._turn(-90))
        self.b_right = Button("turn", tip=tr("Roter mot høyre"), slot=lambda: self._turn(90))
        self.angle = QLabel(TURNS[0])
        self.angle.setProperty("muted", True)
        self.auto = Choice()
        for label, kind, _glyph in AUTOS:
            self.auto.addItem(label, kind)
        self.auto.set_glyphs(*(glyph for _l, _k, glyph in AUTOS))
        self.look = Choice()
        self.look.addItem(tr("Ingen effekt"), "")
        for kind, (label, _draw) in EFFECTS.items():
            self.look.addItem(label, kind)
        self.look.set_glyphs("close", *["brush"] * len(EFFECTS))
        self.look.setMaxVisibleItems(len(EFFECTS) + 1)
        self.strength = Slider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=100)
        self.percent = QLabel("100")
        self.percent.setProperty("muted", True)
        self.percent.setFixedWidth(28)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.use = Check("")
        if carried:
            name = self.use.fontMetrics().elidedText(carried[0], Qt.TextElideMode.ElideMiddle, config.CARRIED_WIDTH)
            self.use.setText(tr("&Bruk redigeringen kopiert fra «{name}»", name=name.replace('&', '&&')))
            self.use.setToolTip(carried[0])
        self.use.setVisible(bool(carried))
        self.where = Choice()
        self.where.addItem(many(n, "På bildet", "På bildene"), True)
        self.where.addItem(many(n, "Som ny kopi", "Som nye kopier"), False)
        self.where.set_glyphs("photos", "save_copy")
        self.when = False                       # the date was wanted instead: that has a dialog of its own
        self.b_when = signed(QPushButton(tr("En&dre dato …"), autoDefault=False), "year")
        self.b_when.clicked.connect(self._ask_when)
        self.note = QLabel("", wordWrap=True)
        self.note.setProperty("muted", True)
        self.note.setMinimumHeight(high(2))                    # so that nothing jumps
        self.note.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._skipped = many(videos, "1 video hoppes over.", "{n} videoer hoppes over.") if videos else ""
        self.ok, row = buttons(self, tr("&Lagre"))
        row.insertWidget(0, self.b_when)

        form = QGridLayout()
        form.setHorizontalSpacing(0)
        form.setColumnMinimumWidth(0, config.BATCH_WORDS)       # in line with the samples
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)
        turn = QHBoxLayout()
        turn.setSpacing(4)
        for w in (self.b_left, self.b_right, self.angle):
            turn.addWidget(w)
        turn.addStretch()
        much = QHBoxLayout()
        much.addWidget(self.strength, 1)
        much.addWidget(self.percent)
        for n, (label, part, buddy) in enumerate(((tr("Roter"), turn, None), (tr("L&ys og farge"), self.auto, self.auto),
                                                  (tr("&Effekt"), self.look, self.look), (tr("&Styrke"), much, self.strength),
                                                  (tr("Lag&res"), self.where, self.where))):
            words = QLabel(label)
            if buddy:                           # not the turning: Alt and a letter would turn at once
                words.setBuddy(buddy)
                buddy.setAccessibleName(label.replace("&", ""))
            form.addWidget(words, n, 0)
            form.addWidget(part, n, 1) if isinstance(part, QWidget) else form.addLayout(part, n, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*config.DIALOG_MARGINS)
        lay.setSpacing(16)
        for part in (title, self.samples, self.use, form, self.note, row):
            lay.addWidget(part) if isinstance(part, QWidget) else lay.addLayout(part)
        lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        self._due = QTimer(self, singleShot=True, interval=0)       # many slider steps, one drawing
        self._due.timeout.connect(self._draw)
        self.auto.currentIndexChanged.connect(self._changed)
        self.look.currentIndexChanged.connect(self._changed)
        self.where.currentIndexChanged.connect(self._changed)
        self.strength.valueChanged.connect(self._changed)
        self.use.toggled.connect(self._take_carried)
        for n, asset in enumerate(chosen):
            self._fetch(tasks, n, asset)
        if carried:
            self.use.setChecked(True)
        self._changed()
        short = self.sizeHint().height() + config.TITLE_BAR - self.screen().availableGeometry().height()
        if short > 0:                           # a low screen: smaller samples, so that the buttons are on it
            self.samples.side = max(config.SAMPLE_LEAST, self.samples.side - (short + 1) // 2)
            self.samples.updateGeometry()

    def _fetch(self, tasks, n: int, asset: Asset) -> None:
        side = round(config.SAMPLE * self.devicePixelRatioF())
        gone = []
        self.destroyed.connect(lambda: gone.append(True))

        def work():
            image = render.decode(self.client.thumbnail(asset.id, "thumbnail" if self.client.is_local else "preview"))
            return image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)

        def done(image):
            if gone or self.result():
                return
            self._raw[n] = image
            self.samples.before[n] = QPixmap.fromImage(image)
            if n == 0:
                self._show_looks(image)
            self._due.start()
        tasks.run(work, done, lambda _exc: None, quiet=True)        # a sample that is missing is no reason to stop

    def _show_looks(self, image: QImage) -> None:
        """Each effect in the list on the first of the pictures."""
        size = QSize(config.LOOK_ICON, config.LOOK_ICON * 3 // 4)
        small = image.scaled(size * 2, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        small = small.copy((small.width() - size.width() * 2) // 2, (small.height() - size.height() * 2) // 2,
                           size.width() * 2, size.height() * 2)
        self.look.glyphs = ()                   # these are pictures, and do not follow the theme
        self.look.setIconSize(QSize(size.width() + 4, size.height()))
        for i in range(self.look.count()):
            kind = self.look.itemData(i)
            drawn = render.toned(small, Tone(look=kind)) if kind else small
            pm = QPixmap((size.width() + 4) * 2, size.height() * 2)         # with some air before the words
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.drawImage(0, 0, drawn)
            p.end()
            pm.setDevicePixelRatio(2)
            self.look.setItemIcon(i, QIcon(pm))

    def _ask_when(self) -> None:
        self.when = True
        self.reject()

    def _turn(self, degrees: int) -> None:
        self.recipe = replace(self.recipe, angle=(self.recipe.angle + degrees) % 360)
        self._changed()

    def _take_carried(self, on: bool) -> None:
        tone = self._carried[1] if on else Tone()
        for w in (self.auto, self.look, self.strength):
            w.blockSignals(True)
        self.auto.setCurrentIndex(max(0, self.auto.findData(tone.auto)))
        self.look.setCurrentIndex(max(0, self.look.findData(tone.look)))
        self.strength.setValue(tone.strength)
        for w in (self.auto, self.look, self.strength):
            w.blockSignals(False)
        self._changed()

    def _changed(self) -> None:
        base = self._carried[1] if self.use.isChecked() else Tone()
        look = self.look.currentData()
        if look != base.look:                   # the colour belonged to another effect
            base = replace(base, tint="", spot=Tone().spot)
        self.recipe = replace(self.recipe, over=self.where.currentData(), tone=replace(base, auto=self.auto.currentData(), look=look, levels=None,
                                                        strength=self.strength.value() if look else 100))
        self.strength.setEnabled(bool(look))
        self.percent.setText(str(self.strength.value()) if look else "")
        self.angle.setText(TURNS[self.recipe.angle])
        for b in (self.b_left, self.b_right):
            b.setAccessibleDescription(tr("Valgt nå: {angle}", angle=TURNS[self.recipe.angle]))
        something, n = replace(self.recipe, over=True) != Recipe(), len(self.pictures)
        if not something:
            text, action = many(n, "Velg det som skal endres på bildet.", "Velg det som skal endres på alle bildene."), tr("&Lagre")
        elif on_the_picture(self.client, self.recipe):
            text = many(n, "Roteringen lagres på bildet i Immich. Originalfilen endres ikke, og du kan angre.",
                        "Roteringen lagres på bildene i Immich. Originalfilen endres ikke, og du kan angre.")
            action = tr("&Lagre roteringen")
        elif self.recipe.over:
            text = (many(n, "Originalen tas vare på, og kan hentes tilbake når du åpner bildet og trykker «Rediger».",
                         "Originalene tas vare på. Åpne et bilde og trykk «Rediger» for å hente originalen tilbake.") if self.client.is_local else
                    many(n, "Det nye bildet overtar album, stjerne og etiketter, og det gamle legges i papirkurven i Immich.",
                         "De nye bildene overtar album, stjerner og etiketter, og de gamle legges i papirkurven i Immich."))
            action = many(n, "&Lagre på bildet", "&Lagre på {n} bilder")
        else:
            place = tr("i samme mappe") if self.client.is_local else tr("i Immich")
            text = many(n, "Lagres som en ny kopi {place}. Originalen er urørt.", "Lagres som {n} nye kopier {place}. Originalene er urørt.", place=place)
            action = many(n, "&Lagre kopien", "&Lagre {n} kopier")
        self.note.setText(" ".join(x for x in (text, self._skipped) if x))
        self.ok.setText(action)
        self.ok.setEnabled(something and n > 0)
        self.b_when.setEnabled(not something)   # or what has been chosen would be lost
        self.b_when.setToolTip(tr("Lagre de andre endringene først") if something else "")
        self._due.start()

    def _draw(self) -> None:
        for n, image in enumerate(self._raw):
            if image is not None:
                turned = render.edited(image, Edits().turned(self.recipe.angle))
                self.samples.after[n] = QPixmap.fromImage(render.toned(turned, render.measured(self.recipe.tone, turned)))
        self.samples.update()


class RenameDialog(Dialog):
    """New names for files on this PC. files: (path, taken), in the order they get their numbers. folders: what there is
    beside them. The answer is in `wish`."""

    def __init__(self, parent, files: list[tuple[str, str]], folders: Folders | None = None):
        super().__init__(parent)
        self.files, self.wish = files, Wish()
        self._folders = folders or Folders([p for p, _taken in files])
        one = len(files) == 1
        self.setWindowTitle(tr("Gi nytt navn"))
        title = QLabel(many(1 if one else len(files), "Gi nytt navn", "Gi {n} filer nytt navn"))
        title.setProperty("title", True)
        self.name = QLineEdit(Path(files[0][0]).stem if one else "", placeholderText=tr("Skriv et navn, for eksempel Sommerferie"))
        self.name.setAccessibleName(tr("Navn"))
        self.name.setMinimumWidth(config.RENAME_WIDTH)
        self.name.selectAll()
        self.date = Check(tr("Sett &datoen bildet ble tatt foran"))
        self.first = QSpinBox(minimum=1, maximum=99_999, value=1)
        self.first.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)       # the arrow keys and the wheel do it
        words = QLabel(tr("Første &nummer"))
        words.setBuddy(self.first)
        words.setVisible(not one)
        self.first.setVisible(not one)
        count = QHBoxLayout()
        count.setSpacing(10)
        count.addWidget(words)
        count.addWidget(self.first)
        count.addStretch()
        self.preview = QLabel("")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignTop)
        lines = min(len(files), config.NAMES_SHOWN) + (len(files) > config.NAMES_SHOWN)
        self.preview.setMinimumHeight(high(lines))
        note = tr("Navnet på selve filen endres. Du kan angre med Ctrl+Z.")
        self.note = QLabel(note if one else tr("Nummereres etter når bildene er tatt. ") + note, wordWrap=True)
        self.note.setProperty("muted", True)
        self.ok, row = buttons(self, tr("&Gi nytt navn"), "edit")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*config.DIALOG_MARGINS)
        lay.setSpacing(14)
        lay.addWidget(title)
        lay.addWidget(self.name)
        lay.addWidget(self.date)
        if not one:
            lay.addLayout(count)
        lay.addWidget(self.preview)
        lay.addWidget(self.note)
        lay.addLayout(row)
        self.name.textChanged.connect(self._changed)
        self.date.toggled.connect(self._changed)
        self.first.valueChanged.connect(self._changed)
        self._changed()

    def _changed(self) -> None:
        self.wish = Wish(self.name.text(), self.date.isChecked(), self.first.value())
        wrong = problem(self.name.text().strip(), not self.wish.date)
        nothing = not self.name.text().strip() and not self.wish.date
        self.ok.setEnabled(not wrong and not nothing)
        if wrong:
            return self.preview.setText(wrong)
        if nothing:
            return self.preview.setText(tr("Skriv et navn, eller velg datoen."))
        few = plan(self.files[:config.NAMES_SHOWN], self.wish, self._folders)
        if len(few) == len(self.files) and all(a == b for a, b in few):
            self.ok.setEnabled(False)           # they are called that already
        fits = self.preview.fontMetrics()
        lines = [f"{fits.elidedText(Path(a).name, Qt.TextElideMode.ElideMiddle, config.RENAME_WIDTH // 2 - 20)}  →  "
                 f"{fits.elidedText(Path(b).name, Qt.TextElideMode.ElideMiddle, config.RENAME_WIDTH // 2 - 20)}" for a, b in few]
        more = len(self.files) - len(few)
        self.preview.setText("\n".join(lines + ([tr("og {n} til", n=number(more))] if more else [])))
