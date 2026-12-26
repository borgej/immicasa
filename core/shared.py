"""A lock that all windows of the app have together. Qt-free."""

from __future__ import annotations

import ctypes
import hashlib
import os
from ctypes import wintypes

SYNCHRONIZE = 0x100000                                          # the right to wait for a lock, and no more
FREE, LEFT, TIMEOUT, FOREVER = 0x0, 0x80, 0x102, 0xFFFFFFFF     # LEFT: whoever had it was stopped
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateMutexW.argtypes, _kernel.CreateMutexW.restype = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE
_kernel.OpenMutexW.argtypes, _kernel.OpenMutexW.restype = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR), wintypes.HANDLE
_kernel.WaitForSingleObject.argtypes = wintypes.HANDLE, wintypes.DWORD
_kernel.WaitForSingleObject.restype = wintypes.DWORD
_kernel.ReleaseMutex.argtypes = _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)


class Shared:
    """One thread in one window has it at a time, and may take it again. Windows gives it back when a program is stopped."""

    def __init__(self, file):
        """The windows that use this file share the lock."""
        name = "Global\\ImmiCasa-" + hashlib.sha1(os.path.normcase(os.path.abspath(file)).encode("utf-8", "surrogatepass")).hexdigest()
        self._handle = (_kernel.CreateMutexW(None, False, name)
                        or _kernel.OpenMutexW(SYNCHRONIZE, False, name)     # the other window runs as administrator
                        or _kernel.CreateMutexW(None, False, None))

    def acquire(self, seconds: float | None = None) -> bool:
        """False if it was still taken after so long."""
        answer = _kernel.WaitForSingleObject(self._handle, FOREVER if seconds is None else round(seconds * 1000))
        if answer not in (FREE, LEFT, TIMEOUT):
            raise ctypes.WinError(ctypes.get_last_error())
        return answer != TIMEOUT

    def release(self) -> None:
        _kernel.ReleaseMutex(self._handle)

    def __enter__(self) -> None:
        self.acquire()

    def __exit__(self, *_exc) -> None:
        self.release()

    def __del__(self):
        _kernel.CloseHandle(self._handle)
