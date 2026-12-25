"""Small ACP (Agent Client Protocol) client for `agy acp`, used only for the Phase 0 tests.

It starts one ACP server, speaks newline-delimited JSON-RPC over its pipes, answers permission
requests with a chosen policy, and records the whole exchange (redacted) as JSON lines.
"""
import json
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
AGY = os.environ.get("AGY_EXE", "agy")

# Every variable that could move a run to a key or another endpoint. They are removed from each test
# process; a test puts a fake value back only when that is the point of the test.
LOGIN_NAMES = re.compile(r"(?i)^(GEMINI_|GOOGLE_|ANTIGRAVITY_|AGY_|VERTEX|CLOUDSDK_|GCP_|GCLOUD_|ANTHROPIC_|OPENAI_)")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if not LOGIN_NAMES.match(k) and k not in ("CLAUDECODE", "CODEX_THREAD_ID")}
    env["MODEL_ROUTER"] = "off"
    env.update(extra or {})
    return env


def redact(text):
    text = EMAIL.sub("<email>", text)
    return re.sub(r'("(?:[a-zA-Z_]*project(?:Id|_id)?|account|accountName|displayName|userName)"\s*:\s*)"[^"]*"', r'\1"<redacted>"', text)


class RpcError(Exception):
    def __init__(self, error):
        super().__init__(json.dumps(error)[:600])
        self.error = error


class Acp:
    """One ACP server process. `permission` is a function(params) -> optionId or None (= cancelled)."""

    def __init__(self, name, args=(), env=None, cwd=None, permission=None, capabilities=None):
        self.log = WORK / "logs" / f"{name}.jsonl"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.write_text("", encoding="utf-8")
        self.permission = permission or (lambda params: None)
        self.capabilities = capabilities if capabilities is not None else {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}
        self.next_id, self.waiting, self.updates, self.requests = 1, {}, [], []
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.argv = [AGY, "acp", *args]
        self.process = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        cwd=cwd, env=env or clean_env(), creationflags=NO_WINDOW)
        self.stderr = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_error, daemon=True).start()

    def note(self, direction, message):
        line = json.dumps({"t": round(time.monotonic() - self.started, 3), "dir": direction, "msg": message}, ensure_ascii=False)
        with self.lock, self.log.open("a", encoding="utf-8") as stream:
            stream.write(redact(line) + "\n")

    def _read_error(self):
        for raw in self.process.stderr:
            self.stderr.append(redact(raw.decode("utf-8", "replace").rstrip()))

    def _read(self):
        for raw in self.process.stdout:
            try:
                message = json.loads(raw)
            except ValueError:
                self.note("bad", raw.decode("utf-8", "replace")[:500])
                continue
            self.note("in", message)
            if "method" in message and "id" in message:
                threading.Thread(target=self._serve, args=(message,), daemon=True).start()
            elif "method" in message:
                self.updates.append((time.monotonic() - self.started, message))
            else:
                self.waiting.pop(message.get("id"), queue.Queue()).put(message)
        self.note("eof", None)
        for q in list(self.waiting.values()):
            q.put({"error": {"code": 0, "message": "the ACP server closed its output"}})

    def _serve(self, message):
        self.requests.append(message)
        if message["method"] == "session/request_permission":
            option = self.permission(message["params"])
            outcome = {"outcome": "selected", "optionId": option} if option else {"outcome": "cancelled"}
            self.send({"jsonrpc": "2.0", "id": message["id"], "result": {"outcome": outcome}})
        else:
            self.send({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "not offered by this client"}})

    def send(self, message):
        self.note("out", message)
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()

    def begin(self, method, params):
        q = queue.Queue()
        with self.lock:
            ident, self.next_id = self.next_id, self.next_id + 1
            self.waiting[ident] = q
        self.send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
        return q

    def finish(self, q, timeout=60):
        message = q.get(timeout=timeout)
        if "error" in message:
            raise RpcError(message["error"])
        return message["result"]

    def call(self, method, params, timeout=60):
        return self.finish(self.begin(method, params), timeout)

    def notify(self, method, params):
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def initialize(self):
        return self.call("initialize", {"protocolVersion": 1, "clientCapabilities": self.capabilities,
                                        "clientInfo": {"name": "mas-desktop-spike", "version": "0"}})

    def text(self, since=0):
        parts = []
        for _, m in self.updates[since:]:
            update = m.get("params", {}).get("update", {})
            if update.get("sessionUpdate") == "agent_message_chunk":
                parts.append(update.get("content", {}).get("text", ""))
        return "".join(parts)

    def close(self, timeout=15):
        """Close stdin and wait: the clean stop. Returns (exit code or None, seconds)."""
        begun = time.monotonic()
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            return self.process.wait(timeout), round(time.monotonic() - begun, 2)
        except subprocess.TimeoutExpired:
            return None, round(time.monotonic() - begun, 2)
