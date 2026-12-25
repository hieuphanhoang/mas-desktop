"""Which login would an agy run use? Zero-cost calls only, each with and without a FAKE key.

Prints shapes and names, never a key, an account or a project.
Usage: uv run --no-project --with psutil==7.2.2 probe_login.py [case ...]
"""
import json
import subprocess
import sys

import processes
from acp_client import AGY, NO_WINDOW, WORK, Acp, RpcError, clean_env, redact

FAKE = "fake-key-for-login-test-0000"
CASES = {
    "none": {},
    "GEMINI_API_KEY": {"GEMINI_API_KEY": FAKE},
    "GOOGLE_API_KEY": {"GOOGLE_API_KEY": FAKE},
    "both": {"GEMINI_API_KEY": FAKE, "GOOGLE_API_KEY": FAKE},
    "gateway": {"AGY_LLM_GATEWAY_API_KEY": FAKE},
}


def command(env, *args):
    r = subprocess.run([AGY, *args], env=env, cwd=WORK / "p-plain", capture_output=True, timeout=90, creationflags=NO_WINDOW)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def case(name):
    env = clean_env(CASES[name])
    print(f"=== {name}")
    code, out, err = command(env, "usage", "--json")
    try:
        data = json.loads(out)
        groups = [g["name"] for g in data.get("command", {}).get("data", {}).get("groups", [])]
        print("usage: exit", code, "status", data.get("status"), "groups", groups, "error", redact(str(data.get("error") or ""))[:200])
    except ValueError:
        print("usage: exit", code, "out", redact(out)[:200], "err", redact(err)[:200])
    code, out, err = command(env, "models")
    print("models: exit", code, "count", sum("\t" in line for line in out.splitlines()), "err", redact(err)[:160])
    acp = Acp(f"login-{name}", ["--process-per-session"], env=env, cwd=WORK / "p-plain")
    try:
        first = acp.initialize()
        print("authMethods:", [m["id"] for m in first["authMethods"]])
        new = acp.call("session/new", {"cwd": str(WORK / "p-plain"), "mcpServers": []}, 90)
        print("tier:", (new.get("_meta") or {}).get("antigravity"), "models:", len(new["models"]["availableModels"]))
    except RpcError as e:
        print("session/new error:", redact(json.dumps(e.error))[:400])
    mine = [p for p, *_ in processes.tree(acp.process.pid)]
    print("close:", acp.close(), "left:", processes.alive(mine))


if __name__ == "__main__":
    for selected in sys.argv[1:] or CASES:
        case(selected)
