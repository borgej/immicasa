"""How loud videos are: a button that turns the sound off and on, and a slider."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtMultimedia import QAudio, QAudioOutput
from PySide6.QtWidgets import QHBoxLayout, QWidget

from core.language import tr
from core.config import VOLUME_STEP, VOLUME_WIDTH
from ui.theme import Button, Slider


class Volume(QWidget):
    changed = Signal(int, bool)                 # the level, and whether the sound is off

    def __init__(self, parent=None):
        super().__init__(parent)
        self.output: QAudioOutput | None = None
        self.level, self.muted = 100, False
        self.button = Button("sound", "", "", self.toggle)
        self.button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.slider = Slider(Qt.Orientation.Horizontal, maximum=100, singleStep=VOLUME_STEP, pageStep=2 * VOLUME_STEP)
        self.slider.setFixedWidth(VOLUME_WIDTH)
        self.slider.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.slider.setAccessibleName(tr("Lydstyrke"))
        self.slider.valueChanged.connect(self._moved)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(4)
        lay.addWidget(self.button)
        lay.addWidget(self.slider)
        self._show()

    def restore(self, level: int, muted: bool) -> None:
        self.level, self.muted = min(100, max(0, level)), muted
        self._show()

    def use(self, output: QAudioOutput) -> None:
        self.output = output
        self._show()

    def step(self, n: int) -> None:
        self.slider.setValue(self.level + n * VOLUME_STEP)

    def toggle(self) -> None:
        if self.muted or not self.level:
            self.level, self.muted = self.level or 50, False
        else:
            self.muted = True
        self._show()
        self.changed.emit(self.level, self.muted)

    def _moved(self, value: int) -> None:
        self.level, self.muted = value, False   # whoever moves it wants to hear it
        self._show()
        self.changed.emit(self.level, self.muted)

    def _show(self) -> None:
        heard = 0 if self.muted else self.level
        self.slider.blockSignals(True)
        self.slider.setValue(heard)
        self.slider.blockSignals(False)
        self.button.set_glyph("sound" if heard else "silent")
        what = tr("Slå av lyden (M)") if heard else tr("Slå på lyden (M)")
        self.button.setToolTip(what)
        self.button.setAccessibleName(what)
        self.slider.setToolTip(tr("Lydstyrke: {heard} % (pil opp og ned)", heard=heard))
        if self.output:
            scale = QAudio.VolumeScale          # half way sounds half as loud
            self.output.setVolume(QAudio.convertVolume(heard / 100, scale.LogarithmicVolumeScale, scale.LinearVolumeScale))
            self.output.setMuted(not heard)
