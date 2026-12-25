"""Starts a turn that cannot reach any model (the endpoint is a closed local port) to see which MCP
servers the first turn loads. No model run, so it can be repeated freely.

Usage: uv run --no-project --with psutil==7.2.2 probe_offline_turn.py [case ...]
"""
import json
import sys
import time

from acp_client import WORK, Acp, RpcError, clean_env, redact
from probe_home import HOME, make_home
from probe_mcp import events, project, server
from probe_turn0 import clear

CLOSED = "http://127.0.0.1:9"


def settings(**values):
    path = HOME / "antigravity-cli/settings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(values)
    path.write_text(json.dumps(data), encoding="utf-8")


def turn(name, folder, servers=(), flags=(), wait=12, extra=None):
    clear()
    acp = Acp("offline-" + name, ["--process-per-session", "--gemini-dir", str(HOME), "--cloud_code_endpoint", CLOSED, *flags], cwd=folder, env=clean_env())
    outcome = "?"
    try:
        acp.initialize()
        new = acp.call("session/new", {"cwd": str(folder), "mcpServers": list(servers), **(extra or {})}, 90)
        q = acp.begin("session/prompt", {"sessionId": new["sessionId"], "prompt": [{"type": "text", "text": "hi"}]})
        until = time.monotonic() + wait
        while time.monotonic() < until and q.empty():
            time.sleep(0.2)
        outcome = "no answer in time" if q.empty() else redact(json.dumps(q.get()))[:200]
        acp.notify("session/cancel", {"sessionId": new["sessionId"]})
    except RpcError as e:
        outcome = "error " + redact(str(e))[:200]
    time.sleep(2)
    started = {k: any(e["event"] == "start" for e in events(k)) for k in ("session", "plugin", "global")}
    print(f"{name:28} started: {started} | outcome: {outcome} | close: {acp.close()}")
    return started


def main(chosen):
    plug = project("p-plugin", True)
    cases = {
        "A global+plugin": lambda: (make_home(True), turn("A", plug)),
        "B plugin only": lambda: (make_home(False), turn("B", plug)),
        "C plain, no servers": lambda: (make_home(False), turn("C", project("p-plain"))),
        "D plain, one chosen": lambda: (make_home(False), turn("D", project("p-plain"), [server("session")])),
    }
    for name, run in cases.items():
        if not chosen or name[0] in chosen:
            print("--", name)
            run()


if __name__ == "__main__":
    main(sys.argv[1:])
