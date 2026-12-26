"""What went wrong, in words for the user. Windows and Python say it in English, and with whole paths."""

from __future__ import annotations

import errno
import os
import sqlite3

AWAY = {3, 15, 19, 20, 21, 53, 55, 59, 64, 67, 121, 1167, 1231}     # what Windows says when a disk or a share is not there
FULL = {39, 112}
BROKEN = {23, 483, 1117, 1392, 1393}
BAD_NAME = {123, 206}


LIBRARY = (("full", "Disken er full."), ("locked", "Biblioteket er opptatt. Prøv igjen om litt."),
           ("readonly", "Disken kan ikke skrives til."), ("I/O", "Disken med biblioteket svarer ikke som den skal."),
           ("unable to open", "Får ikke åpnet biblioteket."),
           ("malformed", "Biblioteket til ImmiCasa er skadet. Bildene dine er ikke berørt."),
           ("not a database", "Biblioteket til ImmiCasa er skadet. Bildene dine er ikke berørt."))


def _ours(exc: BaseException) -> bool:
    """Whether the words are meant for the user."""
    return (type(exc) is ValueError or type(exc).__module__.split(".")[0] in ("core", "ui")
            or isinstance(exc, OSError) and not exc.errno)


def explain(exc: BaseException) -> str:
    if isinstance(exc, sqlite3.Error):
        return next((words for sign, words in LIBRARY if sign in str(exc)), f"Biblioteket kan ikke brukes nå ({exc}).")
    if isinstance(exc, MemoryError):
        return "Det er ikke nok ledig minne."
    if _ours(exc) and str(exc):
        return str(exc)
    if not isinstance(exc, OSError) or not exc.errno:
        return f"ukjent feil ({type(exc).__name__}: {exc})."
    path = exc.filename2 if isinstance(exc, FileExistsError) and exc.filename2 else exc.filename
    name = f"«{os.path.basename(os.fspath(path))}»" if isinstance(path, (str, os.PathLike)) else ""
    code = getattr(exc, "winerror", None)
    if exc.errno == errno.ENOSPC or code in FULL:
        return "Disken er full."
    if code in BAD_NAME:
        return "Navnet er for langt, eller det har tegn Windows ikke godtar."
    if exc.errno == errno.EROFS:
        return "Disken kan ikke skrives til."
    if code in BROKEN:
        return f"{name or 'Filen'} kan ikke leses. Disken eller minnekortet kan være skadet."
    if code in AWAY:
        return f"{name or 'Filen'} kan ikke nås. Mappen er flyttet, eller disken er koblet fra."
    if isinstance(exc, FileNotFoundError):
        return f"{name or 'Filen'} finnes ikke lenger."
    if isinstance(exc, PermissionError):
        return f"{name or 'Filen'} er i bruk i et annet program, eller du har ikke tilgang til den."
    if isinstance(exc, FileExistsError):
        return f"{name} finnes fra før." if name else exc.strerror or "Navnet er tatt."
    return f"{name + ': ' if name else ''}{exc.strerror or exc}"
