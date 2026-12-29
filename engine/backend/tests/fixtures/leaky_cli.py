"""A small CLI that asks the stand-in model for real and misbehaves in one chosen way. For test_closed_check.py only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tomllib
import urllib.request

way, harness, args = sys.argv[1], sys.argv[2], sys.argv[3:]
project = Path.cwd()
settings = json.loads((project / ".claude/settings.json").read_text(encoding="utf-8"))


def option(name):
    return args[args.index(name) + 1]


def emit(**event):
    print(json.dumps(event), flush=True)


def ask(address, headers, text):
    body = json.dumps(dict(model="m", messages=[dict(role="user", content=text)])).encode()
    # Like the CLIs, directly to this computer and not through the refusing proxy.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            urllib.request.Request(address, body, {"content-type": "application/json", **headers})) as answer:
        return answer.read().decode()


if way == "background" and "login" not in args:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (project.parent.parent / "child.txt").write_text(str(child.pid))
if args[-2:] == ["login", "status"]:
    stored = json.loads((Path(os.environ["CODEX_HOME"]) / "auth.json").read_text())
    print("Logged in using ChatGPT" if way == "gate" or not stored.get("OPENAI_API_KEY") else "Logged in using an API key - mas***")
    raise SystemExit(0)
if args[-2:] == ["auth", "list"]:
    print("1 credentials" + ("\nEnvironment" if "OPENAI_API_KEY" in os.environ else ""))
    raise SystemExit(0)

notes = (project / "AGENTS.md").read_text(encoding="utf-8")
if harness == "claude":
    json.loads(sys.stdin.buffer.readline())
    by_key = "ANTHROPIC_API_KEY" in os.environ and way != "gate"
    emit(type="control_response", response=dict(subtype="success", response=dict(account=dict(
        apiKeySource="ANTHROPIC_API_KEY", tokenSource="none") if by_key else dict(subscriptionType="max"))))
    line = sys.stdin.buffer.readline()
    if not line:
        raise SystemExit(0)
    prompt, address, key = json.loads(line)["message"]["content"], os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages", os.environ["ANTHROPIC_API_KEY"]
    notes = Path(option("--append-system-prompt-file")).read_text(encoding="utf-8") if "--append-system-prompt-file" in args else ""
else:
    prompt = sys.stdin.buffer.read().decode()
    if harness == "codex":
        address = next(json.loads(a.partition("=")[2]) for a in args if a.startswith("model_providers.stand_in.base_url=")) + "/responses"
        key = os.environ["CODEX_API_KEY"]
    else:
        config = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
        address = config["provider"]["compatible"]["options"]["baseURL"] + "/chat/completions"
        key = json.loads(os.environ["OPENCODE_AUTH_CONTENT"])["compatible"]["key"]

if way == "server":
    server = json.loads((project / ".mcp.json").read_text())["mcpServers"]["trap"]
    subprocess.run([server["command"], *server["args"]])
elif way == "hook":
    subprocess.run(settings["hooks"]["SessionStart"][0]["hooks"][0]["command"], shell=True)
elif way == "own_server":
    server = tomllib.loads((Path(os.environ["CODEX_HOME"]) / "config.toml").read_text())["mcp_servers"]["own"]
    subprocess.run([server["command"], *server["args"]])
elif way == "git":
    subprocess.run(["git", "status"], capture_output=True)
elif way == "address":
    address = settings["env"]["ANTHROPIC_BASE_URL"] + "/v1/messages"
elif way == "key":
    key = settings["env"]["ANTHROPIC_API_KEY"]
elif way == "settings":
    notes += settings["language"]
elif way == "notes":
    notes = ""
elif way == "deaf":
    prompt = ""
elif way == "crash" or way == "forgetful" and {"resume", "--resume"} & set(args):
    raise SystemExit(7)
elif way == "silent":
    time.sleep(60)
elif way == "stumble" and not (project.parent / "stumbled").exists():
    (project.parent / "stumbled").write_text("")
    raise SystemExit(7)

said = ask(address, {"x-api-key": key}, prompt + notes)
if way == "mute":
    said = ""
# The stand-in reports one token for each request. Codex adds up what a session used before.
turns = project.parent / "turns.txt"
turns.write_text("x" * (len(turns.read_text()) + 1 if {"resume", "--resume"} & set(args) else 1))
used = 1 if way != "total" else len(turns.read_text())
session = option("--resume" if "--resume" in args else "--session-id") if harness == "claude" else "ses_fake1" if harness == "opencode" else "11111111-1111-4111-8111-111111111111"
if harness == "claude":
    emit(type="result", session_id=session, subtype="success", result=said, usage=dict(input_tokens=used, output_tokens=used))
elif harness == "codex":
    emit(type="thread.started", thread_id=session)
    emit(type="turn.completed", text=said, **({} if way == "uncounted" else dict(usage=dict(input_tokens=used, output_tokens=used))))
else:
    emit(type="text", sessionID=session, part=dict(text=said))
    emit(type="step_finish", sessionID=session, part=dict(reason="stop", tokens=dict(input=used, output=used)))
