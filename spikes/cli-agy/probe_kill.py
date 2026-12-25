"""Zero-cost: the ACP front process is killed (as in a crash of its parent). Does anything below it stay?

Usage: uv run --no-project --with psutil==7.2.2 probe_kill.py
"""
import json
import time

import processes
from acp_client import WORK, Acp
from probe_home import HOME, make_home
from probe_mcp import events, project, server
from probe_turn0 import clear

make_home()
for how in ("front killed", "worker killed"):
    clear()
    acp = Acp("kill", ["--process-per-session", "--gemini-dir", str(HOME)], cwd=project("p-plain"))
    acp.initialize()
    new = acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": [server("session")]}, 90)
    time.sleep(2)
    members = processes.tree(acp.process.pid)
    worker = next(pid for pid, name, args in members if "--worker" in args)
    pids = [pid for pid, *_ in members]
    begun = time.monotonic()
    (acp.process.kill() if how == "front killed" else processes.psutil.Process(worker).kill())
    left = pids
    while left and time.monotonic() - begun < 10:
        time.sleep(0.1)
        left = processes.alive(pids)
    print(f"{how}: {len(pids)} processes before, left after {round(time.monotonic() - begun, 1)} s:", [(p, n) for p, n, _ in members if p in left],
          "| MCP server ended by itself:", events("session")[-1]["event"])
    if how == "worker killed":
        try:
            acp.call("session/prompt", {"sessionId": new["sessionId"], "prompt": [{"type": "text", "text": "/usage"}]}, 20)
            print("the front still answers for that session")
        except Exception as e:  # noqa: BLE001 - the point is to show what a caller sees
            print("a prompt to the dead session:", type(e).__name__, str(e)[:200])
    print("close:", acp.close())
modes = [json.loads(line)["msg"]["result"]["modes"]["currentModeId"] for name in ("run-1", "run-2") for line in (WORK / f"logs/{name}.jsonl").read_text(encoding="utf-8").splitlines()
         if isinstance(json.loads(line)["msg"], dict) and "modes" in (json.loads(line)["msg"].get("result") or {})]
print("mode of an ACP session (owner's folder, own folder):", modes)
