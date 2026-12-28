"""The field for a date."""

from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest

from core.config import FIRST_YEAR
from ui.day import DayField
from test_ui import app  # noqa: F401


def test_a_day_is_picked_in_the_calendar(app):  # noqa: F811
    d = DayField(QDate(1987, 5, 17))
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.resize(180, 36)
    d.show()
    box = d.calendarWidget().window()
    box.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    QTest.keyClick(d, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert box.isVisible() and d.calendarWidget().selectedDate() == QDate(1987, 5, 17)
    d.calendarWidget().clicked.emit(QDate(1987, 5, 20))
    d.calendarWidget().activated.emit(QDate(1987, 5, 20))
    assert d.date() == QDate(1987, 5, 20)
    assert d.minimumDate().year() == FIRST_YEAR
    box.hide()
    d.close()
