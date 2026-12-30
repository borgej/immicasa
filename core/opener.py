"""Pictures that are opened from Explorer: what Windows must know, and a copy of the app that starts quickly. Qt-free."""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import sys
import winreg
from pathlib import Path

from core import config, settings
from core.language import tr
from version import __version__

HOME, KIND = r"Software\ImmiCasa", "ImmiCasa.Picture"
LISTED, CLASSES = r"Software\RegisteredApplications", r"Software\Classes"
QUICK = "quick.exe"                             # the app without its libraries, which travels inside the one that is a single file
CHANGED = 0x08000000                            # SHCNE_ASSOCCHANGED


def _programs() -> Path:
    return settings.data_dir() / "program"


def quick() -> Path:
    """Where the copy of this version is, or will be."""
    return _programs() / __version__ / "ImmiCasa.exe"


def packed() -> bool:
    """This is the single file, which must unpack itself each time it starts."""
    return bool(getattr(sys, "_MEIPASS", None)) and (Path(sys._MEIPASS) / QUICK).exists()


def unpack() -> Path | None:
    """Puts the copy in place. None when this app has none with it, as when it is run from its source."""
    goal = quick()
    if goal.exists():
        return goal
    if not packed():
        return None
    part = goal.parent.with_name(f"{__version__}.{os.getpid()}.part")
    try:
        shutil.copytree(sys._MEIPASS, part / "_internal", ignore=lambda _d, names: [n for n in names if n == QUICK])
        shutil.copy2(Path(sys._MEIPASS) / QUICK, part / goal.name)
        try:
            part.rename(goal.parent)
        except OSError:                         # another window was first
            if not goal.exists():
                raise
    finally:
        shutil.rmtree(part, ignore_errors=True)
    return goal


def _clear(every: bool = False) -> None:
    """Older copies. One that is in use is left for the next time."""
    for old in _programs().glob("*"):
        if re.match(r"\d+\.\d+\.\d+(?:-[\w-]+)?(?:\.\d+\.part)?$", old.name) and (every or old != quick().parent and str(old) + "\\" not in _command()):
            try:
                old.rename(gone := old.with_name(old.name.split(".gone")[0] + ".gone"))      # all of it or nothing
            except OSError:
                continue
            shutil.rmtree(gone, ignore_errors=True)
        elif old.name.endswith(".gone"):
            shutil.rmtree(old, ignore_errors=True)


def _put(key: str, name: str, value: str) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def _drop(key: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            while True:
                try:
                    below = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _drop(key + "\\" + below)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except FileNotFoundError:
        pass


def _read(key: str, name: str = "") -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return ""


def _command() -> str:
    return _read(rf"{CLASSES}\{KIND}\shell\open\command")


def registered() -> bool:
    return bool(_command())


def register(program: Path) -> None:
    """ImmiCasa is among the apps Windows offers for these files. Which one is used is for the user to choose, in Windows."""
    about = rf"{HOME}\Capabilities"
    _put(rf"{CLASSES}\{KIND}", "", tr("Bilde eller video"))
    _put(rf"{CLASSES}\{KIND}\DefaultIcon", "", f'"{program}",0')
    _put(rf"{CLASSES}\{KIND}\shell\open", "MultiSelectModel", "Single")         # the rest of the folder is there anyway
    _put(rf"{CLASSES}\{KIND}\shell\open\command", "", f'"{program}" "%1"')
    _put(about, "ApplicationName", "ImmiCasa")
    _put(about, "ApplicationDescription", tr("Viser bilder og videoer, og blar i resten av mappen."))
    _put(about, "ApplicationIcon", f'"{program}",0')
    for suffix in sorted(config.PICKED):
        _put(rf"{about}\FileAssociations", suffix, KIND)
        _put(rf"{CLASSES}\{suffix}\OpenWithProgids", KIND, "")
    _put(LISTED, "ImmiCasa", about)
    _tell()


def unregister() -> None:
    """Windows goes back to asking, or to the app it had before."""
    for suffix in config.PICKED:
        _forget(rf"{CLASSES}\{suffix}\OpenWithProgids", KIND)
    _forget(LISTED, "ImmiCasa")
    _drop(rf"{HOME}\Capabilities")
    _drop(rf"{CLASSES}\{KIND}")
    _tell()
    _clear(every=True)


def _forget(key: str, name: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def _tell() -> None:
    ctypes.windll.shell32.SHChangeNotify(CHANGED, 0, None, None)


def turn_on() -> None:
    register(unpack() or Path(sys.executable))


def keep_up() -> None:
    """After a new version: its copy takes over from the old one. Does nothing unless the user has turned this on."""
    if packed() and registered() and str(quick()) not in _command() and _older():
        turn_on()
    if registered():
        _clear()


def _older() -> bool:
    """An old file that is started again must not take the place of a newer one."""
    found = re.search(r"\\program\\(\d+)\.(\d+)\.(\d+)\\", _command())
    mine = tuple(map(int, re.findall(r"\d+", __version__)[:3]))     # "0.58.1-qol" is (0, 58, 1)
    return not found or tuple(map(int, found.groups())) < mine or not Path(_command().split('"')[1]).exists()
