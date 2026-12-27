"""Read and answer a native dialog from outside, for the installed app, which no test code can enter.

    python dialog.py <text in the title> <button number, or -1 to only read>

Waits up to 30 s for a visible dialog, presses the button (0 is the first) and prints {"title", "text"}.
"""
import ctypes
from ctypes import wintypes
import json
import sys
import time

user32 = ctypes.WinDLL("user32")
CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.SendMessageW.argtypes = user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.EnumChildWindows.argtypes = [wintypes.HWND, CALLBACK, wintypes.LPARAM]
WM_GETTEXT, BM_CLICK, TDM_CLICK_BUTTON = 0x000D, 0x00F5, 0x0400 + 102
FIRST_BUTTON = 100  # Electron numbers the buttons of its dialogs from here


def text(window):
    buffer = ctypes.create_unicode_buffer(4096)
    user32.SendMessageW(window, WM_GETTEXT, 4096, ctypes.addressof(buffer))
    return buffer.value


def kind(window):
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(window, buffer, 256)
    return buffer.value


def windows(parent=None):
    found = []
    visit = CALLBACK(lambda window, _: found.append(window) or True)
    user32.EnumChildWindows(parent, visit, 0) if parent else user32.EnumWindows(visit, 0)
    return found


wanted, button = sys.argv[1], int(sys.argv[2])
for _ in range(300):
    dialog = next((w for w in windows() if user32.IsWindowVisible(w) and kind(w) == "#32770" and wanted in text(w)
                   and any(kind(c) in ("Button", "DirectUIHWND") for c in windows(w))), None)
    if dialog:
        time.sleep(0.5)
        children = windows(dialog)
        said = dict(title=text(dialog), text="\n".join(t for c in children if kind(c) == "Static" and (t := text(c))))
        plain = [c for c in children if kind(c) == "Button" and user32.IsWindowVisible(c)]
        if button >= 0 and any(kind(c) == "DirectUIHWND" for c in children):
            user32.PostMessageW(dialog, TDM_CLICK_BUTTON, FIRST_BUTTON + button, 0)
        elif button >= 0:
            user32.PostMessageW(plain[button], BM_CLICK, 0, 0)
        print(json.dumps(said))
        sys.exit()
    time.sleep(0.1)
sys.exit("no such dialog: " + wanted)
