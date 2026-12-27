"""How pictures are shown and browsed, as chosen in the settings. Never touches a file or the server."""

from __future__ import annotations

from PySide6.QtCore import QKeyCombination, Qt
from PySide6.QtGui import QImage, QKeySequence

from core import config, tone
from ui.effects import EFFECTS, mapped

AREA_BUTTONS = {"middle": Qt.MouseButton.MiddleButton, "right": Qt.MouseButton.RightButton, "off": None}

FITS = ("whole", "own", "actual", "width", "height", "fill")

gamma = 1.0
next_key = previous_key = ""
area = "middle"                                 # the button that drags a frame to zoom to
wheel = "step"                                  # or "zoom"
autoplay, loop, second_screen = True, False, False
crisp = False                                   # far in, each point in the picture is a square
keep_zoom = False                               # also when going to the next picture
fit = "whole"                                   # how large a picture is when it is opened; see FITS
shapes: list[tuple[float, float]] = []          # own ones for cropping: width and height, the newest first
setups: dict[str, tone.Tone] = {}               # saved light and effect, by name
_tables: tuple[bytes, bytes, bytes] | None = None


def use(conf: dict) -> None:
    global next_key, previous_key, area, wheel, fit, keep_zoom, crisp, autoplay, loop, second_screen, shapes
    next_key, previous_key = conf["key_next"], conf["key_previous"]
    area = conf["zoom_area"] if conf["zoom_area"] in AREA_BUTTONS else "middle"
    wheel = "zoom" if conf["wheel"] == "zoom" else "step"
    fit = conf["fit"] if conf["fit"] in FITS else "whole"
    keep_zoom, crisp, autoplay, loop, second_screen = (bool(conf[k]) for k in ("keep_zoom", "crisp", "autoplay", "loop", "second_screen"))
    set_gamma(conf["gamma"])
    given = conf["shapes"] if isinstance(conf["shapes"], list) else []
    shapes = [(float(s[0]), float(s[1])) for s in given if isinstance(s, (list, tuple)) and len(s) == 2
              and all(isinstance(x, (int, float)) and 0 < x < 10_000 for x in s)][:config.SHAPES_KEPT]
    use_setups(conf["setups"])


def use_setups(given: object) -> None:
    global setups
    setups = {}
    for one in given if isinstance(given, list) else []:
        name, made = (one.get("name"), tone.from_setup(one, EFFECTS)) if isinstance(one, dict) else ("", None)
        if made and isinstance(name, str) and name.strip() and len(setups) < config.SETUPS_KEPT:
            setups[name.strip()[:config.SETUP_NAME]] = made


def set_gamma(value: float) -> None:
    global gamma, _tables
    least, most = config.GAMMA_SHOWN
    gamma = min(most, max(least, float(value)))
    curve = bytes(round(255 * (v / 255) ** (1 / gamma)) for v in range(256))
    _tables = None if gamma == 1.0 else (curve,) * 3


def tables():
    """What `shown` does right now, for a thread that must not see it change. None: nothing."""
    return _tables


def shown_with(image: QImage | None, curves) -> QImage | None:
    if curves is None or image is None or image.isNull():
        return image
    out = mapped(image, curves)
    out.setColorSpace(image.colorSpace())
    return out


def shown(image: QImage | None) -> QImage | None:
    """The picture as it should look on this screen."""
    return shown_with(image, _tables)


def step_for(event) -> int:
    """1 for the next picture, -1 for the previous one, 0 for any other key."""
    key, mods = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    if not mods and key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
        return 1
    if not mods and key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
        return -1
    pressed = QKeySequence(QKeyCombination(mods, Qt.Key(key))).toString(QKeySequence.SequenceFormat.PortableText)
    return 0 if not pressed else 1 if pressed == next_key else -1 if pressed == previous_key else 0
