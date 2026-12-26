"""API key storage in Windows Credential Manager. The key never touches a file."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_TYPE_GENERIC = 1
_PERSIST_LOCAL_MACHINE = 2
_NOT_FOUND = 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


_adv = ctypes.WinDLL("advapi32", use_last_error=True)
_adv.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
_adv.CredWriteW.restype = wintypes.BOOL
_adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                           ctypes.POINTER(ctypes.POINTER(_Credential))]
_adv.CredReadW.restype = wintypes.BOOL
_adv.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_adv.CredDeleteW.restype = wintypes.BOOL
_adv.CredFree.argtypes = [ctypes.c_void_p]


def _target(server: str) -> str:
    return f"Immichasa:{server}"        # the app's first name: a new one would lose the stored key


def save_key(server: str, key: str) -> None:
    blob = key.encode("utf-8")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    cred = _Credential(Type=_TYPE_GENERIC, TargetName=_target(server), CredentialBlobSize=len(blob),
                       CredentialBlob=buf, Persist=_PERSIST_LOCAL_MACHINE, UserName="api-key")
    if not _adv.CredWriteW(ctypes.byref(cred), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def load_key(server: str) -> str | None:
    ptr = ctypes.POINTER(_Credential)()
    if not _adv.CredReadW(_target(server), _TYPE_GENERIC, 0, ctypes.byref(ptr)):
        err = ctypes.get_last_error()
        if err == _NOT_FOUND:
            return None
        raise ctypes.WinError(err)
    try:
        c = ptr.contents
        return ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-8")
    finally:
        _adv.CredFree(ptr)


def delete_key(server: str) -> None:
    if not _adv.CredDeleteW(_target(server), _TYPE_GENERIC, 0):
        err = ctypes.get_last_error()
        if err != _NOT_FOUND:
            raise ctypes.WinError(err)
