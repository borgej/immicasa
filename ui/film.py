"""The first picture of a video, from the player the app shows videos with. It knows many more kinds than Windows can draw.

All of them are made by one thread that never ends. Qt keeps a link to the graphics card for each thread that has turned a video
picture into an ordinary one, and stands still for good if it must take that down while the thread is ending."""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future
from queue import SimpleQueue

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer, QUrl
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
    if os.stat(path).st_file_attributes & IN_CLOUD:             # do not download it
        return QImage()
    return _ask(path, None)


def pictures_at(path: str, which) -> list[tuple[int, QImage]]:
    """The pictures at which(length), all in ms. Fewer when some cannot be read, and only the first one, at 0, when it is all there is.
    None if there is no video in it. OSError when it may go better another time. Waits, as `first_picture`."""
    if os.stat(path).st_file_attributes & IN_CLOUD:
        raise FileNotFoundError(path)
    return _ask(path, which)


def _ask(path: str, which):
    global _maker, _count
    answer: Future = Future()
    with _lock:
        if _maker is None:
            _maker = threading.Thread(target=_make, name="film", daemon=True)
            _maker.start()
        _count += 1
        _asked.put((_count, path, which, answer))
    return answer.result()


def stop() -> None:
    """Nobody needs those that are waiting."""
    global _given_up
    with _lock:
        _given_up = _count


def _make() -> None:
    while True:
        number, path, which, answer = _asked.get()
        try:
            answer.set_result(_draw(number, path, which))
        except Exception as exc:
            answer.set_exception(exc)


def _draw(number: int, path: str, which):
    """The first picture, or a list when `which` says where."""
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
    if which is None:
        found = frame.toImage() if frame.isValid() else QImage()
    else:
        found = _jump(number, player, sink, loop, which(player.duration())) if frame.isValid() else []
        no_video = opened and not player.hasVideo() or player.error() == QMediaPlayer.Error.FormatError
        if not frame.isValid() and not no_video:
            found = None
    look.stop()
    player.stop()
    player.setVideoSink(None)
    player.setSource(QUrl())                    # lets go of the file
    del frame
    for part in (player, sink, look, loop):     # while this thread still listens: what they have on its list must not outlive them
        part.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if number <= _given_up and (which is not None or found.isNull()):
        raise InterruptedError
    if found is None:
        raise TimeoutError(path)
    return found


def _jump(number: int, player: QMediaPlayer, sink: QVideoSink, loop: QEventLoop, places: list[int]) -> list[tuple[int, QImage]]:
    found, missed = [], 0
    first = sink.videoFrame()
    begins, still = first.startTime(), first.toImage()          # not every video begins at 0
    near = lambda f, ms: f.isValid() and abs((f.startTime() - begins) / 1000 - ms) <= config.FILM_NEAR_MS
    for ms in places:
        before, end = sink.videoFrame().startTime(), time.monotonic() + config.FILM_JUMP_MS / 1000
        here = abs(player.position() - ms) < 20             # it is there already, and no other picture will come
        player.setPosition(ms)
        while not here and (sink.videoFrame().startTime() == before or not near(sink.videoFrame(), ms)) and time.monotonic() < end and number > _given_up:
            loop.exec()
        frame = sink.videoFrame()
        if number <= _given_up or missed > 1:               # it cannot be moved about in
            break
        if not near(frame, ms) or not here and frame.startTime() == before:
            missed += 1
            continue
        image = frame.toImage()
        if not image.isNull():
            found.append((ms, image))
    return found or ([] if still.isNull() or not places else [(0, still)])
