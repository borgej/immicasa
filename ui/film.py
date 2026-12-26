"""The first picture of a video, from the player the app shows videos with. It knows many more kinds than Windows can draw.

All of them are made by one thread that never ends. Qt keeps a link to the graphics card for each thread that has turned a video
picture into an ordinary one, and stands still for good if it must take that down while the thread is ending."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future
from queue import SimpleQueue

from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

from core import config
from core.scanner import IN_CLOUD

_asked: SimpleQueue = SimpleQueue()
_lock = threading.Lock()
_maker: threading.Thread | None = None
_count = _given_up = 0                          # those up to this number are not wanted any more


def first_picture(path: str) -> QImage:
    """Null if the player cannot read it either. Not for the window's own thread: it waits. OSError if the app closes meanwhile."""
    global _maker, _count
    if os.stat(path).st_file_attributes & IN_CLOUD:             # do not download it
        return QImage()
    answer: Future = Future()
    with _lock:
        if _maker is None:
            _maker = threading.Thread(target=_make, name="film", daemon=True)
            _maker.start()
        _count += 1
        _asked.put((_count, path, answer))
    return answer.result()


def stop() -> None:
    """Nobody needs those that are waiting."""
    global _given_up
    with _lock:
        _given_up = _count


def _make() -> None:
    while True:
        number, path, answer = _asked.get()
        try:
            answer.set_result(_first(number, path))
        except Exception as exc:
            answer.set_exception(exc)


def _first(number: int, path: str) -> QImage:
    if number <= _given_up:
        raise InterruptedError
    player, sink, loop, look = QMediaPlayer(), QVideoSink(), QEventLoop(), QTimer(interval=config.FILM_LOOK_MS)
    for news in (sink.videoFrameChanged, player.errorOccurred, look.timeout):
        news.connect(loop.quit)                 # Qt's own slot: the player's threads must not wait for Python
    player.setVideoSink(sink)
    player.setSource(QUrl.fromLocalFile(path))
    player.pause()                              # no sound, and it stops at the first one
    look.start()
    opening = (QMediaPlayer.MediaStatus.NoMedia, QMediaPlayer.MediaStatus.LoadingMedia)
    end, opened = time.monotonic() + config.FILM_OPEN_MS / 1000, False
    while not sink.videoFrame().isValid() and player.error() == QMediaPlayer.Error.NoError and time.monotonic() < end:
        if number <= _given_up:
            break
        if not opened and player.mediaStatus() not in opening:
            if not player.hasVideo():           # only sound, whatever the file is called
                break
            opened, end = True, time.monotonic() + config.FILM_DRAW_MS / 1000
        loop.exec()
    frame = sink.videoFrame()
    image = frame.toImage() if frame.isValid() else QImage()
    player.stop()
    player.setSource(QUrl())                    # lets go of the file
    if image.isNull() and number <= _given_up:
        raise InterruptedError
    return image
