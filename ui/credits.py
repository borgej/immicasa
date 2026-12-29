"""The window with what others have made, and the licenses."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout

from core import credits
from core.config import CREDITS_LIST, CREDITS_ROW, CREDITS_SIZE, DIALOG_MARGINS
from core.language import tr
from ui.glass import Dialog
from ui.glide import Glide
from ui.theme import Button, signed


class CreditsDialog(Dialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Biblioteker og lisenser"))
        self.resize(*CREDITS_SIZE)
        self.all = credits.everyone()
        thanks = QLabel(tr("ImmiCasa bygger på det disse har laget. Takk!"))
        self.list = QListWidget()
        self.list.setProperty("index", True)
        self.list.setFixedWidth(CREDITS_LIST)
        self.list.setAccessibleName(tr("Biblioteker og lisenser"))
        for one in self.all:
            QListWidgetItem(one.name, self.list).setSizeHint(QSize(0, CREDITS_ROW))
        self.name, self.about = QLabel(), QLabel(wordWrap=True)
        self.name.setProperty("title", True)
        self.about.setProperty("muted", True)
        self.words = QPlainTextEdit(readOnly=True, tabChangesFocus=True)
        self.words.setAccessibleName(tr("Lisens"))
        self.b_site = Button("globe", tr("&Nettsted"), kind="plain", slot=self._open)
        for view in (self.list, self.words):
            Glide(view)
        close = signed(QPushButton(tr("&Lukk"), default=True), "close")
        close.clicked.connect(self.accept)
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(self.name)
        head.addWidget(self.about)
        right = QVBoxLayout()
        right.setSpacing(12)
        right.addLayout(head)
        right.addWidget(self.words, 1)
        both = QHBoxLayout()
        both.setSpacing(20)
        both.addWidget(self.list)
        both.addLayout(right, 1)
        below = QHBoxLayout()
        below.addWidget(self.b_site)
        below.addStretch()
        below.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*DIALOG_MARGINS)
        lay.setSpacing(16)
        lay.addWidget(thanks)
        lay.addLayout(both, 1)
        lay.addLayout(below)
        self.list.currentRowChanged.connect(self._tell)
        self.list.setCurrentRow(0)
        self.list.setFocus(Qt.FocusReason.OtherFocusReason)

    def _tell(self, row: int) -> None:
        one = self.all[row]
        self.name.setText(f"{one.name} {one.version}".strip())
        self.about.setText("\n".join(filter(None, (one.use, tr("Lisens: {name}", name=one.license)))))
        self.words.setPlainText(one.text or tr("Dette følger ikke med i appen. Det hentes fra nettet først når du tar det i bruk, og vilkårene står på nettstedet."))
        self.b_site.setToolTip(one.url)         # so that it is known what opens in the browser

    def _open(self) -> None:
        QDesktopServices.openUrl(QUrl(self.all[self.list.currentRow()].url))
