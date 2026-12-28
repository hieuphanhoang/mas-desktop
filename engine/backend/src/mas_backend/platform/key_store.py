"""API keys in Windows Credential Manager. There is no plain-text fallback."""
import ctypes
from ctypes import wintypes as w
import os
from typing import Protocol

GENERIC, LOCAL_MACHINE = 1, 2  # an entry of this Windows user that stays on this computer
NOT_FOUND = 1168
MAX_BYTES = 5 * 512


class KeyStoreUnavailable(Exception):
    """The key was not stored, read or removed."""


class KeyStore(Protocol):
    def put(self, name: str, label: str, key: str) -> None: ...
    def get(self, name: str) -> str | None: ...
    def delete(self, name: str) -> None: ...


class _Credential(ctypes.Structure):
    _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR),
                ("LastWritten", w.FILETIME), ("CredentialBlobSize", w.DWORD), ("CredentialBlob", ctypes.c_void_p),
                ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]


class WindowsKeyStore:
    def __init__(self):
        self.api = ctypes.WinDLL("advapi32", use_last_error=True)
        self.api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), w.DWORD]
        self.api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential))]
        self.api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        for call in (self.api.CredWriteW, self.api.CredReadW, self.api.CredDeleteW):
            call.restype = w.BOOL
        self.api.CredFree.argtypes = [ctypes.c_void_p]
        self.api.CredFree.restype = None

    @staticmethod
    def failed(action):
        # The number only: Windows never puts the key into an error, and neither does MAS.
        return KeyStoreUnavailable(f"Windows Credential Manager could not {action} the key (error {ctypes.get_last_error()}).")

    def put(self, name, label, key):
        data = key.encode("utf-8")
        if len(data) > MAX_BYTES:
            raise KeyStoreUnavailable("The key is longer than Windows Credential Manager can hold.")
        blob = ctypes.create_string_buffer(data, len(data))
        entry = _Credential(Type=GENERIC, TargetName=name, UserName=label, Persist=LOCAL_MACHINE,
                            Comment="Stored by MAS Desktop", CredentialBlobSize=len(data),
                            CredentialBlob=ctypes.cast(blob, ctypes.c_void_p))
        if not self.api.CredWriteW(ctypes.byref(entry), 0):
            raise self.failed("store")

    def get(self, name):
        entry = ctypes.POINTER(_Credential)()
        if not self.api.CredReadW(name, GENERIC, 0, ctypes.byref(entry)):
            if ctypes.get_last_error() == NOT_FOUND:
                return None
            raise self.failed("read")
        try:
            found = entry.contents
            return ctypes.string_at(found.CredentialBlob, found.CredentialBlobSize).decode("utf-8")
        except UnicodeDecodeError:
            raise KeyStoreUnavailable("Another program changed this key in Windows Credential Manager.") from None
        finally:
            self.api.CredFree(entry)

    def delete(self, name):
        if not self.api.CredDeleteW(name, GENERIC, 0) and ctypes.get_last_error() != NOT_FOUND:
            raise self.failed("remove")


class NoKeyStore:
    """Other systems: refuse instead of writing a key into a file."""

    def refuse(self, *_):
        raise KeyStoreUnavailable("API keys can be stored on Windows only.")

    put = delete = refuse

    def get(self, name):
        return None


def system_key_store() -> KeyStore:
    return WindowsKeyStore() if os.name == "nt" else NoKeyStore()
