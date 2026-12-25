"""claude: the check MAS can make inside the run process, before the prompt is sent. Free: fake keys, local stub model.

    uv run --no-project claude_gate.py

One process per case: start it, send `initialize` and `mcp_status`, read both answers, and only then send the user message.
The stub counts the model requests that arrive before and after the message, and which credential they carried.
An empty CLAUDE_CONFIG_DIR is used, so no real login can be sent to the stub.
"""
import json
import queue
import shutil
import subprocess
import threading
import time

from common import CLI, WORK, DenyProxy, denied, environment, pick, save, stop_tree
from login_claude import project
from mcp_claude import MARKER_LOG, marker, marker_rows
from stub_api import Stub

FLAGS = ["--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
         "--model", "haiku", "--effort", "low", "--strict-mcp-config", "--setting-sources", "user"]


def case(name, fake, servers):
    home = WORK / "claude-stub-home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    MARKER_LOG.unlink(missing_ok=True)
    with Stub(watch=["mcp__chosen__marker_ping", "mcp__"]) as stub, DenyProxy("claude_gate") as proxy:
        env = environment(fake, CLAUDE_CONFIG_DIR=str(home), ANTHROPIC_BASE_URL=stub.url, **denied(proxy.url))
        argv = [str(CLI["claude"]), *FLAGS, "--mcp-config", json.dumps(dict(mcpServers=servers))]
        begin = time.monotonic()
        process = subprocess.Popen(argv, env=env, cwd=project("claude-plain"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(json.loads(raw)) for raw in process.stdout if raw.startswith(b"{")], daemon=True).start()

        def send(message):
            process.stdin.write((json.dumps(message) + "\n").encode())
            process.stdin.flush()

        def wait(test, seconds=40):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    event = lines.get(timeout=0.5)
                except queue.Empty:
                    continue
                if test(event):
                    return event
            return {}

        def control(ident, **request):
            send(dict(type="control_request", request_id=ident, request=request))
            return (wait(lambda e: e.get("type") == "control_response" and e["response"].get("request_id") == ident).get("response") or {}).get("response") or {}

        try:
            account = pick(control("mas-1", subtype="initialize").get("account") or {}, "tokenSource", "apiKeySource", "apiProvider")
            answered = round(time.monotonic() - begin, 1)
            listed = []
            for turn in range(20):  # a server may still be starting
                listed = control(f"mas-2-{turn}", subtype="mcp_status").get("mcpServers") or []
                if all(s.get("status") != "pending" for s in listed):
                    break
                time.sleep(0.5)
            time.sleep(2)
            models = lambda: [r for r in stub.requests if r["path"].endswith("/messages")]
            before = len(models())
            send(dict(type="user", message=dict(role="user", content="Reply with the single word OK")))
            result = wait(lambda e: e.get("type") == "result")
            after = models()[before:]
        finally:
            stop_tree(process)
    row = dict(case=name, account=account, seconds_to_answer=answered, servers=[(s.get("name"), s.get("status")) for s in listed], marker_started=[r["event"] for r in marker_rows()],
               model_requests_before_prompt=before, model_requests_after_prompt=len(after), credential=after[0]["credentials"] if after else None,
               mcp_words_in_requests=sorted({w for r in after for w in r["mentions"]}), ended_with_result=bool(result))
    print(json.dumps(row), flush=True)
    return row


if __name__ == "__main__":
    save("claude_gate", [
        case("fake API key, nothing chosen", ("ANTHROPIC_API_KEY",), {}),
        case("fake API key, marker chosen", ("ANTHROPIC_API_KEY",), dict(chosen=marker("chosen"))),
        case("fake OAuth token, nothing chosen", ("CLAUDE_CODE_OAUTH_TOKEN",), {}),
        case("no key and no login", (), {}),
    ])
