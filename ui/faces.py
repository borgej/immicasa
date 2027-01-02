"""Finding faces in the pictures on the PC, and knowing them again. The work is done in another process (core/engine.py); this
feeds it, writes down what it finds, and says how far it has come."""

from __future__ import annotations

import os
import shutil
import threading
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from core import parts, settings
from core.catalog import cut_off
from core.config import (DIALOG_MARGINS, COLOUR_TELL_S, WORK_BUTTON, WORK_SPACE, FACE_AGAIN, FACE_AHEAD, FACE_AIR, FACE_ASKED, FACE_FILM_GAP_S, FACE_FILM_MOST, FACE_FILM_PART, FACE_HINT, FACE_HINTS, FACE_KEPT_SIDE, FACE_SIDE, FACE_SMALL, FACE_SORT_EVERY, FACE_SURE,
                         FACE_TRY, THUMB_QUALITY, VIDEOS)
from core.engine import Broken, Engine, Stopped
from core.faces import likeness
from core.language import many, number, tr
from core.library import file_size, pictures
from core.people import key
from core.scanner import IN_CLOUD
from ui import film, shell
from ui.colour_bar import _give_way
from ui.dialogs import buttons
from ui.folders import ActivityLine, ShortLabel
from ui.glass import Dialog
from ui.render import unpacked
from ui.theme import Button, Check, font, icon, theme
from ui.workicon import WorkIcon

OFF, FETCHING, WORKING, ASKING, PAUSED, DONE = "off", "fetching", "working", "asking", "paused", "done"
WAITING = "waiting"                             # for the other one to be done
CRASHES = 5                                     # so many times the other process may go away before we stop


def pixels_of(image: QImage) -> tuple[bytes, int, int]:
    """Red, green and blue for each pixel, without anything between the lines."""
    if max(image.width(), image.height()) > FACE_SIDE * 1.5:
        image = image.scaled(FACE_SIDE, FACE_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    wide, high, line = image.width(), image.height(), image.bytesPerLine()
    data = bytes(image.constBits())
    if line != wide * 3:
        data = b"".join(data[y * line:y * line + wide * 3] for y in range(high))
    return data, wide, high


def with_air(image: QImage) -> QImage:
    """A face that fills the whole picture is not found."""
    side = round(max(image.width(), image.height()) * (1 + 2 * FACE_AIR))
    out = QImage(side, side, QImage.Format.Format_RGB32)
    out.fill(Qt.GlobalColor.gray)
    p = QPainter(out)
    p.drawImage((side - image.width()) // 2, (side - image.height()) // 2, image)
    p.end()
    return out


def pixels(path: str) -> tuple[bytes, int, int] | None:
    """None when nobody can draw it."""
    image = shell.drawn(path, FACE_SIDE)
    return None if image.isNull() else pixels_of(image)


def moments(length: int, every: int = FACE_FILM_GAP_S, most: int = FACE_FILM_MOST) -> list[int]:
    """Where to look in a video of this length, in ms."""
    gap = max(every * 1000, length / most)
    return [round(gap * (n + .5)) for n in range(int(length / gap))] or [length // 2]


def along(path: str, every: int, most: int, cancel):
    """The pictures at those moments, as (ms, picture), a few at a time. Only the first one, at 0, when it cannot be moved about in."""
    places: list[int] = []
    done = 0

    def which(length: int) -> list[int]:
        places[:] = places or moments(length, every, most)
        return places[done:done + FACE_FILM_PART]
    while not cancel.is_set() and (not places or done < len(places)):
        there = film.pictures_at(path, which)
        if not there or done and there[0][0] == 0:              # it cannot be read, or not further than this
            return
        done += FACE_FILM_PART
        for at, image in there:
            if cancel.is_set():
                return
            yield at, image
        if there[0][0] == 0:
            return


def bring(folder: Path, wanted: tuple, mark: str, cancel, say) -> bool:
    """What is needed, from the net. say(bytes so far), now and then. False if it was cancelled."""
    folder.mkdir(parents=True, exist_ok=True)
    needs = parts.room(parts.missing(folder, wanted))
    if shutil.disk_usage(folder).free < needs:
        raise ValueError(tr("Det er ikke nok plass på disken. Det trengs {size}.", size=file_size(needs)))
    told = 0.0

    def tell(n: int) -> None:
        nonlocal told
        if time.monotonic() - told > 0.2:
            told = time.monotonic()
            say(n)
    try:
        return parts.fetch(folder, tell, cancel.is_set, parts=wanted, mark=mark)
    except parts.Damaged as exc:
        raise ValueError(tr("Nedlastingen ble skadet på veien. Prøv en gang til.")) from exc


class Recognition(QObject):
    """All of it, as the window sees it."""
    changed = Signal()                          # `state` or `facts`
    found = Signal()                            # there are more persons, or more pictures of them
    failed = Signal(object)                     # why it stopped
    _said = Signal(object, str, object)

    def __init__(self, conf: dict, parent=None):
        super().__init__(parent)
        self.conf, self.folder = conf, settings.data_dir() / "faces"
        self.state, self.facts, self.fetched = OFF, {"left": 0, "seen": 0, "faces": 0, "loose": 0}, 0
        self.engine: Engine | None = None
        self.size = 0                           # of all that is being fetched
        self._catalog = self._friends = None
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._age, self._keeping = 0, threading.Lock()         # goes up when everything is to be looked at again
        self._again = False                     # someone got a name: strangers may be known now
        self._late = self._met = False
        self._said.connect(self._pass_on)

    @property
    def model(self) -> str:
        return self.conf["faces_model"] if self.conf["faces_model"] in parts.MODELS else parts.USUAL

    @property
    def same(self) -> float:
        """How alike two faces must be to be the same person."""
        return self.conf["faces_same"] - parts.LOWER.get(self.model, 0)

    @property
    def wanted(self) -> tuple:
        return parts.of(self.model)

    @property
    def ready(self) -> bool:
        return parts.ready(self.folder, parts.stamp(self.model))

    def another_model(self) -> None:
        """It was chosen in the settings. The names stay, and every picture is looked through with the new one."""
        self._end(False)
        self._met = False
        self.start(self._catalog, self._friends)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._cancel.is_set())

    def _keep(self, **values) -> None:
        self.conf.update(values)
        settings.save(self.conf)

    def _now(self, state: str) -> None:
        self.state = state
        self.changed.emit()

    # ---- what the user does
    def turn_on(self) -> None:
        self._keep(faces="try" if self.conf["faces"] != "on" else "on", faces_paused=False, faces_after="")
        self.start(self._catalog, self._friends)

    def turn_off(self, remove: bool) -> None:
        """The names, and who is in which picture, stay."""
        self._keep(faces="", faces_paused=False, faces_after="")
        self._end(remove)
        self._now(OFF)

    def _end(self, remove: bool) -> None:
        self.stop()
        before, engine, self.engine = self._thread, self.engine, None

        def end() -> None:
            if engine:
                engine.close()
            if before:
                before.join()                   # it may be unpacking what is to be removed
            if remove:
                parts.remove(self.folder)
        self._thread = threading.Thread(target=end, daemon=True)        # the next start waits for it
        self._thread.start()

    def go_on(self) -> None:
        """All of the pictures, or on with it after a pause."""
        self._keep(faces="on" if self.state == ASKING else self.conf["faces"], faces_paused=False, faces_after="")
        self.start(self._catalog, self._friends)

    def pause(self, after: str = "") -> None:
        """after: "content" or "text", when it goes on by itself as soon as that is done."""
        self._keep(faces_paused=True, faces_after=after)
        self.stop()
        self._now(PAUSED)

    def named(self) -> None:
        self._again = True
        self.start(self._catalog, self._friends)

    # ---- the work
    def renew(self, catalog) -> None:
        """Look at everything once more. Not on the GUI thread. What is being looked at now with the old settings does not count."""
        with self._keeping:
            self._age += 1
        catalog.renew_faces()

    def compare_again(self) -> None:
        """What counts as the same person has changed."""
        self._again = True

    def start(self, catalog, friends=None) -> None:
        """friends() gives the client for Immich, or None. Does nothing unless the user has turned it on."""
        self._catalog, self._friends = catalog, friends
        if catalog is None or self.running:
            self._late = self.running           # it may be past looking for more pictures
            return
        self._late = False
        if not self.conf["faces"]:
            return self._now(OFF)
        if self.conf["faces_paused"]:
            return self._now(PAUSED)
        before, cancel = self._thread, threading.Event()
        self._cancel = cancel
        self._now(WORKING if self.ready else FETCHING)

        def work() -> None:
            try:
                if before:
                    before.join()               # the one that was stopped may be in the middle of a picture
                if not self.ready and not self._fetch(cancel):
                    return
                self._say(cancel, "over", self._look_through(cancel, catalog, friends))
            except Exception as exc:
                self._say(cancel, "failed", exc)
            finally:
                catalog.leave()
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def stop(self, wait: float = 0) -> None:
        self._cancel.set()
        if wait and self._thread:
            self._thread.join(wait)

    def close(self) -> None:
        self.stop()
        if self.engine:
            self.engine.close()
        if self._thread:
            self._thread.join(2)

    def _say(self, cancel, what: str, value) -> None:
        try:
            self._said.emit(cancel, what, value)
        except RuntimeError:                    # the window closed meanwhile
            pass

    def _pass_on(self, cancel, what: str, value) -> None:
        if cancel is not self._cancel or cancel.is_set():
            return
        if what == "fetched":
            self.fetched = value
            self.changed.emit()
        elif what == "facts":
            self.facts = value
            self._now(WORKING)
        elif what == "found":
            self.found.emit()
        elif what == "over":
            cancel.set()
            if value == DONE and self.conf["faces"] == "try":
                self._keep(faces="on")
            self._now(value)
            if self._again or self._late and value == DONE:
                self.start(self._catalog, self._friends)
        else:
            cancel.set()
            self._keep(faces_paused=True, faces_after="")        # not again and again: the user presses when it can be tried
            self._now(PAUSED)
            self.failed.emit(value)

    def _fetch(self, cancel) -> bool:
        self.size = parts.size(parts.missing(self.folder, self.wanted))
        return bring(self.folder, self.wanted, parts.stamp(self.model), cancel, lambda n: self._say(cancel, "fetched", n))

    def _running_engine(self) -> Engine:
        if self.engine is None:
            self.engine = Engine(self.folder, self.folder / parts.LIBRARIES)
        return self.engine

    def _look_through(self, cancel, catalog, friends) -> str:
        """How it ended: DONE, or ASKING when the user is to say whether to go on."""
        self._say(cancel, "facts", catalog.face_facts())        # the next steps may take a while
        engine = self._running_engine()
        engine.ask("ready")                     # if that fails, no picture is to blame
        if catalog.printed_by(self.model):
            self._print_again(cancel, engine, catalog)
        if friends and not self._met:
            self._meet(cancel, engine, catalog, friends)
        passed: set[str] = set()                # pictures that could not be opened now
        away: set[str] = set()                  # and folders that are not there
        crashed: Counter = Counter()
        trying, seen = self.conf["faces"] == "try", catalog.face_facts()["seen"]
        told, new, next_sort = 0.0, 0, FACE_SORT_EVERY

        def draw(row):
            """The pixels, None for one nobody can draw, or False when it could not be opened now."""
            path = ""
            try:
                if cancel.is_set():
                    return False
                path = catalog.path(row[0])
                if any(path.startswith(f.rstrip("\\") + "\\") for f in list(away)) or os.stat(path).st_file_attributes & IN_CLOUD:
                    return False
                return path if Path(path).suffix.lower() in VIDEOS else pixels(path)
            except Exception:                   # not only OSError: it may have left the library
                if path and (folder := cut_off(path)):
                    away.add(folder)
                return False
        with ThreadPoolExecutor(2, thread_name_prefix="faces", initializer=_give_way) as pool:
            # Once more when the list is empty: new pictures may have been found meanwhile
            while not cancel.is_set() and (rows := deque(r for r in catalog.without_faces() if r[0] not in passed)):
                waiting: deque = deque()        # the next ones are drawn while this one is looked at
                while (rows or waiting) and not cancel.is_set() and not (trying and seen + new >= FACE_TRY):
                    while rows and len(waiting) < FACE_AHEAD:
                        row = rows.popleft()
                        waiting.append((row, pool.submit(draw, row)))
                    row, drawn = waiting.popleft()
                    data = drawn.result()
                    if data is False:
                        passed.add(row[0])
                        continue
                    conf, age = self.conf | {"faces_same": self.same}, self._age      # they may be changed meanwhile
                    try:
                        faces = (self._in_video(cancel, engine, data, conf) if isinstance(data, str) else
                                 engine.ask("look", *data, conf["faces_sure"], conf["faces_small"]) if data else [])
                        if cancel.is_set():
                            break
                    except Stopped:
                        if cancel.is_set():
                            break
                        crashed[row[0]] += 1
                        if crashed.total() >= CRASHES:
                            raise
                        if crashed[row[0]] < 2:
                            rows.append(row)    # another chance
                            continue
                        faces = []
                    except (ValueError, OSError):    # it is not there now, or too much for the memory
                        passed.add(row[0])
                        continue
                    with self._keeping:
                        if late := age != self._age:
                            rows.append(row)
                        else:
                            catalog.set_faces(*row, faces)
                    if late:
                        continue
                    new += 1
                    if time.monotonic() - told > COLOUR_TELL_S:
                        told = time.monotonic()
                        self._say(cancel, "facts", catalog.face_facts())
                    if new >= next_sort:
                        next_sort = new * 2     # each time takes longer, and there is less news
                        self._sort(cancel, engine, catalog)
                if trying and seen + new >= FACE_TRY:
                    break
        if cancel.is_set():
            return PAUSED
        self._sort(cancel, engine, catalog)
        if not cancel.is_set() and catalog.once_in_videos():
            self._say(cancel, "found", None)
        facts = catalog.face_facts()
        self._say(cancel, "facts", facts)
        return ASKING if trying and facts["left"] > len(passed) else DONE

    def _print_again(self, cancel, engine: Engine, catalog) -> None:
        """Another model: those who have a name must be known to it before the pictures are looked through."""
        faces, facts, told = catalog.without_print(FACE_AGAIN), catalog.face_facts(), 0.0

        def draw(file: str, at: int | None):
            """None: it is not there now, or nobody can draw it. The others will do."""
            try:
                path = catalog.path(file)
                if cancel.is_set() or os.stat(path).st_file_attributes & IN_CLOUD:
                    return None
                if at is None:
                    return pixels(path)
                there = film.pictures_at(path, lambda _length: [at])
                return pixels_of(there[0][1]) if there else None
            except Exception:
                return None
        pictures = deque(dict.fromkeys((file, at) for _face, file, _box, at in faces))
        with ThreadPoolExecutor(2, thread_name_prefix="faces", initializer=_give_way) as pool:
            ahead: deque = deque()              # drawn while the one before is read
            shown, data = None, None
            for n, (face, file, box, at) in enumerate(faces):
                if time.monotonic() - told > COLOUR_TELL_S:
                    told = time.monotonic()
                    self._say(cancel, "facts", facts | {"again": (n, len(faces))})
                if shown != (file, at):
                    while pictures and len(ahead) < FACE_AHEAD:
                        ahead.append(pool.submit(draw, *pictures.popleft()))
                    shown, data = (file, at), ahead.popleft().result()
                if cancel.is_set():
                    return
                try:
                    if data and (print_ := engine.ask("read", *data, box)):
                        catalog.set_print(face, print_)
                except (Stopped, Broken):
                    raise
                except Exception:               # the others will do
                    continue
        catalog.all_printed()
        self._say(cancel, "facts", catalog.face_facts())

    @staticmethod
    def _in_video(cancel, engine: Engine, path: str, conf: dict) -> list[tuple]:
        """Everyone who is in it, once each, from where they are seen best."""
        found: list[tuple] = []
        clear = lambda f: f[1] * (f[0][2] - f[0][0]) * (f[0][3] - f[0][1])
        for at, image in along(path, conf["faces_film_every"], conf["faces_film_most"], cancel):
            for place, sure, print_ in engine.ask("look", *pixels_of(image), conf["faces_film_sure"], conf["faces_film_small"]):
                new = place, sure, print_, at
                same = max(range(len(found)), key=lambda n: likeness(print_, found[n][2]), default=None)
                if same is None or likeness(print_, found[same][2]) < conf["faces_same"]:
                    found.append(new)
                elif clear(new) > clear(found[same]):
                    found[same] = new
        return found

    def _sort(self, cancel, engine: Engine, catalog) -> None:
        """Faces like somebody known get the same person, and those that are like each other become a new one."""
        again, self._again = self._again, False
        loose, fresh, known = catalog.to_sort()
        if not loose or not (fresh or again) or cancel.is_set():
            return
        try:
            asked = loose if again else loose[:fresh]
            which, much = engine.ask("nearest", b"".join(p for _i, p in asked), b"".join(p for _i, p in known))
            belong = {face: known[w][0] for (face, _p), w, m in zip(asked, which, much) if m >= self.same}
            rest = [(n, face, p) for n, (face, p) in enumerate(loose) if face not in belong]
            alike = engine.ask("groups", b"".join(p for _n, _f, p in rest), sum(n < fresh for n, _f, _p in rest), self.same, self.conf["faces_group"])
        except Stopped:
            self._again = again
            raise
        catalog.set_sorted([f for f, _p in loose[:fresh]], belong, [[rest[i][1] for i in g] for g in alike])
        if belong or alike:
            self._say(cancel, "found", None)

    def _meet(self, cancel, engine: Engine, catalog, friends) -> None:
        """Those who have a name in Immich are known here too, by the face Immich shows. Only read from the server."""
        client = None
        try:
            client = friends()
            if client is None:
                return
            known, met = [p for p in client.people() if p["name"]], catalog.met()
            pictured, news = catalog.pictured(), False
            for p in known:
                if cancel.is_set():
                    return
                face = picture = None
                if p["id"] not in met or p["id"] not in pictured:
                    image = unpacked(client.person_thumbnail(p["id"]))
                    if not image.isNull():
                        picture = shell.packed(image.scaled(FACE_KEPT_SIDE, FACE_KEPT_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                                                            Qt.TransformationMode.SmoothTransformation), "JPG", THUMB_QUALITY)
                        news = news or p["id"] not in pictured
                        face = next(iter(self._in_portrait(engine, image)), None) if p["id"] not in met else None
                catalog.meet([(p["id"], p["name"], face, picture)])
                self._again = self._again or face is not None
            self._met = True
            if self._know_strangers(engine, catalog) or news:       # each time: the app may have been closed before it was done
                self._say(cancel, "found", None)
        except Stopped:
            raise
        except Exception:                       # the server is not there: another time
            pass
        finally:
            if client:
                client.close()

    def _know_strangers(self, engine: Engine, catalog) -> bool:
        """Those who were gathered before anyone knew them: somebody, when most of their faces are like the same one."""
        faces, names = catalog.strangers(), {p["id"] for p in catalog.everyone()}
        known = [k for k in catalog.known_faces() if k[0] in names]
        if not faces or not known:
            return False
        which, much = engine.ask("nearest", b"".join(p for _i, p in faces), b"".join(p for _i, p in known))
        votes: dict[str, Counter] = {}
        for (stranger, _p), w, m in zip(faces, which, much):
            votes.setdefault(stranger, Counter())[known[w][0] if m >= self.same else ""] += 1
        best = {s: v.most_common(1)[0] for s, v in votes.items()}
        return catalog.join_strangers({s: who for s, (who, n) in best.items() if who and n * 2 > votes[s].total()})

    # ---- who can this be?
    def hint(self, catalog, image: QImage, box: QRectF, but: str = "") -> tuple[bytes | None, list[tuple[str, bool]]]:
        """The print of the face in the frame, and everyone with a name in the library on the PC, the most alike first, as
        (name, whether it may well be them). but: the name it has now, when that is wrong. Not on the GUI thread."""
        if not self._knows(catalog):
            return None, []
        print_ = self._running_engine().ask("read", *pixels_of(image), (box.left(), box.top(), box.right(), box.bottom()))
        return print_, self._alike(catalog, [print_], but) if print_ else []

    def hint_person(self, catalog, ident: str, client=None) -> list[tuple[str, bool]]:
        """The same for someone who is gathered, but has no name. client: where they are, when it is in Immich. Only read from there."""
        if not self._knows(catalog):
            return []
        if client is None:
            return self._alike(catalog, [p for _i, p in catalog.known_faces(ident)][:FACE_ASKED])
        image = unpacked(client.person_thumbnail(ident))
        return self._alike(catalog, self._in_portrait(self._running_engine(), image))

    def _knows(self, catalog) -> bool:
        return bool(self.conf["faces"] and self.ready and catalog is not None)

    @staticmethod
    def _in_portrait(engine: Engine, image: QImage) -> list[bytes]:
        """The print of the one a picture from Immich is of, if there is a face to be seen."""
        seen = [] if image.isNull() else engine.ask("look", *pixels_of(with_air(image)), FACE_SURE, FACE_SMALL)
        return [max(seen, key=lambda f: f[0][2] - f[0][0])[2]] if seen else []

    def _alike(self, catalog, prints: list[bytes], but: str = "") -> list[tuple[str, bool]]:
        names = {p["id"]: p["name"] for p in catalog.everyone() if not p["isHidden"] and (not but or key(p["name"]) != key(but))}
        known = [k for k in catalog.known_faces() if k[0] in names]
        if not known or not prints:
            return []
        best: dict[str, float] = {}
        for (person, _p), much in zip(known, self._running_engine().ask("nearest", b"".join(p for _i, p in known), b"".join(prints))[1]):
            best[person] = max(much, best.get(person, -1.0))
        least = FACE_HINT - parts.LOWER.get(self.model, 0)
        return [(names[p], n < FACE_HINTS and best[p] >= least) for n, p in enumerate(sorted(best, key=lambda p: -best[p]))]


def words(r: Recognition) -> tuple[str, str]:
    """What is going on, and how far it has come."""
    left, seen = r.facts["left"], r.facts["seen"]
    if r.state == FETCHING:
        return tr("Laster ned ansiktssøk"), tr("{part} av {all}", part=file_size(r.fetched), all=file_size(r.size))
    if r.state == WORKING and "again" in r.facts:
        n, every = r.facts["again"]
        return tr("Gjør klar den nye modellen"), tr("{seen} av {all}", seen=number(n), all=many(every, "1 ansikt", "{n} ansikter"))
    if r.state == WORKING:
        return tr("Finner ansikter"), tr("{seen} av {all}", seen=number(seen), all=number(seen + left)) if seen or left else ""
    if r.state == ASKING:
        return tr("Prøvd på {seen}", seen=pictures(seen)), many(r.facts["faces"], "Fant 1 ansikt", "Fant {n} ansikter")
    if r.state == PAUSED:
        return tr("Ansiktssøk venter") if r.conf["faces_after"] else tr("Ansiktssøk på pause"), tr("{n} gjenstår", n=number(left)) if left else ""
    return "", ""


def part_done(work) -> float | None:
    """From 0 to 1, or None when it is not known."""
    if work.state == FETCHING:
        n, every = work.fetched, work.size
    else:
        n, every = work.facts.get("again") or (work.facts["seen"], work.facts["seen"] + work.facts["left"])
    return n / every if every else None


class FaceStrip(QWidget):
    """One kind of work in the bar at the top, while it goes on, or when the user is to say whether to go on. WorkBar places it."""
    told = Signal()

    def __init__(self, work, told=words, kind: str = "faces"):
        super().__init__()
        self.icon = WorkIcon(kind)
        self.work, self._told = work, told      # or the same for what is in the pictures
        self.wanted = self.asks = self.busy = False     # whether there is anything to show, whether the user is to answer, and whether it is at work now
        self._widest = None, 0                  # (what it is about, how wide the words have been)
        self.text, self.more = ShortLabel(), ShortLabel()
        self.more.setProperty("muted", True)
        for label in (self.text, self.more):    # from the left, and as wide as there is room for
            label.setProperty("small", True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.line = ActivityLine(self)
        self.line.show()
        self.pause = Button("pause", tip=tr("Sett på pause"), slot=work.pause)
        self.go = Button("play", tip=tr("Fortsett"), slot=work.go_on)
        both = QVBoxLayout(self)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(1)
        for b in (self.pause, self.go):
            b.setStyleSheet(f"QPushButton {{ min-height: {WORK_BUTTON}px; max-height: {WORK_BUTTON}px; }}")       # lower than the others, as the line is below
        lay = QHBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(WORK_SPACE)
        lay.addWidget(self.icon)
        said = QVBoxLayout()
        said.setSpacing(0)
        said.addWidget(self.text)
        said.addWidget(self.more)
        lay.addLayout(said, 1)
        lay.addWidget(self.pause)
        lay.addWidget(self.go)
        both.addLayout(lay, 1)
        both.addWidget(self.line)
        self.hide()

    def shorten(self, short: bool) -> None:
        """Without the words when there is no room. They are in the tip all the same."""
        self.text.setHidden(short)
        self.more.setHidden(short or not self.more.text())

    def needs(self, short: bool) -> int:
        wide = self.icon.width() + WORK_SPACE + (self.pause if self.busy else self.go).sizeHint().width()
        if short:
            return wide
        for label in (self.text, self.more):
            label.ensurePolished()
        about, most = (self.text.text(), self.text.font().key()), 0
        if about == self._widest[0]:
            most = self._widest[1]              # steady while the numbers go up
        self._widest = about, max(most, *(label.fontMetrics().horizontalAdvance(label.text()) + 4 for label in (self.text, self.more)))
        return wide + WORK_SPACE + self._widest[1]

    def tell(self, local: bool) -> None:
        state = self.work.state
        text, more = self._told(self.work)
        self.text.setText(text)
        self.more.setText(more)
        self.setToolTip("\n".join(filter(None, (text, more))))
        self.setAccessibleName(", ".join(filter(None, (text, more))))
        self.asks, self.busy = state == ASKING, state in (FETCHING, WORKING)
        self.icon.set_moving(self.busy)
        self.line.set_part(part_done(self.work))
        self.line.setVisible(self.busy or state in (PAUSED, WAITING) and self.line.part is not None)
        # The one that comes is shown first and takes the keyboard over, or it would go to something else in the row
        come, leave = (self.pause, self.go) if self.busy else (self.go, self.pause)
        come.setVisible(self.busy or state in (ASKING, PAUSED, WAITING))
        if self.window().focusWidget() is leave:
            come.setFocus()
        leave.hide()
        for b, does in ((self.pause, tr("Sett på pause")), (self.go, self.work.go_first if state == WAITING else tr("Fortsett"))):
            b.setToolTip("\n".join(filter(None, (does, text, more))))      # what it is about, as the words may not be there
            b.setAccessibleName(", ".join(filter(None, (does, text, more))))
        # A quick look at some new pictures is not worth mentioning
        self.wanted = local and (state in (FETCHING, ASKING, PAUSED) or state in (WORKING, WAITING) and self.work.facts["left"] > 0)
        self.told.emit()


class StartDialog(Dialog):
    """What it is, what is fetched and from where, before anything is done."""

    def __init__(self, parent, server: bool, fetched: bool, conf: dict):
        super().__init__(parent)
        self.setWindowTitle(tr("Ansiktsgjenkjenning"))
        self.setFixedWidth(520)
        self._marks: list[tuple[QLabel, str]] = []
        model = conf["faces_model"] if conf["faces_model"] in parts.MODELS else parts.USUAL
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(14)
        title = QLabel(tr("Finn personer i bildene på PC-en"))
        title.setProperty("title", True)
        lay.addWidget(title)
        for glyph, head, text in (
                ("people", tr("Samler ansikter som ligner"), tr("Du gir dem navn, og ImmiCasa kjenner dem igjen i nye bilder.")),
                ("pc", tr("Alt skjer på denne PC-en"), tr("Bildene og ansiktene sendes ikke til noen. Du kan sette arbeidet på pause når du vil.")),
                *([] if fetched else [("download", tr("Laster ned {size}", size=file_size(parts.size(parts.of(model)))), tr("Modellen InsightFace {model} fra huggingface.co, "
                   "som er gitt fri bare til ikke-kommersiell forskning, og biblioteker fra pypi.org. Du kan fjerne dem igjen i innstillingene.", model=model))]),
                ("photos", tr("Prøver på {n} først", n=pictures(FACE_TRY)), tr("Så ser du om det er nyttig før resten av bildene blir gått gjennom."))):
            row = QHBoxLayout()
            row.setSpacing(16)
            mark = QLabel()
            self._marks.append((mark, glyph))
            name, more = QLabel(head), QLabel(text, wordWrap=True)
            name.setProperty("heading", True)
            more.setProperty("muted", True)
            both = QVBoxLayout()
            both.setSpacing(2)
            both.addWidget(name)
            both.addWidget(more)
            both.addStretch()
            row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            row.addLayout(both, 1)
            lay.addLayout(row)
        self.immich = Check(tr("Kjenn igjen dem so&m har navn i Immich"), checked=conf["faces_immich"] and server)
        self.immich.setVisible(server)
        lay.addWidget(self.immich)
        lay.addSpacing(4)
        self.ok, row = buttons(self, tr("&Start") if fetched else tr("&Last ned og start"), "play" if fetched else "download")
        lay.addLayout(row)
        self.restyle()

    def restyle(self) -> None:
        for mark, glyph in self._marks:
            mark.setPixmap(icon(glyph, theme().accent, 24).pixmap(QSize(24, 24)))
