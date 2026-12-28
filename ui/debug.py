"""The page behind Ctrl+Shift+D in the settings: how things are, and tidying that is seldom needed. Mentioned nowhere in the app."""

from __future__ import annotations

import os
import platform

from PySide6.QtCore import QUrl, qVersion
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from shiboken6 import isValid

from core import settings
from core.language import many, number, tr
from core.library import file_size
from core.problems import explain
from ui.theme import Button
from version import __version__

KEYS = "Ctrl+Shift+D"


class DebugPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.catalog = window, window.catalog
        self.state = QLabel(wordWrap=True)
        self.repeated = QLabel(tr("Teller …") if self.catalog else tr("Åpne lokale filer først."), wordWrap=True)
        self.b_copy = Button("duplicates", tr("&Kopier"), slot=lambda: QGuiApplication.clipboard().setText(self.state.text()), kind="plain")
        self.b_folder = Button("folder", tr("Åpne &datamappen"), slot=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(settings.data_dir()))), kind="plain")
        self.b_tidy = Button("people", tr("&Fjern gjentakelsene"), slot=self.tidy, kind="plain")
        self.b_tidy.setEnabled(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for title, note, text, buttons in (
                (tr("Tilstand"), "", self.state, (self.b_copy, self.b_folder)),
                (tr("Samme person flere ganger i en video"), tr("Beholder ett ansikt per person i hver video: det du selv har valgt, ellers det tydeligste. "
                 "Navn og filer endres ikke."), self.repeated, (self.b_tidy,))):
            head = QLabel(title)
            head.setProperty("heading", True)
            lay.addWidget(head)
            if note:
                said = QLabel(note, wordWrap=True)
                said.setProperty("muted", True)
                lay.addWidget(said)
            lay.addWidget(text)
            row = QHBoxLayout()
            row.setSpacing(8)
            for b in buttons:
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
            lay.addSpacing(8)
        lay.addStretch()
        self._tell({})
        if self.catalog:
            self._count()

    def _tell(self, facts: dict) -> None:
        w, conf = self.window_, self.window_.conf
        lines = [f"ImmiCasa {__version__}, Qt {qVersion()}, Windows {platform.version()}",
                 f"faces: {w.recognition.state or 'off'}, model {conf['faces_model']}, paused {conf['faces_paused']}, after {conf['faces_after']}",
                 f"content: {w.seeing.state or 'off'}, paused {conf['content_paused']}, after {conf['content_after']}",
                 f"text: {w.reading.state or 'off'}, model {conf['text_model']}, paused {conf['text_paused']}"]
        lines += [f"{name}: " + ", ".join(f"{k} {v if isinstance(v, str) else number(v)}" for k, v in some.items()) for name, some in facts.items()]
        self.state.setText("\n".join(lines))

    def _count(self) -> None:
        c = self.catalog

        def look():
            return {"faces": c.face_facts(), "content": c.seen_facts(self.window_.seeing.model), "text": self.window_.reading._facts(c), "library": {"size": file_size(os.stat(c.database).st_size)}}, c.repeated()

        def done(found) -> None:
            if isValid(self):
                facts, (faces, videos) = found
                self._tell(facts)
                self.repeated.setText(many(videos, "1 video har samme person flere ganger.", "{n} videoer har samme person flere ganger.") if faces else
                                      tr("Ingen videoer har samme person flere ganger."))
                self.b_tidy.setEnabled(faces > 0)
        self.window_.tasks.run(look, done, self._failed)

    def tidy(self) -> None:
        self.b_tidy.setEnabled(False)
        self.repeated.setText(tr("Rydder …"))

        def done(n: int) -> None:
            if n:
                self.window_._persons_changed()
            if isValid(self):
                self._count()
        self.window_.tasks.run(self.catalog.once_in_videos, done, self._failed)

    def _failed(self, exc: Exception) -> None:
        if isValid(self):
            self.repeated.setText(explain(exc))
