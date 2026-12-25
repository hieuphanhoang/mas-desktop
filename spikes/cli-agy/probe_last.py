"""Last zero-cost checks: login seen over ACP with a key provider, hiding variables from an MCP server,
and which conversations these tests left in the owner's own agy history.

Usage: uv run --no-project --with psutil==7.2.2 probe_last.py
"""
import json
import subprocess
import time

from acp_client import AGY, NO_WINDOW, WORK, Acp, RpcError, clean_env, redact
from probe_home import HOME, make_home
from probe_login import FAKE
from probe_mcp import events, project, server
from probe_offline_turn import settings
from probe_turn0 import clear, tier


def login_over_acp():
    for title, env, values in (("sign-in, key present", {"GEMINI_API_KEY": FAKE}, {}),
                               ("provider gemini, key present", {"GEMINI_API_KEY": FAKE}, {"modelProvider": "gemini"}),
                               ("provider gemini, no key", {}, {"modelProvider": "gemini"})):
        make_home()
        settings(**values)
        acp = Acp("last-login", ["--process-per-session", "--gemini-dir", str(HOME)], env=clean_env(env), cwd=project("p-plain"))
        try:
            acp.initialize()
            new = acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": []}, 60)
            print(f"{title:30} tier {tier(new)} | models {len(new['models']['availableModels'])} | meta {json.dumps(new.get('_meta'))[:160]}")
        except RpcError as e:
            print(f"{title:30} error {redact(str(e))[:260]}")
        acp.close()
        r = subprocess.run([AGY, "--gemini_dir", str(HOME), "--no-server", "usage", "--json"], env=clean_env(env), cwd=project("p-plain"),
                           capture_output=True, timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        print(f"{'':30} usage exit {r.returncode}: {redact((r.stdout + r.stderr).decode('utf-8', 'replace'))[:130]!r}")
    make_home()


def hide_variables():
    clear()
    entry = server("session")
    entry["env"] += [{"name": "MAS_AGENT_TOKEN", "value": ""}, {"name": "GEMINI_API_KEY", "value": ""}]
    acp = Acp("last-hide", ["--process-per-session", "--gemini-dir", str(HOME)], cwd=project("p-plain"),
              env=clean_env({"MAS_AGENT_TOKEN": "fake-token", "GEMINI_API_KEY": FAKE}))
    acp.initialize()
    acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": [entry]}, 90)
    time.sleep(2)
    print("variable set to empty in the list -> name still present in the server:", events("session")[0]["token_seen"], "(its value is then empty)")
    acp.close()


def left_behind():
    mine = set()
    for log in (WORK / "logs").glob("*.jsonl"):
        if "home" in log.name or log.name.startswith(("run-2", "run-3", "run-4", "offline", "inherit", "last", "print")):
            continue  # these used our own config folder
        for line in log.read_text(encoding="utf-8").splitlines():
            result = (json.loads(line).get("msg") or {})
            if isinstance(result, dict) and isinstance(result.get("result"), dict) and "sessionId" in result["result"]:
                mine.add(result["result"]["sessionId"])
    out = subprocess.run([AGY, "conversations", "list"], capture_output=True, timeout=60, env=clean_env(), creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
    print("sessions opened in the owner's own agy folder:", len(mine), "| still in its list:", [i for i in mine if i in out or i[:8] in out])


if __name__ == "__main__":
    login_over_acp()
    hide_variables()
    left_behind()
