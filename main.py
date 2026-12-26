import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core import settings
from ui.theme import set_mode
from ui.window import Window
from ui.words import Words


def main() -> int:
    # In full screen the buttons lie on top of the video in windows of their own. Without this, the video itself vanishes.
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontCreateNativeWidgetSiblings)
    app = QApplication(sys.argv)
    app.setApplicationName("ImmiCasa")
    app.setStyle("Fusion")
    words = Words(app)
    app.installTranslator(words)
    app.translate("QShortcut", "Space")         # PySide looks once for a method in Words, and needs Python for that: get it done
    set_mode(settings.load()["theme"])
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    window = Window(QIcon(str(base / "ImmiCasa.ico")))
    app.styleHints().colorSchemeChanged.connect(lambda _s: window.restyle())
    window.show()
    window.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
