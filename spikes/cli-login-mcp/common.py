"""Shared helpers for the Phase 0 login and MCP probes (standard library only).

Safety rules built in here, so no single probe can forget one:
- child processes get an allow-listed environment. No real key, token or base URL of this computer is passed on;
- fake key values are obvious fakes and are the only ones ever used;
- the deny proxy lets a CLI start fully but stops every request before it reaches a vendor (no TLS, no header seen);
- saved output goes through `redact`, which keeps an allow-list of fields and drops account data.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
LOGS = WORK / "logs"
DENY_PROXY = Path(os.environ.get("MAS_SPIKE_DENY_PROXY", r"D:\tools\net-deny-proxy\deny_proxy.py"))
NPM = Path(os.environ["APPDATA"]) / "npm/node_modules"
CLI = {
    "claude": Path.home() / ".local/bin/claude.exe",
    "codex": NPM / "@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe",
    "opencode": NPM / "opencode-ai/bin/opencode.exe",
}

FAKE = {
    "ANTHROPIC_API_KEY": "sk-ant-api03-FAKE-mas-desktop-phase0-this-is-not-a-key",
    "ANTHROPIC_AUTH_TOKEN": "FAKE-mas-desktop-phase0-auth-token",
    "CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-FAKE-mas-desktop-phase0-this-is-not-a-token",
    "OPENAI_API_KEY": "sk-proj-FAKE-mas-desktop-phase0-openai",
    "CODEX_API_KEY": "sk-proj-FAKE-mas-desktop-phase0-codex",
    "CODEX_ACCESS_TOKEN": "FAKE-mas-desktop-phase0-access-token",
    "GEMINI_API_KEY": "FAKE-mas-desktop-phase0-gemini",
    "GOOGLE_GENERATIVE_AI_API_KEY": "FAKE-mas-desktop-phase0-google",
    "MAS_AGENT_TOKEN": "FAKE-mas-desktop-phase0-agent-token",
}

# Same list as mas_backend.adapters.clean_environment, minus every key, token and proxy name.
ALLOWED = {
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME", "USERPROFILE", "APPDATA",
    "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "USERNAME", "USERDOMAIN", "LANG", "LC_ALL",
    "SYSTEMDRIVE", "HOMEDRIVE", "HOMEPATH", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS",
}


def environment(fake: tuple[str, ...] | list[str] = (), **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k.upper() in ALLOWED}
    env.update(MODEL_ROUTER="off", CLAUDE_MODEL_ROUTER="off", CODEX_MODEL_ROUTER="off",
               PYTHONUTF8="1", PYTHONIOENCODING="utf-8", NO_COLOR="1")
    env.update({name: FAKE[name] for name in fake})
    env.update(extra)
    return env


def denied(proxy_url: str) -> dict[str, str]:
    """Proxy settings that send every outside request into the deny proxy."""
    names = {name: proxy_url for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
    return {**names, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}


class DenyProxy:
    """D:\\tools\\net-deny-proxy as a child process of this probe; `attempts()` lists the refused targets."""

    def __init__(self, name: str):
        LOGS.mkdir(parents=True, exist_ok=True)
        self.log = LOGS / f"{name}.proxy.jsonl"
        self.ready = LOGS / f"{name}.proxy.url"
        for old in (self.log, self.ready):
            old.unlink(missing_ok=True)

    def __enter__(self):
        self.process = subprocess.Popen(
            [sys.executable, "-I", str(DENY_PROXY), "--log", str(self.log), "--ready-file", str(self.ready), "--seconds", "900"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(100):
            if self.ready.exists() and self.ready.read_text().strip():
                break
            time.sleep(0.05)
        self.url = self.ready.read_text().strip()
        return self

    def __exit__(self, *_):
        self.process.kill()
        self.process.wait()
        self.ready.unlink(missing_ok=True)

    def attempts(self) -> list[str]:
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line.strip()]
        return sorted({f"{r.get('host')}:{r.get('port')}" for r in rows})


def stop_tree(process: subprocess.Popen) -> None:
    """Stop one process this script started, together with the children it made. Never anything else."""
    if process.poll() is None:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()


def run_lines(argv, *, env, cwd, stdin: str | None = None, timeout: float = 60, until=None, linger: float = 0):
    """Run a CLI, return (exit code or None if stopped, stdout lines, stderr text).

    `until(line)` true: keep the process for `linger` more seconds, then stop its tree.
    """
    process = subprocess.Popen([str(a) for a in argv], env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
    lines: list[str] = []
    errors: list[bytes] = []
    q: queue.Queue[str | None] = queue.Queue()

    def read_out():
        for raw in process.stdout:
            q.put(raw.decode("utf-8", "replace").rstrip("\r\n"))
        q.put(None)

    threading.Thread(target=read_out, daemon=True).start()
    err_thread = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
    err_thread.start()
    try:
        if stdin is not None:
            process.stdin.write(stdin.encode("utf-8"))
        process.stdin.close()
    except OSError:
        pass
    deadline = time.monotonic() + timeout
    stopped = False
    while True:
        try:
            line = q.get(timeout=max(0.05, min(0.5, deadline - time.monotonic())))
        except queue.Empty:
            if time.monotonic() >= deadline:
                stopped = True
                break
            continue
        if line is None:
            break
        lines.append(line)
        if until and until(line):
            until = None
            stopped = True
            deadline = min(deadline, time.monotonic() + linger)
            if not linger:
                break
    if stopped or process.poll() is None:
        try:
            process.wait(0.5 if stopped else 10)
        except subprocess.TimeoutExpired:
            stopped = True
    code = None if stopped and process.poll() is None else process.poll()
    stop_tree(process)
    err_thread.join(5)
    return code, lines, (errors[0].decode("utf-8", "replace") if errors else "")


SECRET = re.compile(r"(sk-[A-Za-z0-9_\-*]{4,}|eyJ[A-Za-z0-9_\-.]{10,}|[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"
                    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)


def redact(text: str) -> str:
    """Free text: hide fake and real key shapes, tokens, e-mail addresses, ids and the user's folder name."""
    for name, value in FAKE.items():
        text = text.replace(value, f"<fake {name}>")
    text = SECRET.sub("<redacted>", text)
    return text.replace(str(Path.home()), "~").replace(Path.home().as_posix(), "~")


def pick(value: dict, *names: str) -> dict:
    """Keep only named fields; list the names (not the values) of everything dropped."""
    kept = {n: value[n] for n in names if n in value}
    other = sorted(set(value) - set(kept))
    return {**kept, **({"_other_fields_not_saved": other} if other else {})}


def save(name: str, data) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / f"{name}.json").write_text(redact(json.dumps(data, indent=2, ensure_ascii=False)) + "\n", encoding="utf-8")


def show(title: str, data) -> None:
    print(f"== {title}\n{redact(json.dumps(data, indent=2, ensure_ascii=False))}", flush=True)
