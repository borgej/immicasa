"""Mistakes in the app itself. Without this nobody would see them: the program has no console, and Qt goes on as if nothing happened."""

from __future__ import annotations

import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from core import config
from core.language import tr
from version import __version__


def write(path: Path, kind, exc, trace) -> None:
    """At the end of the log. The oldest half goes when it is full."""
    try:
        text = path.read_text("utf-8", errors="replace") if path.exists() else ""
        if len(text) > config.LOG_MOST:
            text = text[len(text) // 2:]
        text += f"--- {datetime.now():%Y-%m-%d %H:%M:%S}  ImmiCasa {__version__}\n{''.join(traceback.format_exception(kind, exc, trace))}\n"
        path.write_text(text, "utf-8", errors="replace")      # a file name may hold half a letter
    except OSError:                             # a full disk must not become one more mistake
        pass


def listen(path: Path, tell) -> None:
    """tell(text): shown to the user, on the thread of the windows, and not more than once a minute."""
    last, lock = [-config.LOG_TELL_S], threading.Lock()

    def met(kind, exc, trace) -> None:
        if issubclass(kind, KeyboardInterrupt):
            return
        with lock:
            write(path, kind, exc, trace)
        if sys.__stderr__:
            traceback.print_exception(kind, exc, trace, file=sys.__stderr__)
        if threading.current_thread() is threading.main_thread() and time.monotonic() - last[0] > config.LOG_TELL_S:
            last[0] = time.monotonic()
            try:
                tell(tr("Noe gikk galt i appen. Start den på nytt hvis noe henger. Detaljene står i filen {name}.", name=path.name))
            except Exception:                   # the window itself may be what is broken
                pass
    sys.excepthook = met
    threading.excepthook = lambda a: a.exc_type and met(a.exc_type, a.exc_value, a.exc_traceback)
