"""Zero-cost: a config folder of our own for ACP and -p, and what a listed MCP server inherits.

Usage: uv run --no-project --with psutil==7.2.2 probe_home.py
"""
import json
import subprocess
import sys
import time

import processes
from acp_client import AGY, HERE, NO_WINDOW, WORK, Acp, clean_env, redact
from probe_mcp import MARK, PYTHON, events, project, server
from probe_turn0 import clear, tier

HOME = WORK / "gemini-home"


def make_home(with_global=False, permissions=None, plugins_off=()):
    """Our own 'global' folder: optional marker server and permission rules. The owner's stays untouched."""
    config, cli = HOME / "config", HOME / "antigravity-cli"
    config.mkdir(parents=True, exist_ok=True)
    cli.mkdir(parents=True, exist_ok=True)
    servers = {"globalmarker": {"command": PYTHON, "args": [str(HERE / "marker_mcp.py"), str(MARK / "global.log"), "global"]}} if with_global else {}
    (config / "mcp_config.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    (cli / "settings.json").write_text(json.dumps({"permissions": permissions or {"allow": [], "deny": [], "ask": []}}), encoding="utf-8")
    # agy keeps the on/off state of plugins by name in config.json; a project's plugin can be named here too.
    (config / "config.json").write_text(json.dumps({"plugins": {"swarm": {"enabled": False}, **{n: {"enabled": False} for n in plugins_off}}}), encoding="utf-8")
    return HOME


if __name__ == "__main__":
    make_home()
    for flags in (["--gemini-dir", str(HOME)], ["--gemini_dir", str(HOME)]):
        r = subprocess.run([AGY, *flags, "--no-server", "usage", "--json"], cwd=project("p-plain"), env=clean_env(), capture_output=True,
                           timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        print(flags[0], "before a command: exit", r.returncode, redact(r.stdout.decode("utf-8", "replace"))[:90], redact(r.stderr.decode("utf-8", "replace"))[:160])
    for name in ("ANTIGRAVITY_GEMINI_DIR",):
        r = subprocess.run([AGY, "--no-server", "mcp", "list"], cwd=project("p-plain"), env=clean_env({name: str(make_home(True))}), capture_output=True,
                           timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        print(name, "-> `mcp list` shows our own server:", b"globalmarker" in r.stdout, "exit", r.returncode)
    r = subprocess.run([AGY, "--gemini_dir", str(make_home(True)), "mcp", "list"], cwd=project("p-plain"), env=clean_env(), capture_output=True,
                       timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    print("--gemini_dir -> `mcp list` shows our own server:", b"globalmarker" in r.stdout, "exit", r.returncode, r.stderr.decode()[:120])
    make_home()
    clear()
    acp = Acp("inherit", ["--process-per-session", "--gemini-dir", str(HOME)], cwd=project("p-plain"),
              env=clean_env({"MAS_AGENT_TOKEN": "fake-token", "GEMINI_API_KEY": "fake-key"}))
    acp.initialize()
    new = acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": [server("session")]}, 90)
    time.sleep(2)
    first = events("session")[0]
    print("listed server inherits: MAS_AGENT_TOKEN", first["token_seen"], "| GEMINI_API_KEY", first["key_seen"], "| tier", tier(new))
    print("close:", acp.close(), "agy now:", sorted(processes.agy_processes()))
