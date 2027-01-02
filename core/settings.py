"""Settings file and data folder. The API key is not here; see credentials.py."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from core.config import CELL_DEFAULT, SAVE_TRIES, FACE_FILM_GAP_S, FACE_FILM_MOST, FACE_GROUP, FACE_SAME, FACE_SMALL, FACE_SURE, READ_FILM_GAP_S, READ_FILM_MOST, READ_FILM_SHOW, READ_SHOW, LOOK_LIKE, LOOK_MOST, LOOK_NEAR, LOOK_USUAL

DEFAULTS = {"source": "", "offered": False, "server": "", "read_only": True, "cell": CELL_DEFAULT, "even": False, "thumb_text": False, "theme": "system", "language": "system", "glass": "auto", "people_by": "count",
            "gamma": 1.0, "key_next": "", "key_previous": "", "zoom_area": "middle", "fit": "whole", "keep_zoom": False, "crisp": False, "autoplay": True, "loop": False, "second_screen": False,
            "volume": 100, "muted": False, "sort": "newest", "colours": False, "in_files": False, "faces": "", "faces_paused": False, "faces_after": "", "faces_immich": True, "faces_model": "buffalo_l", "content": False, "content_paused": False, "content_after": False, "content_model": LOOK_USUAL, "content_near": LOOK_NEAR, "content_most": LOOK_MOST, "content_like": LOOK_LIKE, "content_best": True, "text": False, "text_paused": False, "text_model": "small", "text_sure": READ_SHOW, "text_film": False, "text_film_sure": READ_FILM_SHOW, "text_film_every": READ_FILM_GAP_S, "text_film_most": READ_FILM_MOST, "faces_sure": FACE_SURE, "faces_small": FACE_SMALL, "faces_film_sure": FACE_SURE, "faces_film_small": FACE_SMALL,
            "faces_film_every": FACE_FILM_GAP_S, "faces_film_most": FACE_FILM_MOST, "faces_same": FACE_SAME, "faces_group": FACE_GROUP, "window": "",
            "shapes": [], "searches": [], "searches_immich": [], "keep_searches": True, "setups": [], "export": {}, "print": {}, "anim": {}, "scan": {}, "map_tiles": "", "map_search": "", "updates": True, "updates_auto": False, "hide": False, "hide_immich": False, "shots": False, "shots_label": "", "shots_folders": [], "hide_names": "Skjermbilde*; Screenshot*"}


def data_dir() -> Path:
    # The first name of the app, kept so that nothing has to be moved.
    base = os.environ.get("IMMICHASA_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Immichasa"
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


_known: dict[str, dict] = {}                    # what this process last read or wrote, by folder


def _read(path: Path) -> dict | None:
    """None when it is not there, or not to be read."""
    for wait in (*SAVE_TRIES, 0):
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
            return stored if isinstance(stored, dict) else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError):           # another window, a backup or a virus scanner is at it
            time.sleep(wait)
    return None


def _stored() -> dict:
    """The copy is used when the file itself is lost or damaged: the address of the server must not be."""
    path = data_dir() / "settings.json"
    stored = _read(path)
    return (_read(path.with_suffix(".bak")) or {}) if stored is None else stored


def load() -> dict:
    stored = _stored()

    def fits(value, default) -> bool:           # a damaged value must not keep the app from starting
        return type(value) is type(default) or (type(default) is float and type(value) is int)
    values = {k: stored[k] if k in stored and fits(stored[k], v) else v for k, v in DEFAULTS.items()}
    if stored.get("faces_closely") and "faces_film_every" not in stored:       # what it was called until 0.37
        values |= {"faces_film_every": 1, "faces_film_most": 600}
    if stored.get("hide") and "hide_immich" not in stored:                     # by their names, everywhere, until 0.41
        values |= {"hide_immich": True, "shots": True}
    if stored.get("faces_after") is True:       # there was only one thing to wait for in 0.45
        values["faces_after"] = "content"
    _known[str(data_dir())] = dict(values)
    return values


def stored_list(key: str) -> list:
    """As it is in the file now: another window may have added to it since this one started."""
    value = _stored().get(key)
    return value if isinstance(value, list) else []


def stored_choice(key: str) -> bool:
    """The same for something that is on or off."""
    return bool(_stored().get(key, DEFAULTS[key]))


def save(values: dict, always: tuple = ()) -> bool:
    """False if they could not be stored. They still hold until the app is closed, so nothing has to stop because of it.
    Only what was changed here is written: an older window that is still open, or an older version of the app, must not put
    back what was there when it started. always: these too, as another window may have written others there."""
    try:
        path, known = data_dir() / "settings.json", _known.get(str(data_dir()), {})
        stored = _stored()
        text = json.dumps({**stored, **{k: v for k, v in values.items() if k in always or k not in stored or k not in known or known[k] != v}}, indent=2)
        _write(path, text)
        _known[str(data_dir())] = {**known, **values}      # merged: a partial save must not make the next one write what it does not hold
        _write(path.with_suffix(".bak"), text)
    except OSError:
        return False
    return True


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for wait in SAVE_TRIES:
            try:
                return os.replace(tmp, path)
            except PermissionError:             # a backup or a virus scanner is reading it
                time.sleep(wait)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
