"""Windows DPAPI-backed storage for user-entered API credentials.

Encrypted values are bound to the Windows user that runs the API server.
The database never stores unencrypted keys. Do not log plaintext or exceptions.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


class CredentialVaultError(RuntimeError):
    pass


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _protect(raw: bytes, *, decrypt: bool) -> bytes:
    if sys.platform != "win32":
        raise CredentialVaultError("Direct API Key storage requires Windows DPAPI")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.restype = wintypes.BOOL
    if decrypt:
        operation.argtypes = [
            ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
        ]
    else:
        operation.argtypes = [
            ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
        ]
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    source = DATA_BLOB(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = DATA_BLOB()
    args = [ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(output)]
    try:
        if not operation(*args):
            raise CredentialVaultError("Windows could not protect or retrieve the API Key")
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        if output.pbData:
            kernel.LocalFree(ctypes.cast(output.pbData, ctypes.c_void_p))


def protect_api_key(api_key: str) -> bytes:
    if not api_key or not api_key.strip():
        raise CredentialVaultError("API Key must not be empty")
    return _protect(api_key.encode("utf-8"), decrypt=False)


def reveal_api_key(encrypted: bytes) -> str:
    if not encrypted:
        raise CredentialVaultError("Encrypted API Key missing")
    try:
        return _protect(encrypted, decrypt=True).decode("utf-8")
    except UnicodeError as exc:
        raise CredentialVaultError("Stored API Key is invalid") from None



def resolve_environment_api_key(row: object) -> str:
    """Backend-only; never call from routes that serialize responses.

    Prefer the Windows-protected page credential; retain legacy env var
    references for old configuration records.
    """
    import os
    encrypted = getattr(row, "credential_ciphertext", None)
    if encrypted is not None:
        return reveal_api_key(encrypted)
    reference = getattr(row, "credential_env_var", "")
    if not reference:
        raise CredentialVaultError("No API Key configured for this environment")
    key = os.environ.get(reference)
    if not key:
        raise CredentialVaultError("Legacy API credential environment variable is not set")
    return key
