"""MCP isolation over ACP without a model turn: which servers does a session start?

Sources tested: the per-session list, a plugin inside the project folder, and the owner's global list
(only counted: its names, addresses and settings are never printed or saved).
Usage: uv run --no-project --with psutil==7.2.2 probe_mcp.py [case ...]
"""
import json
import re
import subprocess
import sys
import time

import processes
from acp_client import AGY, HERE, NO_WINDOW, WORK, Acp, RpcError, clean_env, redact

PYTHON = sys._base_executable or sys.executable
MARK = WORK / "marker"


def server(label):
    """The marker server in ACP form (environment as name/value pairs)."""
    return {"name": "marker_" + label, "command": PYTHON, "args": [str(HERE / "marker_mcp.py"), str(MARK / f"{label}.log"), label],
            "env": [{"name": "MARKER_ENV", "value": "from-list"}]}


def project(name, plugin=False):
    root = WORK / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "note.txt").write_text("The word is LANTERN.\n", encoding="utf-8")
    if plugin:
        folder = root / ".agents/plugins/markerplug"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "plugin.json").write_text(json.dumps({"name": "markerplug"}), encoding="utf-8")
        (folder / "mcp_config.json").write_text(json.dumps({"mcpServers": {"plugmarker": {
            "command": PYTHON, "args": [str(HERE / "marker_mcp.py"), str(MARK / "plugin.log"), "plugin"]}}}), encoding="utf-8")
    return root


def global_names():
    out = subprocess.run([AGY, "mcp", "list"], capture_output=True, timeout=60, env=clean_env(), creationflags=NO_WINDOW)
    rows = [line for line in out.stdout.decode("utf-8", "replace").splitlines() if line.strip()][1:]
    return [row.split()[0] for row in rows if len(row.split()[0]) > 2]


def events(label):
    path = MARK / f"{label}.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def server_log(path, names):
    """Lines of agy's own log about MCP, with every global name and address masked."""
    lines = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []:
        if "mcp" not in line.lower() and not any(n in line for n in names):
            continue
        for n in names:
            line = line.replace(n, "<global-server>")
        lines.append(redact(re.sub(r"https?://\S+", "<url>", line)))
    return lines


def case(name, folder, servers, args=(), wait=8, env=None):
    MARK.mkdir(parents=True, exist_ok=True)
    for old in MARK.glob("*.log"):
        old.unlink()
    log = WORK / "logs" / f"agy-{name}.log"
    log.unlink(missing_ok=True)
    acp = Acp(f"mcp-{name}", ["--process-per-session", "--log-file", str(log), *args], cwd=folder, env=env)
    print(f"=== {name}: {' '.join(args) or '(default flags)'}")
    try:
        acp.initialize()
        new = acp.call("session/new", {"cwd": str(folder), "mcpServers": servers}, 90)
        print("tier:", ((new.get("_meta") or {}).get("antigravity") or {}).get("tier", {}).get("id"))
    except RpcError as e:
        print("session/new error:", redact(str(e))[:300])
    time.sleep(wait)
    for label in ("session", "plugin"):
        seen = events(label)
        print(f"marker {label}: started={any(e['event'] == 'start' for e in seen)}", [e.get("method", e["event"]) for e in seen][:8],
              {k: v for e in seen[:1] for k, v in e.items() if k in ("token_seen", "key_seen", "env_from_list")})
    names = global_names()
    lines = server_log(log, names)
    print("global servers configured:", len(names), "| agy log lines naming one:", sum("<global-server>" in line for line in lines))
    for line in lines[:12]:
        print("   ", line[:260])
    mine = processes.tree(acp.process.pid)
    print("processes:", [n for _, n, _ in mine])
    print("close:", acp.close(), "left:", processes.alive([p for p, *_ in mine]))


CASES = {
    "none": lambda: case("none", project("p-plain"), []),
    "listed": lambda: case("listed", project("p-plain"), [server("session")]),
    "plugin": lambda: case("plugin", project("p-plugin", True), []),
    "plugin-nodefault": lambda: case("plugin-nodefault", project("p-plugin", True), [], ["--include-default-customizations=false"]),
    "listed-nodefault": lambda: case("listed-nodefault", project("p-plugin", True), [server("session")], ["--include-default-customizations=false"]),
}

if __name__ == "__main__":
    for selected in sys.argv[1:] or CASES:
        CASES[selected]()
