"""Settings file and data folder. The API key is not here; see credentials.py."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from core.config import CELL_DEFAULT, SAVE_TRIES

DEFAULTS = {"source": "", "server": "", "read_only": True, "cell": CELL_DEFAULT, "theme": "system", "language": "system", "glass": "auto", "people_by": "count",
            "gamma": 1.0, "key_next": "", "key_previous": "", "zoom_area": "middle", "wheel": "step", "fit": "whole", "keep_zoom": False, "autoplay": True, "loop": False, "second_screen": False,
            "volume": 100, "muted": False, "sort": "newest", "colours": False, "in_files": False, "faces": "", "faces_paused": False, "faces_immich": True, "window": ""}


def data_dir() -> Path:
    # The first name of the app, kept so that nothing has to be moved.
    base = os.environ.get("IMMICHASA_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Immichasa"
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


def load() -> dict:
    try:
        stored = json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stored = {}
    if not isinstance(stored, dict):
        stored = {}

    def fits(value, default) -> bool:           # a damaged value must not keep the app from starting
        return type(value) is type(default) or (type(default) is float and type(value) is int)
    return {k: stored[k] if k in stored and fits(stored[k], v) else v for k, v in DEFAULTS.items()}


def save(values: dict) -> bool:
    """False if they could not be stored. They still hold until the app is closed, so nothing has to stop because of it."""
    try:
        path = data_dir() / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(values, indent=2), encoding="utf-8")
        for wait in SAVE_TRIES:
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:             # a backup or a virus scanner is reading it
                time.sleep(wait)
        os.replace(tmp, path)
    except OSError:
        return False
    return True
