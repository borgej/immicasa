"""Who made the app, and where to find more."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from core.config import DIALOG_MARGINS, ABOUT_ICON, COFFEE, DIALOG_TEXT, MADE_BY, SOURCE
from core.language import tr
from ui.glass import Dialog
from ui.theme import Button, signed
from version import __version__


class AboutDialog(Dialog):
    LOOK = 2                                    # the answer when the user wants to know whether there is a newer version

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Om ImmiCasa"))
        logo = QLabel()
        logo.setPixmap(parent.windowIcon().pixmap(QSize(ABOUT_ICON, ABOUT_ICON), self.devicePixelRatioF()))
        name, made = QLabel("ImmiCasa"), QLabel(tr("Laget av {who}", who=MADE_BY))
        name.setProperty("title", True)
        version = QLabel(tr("Versjon {version}", version=__version__), textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        version.setProperty("muted", True)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.b_look = QPushButton(tr("S&e etter ny versjon"))
        self.b_look.setProperty("kind", "link")
        self.b_look.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_look.clicked.connect(lambda: self.done(self.LOOK))
        for w in (name, version, made):
            words.addWidget(w)
        words.addWidget(self.b_look, 0, Qt.AlignmentFlag.AlignLeft)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(logo)
        top.addLayout(words, 1)
        about = QLabel(tr("Bilder på PC-en og på din egen Immich-server, i samme ånd som Google Picasa."))
        terms = QLabel(tr("Fri programvare med MIT-lisens. Bruker Qt for Python (LGPL). ImmiCasa er ikke laget av eller knyttet til Immich eller Google."))
        terms.setProperty("muted", True)
        for label in (about, terms):
            label.setWordWrap(True)
            label.setFixedWidth(DIALOG_TEXT)
        self.b_coffee = QPushButton(tr("☕  &Spander en kaffe"))
        self.b_coffee.setProperty("kind", "coffee")
        self.b_source = Button("globe", tr("&GitHub"), kind="plain")
        links = QHBoxLayout()
        for b, address in ((self.b_coffee, COFFEE), (self.b_source, SOURCE)):
            b.setToolTip(address)               # so that it is known what opens in the browser
            b.clicked.connect(lambda _on=False, to=address: QDesktopServices.openUrl(QUrl(to)))
            links.addWidget(b)
        close = signed(QPushButton(tr("&Lukk"), default=True), "close")
        close.clicked.connect(self.accept)
        links.addStretch()
        links.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(14)
        lay.addLayout(top)
        lay.addWidget(about)
        lay.addWidget(terms)
        lay.addLayout(links)
        close.setFocus()
