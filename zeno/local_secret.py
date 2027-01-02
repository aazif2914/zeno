"""Windows user-bound storage for opt-in local features."""
import ctypes
from ctypes import wintypes
import sys


class _Blob(ctypes.Structure):
    _fields_ = (("size", wintypes.DWORD), ("ptr", ctypes.c_void_p))


def _transform(data, encrypt):
    if sys.platform != "win32":
        raise ValueError("Windows account encryption is required for this setting.")
    raw = ctypes.create_string_buffer(data)
    src = _Blob(len(data), ctypes.cast(raw, ctypes.c_void_p))
    out = _Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("Windows could not access this protected setting.")
    try:
        return ctypes.string_at(out.ptr, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.ptr))


def protect(data: bytes) -> bytes:
    return _transform(data, True)


def reveal(data: bytes) -> bytes:
    return _transform(data, False)
