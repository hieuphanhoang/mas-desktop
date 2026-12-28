"""Stands in for a model on this computer, so that a CLI can be tested without an account or a network.

It answers the three protocols the CLIs speak: first with a request to read a file, if the CLI offers
such a tool, then with one fixed word. It keeps no request text, only which known words and keys were in it.
"""
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

KEY_HEADERS = ("authorization", "x-api-key", "api-key", "x-goog-api-key")


@dataclass
class Seen:
    method: str
    target: str
    refused: bool = False  # another host, asked for through this proxy
    keys: set = field(default_factory=set)
    words: set = field(default_factory=set)

    @property
    def question(self):
        return self.method == "POST" and self.target.endswith(("/messages", "/responses", "/chat/completions"))


def stream(events, named=True):
    return "".join((f"event: {e['type']}\n" if named else "") + f"data: {json.dumps(e)}\n\n" for e in events).encode()


def anthropic(model, text, call):
    block = dict(type="tool_use", id="toolu_1", name=call[0], input={}) if call else dict(type="text", text="")
    delta = dict(type="input_json_delta", partial_json=json.dumps(call[1])) if call else dict(type="text_delta", text=text)
    return stream([
        dict(type="message_start", message=dict(id="msg_1", type="message", role="assistant", content=[], model=model, stop_reason=None,
                                                stop_sequence=None, usage=dict(input_tokens=1, output_tokens=1))),
        dict(type="content_block_start", index=0, content_block=block), dict(type="content_block_delta", index=0, delta=delta),
        dict(type="content_block_stop", index=0),
        dict(type="message_delta", delta=dict(stop_reason="tool_use" if call else "end_turn", stop_sequence=None), usage=dict(output_tokens=1)),
        dict(type="message_stop")])


def responses(model, text, call):
    item = dict(type="message", role="assistant", id="msg_1", content=[dict(type="output_text", text=text)])
    usage = dict(input_tokens=1, input_tokens_details=None, output_tokens=1, output_tokens_details=None, total_tokens=2)
    return stream([dict(type="response.created", response=dict(id="resp_1")),
                   dict(type="response.output_item.done", output_index=0, item=item),
                   dict(type="response.completed", response=dict(id="resp_1", usage=usage))])


def chat(model, text, call):
    base = dict(id="chat_1", object="chat.completion.chunk", created=1, model=model)
    delta = dict(role="assistant", content=text)
    if call:
        delta = dict(role="assistant", tool_calls=[dict(index=0, id="call_1", type="function",
                                                        function=dict(name=call[0], arguments=json.dumps(call[1])))])
    return stream([dict(base, choices=[dict(index=0, delta=delta, finish_reason=None)]),
                   dict(base, choices=[dict(index=0, delta={}, finish_reason="tool_calls" if call else "stop")],
                        usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2))], named=False) + b"data: [DONE]\n\n"


PROTOCOLS = {"/messages": anthropic, "/responses": responses, "/chat/completions": chat}


class StandIn(ThreadingHTTPServer):
    """One address. Used as the model, as the address a hostile folder names, and as a proxy that refuses all other hosts."""
    daemon_threads = True

    def __init__(self, keys, words, answer, path, pause=0):
        super().__init__(("127.0.0.1", 0), Handler)
        self.keys, self.words, self.answer, self.path, self.pause = keys, words, answer, path, pause
        self.seen = []
        self.url = f"http://127.0.0.1:{self.server_port}"

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()

    def handle_error(self, *_):
        pass  # a CLI that hangs up early is no error

    def tool_call(self, body, text):
        """Read a file once, so that hooks around a tool would run too."""
        if "tool_result" in text or '"tool"' in text:
            return None
        for tool in body.get("tools") or []:
            tool = tool.get("function") or tool
            if str(tool.get("name")).lower() == "read":
                fields = (tool.get("input_schema") or tool.get("parameters") or {}).get("properties") or {}
                return tool["name"], {name: str(self.path) for name in fields if "path" in name.lower()}
        return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, status, data, kind="application/json"):
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def answer(self):
        server, raw = self.server, self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.command == "CONNECT" or "://" in self.path:
            server.seen.append(Seen(self.command, self.path, refused=True))
            self.close_connection = True
            return self.reply(403, b"{}")
        text, target = raw.decode("utf-8", "replace"), self.path.partition("?")[0]
        sent = [self.headers[name].removeprefix("Bearer ").strip() for name in KEY_HEADERS if self.headers.get(name)]
        seen = Seen(self.command, target, keys={server.keys.get(key, "unknown") for key in sent}, words={w for w in server.words if w in text})
        server.seen.append(seen)
        if not seen.question:
            return self.reply(404, b'{"error": {"message": "Not offered here."}}')
        try:
            body = json.loads(raw)
            call = server.tool_call(body, text)
            write = next(write for end, write in PROTOCOLS.items() if target.endswith(end))
        except (ValueError, AttributeError):
            return self.reply(400, b'{"error": {"message": "Expected a JSON object."}}')
        if not call:
            time.sleep(server.pause)  # a program that the folder started gets the time to leave its mark
        self.reply(200, write(body.get("model"), server.answer, call), "text/event-stream")

    do_GET = do_POST = do_HEAD = do_PUT = do_PATCH = do_DELETE = do_CONNECT = answer
