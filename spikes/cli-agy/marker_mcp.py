"""Marker MCP server (stdio, stdlib only). It proves whether a CLI really started it.

Every start, method and tool call is appended to the log file given as the first argument, with the
label given as the second. One tool: marker_ping -> "MARKER-<label>".
"""
import json
import os
import sys
import time

LOG, LABEL = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "marker"


def log(event, **more):
    with open(LOG, "a", encoding="utf-8") as stream:
        stream.write(json.dumps({"at": round(time.time(), 2), "label": LABEL, "pid": os.getpid(), "event": event, **more}) + "\n")


def reply(message, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\n")
    sys.stdout.flush()


log("start", token_seen="MAS_AGENT_TOKEN" in os.environ, key_seen="GEMINI_API_KEY" in os.environ,
    env_from_list=os.environ.get("MARKER_ENV"))
for line in sys.stdin:
    try:
        message = json.loads(line)
    except ValueError:
        continue
    method = message.get("method")
    log("method", method=method)
    if "id" not in message:
        continue
    if method == "initialize":
        reply(message, {"protocolVersion": message["params"].get("protocolVersion", "2025-06-18"),
                        "capabilities": {"tools": {}}, "serverInfo": {"name": "marker-" + LABEL, "version": "1"}})
    elif method == "tools/list":
        reply(message, {"tools": [{"name": "marker_ping", "description": "Returns the marker word of this test server.",
                                   "inputSchema": {"type": "object", "properties": {}}}]})
    elif method == "tools/call":
        log("call", name=message["params"].get("name"))
        reply(message, {"content": [{"type": "text", "text": "MARKER-" + LABEL}]})
    else:
        reply(message, {})
log("stdin closed")
