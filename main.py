import multiprocessing
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.freeze_support()            # the process that finds faces ends here, and needs nothing of what is below

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core import language, opener, settings, update

language.use(settings.load()["language"])       # first of all: many texts are read when the modules below are loaded

from ui import dragging, trouble                # noqa: E402
from ui.theme import set_mode                   # noqa: E402
from ui.window import Window                    # noqa: E402
from ui.words import Words                      # noqa: E402


def main() -> int:
    # In full screen the buttons lie on top of the video in windows of their own. Without this, the video itself vanishes.
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QApplication(sys.argv)
    app.setApplicationName("ImmiCasa")
    app.setStyle("Fusion")
    if not language.english:                    # Qt's own words are English
        words = Words(app)
        app.installTranslator(words)
        app.translate("QShortcut", "Space")     # PySide looks once for a method in Words, and needs Python for that: get it done
    set_mode(settings.load()["theme"])
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    window = Window(QIcon(str(base / "ImmiCasa.ico")))
    trouble.listen(settings.data_dir() / "errors.log", window.toast)
    app.styleHints().colorSchemeChanged.connect(lambda _s: window.restyle())
    window.show()
    update.take_part()
    given = [a for a in sys.argv[1:] if os.path.isfile(a)]
    if given:
        window.look_at(given[0])
    else:
        window.start()
        window.tasks.run(opener.keep_up, None, lambda _exc: None, quiet=True)
        window.tasks.run(update.tidy, None, lambda _exc: None, quiet=True)
        window.tasks.run(dragging.tidy, None, lambda _exc: None, quiet=True)
        window.tasks.run(window.thumbs.tidy, None, lambda _exc: None, quiet=True)
        window.look_for_update()
    answer = app.exec()
    if window.updates.ready:
        try:
            update.put_in_place(window.updates.ready)
        except OSError:                         # it is still there, and is tried again the next time
            pass
    if window.again:
        update.start_again()
    return answer


if __name__ == "__main__":
    sys.exit(main())
