"""How much room the pictures take in Immich, below the list of sources."""

from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from core.language import decimal, tr
from ui.theme import CAPTION, font


def room(size: int) -> str:
    """As Immich writes it, so that the numbers are the same in both places."""
    return decimal(f"{size / 2**40:.1f} TiB" if size >= 2**40 else f"{size / 2**30:.1f} GiB" if size >= 2**30 else f"{size / 2**20:.0f} MiB")


class Storage(QWidget):
    def __init__(self):
        super().__init__()
        head = QLabel(tr("Lagring"))
        head.setProperty("heading", True)
        self.text = QLabel()
        self.text.setFont(font(CAPTION))
        self.text.setProperty("muted", True)
        self.bar = QProgressBar(maximum=1000, textVisible=False)
        self.bar.setAccessibleName(tr("Lagring"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 14)
        lay.setSpacing(4)
        for w in (head, self.text, self.bar):
            lay.addWidget(w)
        self.hide()

    def tell(self, found: tuple[int, int | None] | None) -> None:
        """found: used, and the whole of it when there is a limit."""
        self.setVisible(found is not None)
        if not found:
            return
        used, whole = found
        self.text.setText(tr("{used} av {whole} brukt", used=room(used), whole=room(whole)) if whole else tr("{used} brukt", used=room(used)))
        self.bar.setVisible(bool(whole))
        self.bar.setValue(round(1000 * min(1, used / whole)) if whole else 0)
