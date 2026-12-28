"""How far the work has come, on the button on the taskbar."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, c_int, c_long, c_ulonglong, c_void_p

from PySide6.QtCore import QObject, QTimer

from core.config import TASKBAR_MS

NOTHING, NORMAL = 0, 2                          # what Windows calls the states
STEPS = 1000


class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]


_CLASS = _Guid(0x56FDF344, 0xFD6D, 0x11D0, (ctypes.c_ubyte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90))
_LIST3 = _Guid(0xEA1AFB91, 0x9E28, 0x4B86, (ctypes.c_ubyte * 8)(0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF))
_IN_PROCESS = 1
_BEGIN, _VALUE, _STATE = 3, 9, 10               # places in the table of ITaskbarList3


def _taskbar():
    """What Windows is told through, or None. Only for the window's own thread, which Qt has made ready for it."""
    ole, it = ctypes.WinDLL("ole32"), c_void_p()
    ole.CoCreateInstance.argtypes = [POINTER(_Guid), c_void_p, ctypes.c_ulong, POINTER(_Guid), POINTER(c_void_p)]
    ole.CoCreateInstance.restype = c_long
    if ole.CoCreateInstance(ctypes.byref(_CLASS), None, _IN_PROCESS, ctypes.byref(_LIST3), ctypes.byref(it)) < 0:
        return None
    return it if _call(it, _BEGIN) >= 0 else None


def _call(it: c_void_p, place: int, *given) -> int:
    table = ctypes.cast(ctypes.cast(it, POINTER(c_void_p))[0], POINTER(c_void_p))
    return ctypes.WINFUNCTYPE(c_long, c_void_p, *[type(g) for g in given])(table[place])(it, *given)


class TaskbarProgress(QObject):
    """part(): how much is done, from 0 to 1, or None when nothing is going on."""

    def __init__(self, window, part):
        super().__init__(window)
        self._window, self._part, self._list, self._shown = window, part, None, False
        self._look = QTimer(self, interval=TASKBAR_MS)
        self._look.timeout.connect(self.tell)
        self._look.start()

    def tell(self) -> None:
        part = self._part() if self._window.isVisible() else None
        if part is None and not self._shown:
            return
        if self._list is None:
            self._list = _taskbar()
            if self._list is None:              # there is no taskbar to tell
                return self._look.stop()
        window = c_void_p(int(self._window.winId()))
        if part is None:
            _call(self._list, _STATE, window, c_int(NOTHING))
        else:                                   # each time: the taskbar may have been started again
            _call(self._list, _STATE, window, c_int(NORMAL))
            _call(self._list, _VALUE, window, c_ulonglong(max(1, round(part * STEPS))), c_ulonglong(STEPS))
        self._shown = part is not None
