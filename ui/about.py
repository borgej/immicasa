"""Who made the app, and where to find more."""

from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSpacerItem, QVBoxLayout

from core.config import ANSWER_SIGN, BUSY_LEAST_MS, DIALOG_MARGINS, ABOUT_ICON, COFFEE, DIALOG_TEXT, MADE_BY, SOURCE, TERMS
from core.language import tr
from ui.activity import Ring
from ui.credits import CreditsDialog
from ui.glass import Dialog
from ui.theme import Button, icon, signed, theme
from ui.updates import FOUND
from version import __version__


def _lines(words: str, metrics, width: int) -> str:
    """Broken by hand, so that the height is known beside the picture."""
    lines = [""]
    for word in words.split():
        longer = f"{lines[-1]} {word}".strip()
        if metrics.horizontalAdvance(longer) <= width or not lines[-1]:
            lines[-1] = longer
        else:
            lines.append(word)
    return "\n".join(lines)


class AboutDialog(Dialog):
    UPDATE = 2                                  # the answer when the user wants the new version that was found

    def __init__(self, parent, updates):
        super().__init__(parent)
        self.updates = updates
        self.setWindowTitle(tr("Om ImmiCasa"))
        logo = QLabel()
        logo.setPixmap(parent.windowIcon().pixmap(QSize(ABOUT_ICON, ABOUT_ICON), self.devicePixelRatioF()))
        self.name = name = QLabel("ImmiCasa")
        made = QLabel(tr("Laget av {who}", who=MADE_BY))
        name.setProperty("title", True)
        version = QLabel(tr("Versjon {version}", version=__version__), textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        version.setProperty("muted", True)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.b_look = QPushButton(tr("S&e etter ny versjon"))
        self.b_look.setProperty("kind", "link")
        self.b_look.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_look.clicked.connect(self._look)
        self.ring, self.sign, self.said = Ring(ANSWER_SIGN), QLabel(), QLabel()
        self.b_next = QPushButton()             # what can be done about the answer
        self.b_next.clicked.connect(self._next)
        self._since, self._found = 0.0, ("", "")
        self._tell = QTimer(self, singleShot=True)
        self._tell.timeout.connect(self._show_answer)
        updates.answered.connect(self._answered)
        for w in (name, version, made):
            words.addWidget(w)
        answer = QHBoxLayout()
        answer.setSpacing(8)
        for w in (self.ring, self.sign, self.said, self.b_look):
            answer.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
            w.setVisible(w is self.b_look)
        answer.addStretch()
        words.addLayout(answer)
        self._air = QSpacerItem(0, 0)           # over the button, only while it is there
        words.addItem(self._air)
        words.addWidget(self.b_next, 0, Qt.AlignmentFlag.AlignLeft)
        words.addStretch()
        self.b_next.hide()
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(words, 1)
        about = QLabel(tr("Bilder på PC-en og på din egen Immich-server, i samme ånd som Google Picasa."))
        terms = QLabel(tr("Gratis, men ikke til kommersiell bruk (PolyForm Noncommercial 1.0.0). Bruker Qt for Python (LGPL). ImmiCasa er ikke laget av eller knyttet til Immich eller Google."))
        terms.setProperty("muted", True)
        for label in (about, terms):
            label.setWordWrap(True)
            label.setMinimumWidth(DIALOG_TEXT)      # not fixed: the height is reckoned from the width of the window
        self.b_terms = QPushButton(tr("Les &vilkårene"))
        self.b_terms.setProperty("kind", "link")
        self.b_terms.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_credits = QPushButton(tr("&Biblioteker og lisenser"))
        self.b_credits.setProperty("kind", "link")
        self.b_credits.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_credits.clicked.connect(self._show_credits)
        self.b_coffee = QPushButton(tr("☕  &Spander en kaffe"))
        self.b_coffee.setProperty("kind", "coffee")
        self.b_source = Button("globe", tr("&GitHub"), kind="plain")
        links = QHBoxLayout()
        for b, address in ((self.b_terms, TERMS), (self.b_coffee, COFFEE), (self.b_source, SOURCE)):
            b.setToolTip(address)               # so that it is known what opens in the browser
            b.clicked.connect(lambda _on=False, to=address: QDesktopServices.openUrl(QUrl(to)))
        links.addWidget(self.b_coffee)
        links.addWidget(self.b_source)
        self.b_close = close = signed(QPushButton(tr("&Lukk"), default=True), "close")
        close.clicked.connect(self.accept)
        links.addStretch()
        links.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(14)
        lay.addLayout(top)
        lay.addWidget(about)
        lay.addWidget(terms)
        reading = QHBoxLayout()
        reading.setSpacing(20)
        reading.addWidget(self.b_terms)
        reading.addWidget(self.b_credits)
        reading.addStretch()
        lay.addLayout(reading)
        lay.addLayout(links)
        close.setFocus()

    def _look(self) -> None:
        self._since = time.monotonic()
        for w in (self.b_look, self.sign, self.b_next):
            w.hide()
        self._say(tr("Ser etter ny versjon …"))
        self.ring.show()
        self.said.show()
        self._fit()
        self.b_close.setFocus()
        self.updates.look(asked=True)

    def _say(self, words: str, problem: bool = False) -> None:
        self.said.setProperty("problem", problem)
        self.said.style().polish(self.said)
        self.said.setText(_lines(words, self.said.fontMetrics(), DIALOG_TEXT - ABOUT_ICON - 16 - ANSWER_SIGN - 8))

    def _answered(self, kind: str, words: str) -> None:
        """A flash of a few milliseconds only looks like a fault."""
        self._found = kind, words
        self._tell.start(max(0, int(BUSY_LEAST_MS - (time.monotonic() - self._since) * 1000)))

    def _show_answer(self) -> None:
        kind, words = self._found
        self.ring.hide()
        self._say(words, kind == "failed")
        self.sign.setPixmap(icon("check" if kind == "none" else "download", theme().accent, ANSWER_SIGN).pixmap(ANSWER_SIGN, ANSWER_SIGN))
        self.sign.setVisible(kind != "failed")
        if kind != "none":
            self.b_next.setText(tr("&Prøv igjen") if kind == "failed" else tr("&Oppdater …") if self.updates.state == FOUND else tr("V&is …"))
            self.b_next.setProperty("kind", "" if kind == "failed" else "primary")
            self.b_next.style().polish(self.b_next)
            signed(self.b_next, "refresh" if kind == "failed" else "download")
            self.b_next.show()
            self.b_next.setFocus()
        self._fit()

    def _fit(self) -> None:
        """As tall as the words need at this width."""
        self._air.changeSize(0, 0 if self.b_next.isHidden() else 8)
        self.layout().invalidate()
        self.layout().activate()
        self.resize(self.width(), self.layout().totalHeightForWidth(self.width()))

    def _next(self) -> None:
        if self._found[0] == "failed":
            self._look()
        else:
            self.done(self.UPDATE)

    def _show_credits(self) -> None:
        window = CreditsDialog(self)
        window.exec()
        window.deleteLater()
