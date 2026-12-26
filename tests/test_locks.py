"""Many threads read pictures while Qt wants to say something about some of them. Once, that stopped the app for good."""

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from tests.test_ui import app  # noqa: F401
from ui import words

READING = """
import sys, threading, time
from pathlib import Path
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from ui import render
from ui.shell import packed
from ui.tasks import Thumbnails
from ui.words import Words
app = QApplication([])
app.installTranslator(Words(app))
folder = Path(sys.argv[1])
image = QImage(300, 200, QImage.Format.Format_RGB32)
image.fill(QColor("red"))
data = packed(image, "JPG"), packed(image, "PNG")
bad = [data[0][:300], data[1][:60], b"GIF89a" + bytes(50), b"BM" + bytes(60), b"RIFF1234WEBPVP8 " + bytes(99), b"x"]
paths = [folder / f"{n}.jpg" for n in range(len(bad))]
for path, some in zip(paths, bad):
    path.write_bytes(some)
class Client:
    def thumbnail(self, ident):
        return data[int(ident) % 2] if int(ident) % 3 else bad[int(ident) % len(bad)]
thumbs = Thumbnails(folder / "thumbs")
end, done = time.monotonic() + 4, []
def work(n):
    k = 0
    while time.monotonic() < end:
        k += 1
        if n % 2:
            thumbs.fetch(Client(), f"{n}-{k % 50}", "asset", str(k))
        else:
            render.reduced(str(paths[k % len(paths)]), 100)
            render.unpacked(data[k % 2])
    done.append(k)
threads = [threading.Thread(target=work, args=(n,), daemon=True) for n in range(8)]
for t in threads: t.start()
while len(done) < len(threads):
    app.processEvents()
    time.sleep(.001)
print("done", min(done), flush=True)
thumbs.stop()
"""


def test_reading_pictures_never_stops_the_app(tmp_path):
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", READING, str(tmp_path)], cwd=Path(__file__).parent.parent,
                         capture_output=True, text=True, timeout=30)
    assert "done" in out.stdout, out.stderr[-800:]


def test_qt_reads_its_words_without_python(app):  # noqa: F811
    assert not {"translate", "isEmpty", "load", "event", "eventFilter"} & set(vars(words.Words))
    norwegian = words.Words(app)
    app.installTranslator(norwegian)
    try:
        for place in words.PLACES:
            for source, word in words.WORDS.items():
                assert QCoreApplication.translate(place, source) == word
        for source, word in words.KEYS.items():
            assert QCoreApplication.translate("QShortcut", source) == word
        assert QCoreApplication.translate("QFile", "Unknown error") == "Unknown error"
    finally:
        app.removeTranslator(norwegian)
