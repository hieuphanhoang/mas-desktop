"""A local stand-in for a model API. It answers every model request with an error and keeps no secret.

For each request it records: the path, the NAMES of the credential headers, whether the value equals one of our own fake
values (then its name), the names of the tools the CLI offered to the model, and which of the watched words the request
text contains. Header values are compared and dropped; request texts are not kept.
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import FAKE

CREDENTIAL = ("authorization", "x-api-key", "api-key", "x-goog-api-key", "proxy-authorization", "cookie")


def tool_names(body) -> list[str]:
    """Tool names from the `tools` field and from codex's `additional_tools` input items; `group[inner, ...]` for groups."""
    listed = list(body.get("tools") or [])
    for item in body.get("input") if isinstance(body.get("input"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("tools"), list):
            listed += item["tools"]
    names = []
    for tool in listed:
        name = tool.get("name") or (tool.get("function") or {}).get("name") or tool.get("type")
        inner = [t.get("name") for t in tool.get("tools") or [] if isinstance(t, dict)]
        names.append(f"{name}[{', '.join(map(str, inner))}]" if inner else str(name))
    return names


def tool_blocks(body) -> list[str]:
    """The raw `<tools>` messages, in order. They hold server names and short descriptions only."""
    texts = [part.get("text") or "" for item in (body.get("input") if isinstance(body.get("input"), list) else [])
             if isinstance(item, dict) and isinstance(item.get("content"), list) for part in item["content"]]
    return [b.strip()[:600] for t in texts for b in re.findall(r"<tools>(.*?)</tools>", t, re.S)]


def deferred_names(body) -> list[str]:
    """Names in codex's `<tools> Deferred tool namespaces: - name: text </tools>` developer message (MCP servers show up here)."""
    found = []
    for item in body.get("input") if isinstance(body.get("input"), list) else []:
        for part in item.get("content") or [] if isinstance(item, dict) and isinstance(item.get("content"), list) else []:
            text = part.get("text") or ""
            for block in re.findall(r"<tools>(.*?)</tools>", text, re.S):
                found += [m.group(1) for m in re.finditer(r"^- ([^:\n]+)", block, re.M)]
    return found


class Stub:
    def __init__(self, watch=()):
        self.requests: list[dict] = []
        self.watch = tuple(watch)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def answer(self):
                size = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(size) if size else b""
                record = dict(method=self.command, path=self.path.split("?")[0], credentials={})
                for name in CREDENTIAL:
                    value = self.headers.get(name)
                    if value is not None:
                        bare = value.removeprefix("Bearer ").strip()
                        record["credentials"][name] = next((k for k, v in FAKE.items() if v == bare), "NOT one of our fake values")
                        del value, bare
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError:
                    body = {}
                if isinstance(body, dict):
                    text = raw.decode("utf-8", "replace").lower()
                    record.update(model=body.get("model"), tools=tool_names(body), deferred=deferred_names(body), blocks=tool_blocks(body), mentions=[w for w in outer.watch if w.lower() in text])
                outer.requests.append(record)
                reply = json.dumps(dict(type="error", error=dict(type="invalid_request_error", code="stub", message="stub: no model here"))).encode()
                self.send_response(400)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            do_GET = do_POST = do_HEAD = answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.handle_error = lambda *_: None  # a CLI that closes its socket early is not an error here
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
