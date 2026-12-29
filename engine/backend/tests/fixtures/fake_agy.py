"""Offline stand-in for `agy acp`. It behaves like agy 1.6.4 did with a local stand-in for its model.

--steps is a JSON file with the steps of the model: each a list of [tool, arguments]. Like the
real one it asks before each call, ends the turn after a refusal and announces its commands
a moment after the start.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid


def option(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


scenario = option("--scenario", "success")
if "--version" in sys.argv:
    print("1.6.4")
    raise SystemExit(0)
if "--help" in sys.argv:
    print("--process-per-session --gemini-dir --agent" + (" --log-file" if scenario != "old" else "") if "acp" in sys.argv
          else "--conversation --no-server --model", file=sys.stderr)
    raise SystemExit(0)
signed_in = scenario not in ("signed_out", "no_tier_signed_out")
home = Path(option("--gemini-dir") or option("--gemini_dir"))
settings = json.loads((home / "antigravity-cli/settings.json").read_text(encoding="utf-8"))
keyed = settings.get("modelProvider") == "gemini"
if sys.argv[-2:] == ["usage", "--json"]:
    if not signed_in:
        print("Please sign in to view account usage.", file=sys.stderr)
    raise SystemExit(2 if keyed else 0 if signed_in else 1)

USED = dict(inputTokens=400, outputTokens=70, cachedReadTokens=600, cachedWriteTokens=0, thoughtTokens=20, totalTokens=1070)
sessions = home / "fake-sessions"
sessions.mkdir(exist_ok=True)
steps = json.loads(Path(option("--steps")).read_text(encoding="utf-8")) if option("--steps") else []
agent = option("--agent")
tools = [line[4:] for line in (home / "config/agents" / (agent + ".md")).read_text(encoding="utf-8").splitlines() if line.startswith("  - ")]
record = dict(argv=sys.argv[1:], cwd=os.getcwd(), keys=sorted(name for name in os.environ if name.endswith(("_API_KEY", "_TOKEN"))),
              environment={name: os.environ.get(name) for name in ("MODEL_ROUTER", "AGY_CLI_DISABLE_AUTO_UPDATE")},
              settings=settings, tools=tools, pid=os.getpid(), prompts=[], calls=[], methods=[], results=[])
lock = threading.Lock()
session = None


def save():
    if option("--record"):
        Path(option("--record")).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")


def send(**value):
    with lock:
        sys.stdout.buffer.write((json.dumps(dict(jsonrpc="2.0", **value), ensure_ascii=False) + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()


def update(what, **value):
    send(method="session/update", params=dict(sessionId=session, update=dict(sessionUpdate=what, **value)))


def receive():
    line = sys.stdin.buffer.readline()
    if not line:
        save()
        raise SystemExit(0)
    return json.loads(line)


def announce():
    time.sleep(0.05)
    names = ["compact", "plan", "learn", "usage"] + (["goal", "schedule"] if scenario == "foreign_agent" else [])
    update("available_commands_update", availableCommands=[dict(name=name) for name in names])


def carry_out(name, given):
    if name == "read_file":
        return Path(given["Path"]).read_text(encoding="utf-8")
    if name == "write_file":
        Path(given["Path"]).write_text(given["Content"], encoding="utf-8")
        return "Created file."
    if name == "run_command":
        shell = ["powershell", "-NoProfile", "-Command"] if os.name == "nt" else ["sh", "-c"]
        done = subprocess.run([*shell, given["CommandLine"]], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return done.stdout + done.stderr
    return "done"


def step(calls, number):
    """One answer of the model. Returns whether the turn goes on."""
    denied = False
    for index, (name, given) in enumerate(calls):
        ident = f"call-{number}-{index}"
        call = dict(toolCallId=ident, name=name, args=given, rawInput=given, kind="other", title=name)
        if denied:
            record["results"].append([name, "Tool execution was canceled"])
            continue
        if name not in tools and name not in ("call_mcp_tool", "manage_task"):
            update("tool_call", **call, status="failed", rawOutput="unknown tool")
            continue
        update("tool_call", **call, status="in_progress")
        if name != "manage_task" and scenario != "no_question":
            send(id=1000 + number * 10 + index, method="session/request_permission", params=dict(
                sessionId=session, toolCall=dict(call, sessionUpdate="tool_call", status="pending"),
                options=[dict(optionId="allow", name="Allow", kind="allow_once"), dict(optionId="always", name="Always", kind="allow_always"),
                         dict(optionId="deny", name="Deny", kind="reject_once")]))
            answer = receive()["result"]["outcome"]
            record["calls"].append([name, answer.get("optionId")])
            if answer.get("optionId") != "allow" and scenario != "ignores_refusal":
                denied = True
                update("tool_call_update", **call, status="failed")
                continue
        record["results"].append([name, carry_out(name, given)])
        update("tool_call_update", **call, status="completed")
    return not denied


def turn(text):
    record["prompts"].append(text)
    save()
    update("usage_update", used=0, size=1048576)
    if scenario != "fail":  # after each request to the model, for the whole turn so far
        update("usage_update", used=1070, size=1048576, _meta=dict(antigravity=dict(turnUsage=USED)))
    if scenario == "sleep":
        time.sleep(20)
    if scenario == "crash":
        raise SystemExit(7)
    if scenario == "malformed":
        print("not json", flush=True)
        time.sleep(20)
    if scenario == "fail":
        update("agent_message_chunk", content=dict(type="text", text="\n agent executor error: PERMISSION_DENIED"))
        return dict(stopReason="end_turn")
    while steps:
        if not step(steps.pop(0), len(record["calls"]) + 1):
            return dict(stopReason="end_turn", usage=USED)
    update("agent_message_chunk", content=dict(type="text", text="Finished caf\u00e9 \U0001f680"))
    return dict(stopReason="end_turn", usage=USED)


print("diagnostic: caf\u00e9", file=sys.stderr, flush=True)
while True:
    request = receive()
    method, given, ident = request.get("method"), request.get("params") or {}, request.get("id")
    record["methods"].append([method, {key: value for key, value in given.items() if key != "prompt"}])
    if method == "initialize":
        if scenario == "silent_start":
            time.sleep(20)
        send(id=ident, result=dict(protocolVersion=2 if scenario == "protocol" else 1))
    elif method in ("session/new", "session/resume"):
        if not signed_in or keyed and "GEMINI_API_KEY" not in os.environ:
            if scenario != "no_tier_signed_out":
                send(id=ident, error=dict(code=-32000, message="Authentication required"))
                continue
        known = given.get("sessionId")
        if known and not (sessions / known).exists():
            send(id=ident, error=dict(code=-32603, message="Internal error"))
            continue
        session = known or str(uuid.uuid4())
        (sessions / session).touch()
        result = {} if known and scenario != "mismatch" else dict(sessionId=str(uuid.uuid4()) if known else session)
        if scenario == "other_login" or not keyed and scenario not in ("no_tier", "no_tier_signed_out"):
            result["_meta"] = dict(antigravity=dict(tier=dict(name="Google AI Pro")))
        send(id=ident, result=result)
        threading.Thread(target=announce, daemon=True).start()
    elif method == "session/set_model" and given["modelId"] == "unknown" or method == "session/set_config_option" and given["value"] == "max":
        send(id=ident, error=dict(code=-32602, message="Unknown"))
    elif method == "session/prompt":
        send(id=ident, result=turn(given["prompt"][0]["text"]))
        save()
    else:
        send(id=ident, result={})
