"""A field for a date: written with the keyboard, or picked in a calendar."""

from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, QLocale, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QTextCharFormat
from PySide6.QtWidgets import QCalendarWidget, QDateEdit, QToolButton

from core import language
from core.config import DAY_CELL, FIRST_YEAR
from core.language import tr
from ui.glass import Backdrop
from ui.theme import icon, paint_icon, theme

SIGN = 34                       # the width of the part with the icon


class Calendar(QCalendarWidget):
    def __init__(self):
        super().__init__(gridVisible=False, verticalHeaderFormat=QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader,
                         horizontalHeaderFormat=QCalendarWidget.HorizontalHeaderFormat.ShortDayNames)
        where = QLocale(QLocale.Language.NorwegianBokmal if language.current() == "no" else QLocale.Language.English,
                        QLocale.system().territory())
        self.setLocale(where)
        self.setFirstDayOfWeek(QLocale.system().firstDayOfWeek())
        self.setMinimumSize(QSize(DAY_CELL * 7 + 16, DAY_CELL * 7 + 52))
        for name, said in (("qt_calendar_prevmonth", tr("Forrige måned")), ("qt_calendar_nextmonth", tr("Neste måned"))):
            b = self.findChild(QToolButton, name)
            b.setToolTip(said)
            b.setAccessibleName(said)
        self.restyle()

    def restyle(self) -> None:
        head = QTextCharFormat()
        head.setForeground(theme().muted)
        self.setHeaderTextFormat(head)
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):        # Qt makes them red
            self.setWeekdayTextFormat(day, head)
        for name, glyph in (("qt_calendar_prevmonth", "left"), ("qt_calendar_nextmonth", "right")):
            self.findChild(QToolButton, name).setIcon(icon(glyph))

    def paintCell(self, p: QPainter, rect: QRect, day: QDate) -> None:
        t, chosen = theme(), day == self.selectedDate()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(rect.width(), rect.height()) - 4
        round_ = QRectF(0, 0, side, side)
        round_.moveCenter(QRectF(rect).center())
        if chosen:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.accent)
            p.drawEllipse(round_)
        elif day == QDate.currentDate():
            p.setPen(t.accent)
            p.drawEllipse(round_.adjusted(.5, .5, -.5, -.5))
        there = self.minimumDate() <= day <= self.maximumDate()
        p.setPen(t.on_accent if chosen else t.text if day.month() == self.monthShown() and there else t.faint)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(day.day()))
        p.restore()


class DayField(QDateEdit):
    def __init__(self, day: QDate):
        super().__init__(day, calendarPopup=True, displayFormat=tr("dd.MM.yyyy"), minimumDate=QDate(FIRST_YEAR, 1, 1))
        self._calendar = Calendar()
        self.setCalendarWidget(self._calendar)
        self.setToolTip(tr("Klikk på ikonet for å velge i en kalender (Alt+pil ned)"))
        self._backdrop = Backdrop(self._calendar.window(), self.window)      # the popup, which Qt has made by now

    def _sign(self) -> QRect:
        return QRect(self.width() - SIGN, 0, SIGN, self.height())

    def open(self) -> None:
        """Qt has no other way in than a click on its arrow."""
        at = QPointF(self._sign().center())
        self.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, at, QPointF(self.mapToGlobal(at.toPoint())), Qt.MouseButton.LeftButton,
                                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    def mousePressEvent(self, e) -> None:
        self._calendar.restyle()                # the theme may be another
        super().mousePressEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_F4 or e.key() == Qt.Key.Key_Down and e.modifiers() & Qt.KeyboardModifier.AltModifier:
            return self.open()
        super().keyPressEvent(e)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        colour: QColor = theme().muted if self.isEnabled() else theme().faint
        paint_icon(QPainter(self), "year", QRectF(self.width() - 27, self.height() / 2 - 8, 16, 16), colour)
