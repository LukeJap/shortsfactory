"""Locks a short secret so only this Windows account on this PC can read it.

Used for the YouTube sign-in. Windows itself does the locking (DPAPI), so there
is no password of ours to lose. A copy of the file is useless anywhere else.
"""

from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import wintypes

_NO_WINDOWS = 0x1  # never ask the user anything


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _through_windows(name: str, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise OSError("The YouTube sign-in can only be kept safely on Windows for now.")
    given, made = _Blob(len(data), ctypes.create_string_buffer(data, len(data))), _Blob()
    work = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    if not work(ctypes.byref(given), None, None, None, None, _NO_WINDOWS, ctypes.byref(made)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(made.data, made.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(made.data, ctypes.c_void_p))


def lock(secret: str) -> str:
    return base64.b64encode(_through_windows("CryptProtectData", secret.encode())).decode()


def unlock(locked: str) -> str:
    """Raises OSError when it was locked by another account or PC."""
    try:
        data = base64.b64decode(locked, validate=True)
    except ValueError as exc:
        raise OSError("The saved sign-in is damaged.") from exc
    return _through_windows("CryptUnprotectData", data).decode()
