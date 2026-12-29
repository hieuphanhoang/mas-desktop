"""Offline subprocess fixture implementing the managed CLI protocols."""

import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import time


def option(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


if "--child" in sys.argv:
    time.sleep(20)
    raise SystemExit(0)
if "--version" in sys.argv:
    print("fake-provider 1.0")
    raise SystemExit(0)
if "--help" in sys.argv:
    print(
        "SESSION_ID --json --sandbox --model --session-id --resume --output-format --permission-prompts --format --session --agent --pure --title --name"
        " --input-format --strict-mcp-config --mcp-config --setting-sources --append-system-prompt --ignore-user-config --disable --no-subagents --web-search --effort",
        file=sys.stderr if option("--harness") == "opencode" else sys.stdout,
    )
    raise SystemExit(0)
harness = option("--harness")
scenario = option("--scenario", "success")
if sys.argv[-2:] == ["login", "status"]:
    print({"signed_out": "Not logged in", "key_login": "Logged in using an API key - sk-***"}.get(scenario, "Logged in using ChatGPT"))
    raise SystemExit(scenario == "signed_out")
if sys.argv[-3:] == ["mcp", "list", "--json"]:
    print("WARNING: not a part of the answer", file=sys.stderr)
    print(json.dumps([dict(name=name) for name in option("--servers", "mail,odd-1").split(",")]))
    raise SystemExit(0)
if sys.argv[-2:] == ["auth", "list"]:
    stored = json.loads(os.environ.get("OPENCODE_AUTH_CONTENT", '{"a": 1, "b": 2}'))
    print(f"{len(stored)} credentials" + ("\nEnvironment\nGoogle GEMINI_API_KEY" if scenario == "key_login" else ""))
    raise SystemExit(0)
if scenario == "crash_before_init":
    raise SystemExit(7)
if scenario == "gone" and {"resume", "--resume"} & set(sys.argv):
    print("No conversation found with that session ID", file=sys.stderr)
    raise SystemExit(1)
if "--input-format" in sys.argv:
    # Claude's stream input: first the question which login it uses, then the prompt.
    request = json.loads(sys.stdin.buffer.readline())
    assert request["type"] == "control_request" and request["request"] == {"subtype": "initialize"}
    account = {"apiKeySource": "ANTHROPIC_API_KEY", "tokenSource": "none"} if "ANTHROPIC_API_KEY" in os.environ else {"subscriptionType": "max"}
    account = {"signed_out": {"tokenSource": "none"}, "key_login": {"apiKeySource": "apiKeyHelper"},
               "elsewhere": {"apiProvider": "bedrock"}}.get(scenario, account)
    if scenario == "silent_gate":
        time.sleep(20)
    sys.stdout.write(json.dumps(dict(type="system", subtype="hook_started")) + "\n")
    sys.stdout.write(json.dumps(dict(type="control_response", response=dict(
        subtype="success", request_id=request["request_id"], response=dict(account=account, models=[dict(value="opus", displayName="Opus")])))) + "\n")
    sys.stdout.flush()
    line = sys.stdin.buffer.readline()
    if not line:
        raise SystemExit(0)  # MAS only asked
    prompt = json.loads(line)["message"]["content"]
    assert not sys.stdin.buffer.read()
else:
    prompt = sys.stdin.buffer.read().decode("utf-8")
session = option("--session-id") or option("--resume") or option("--session")
if harness == "codex" and "resume" in sys.argv:
    session = sys.argv[sys.argv.index("resume") + 1]
    if "--no-subagents" in sys.argv:
        raise SystemExit("Error: --subagents and --no-subagents require a fresh local exec prompt")
session = session or ("ses_fakeFirst123" if harness == "opencode" else "11111111-1111-4111-8111-111111111111")
record = dict(
    argv=sys.argv[1:],
    prompt=prompt,
    session=session,
    pid=os.getpid(),
    folder=os.getcwd(),
    inherited_session=any(k in os.environ for k in ("CLAUDECODE", "CODEX_THREAD_ID")),
    has_scoped_token="MAS_AGENT_TOKEN" in os.environ,
    launch_path=os.environ.get("PATH"),
    mas_executable=shutil.which("mas"),
    # Which of the known keys arrived, never their values.
    keys=sorted(name for name in os.environ if name.endswith(("_API_KEY", "_TOKEN", "_AUTH_CONTENT"))),
)
if harness == "opencode":
    record.update(
        config=json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")),
        auto_updates=os.environ.get("OPENCODE_DISABLE_AUTOUPDATE"),
        project_config=os.environ.get("OPENCODE_DISABLE_PROJECT_CONFIG"),
        config_home=os.environ.get("XDG_CONFIG_HOME"),
    )
if scenario == "child":
    child = subprocess.Popen(
        [sys.executable, __file__, "--child"],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    record["child_pid"] = child.pid
record_path = option("--record")
if record_path:
    with Path(record_path).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def codex_total(read, cached, written):
    """Like Codex 0.180: a continued session reports its total since it began, not the last turn."""
    turns = 1
    for line in Path(record_path).read_text(encoding="utf-8").splitlines() if record_path else ():
        turns = turns + 1 if "resume" in json.loads(line)["argv"] else 1
    return dict(input_tokens=read * turns, cached_input_tokens=cached * turns, cache_write_input_tokens=0, output_tokens=written * turns)


def emit(value):
    raw = (json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8")
    if scenario == "unicode":
        for byte in raw:
            sys.stdout.buffer.write(bytes([byte]))
        sys.stdout.buffer.flush()
    else:
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()


if scenario == "mismatch":
    session = "ses_other456" if harness == "opencode" else "22222222-2222-4222-8222-222222222222"
emit(
    dict(type="system", subtype="init", session_id=session, model="fake-model-1")
    if harness == "claude"
    else dict(type="step_start", sessionID=session, part=dict(type="step-start"))
    if harness == "opencode"
    else dict(type="thread.started", thread_id=session)
)
if scenario == "crash":
    raise SystemExit(7)
if harness == "claude" and "ANTHROPIC_API_KEY" not in os.environ:
    hour = int(time.time()) // 3600 * 3600
    emit(dict(type="rate_limit_event", session_id=session, rate_limit_info=dict(
        status="allowed", resetsAt=hour + 7200, rateLimitType="five_hour", isUsingOverage=False,
        unifiedWindows=dict(five_hour=dict(utilization=0.09, resetsAt=hour + 7200), seven_day=dict(utilization=0.155, resetsAt=hour + 7200 * 40)))))
if scenario in ("sleep", "child"):
    time.sleep(20)
if scenario == "malformed":
    print("not json", flush=True)
    time.sleep(20)
if scenario in ("cut", "bytes", "long"):
    sys.stdout.buffer.write({
        "cut": b'{"type": "assis',
        "bytes": b'{"type": "note", "text": "\xff\xfe"}\n',
        "long": b'{"type": "note", "text": "' + b"x" * (3 * 1024 * 1024) + b'"}\n',
    }[scenario])
    sys.stdout.buffer.flush()
    if scenario != "cut":
        time.sleep(20)
    raise SystemExit(0)
if scenario == "silent":
    raise SystemExit(0)
if scenario in ("chat", "gone", "limit"):
    # The events of a chat: partial text, a look into a file, and an end with usage.
    path = os.path.join(os.getcwd(), "main.c")

    def part(**event):
        emit(dict(type="stream_event", session_id=session, parent_tool_use_id=None, event=event))

    def whole(role, *blocks, model="fake-model-1"):
        emit(dict(type=role, session_id=session, message=dict(role=role, content=list(blocks), **(dict(model=model) if role == "assistant" else {}))))

    if harness == "claude" and scenario == "limit":
        whole("assistant", dict(type="text", text="You have hit your limit"), model="<synthetic>")
        emit(dict(type="result", subtype="success", is_error=True, session_id=session, result="You have hit your limit"))
    elif harness == "claude":
        part(type="message_start", message=dict(model="fake-model-1"))
        part(type="content_block_start", index=0, content_block=dict(type="text", text=""))
        part(type="content_block_delta", index=0, delta=dict(type="text_delta", text="I look"))
        whole("assistant", dict(type="text", text="I look at it."))
        whole("assistant", dict(type="tool_use", id="t1", name="Read", input=dict(file_path=path, offset=1, limit=20)))
        whole("user", dict(type="tool_result", tool_use_id="t1", content="1 int main"))
        part(type="message_start", message=dict(model="fake-model-1"))
        for text in ("It is ", "in main.c:1."):
            part(type="content_block_delta", index=0, delta=dict(type="text_delta", text=text))
        time.sleep(float(option("--pause", "0")))
        whole("assistant", dict(type="text", text="It is in main.c:1."))
        emit(dict(type="result", subtype="success", is_error=False, session_id=session, result="It is in main.c:1.",
                  usage=dict(input_tokens=10, cache_read_input_tokens=80, cache_creation_input_tokens=10, output_tokens=20)))
    elif scenario == "limit":
        emit(dict(type="error", message="You have hit your limit"))
        emit(dict(type="turn.failed", error=dict(message="You have hit your limit")))
        raise SystemExit(1)
    else:
        command = dict(id="item_1", type="command_execution", command='"C:\\Program Files\\pwsh.exe" -Command "Get-Content main.c"', aggregated_output="")
        emit(dict(type="item.completed", item=dict(id="item_0", type="agent_message", text="I look at it.")))
        emit(dict(type="item.started", item=dict(command, exit_code=None, status="in_progress")))
        emit(dict(type="item.completed", item=dict(command, exit_code=0, status="completed")))
        emit(dict(type="error", message="Reconnecting... 1/5"))
        time.sleep(float(option("--pause", "0")))
        emit(dict(type="item.completed", item=dict(id="item_2", type="agent_message", text="It is in main.c:1.")))
        emit(dict(type="turn.completed", usage=codex_total(100, 80, 20)))
    raise SystemExit(0)
if harness == "opencode" and scenario == "tool_only":
    emit(dict(type="step_finish", sessionID=session, part=dict(reason="tool-calls")))
    raise SystemExit(0)
if harness == "opencode" and scenario == "secret":
    sys.stderr.write(os.environ.get("OPENCODE_AUTH_CONTENT", "") + "\n")
sys.stderr.buffer.write('diagnostic: "quotes" caf\u00e9 \U0001f680\n'.encode("utf-8"))
sys.stderr.buffer.flush()
emit(
    dict(
        type="assistant",
        session_id=session,
        message=dict(content=[dict(type="text", text="caf\u00e9 \U0001f680 ' \" $()")]),
    )
    if harness == "claude"
    else dict(type="text", sessionID=session, part=dict(text="caf\u00e9 \U0001f680 ' \" $()"))
    if harness == "opencode"
    else dict(
        type="item.completed",
        item=dict(type="agent_message", text="caf\u00e9 \U0001f680 ' \" $()"),
    )
)
emit(
    dict(
        type="result",
        session_id=session,
        subtype="error_during_execution" if scenario == "fail" else "success",
        is_error=scenario == "fail",
        result=option("--answer", "caf\u00e9"),
        usage=dict(input_tokens=100, cache_creation_input_tokens=300, cache_read_input_tokens=600, output_tokens=70),
    )
    if harness == "claude"
    else dict(type="error", sessionID=session, error=dict(name="FakeProviderError"))
    if harness == "opencode" and scenario == "fail"
    else dict(type="step_finish", sessionID=session, part=dict(reason="stop", cost=0.01, tokens=dict(
        total=1070, input=400, output=50, reasoning=20, cache=dict(write=0, read=600))))
    if harness == "opencode"
    else dict(type="turn.failed") if scenario == "fail"
    else dict(type="turn.completed", usage=codex_total(1000, 600, 70))
)
