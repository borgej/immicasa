"""The other process, where faces are found, or what is in the pictures or written in them. It has numpy and onnxruntime; the app itself does not. Qt-free."""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import platform
import sys
import threading
import time
from pathlib import Path

from core.config import FACE_IDLE_S, FACE_THREADS

BELOW_NORMAL = 0x4000
WAIT_S = 120                                    # a picture never takes this long


class Stopped(OSError):
    """The other process went away."""


def _begin(pipe, folder: str, libraries: str, threads: int, what: str) -> None:
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), BELOW_NORMAL)
    os.environ["OPENBLAS_NUM_THREADS"] = str(threads)       # numpy would take the whole processor
    platform._wmi = None                        # onnxruntime asks which Windows this is. Asking WMI may crash the process; there is another way
    if libraries:
        sys.path.insert(0, libraries)
    try:
        if what == "look":
            from core import look as work
        elif what == "read":
            from core import read as work
        else:
            from core import recognise as work
    except Exception as exc:
        pipe.send((False, f"{type(exc).__name__}: {exc}"))
        return
    work.serve(pipe, folder, libraries, threads)


def answer(pipe, can: dict) -> None:
    """Answers questions until the app is gone. (name, arguments) in, (True, answer) or (False, why) out."""
    pipe.send((True, "here"))
    while True:
        try:
            name, given = pipe.recv()
        except (EOFError, OSError):
            return
        try:
            said = True, can[name](*given)
        except Exception as exc:                # one picture must not stop the rest
            said = False, f"{type(exc).__name__}: {exc}"
        try:
            pipe.send(said)
        except OSError:
            return


class Broken(RuntimeError):
    """The other process cannot do anything, for example because a library is damaged."""


class Engine:
    """Any thread may ask; one is answered at a time. The process is started when it is needed, and closed when it has nothing to do."""

    def __init__(self, models: Path, libraries: Path | None, what: str = "faces", idle: float = FACE_IDLE_S):
        self._what, self._idle = what, idle
        self._models, self._libraries = str(models), str(libraries or "")
        self._lock, self._gone = threading.Lock(), False
        self._process = self._pipe = None
        self._used, self._watch = 0.0, None

    def ask(self, name: str, *given):
        """The answer. ValueError when it could not be done, Stopped when the process is no more."""
        with self._lock:
            if self._gone:
                raise Stopped("closed")
            again = self._process is None and name in ("ready", "warm")     # no picture is to blame if it dies now: one more try
            while True:
                try:
                    if self._process is None:
                        self._start()
                    self._pipe.send((name, given))
                    return self._answer()
                except (EOFError, BrokenPipeError, ConnectionError) as exc:
                    self._end()
                    if not again or self._gone:
                        raise Stopped(str(exc)) from exc
                    again = False
                finally:
                    self._used = time.monotonic()

    def _start(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._pipe, theirs = context.Pipe()
        process = context.Process(target=_begin, daemon=True, args=(
            theirs, self._models, self._libraries, max(1, min(FACE_THREADS, (os.cpu_count() or 1) // 3)), self._what))
        try:
            process.start()
            self._process = process
            theirs.close()
            self._answer()
        except ValueError as exc:
            self._end()
            raise Broken(str(exc)) from exc
        except BaseException:
            self._end()
            raise
        self._watch = threading.Thread(target=self._close_when_idle, args=(self._process,), daemon=True)
        self._watch.start()

    def _answer(self):
        good = None
        while good is None:                     # it is still at it
            if not self._pipe.poll(WAIT_S):
                self._end()
                raise Stopped("no answer")
            good, answer = self._pipe.recv()
        if not good:
            raise ValueError(answer)
        return answer

    def _close_when_idle(self, process) -> None:
        while True:
            time.sleep(1)
            with self._lock:
                if self._process is not process:
                    return
                if time.monotonic() - self._used > self._idle:
                    return self._end()

    def _end(self) -> None:
        process, pipe, self._process, self._pipe = self._process, self._pipe, None, None
        if pipe:
            pipe.close()
        if process and process.pid:
            process.join(0.5)
            if process.is_alive():
                process.kill()
                process.join(5)

    def close(self) -> None:
        """For good. What is being worked on is dropped."""
        self._gone = True
        while not self._lock.acquire(timeout=0.3):
            process = self._process
            if process:
                process.kill()                  # whoever waits for an answer is told that it is gone
        try:
            self._end()
        finally:
            self._lock.release()
