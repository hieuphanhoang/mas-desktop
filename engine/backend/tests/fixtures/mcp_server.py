"""A small MCP server for tests: a program that speaks over its standard streams, or HttpServer inside the test.

    python mcp_server.py --log FILE [--label NAME] [--era legacy|modern|both] [--fault FAULT] [--watch NAME ...]

The log says what the program was started with, how it ended and which tools were called.
Protocol: https://modelcontextprotocol.io/specification/2026-07-28 and 2025-11-25.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import sys
import threading
import time

MODERN, LEGACY = "2026-07-28", "2025-11-25"
VERSION = "io.modelcontextprotocol/protocolVersion"
NOTHING = dict(type="object", properties={}, additionalProperties=False)
TOOLS = [
    dict(name="look", description="Reads one thing.", inputSchema=NOTHING, annotations=dict(readOnlyHint=True)),
    dict(name="note.add", title="Add a note", description="Writes a new note.", inputSchema=NOTHING,
         annotations=dict(readOnlyHint=False, destructiveHint=False)),
    dict(name="wipe", description="Deletes everything.", inputSchema=NOTHING),
]


def answer(message, era, called=lambda name: None):
    """The answer to one message, None for a notification. A legacy server does not know the modern messages."""
    ident, method, params = message.get("id"), message.get("method"), message.get("params") or {}
    if ident is None or method is None:
        return None
    asked = (params.get("_meta") or {}).get(VERSION)

    def refused(code, text, **data):
        return dict(jsonrpc="2.0", id=ident, error=dict(code=code, message=text, **(dict(data=data) if data else {})))

    def result(**value):
        return dict(jsonrpc="2.0", id=ident, result=dict(value, **(dict(resultType="complete", ttlMs=0, cacheScope="private") if asked else {})))

    if asked and era == "legacy" or method not in ("server/discover", "initialize", "ping", "tools/list", "tools/call"):
        return refused(-32601, "Method not found")
    if asked and asked != MODERN:
        return refused(-32022, "Unsupported protocol version", supported=[MODERN], requested=asked)
    if not asked and era == "modern":
        return refused(-32602, f"This server needs protocol {MODERN}.")
    about = dict(name="notes", version="1.2.3")
    if method == "server/discover":
        return result(supportedVersions=[MODERN], capabilities=dict(tools={}), _meta={"io.modelcontextprotocol/serverInfo": about})
    if method == "initialize":
        return result(protocolVersion=LEGACY, capabilities=dict(tools={}), serverInfo=about)
    if method == "tools/list":  # in two pages
        return result(tools=TOOLS[2:]) if params.get("cursor") == "more" else result(tools=TOOLS[:2], nextCursor="more")
    if method == "tools/call":
        called(params.get("name"))
        return result(content=[dict(type="text", text=f"done: {params.get('name')}")], isError=False)
    return result()


class HttpServer:
    """key: the authorization it wants. stream: answers as an event stream. fault: moved, broken, old or sign_in."""

    def __init__(self, era="both", stream=False, key=None, fault=None):
        self.requests, self.calls, self.sessions = [], [], set()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def reply(self, status, value=None, kind="application/json", **headers):
                data = value if isinstance(value, bytes) else json.dumps(value).encode() if value is not None else b""
                self.send_response(status)
                for name, text in {"Content-Type": kind, "Content-Length": str(len(data)), **headers}.items():
                    self.send_header(name.replace("_", "-"), text)
                self.end_headers()
                self.wfile.write(data)

            def do_DELETE(self):
                outer.requests.append(dict(method="DELETE", headers=dict(self.headers.items())))
                outer.sessions.discard(self.headers.get("mcp-session-id"))
                self.reply(200)

            def do_GET(self):
                self.reply(405)

            def do_POST(self):
                message = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.requests.append(dict(method=message.get("method"), headers=dict(self.headers.items()), message=message))
                if fault == "moved":
                    return self.reply(307, Location="https://elsewhere.invalid/mcp")
                if fault == "broken":
                    return self.reply(500, b"<html>the server is broken</html>", "text/html")
                if fault == "old":
                    return self.reply(404, b"Cannot POST /sse", "text/html")
                if key and self.headers.get("authorization") != key:
                    more = {"WWW-Authenticate": 'Bearer resource_metadata="https://example.invalid/x"'} if fault == "sign_in" else {}
                    return self.reply(401, dict(error="invalid_token"), **more)
                asked = ((message.get("params") or {}).get("_meta") or {}).get(VERSION)
                session = self.headers.get("mcp-session-id")
                if asked and era != "legacy":
                    if (self.headers.get("mcp-protocol-version"), self.headers.get("mcp-method")) != (asked, message["method"]):
                        return self.reply(400, dict(jsonrpc="2.0", id=message.get("id"), error=dict(code=-32020, message="Header mismatch")))
                elif message.get("method") != "initialize" and session not in outer.sessions:
                    return self.reply(400, dict(jsonrpc="2.0", id=None, error=dict(code=-32000, message="Bad Request: Server not initialized")))
                if message.get("id") is None or "method" not in message:
                    return self.reply(202)
                value = answer(message, era, outer.calls.append)
                headers = {}
                if message["method"] == "initialize" and "result" in value:
                    outer.sessions.add("session-1")
                    headers["Mcp-Session-Id"] = "session-1"
                if "error" in value:
                    return self.reply(404 if value["error"]["code"] == -32601 else 400, value)
                if not stream:
                    return self.reply(200, value, **headers)
                events = [": hello\n\n", "id: 1\ndata: \n\n", "event: message\ndata: "
                          + json.dumps(dict(jsonrpc="2.0", method="notifications/message", params={})) + "\n\n"]
                if not asked:  # an older server may ask something back
                    events.append("data: " + json.dumps(dict(jsonrpc="2.0", id="server-1", method="ping")) + "\r\n\r\n")
                text = json.dumps(value, indent=1).replace("\n", "\ndata: ")
                self.reply(200, "".join([*events, f"data: {text}\n\n"]).encode(), "text/event-stream", **headers)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_: None
        self.url = f"http://127.0.0.1:{self.server.server_port}/mcp"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    parser.add_argument("--label", default="notes")
    parser.add_argument("--era", choices=("legacy", "modern", "both"), default="legacy")
    parser.add_argument("--fault", choices=("silent", "exits", "noise", "endless", "child", "slow", "stays"))
    parser.add_argument("--watch", nargs="*", default=[], help="variables whose values the log may hold")
    options, rest = parser.parse_known_args()

    def note(event, **more):
        with open(options.log, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(event=event, label=options.label, pid=os.getpid(), **more)) + "\n")

    def write(value):
        sys.stdout.buffer.write((json.dumps(value) + "\n").encode())
        sys.stdout.buffer.flush()

    note("started", folder=os.getcwd(), arguments=rest, names=sorted(name for name, value in os.environ.items() if value),
         watched={name: os.environ.get(name) for name in options.watch})
    print("notes server is ready", file=sys.stderr, flush=True)
    if options.fault == "exits":
        print("Traceback: no licence for " + os.environ.get("NOTES_TOKEN", "nobody"), file=sys.stderr, flush=True)
        raise SystemExit(3)
    if options.fault == "child":  # like npx: the real server is another process, which outlives its parent
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        note("child", child=child.pid)
    if options.fault == "endless":
        while True:
            sys.stdout.buffer.write(b"x" * 65536)
    if options.fault == "slow":
        time.sleep(6)
    for raw in sys.stdin.buffer:
        message = json.loads(raw)
        note("received", method=message.get("method"))
        if options.fault == "silent":
            continue
        if options.fault == "noise":
            print("Listening ...", flush=True)
        value = answer(message, options.era, lambda name: note("called", tool=name))
        if value is not None:
            write(value)
    note("input ended")
    if options.fault == "stays":
        time.sleep(60)


if __name__ == "__main__":
    main()
