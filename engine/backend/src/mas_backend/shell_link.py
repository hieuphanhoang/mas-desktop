"""Private pipe between the engine and the MAS Desktop window that started it.

Desktop -> engine (stdin): one JSON line {"secret": "<64 hex digits>"}, then nothing.
The pipe stays open: its end means the window is gone, and the engine stops by itself.
Engine -> desktop (stdout): JSON lines {"event": "ready" | "failed" | "stopped", ...}.
"""
import json
import os
import re
import sys
import threading

HARD_STOP_SECONDS = 15


class ShellLink:
    def __init__(self):
        # Keep both pipes to ourselves: agents, terminals and stray print() calls
        # get the null device and stderr instead.
        self.reader = os.fdopen(os.dup(0), "rb", buffering=0)
        self.writer = os.fdopen(os.dup(1), "wb", buffering=0)
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
        os.dup2(2, 1)
        sys.stdin = open(0, "r", closefd=False)

    def secret(self):
        line = bytearray()
        while len(line) < 4096:
            char = self.reader.read(1)
            if not char or char == b"\n":
                break
            line += char
        try:
            value = json.loads(line)["secret"]
        except (ValueError, KeyError, TypeError):
            value = None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("Expected the start secret of MAS Desktop on standard input.")
        return value

    def send(self, event, **data):
        try:
            self.writer.write((json.dumps(dict(event=event, **data)) + "\n").encode())
        except OSError:
            pass  # the window is gone; the watcher stops the engine

    def watch(self, stop):
        """Call stop() once the window quits or crashes, and never outlive it for long."""
        def wait():
            try:
                while self.reader.read(4096):
                    pass
            except OSError:
                pass
            limit = threading.Timer(HARD_STOP_SECONDS, os._exit, args=(3,))
            limit.daemon = True
            limit.start()
            stop()
        threading.Thread(target=wait, name="shell-link", daemon=True).start()
