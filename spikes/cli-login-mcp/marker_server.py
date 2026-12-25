"""A harmless stdio MCP server that proves whether a CLI started it.

    python -I marker_server.py --log <file.jsonl> --label <text>

It appends one line to the log when it starts (label, process ids and the NAMES of key-like environment variables it was
given with a value, never the value itself) and one line per tool call. It offers a single tool, `marker_ping`, that returns "pong".
"""
import argparse
import json
import os
import sys
import time

WATCHED = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
           "CODEX_ACCESS_TOKEN", "GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "MAS_AGENT_TOKEN")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--label", required=True)
    args = ap.parse_args()

    def log(event, **more):
        with open(args.log, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(event=event, label=args.label, time=time.strftime("%H:%M:%S"), pid=os.getpid(),
                                         parent=os.getppid(), **more)) + "\n")

    log("started", key_names_received=[n for n in WATCHED if os.environ.get(n)],
        of_these_our_fakes=[n for n in WATCHED if "FAKE-mas-desktop-phase0" in os.environ.get(n, "")])
    for raw in sys.stdin.buffer:
        try:
            message = json.loads(raw)
        except ValueError:
            continue
        ident, method = message.get("id"), message.get("method")
        if ident is None:
            continue
        if method == "initialize":
            result = dict(protocolVersion=message["params"].get("protocolVersion", "2025-06-18"), capabilities=dict(tools={}),
                          serverInfo=dict(name="marker", version="1.0"))
        elif method == "tools/list":
            result = dict(tools=[dict(name="marker_ping", description="Returns pong. Harmless test tool.",
                                      inputSchema=dict(type="object", properties={}, additionalProperties=False),
                                      annotations=dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False))])
        elif method == "tools/call":
            log("called", tool=message["params"].get("name"))
            result = dict(content=[dict(type="text", text="pong")], isError=False)
        elif method == "ping":
            result = {}
        else:
            reply = dict(jsonrpc="2.0", id=ident, error=dict(code=-32601, message="method not found"))
            sys.stdout.buffer.write((json.dumps(reply) + "\n").encode())
            sys.stdout.buffer.flush()
            continue
        sys.stdout.buffer.write((json.dumps(dict(jsonrpc="2.0", id=ident, result=result)) + "\n").encode())
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
