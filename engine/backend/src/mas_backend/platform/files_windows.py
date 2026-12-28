"""Windows file calls whose sharing rules Python's own functions hide."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import msvcrt
import os

READ, DELETE, LIST_FOLDER = 0x80000000, 0x00010000, 0x0001
SHARE_READ, SHARE_WRITE, SHARE_DELETE = 1, 2, 4
OPEN_EXISTING, OPEN_FOLDER, OPEN_LINK = 3, 0x02000000, 0x00200000
RENAME_INFO = 3
DACL = 4
SHARING_VIOLATION = 32

TEXT, NUMBER, HANDLE, POINTER = wintypes.LPCWSTR, wintypes.DWORD, wintypes.HANDLE, ctypes.c_void_p
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = (TEXT, NUMBER, NUMBER, POINTER, NUMBER, NUMBER, HANDLE)
kernel32.CreateFileW.restype = HANDLE
kernel32.ReplaceFileW.argtypes = (TEXT, TEXT, TEXT, NUMBER, POINTER, POINTER)
kernel32.CopyFileW.argtypes = (TEXT, TEXT, wintypes.BOOL)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
advapi32.GetFileSecurityW.argtypes = (TEXT, NUMBER, POINTER, NUMBER, POINTER)
advapi32.SetFileSecurityW.argtypes = (TEXT, NUMBER, POINTER)
# PyDLL keeps the interpreter lock: no other thread runs between two renames.
rename_call = ctypes.PyDLL("kernel32", use_last_error=True).SetFileInformationByHandle
rename_call.argtypes = (HANDLE, ctypes.c_int, POINTER, NUMBER)


def done(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())


def long(path):
    """This form has no 260 character limit."""
    text = str(path)
    return text if text.startswith("\\\\?\\") else "\\\\?\\" + text


def open_file(path, access=READ, share=SHARE_READ | SHARE_WRITE | SHARE_DELETE, flags=0):
    """A descriptor. By default other programs may still write, rename and delete."""
    handle = kernel32.CreateFileW(long(path), access, share, None, OPEN_EXISTING, flags, None)
    done(handle != HANDLE(-1).value)
    return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)


@contextmanager
def opened(path, *how):
    descriptor = open_file(path, *how)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def rename(descriptor, path):
    """Rename an open file (DELETE access). FileExistsError if the name is taken."""
    name = long(path)
    length = len(name.encode("utf-16-le")) // 2

    class RenameInfo(ctypes.Structure):
        _fields_ = [("replace", NUMBER), ("root", HANDLE), ("bytes", NUMBER), ("name", wintypes.WCHAR * (length + 1))]

    info = RenameInfo(0, None, length * 2, name)
    done(rename_call(msvcrt.get_osfhandle(descriptor), RENAME_INFO, ctypes.byref(info), ctypes.sizeof(info)))


def replace(target, new, backup):
    """New takes the target's place, permissions, attributes, streams and creation time."""
    if not kernel32.ReplaceFileW(long(target), long(new), long(backup), 0, None, None):
        code = ctypes.get_last_error()
        # 1175 to 1177: one of the files could not be moved because somebody reads it.
        raise ctypes.WinError(SHARING_VIOLATION if 1175 <= code <= 1177 else code)


def twin(source, path):
    """Another file that carries the permissions, attributes and streams of the source."""
    source, path = long(source), long(path)
    try:
        os.link(source, path)
    except FileNotFoundError:
        raise
    except OSError:
        # USB sticks and some cloud folders have no hard links.
        done(kernel32.CopyFileW(source, path, True))
        size = NUMBER()
        advapi32.GetFileSecurityW(source, DACL, None, 0, ctypes.byref(size))
        permissions = ctypes.create_string_buffer(size.value)
        done(advapi32.GetFileSecurityW(source, DACL, permissions, size, ctypes.byref(size)))
        done(advapi32.SetFileSecurityW(path, DACL, permissions))
