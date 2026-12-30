"""
core/secretstore.py - API keys in the settings file, readable only here.

config/api_keys.json is a plain JSON file. A key written there as-is is
readable by anything that copies the file: a backup, a sync folder, a support
zip, another account with access to the folder. So every secret in
it (gemini_api_key, a provider's api_key, a plugin's bot_token...) is stored
encrypted, and opened again when the settings are read.

    protect(value)       -> the string to store
    reveal(stored)       -> the value, or "" when it cannot be opened here
    protect_tree(data)   -> a copy of the settings with every secret protected
    reveal_tree(data)    -> a copy with every protected value opened
    is_secret_name(key)  -> whether a setting of that name is a secret

WINDOWS
    DPAPI (CryptProtectData), user scope: only this Windows account on this
    computer can open it - the account's own login secret is the key, so there
    is nothing of ours to store or lose. It does NOT stop a program already
    running as this user; nothing stored on the computer can. It stops the
    file from being enough.

ELSEWHERE (Linux, macOS)
    AES-256-GCM with a random key of this program, which core/oskey keeps: in the
    desktop's Secret Service, or in a private file in the user's config folder
    (always the file on macOS). When no key can be had in this run,
    available() is False and values are stored as they are.

MIGRATION
    A plain key from an older version reads as it is, and is encrypted the next
    time the settings are written (memory/config_manager). A protected value
    copied to another computer or account does not open there and reads as "":
    the key has to be entered again, never sent anywhere.

FORMAT
    "dpapi1:<base64>" (Windows) or "aead1:<base64 nonce+ciphertext>" (elsewhere)
    when protected; anything else is a plain value. A value from the other kind
    of system does not open here and reads as "".

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import base64
import os
import sys

_DPAPI = "dpapi1:"
_AEAD = "aead1:"
_PREFIX = _DPAPI if sys.platform == "win32" else _AEAD   # what protect() writes here
_NONCE = 12

# Elsewhere than Windows: protect with the key core/oskey keeps. Tests turn it off.
os_key = True
# Bound into every value. Deliberately not the setting's name: settings get
# renamed and moved between versions, and a moved value must still open.
_ENTROPY = b"vortis|settings"

# Setting names that hold a secret, by their ending (lower case).
_SECRET_ENDINGS = ("api_key", "_token", "_secret", "password")
_SECRET_NAMES = {"token", "secret"}


def is_secret_name(key) -> bool:
    k = str(key or "").lower()
    return k in _SECRET_NAMES or k.endswith(_SECRET_ENDINGS)


def _key() -> bytes | None:
    if not os_key:
        return None
    from core import oskey
    return oskey.key()


def available() -> bool:
    """True when protect() really protects on this system."""
    return sys.platform == "win32" or _key() is not None


def is_protected(stored) -> bool:
    return isinstance(stored, str) and stored.startswith((_DPAPI, _AEAD))


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, ctypes.POINTER(_Blob),
                                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(_Blob)]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                                            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(_Blob)]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
    _UI_FORBIDDEN = 0x1          # CRYPTPROTECT_UI_FORBIDDEN: never show a prompt

    def _blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _call(fn, data: bytes) -> bytes:
        inp, _keep1 = _blob(data)
        ent, _keep2 = _blob(_ENTROPY)
        out = _Blob()
        if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out)):
            raise OSError(ctypes.get_last_error(), "DPAPI refused")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def _protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data)

    def _unprotect(data: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, data)

else:
    def _aead():
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        k = _key()
        if k is None:
            raise OSError("no key on this system")
        return AESGCM(k)

    def _protect(data: bytes) -> bytes:
        nonce = os.urandom(_NONCE)
        return nonce + _aead().encrypt(nonce, data, _ENTROPY)

    def _unprotect(data: bytes) -> bytes:
        return _aead().decrypt(data[:_NONCE], data[_NONCE:], _ENTROPY)


def protect(value, name: str = "") -> str:
    """The string to store for `value` (`name` is accepted for Academy plugins and not used). "" and non-strings stay as they are;
    a value already protected is returned unchanged."""
    if not isinstance(value, str) or not value or is_protected(value) or not available():
        return value
    try:
        return _PREFIX + base64.b64encode(_protect(value.encode("utf-8"))).decode("ascii")
    except Exception:
        return value        # never lose a key because protection failed


# Opened values, by stored form: the settings are read many times a second,
# and each stored form opens to the same value for as long as it exists.
_opened: dict[str, str] = {}


def reveal(stored, name: str = "", cache: bool = True) -> str:
    """The value behind `stored`; a plain value as it is; "" when a protected
    value does not open on this computer and account."""
    if not is_protected(stored):
        return stored
    if not stored.startswith(_PREFIX):
        return ""           # protected on another kind of system
    hit = _opened.get(stored)
    if hit is not None:
        return hit
    try:
        value = _unprotect(base64.b64decode(stored[len(_PREFIX):], validate=True)).decode("utf-8")
    except Exception:
        return ""
    if not cache:
        return value
    if len(_opened) > 256:
        _opened.clear()
    _opened[stored] = value
    return value


def reveal_tree(data):
    """`data` with every protected string opened, at any depth. Returns the
    same object when nothing in it is protected (the common case: no copy)."""
    if isinstance(data, dict):
        out = None
        for k, v in data.items():
            nv = reveal_tree(v)
            if nv is not v:
                if out is None:
                    out = dict(data)
                out[k] = nv
        return data if out is None else out
    if isinstance(data, list):
        items = [reveal_tree(v) for v in data]
        return data if all(a is b for a, b in zip(items, data)) else items
    if is_protected(data):
        return reveal(data)
    return data


def protect_tree(data):
    """A copy of `data` with every plain value under a secret name protected.
    Unchanged (the same object) where there is nothing to protect."""
    if isinstance(data, dict):
        out = None
        for k, v in data.items():
            if isinstance(v, str) and v and is_secret_name(k) and not is_protected(v):
                nv = protect(v)
            elif isinstance(v, (dict, list)):
                nv = protect_tree(v)
            else:
                nv = v
            if nv is not v:
                if out is None:
                    out = dict(data)
                out[k] = nv
        return data if out is None else out
    if isinstance(data, list):
        items = [protect_tree(v) for v in data]
        return data if all(a is b for a, b in zip(items, data)) else items
    return data
