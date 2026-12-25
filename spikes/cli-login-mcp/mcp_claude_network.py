"""MCP isolation: claude with the network ON, so claude.ai connectors can load. Free: no prompt is ever sent.

    uv run --no-project mcp_claude_network.py

Uses the control requests of `--input-format stream-json`: `initialize`, then `mcp_status` a few times while servers connect.
Server settings in the answer are dropped at once; only name, status, scope and the number of tools are kept.
"""
import json
import queue
import subprocess
import threading
import time

from common import environment, redact, save, stop_tree
from mcp_claude import BASE, MARKER_LOG, folder, marker, marker_rows


def ask(cwd, flags, *, seconds=20):
    MARKER_LOG.unlink(missing_ok=True)
    process = subprocess.Popen([str(a) for a in [*BASE, "--input-format", "stream-json", *flags]], env=environment(), cwd=cwd, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    answers: queue.Queue = queue.Queue()

    def read():
        for raw in process.stdout:
            try:
                value = json.loads(raw)
            except ValueError:
                continue
            if value.get("type") == "control_response":
                answers.put(value["response"])

    threading.Thread(target=read, daemon=True).start()

    def call(ident, subtype):
        process.stdin.write((json.dumps(dict(type="control_request", request_id=ident, request=dict(subtype=subtype))) + "\n").encode())
        process.stdin.flush()
        return answers.get(timeout=30)

    try:
        call("init", "initialize")
        servers = []
        end = time.monotonic() + seconds
        n = 0
        while time.monotonic() < end:
            n += 1
            body = call(f"mcp-{n}", "mcp_status").get("response") or {}
            servers = [dict(name=s.get("name"), status=s.get("status"), scope=s.get("scope"), tools=len(s.get("tools") or [])) for s in body.get("mcpServers") or []]
            if servers and all(s["status"] != "pending" for s in servers):
                break
            time.sleep(1.5)
    finally:
        stop_tree(process)
    return servers


def main():
    plain = folder("mcp-claude-plain", {})
    none = json.dumps(dict(mcpServers={}))
    chosen = json.dumps(dict(mcpServers=dict(chosen=marker("chosen"))))
    quiet = ["--settings", '{"disableAllHooks":true}']
    result = {}
    for name, flags in (("strict, nothing chosen", ["--strict-mcp-config", "--mcp-config", none, *quiet]),
                        ("strict, marker chosen", ["--strict-mcp-config", "--mcp-config", chosen, *quiet]),
                        ("today's MAS flags", quiet),
                        ("not strict, --setting-sources \"\"", ["--setting-sources", "", *quiet])):
        servers = ask(plain, flags, seconds=8 if "strict, nothing" in name else 25)
        result[name] = dict(servers=servers, marker_started=[r["label"] for r in marker_rows() if r["event"] == "started"])
        print(f"== {name}: {len(servers)} servers, {sum(s['tools'] for s in servers)} tools, marker started: {result[name]['marker_started']}")
        for s in servers:
            print("   ", redact(f'{s["name"]:<34} {s["status"]:<12} scope={s["scope"]} tools={s["tools"]}'))
    save("mcp_claude_network", result)


if __name__ == "__main__":
    main()
