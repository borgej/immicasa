"""What went wrong, in words for the user. Windows and Python say it in English, and with whole paths."""

from __future__ import annotations

import errno
import os
import sqlite3

from core.language import tr
AWAY = {3, 15, 19, 20, 21, 53, 55, 59, 64, 67, 121, 1167, 1231}     # what Windows says when a disk or a share is not there
FULL = {39, 112}
BROKEN = {23, 483, 1117, 1392, 1393}
BAD_NAME = {123, 206}


LIBRARY = (("full", tr("Disken er full.")), ("locked", tr("Biblioteket er opptatt. Prøv igjen om litt.")),
           ("readonly", tr("Disken kan ikke skrives til.")), ("I/O", tr("Disken med biblioteket svarer ikke som den skal.")),
           ("unable to open", tr("Får ikke åpnet biblioteket.")),
           ("malformed", tr("Biblioteket til ImmiCasa er skadet. Bildene dine er ikke berørt.")),
           ("not a database", tr("Biblioteket til ImmiCasa er skadet. Bildene dine er ikke berørt.")))


def _ours(exc: BaseException) -> bool:
    """Whether the words are meant for the user."""
    return (type(exc) is ValueError or type(exc).__module__.split(".")[0] in ("core", "ui")
            or isinstance(exc, OSError) and not exc.errno)


def explain(exc: BaseException) -> str:
    if isinstance(exc, sqlite3.Error):
        return next((words for sign, words in LIBRARY if sign in str(exc)), tr("Biblioteket kan ikke brukes nå ({exc}).", exc=exc))
    if isinstance(exc, MemoryError):
        return tr("Det er ikke nok ledig minne.")
    if _ours(exc) and str(exc):
        return str(exc)
    if not isinstance(exc, OSError) or not exc.errno:
        return tr("ukjent feil ({kind}: {exc}).", kind=type(exc).__name__, exc=exc)
    path = exc.filename2 if isinstance(exc, FileExistsError) and exc.filename2 else exc.filename
    name = tr("«{name}»", name=os.path.basename(os.fspath(path))) if isinstance(path, (str, os.PathLike)) else ""
    code = getattr(exc, "winerror", None)
    who = name or tr("Filen")
    if exc.errno == errno.ENOSPC or code in FULL:
        return tr("Disken er full.")
    if code in BAD_NAME:
        return tr("Navnet er for langt, eller det har tegn Windows ikke godtar.")
    if exc.errno == errno.EROFS:
        return tr("Disken kan ikke skrives til.")
    if code in BROKEN:
        return tr("{who} kan ikke leses. Disken eller minnekortet kan være skadet.", who=who)
    if code in AWAY:
        return tr("{who} kan ikke nås. Mappen er flyttet, eller disken er koblet fra.", who=who)
    if isinstance(exc, FileNotFoundError):
        return tr("{who} finnes ikke lenger.", who=who)
    if isinstance(exc, PermissionError):
        return tr("{who} er i bruk i et annet program, eller du har ikke tilgang til den.", who=who)
    if isinstance(exc, FileExistsError):
        return tr("{name} finnes fra før.", name=name) if name else exc.strerror or tr("Navnet er tatt.")
    return f"{name + ': ' if name else ''}{exc.strerror or exc}"
