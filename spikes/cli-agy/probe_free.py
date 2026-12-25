"""Zero-cost ACP probes: initialize and session/new only, no model turn.

Usage: uv run --no-project --with psutil==7.2.2 probe_free.py [initialize]
"""
import json
import sys
import time

import processes
from acp_client import WORK, Acp, RpcError, redact


def show(title, value):
    print(f"--- {title}\n{redact(json.dumps(value, indent=1, ensure_ascii=False))}")


def initialize():
    project = WORK / "p-plain"
    project.mkdir(parents=True, exist_ok=True)
    before = set(processes.agy_processes())
    acp = Acp("free-initialize", ["--process-per-session"], cwd=project)
    begun = time.monotonic()
    show("initialize", acp.initialize())
    print("initialize seconds", round(time.monotonic() - begun, 2))
    try:
        begun = time.monotonic()
        result = acp.call("session/new", {"cwd": str(project), "mcpServers": []}, 90)
        print("session/new seconds", round(time.monotonic() - begun, 2))
        show("session/new", result)
    except RpcError as e:
        show("session/new error", e.error)
    time.sleep(2)
    show("processes", processes.tree(acp.process.pid))
    show("notifications", [m for _, m in acp.updates][:6])
    mine = {p for p, *_ in processes.tree(acp.process.pid)} | (set(processes.agy_processes()) - before)
    code, seconds = acp.close()
    time.sleep(1)
    print("close: exit", code, "after", seconds, "s; still alive:", processes.alive(mine))
    print("stderr lines:", len(acp.stderr), acp.stderr[:3])


if __name__ == "__main__":
    {"initialize": initialize}[sys.argv[1] if len(sys.argv) > 1 else "initialize"]()
