"""A minimal client for `codex app-server` over stdio (one JSON object per line)."""
import json
import queue
import subprocess
import threading
import time

from common import CLI, stop_tree


class AppServer:
    """Starts its own app-server process; it does not attach to the shared daemon of the Codex app."""

    def __init__(self, env, cwd, flags=()):
        self.process = subprocess.Popen([str(CLI["codex"]), "app-server", *flags], env=env, cwd=cwd, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        self.messages: queue.Queue = queue.Queue()
        self.notifications: list[dict] = []
        self.ident = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.process.stdout:
            try:
                self.messages.put(json.loads(raw))
            except ValueError:
                pass
        self.messages.put(None)

    def __enter__(self):
        self.call("initialize", dict(clientInfo=dict(name="mas_phase0_probe", title="MAS Phase 0 probe", version="0.0.1")))
        self._send(dict(method="initialized"))
        return self

    def __exit__(self, *_):
        stop_tree(self.process)

    def _send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()

    def call(self, method, params=None, timeout=30):
        self.ident += 1
        ident = self.ident
        self._send(dict(id=ident, method=method, params=params or {}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                message = self.messages.get(timeout=0.5)
            except queue.Empty:
                continue
            if message is None:
                return dict(error="app-server ended")
            if message.get("id") == ident and "method" not in message:
                return message.get("result") if "result" in message else dict(error=message.get("error"))
            self.notifications.append(message)
        return dict(error="timeout")

    def drain(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                message = self.messages.get(timeout=0.2)
            except queue.Empty:
                continue
            if message is None:
                break
            self.notifications.append(message)
        return self.notifications
