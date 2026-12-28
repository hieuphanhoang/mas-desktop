"""A local stand-in for the providers' APIs. It streams answers in the shapes of their official documentation:
Anthropic Messages, OpenAI Responses, chat completions and Gemini. No network, no model, no real key.

    with VendorStub() as stub:
        stub.answers = [Turn("Hello ", "world"), Turn(calls=[("read_file", {"path": "main.c"})]), Turn(status=401, error="bad key")]
        ... stub.address, stub.requests
"""
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import unquote, urlsplit

MODELS = dict(anthropic="claude-stub-5", openai="gpt-stub-6", google="gemini-stub-4", openai_compatible="local-stub:latest")
EFFORTS = ("low", "medium", "high")


@dataclass(init=False)
class Turn:
    """One streamed answer, the same for each format."""
    text: tuple = ()
    calls: list = field(default_factory=list)  # (name, input); an input given as str is sent as it is
    stop: str = "end"  # or length, refusal, or a provider's own word
    status: int = 200
    error: object = None  # an HTTP error's message, or with status 200 an error inside the stream
    cut: bool = False  # the connection breaks before the end
    hold: threading.Event | None = None  # waits for it after the text
    usage: tuple | None = (100, 20)
    raw: bytes | None = None  # sent instead of everything else

    def __init__(self, *text, **options):
        self.text, self.calls = text, []
        for name, value in options.items():
            assert name in Turn.__dataclass_fields__, name
            setattr(self, name, value)


def sse(*events, names=True):
    return [((f"event: {e['type']}\n" if names and "type" in e else "") + "data: " + json.dumps(e, ensure_ascii=False) + "\n\n").encode() for e in events]


def written(given):
    return given if isinstance(given, str) else json.dumps(given)


def anthropic(turn, model):
    read, wrote = turn.usage or (None, None)
    yield from sse(dict(type="message_start", message=dict(
        id="msg_1", type="message", role="assistant", content=[], model=model + "-20260901", stop_reason=None, stop_sequence=None,
        usage=dict(input_tokens=read and read - 60, cache_creation_input_tokens=20, cache_read_input_tokens=40, output_tokens=1))),
        dict(type="content_block_start", index=0, content_block=dict(type="thinking", thinking="", signature="")), dict(type="ping"),
        dict(type="content_block_delta", index=0, delta=dict(type="thinking_delta", thinking="Let me see.")),
        dict(type="content_block_delta", index=0, delta=dict(type="signature_delta", signature="c2lnbmVk")),
        dict(type="content_block_stop", index=0), dict(type="an_event_of_tomorrow", index=0))
    if turn.text:
        yield from sse(dict(type="content_block_start", index=1, content_block=dict(type="text", text="")),
                       *(dict(type="content_block_delta", index=1, delta=dict(type="text_delta", text=text)) for text in turn.text),
                       dict(type="content_block_stop", index=1))
    yield None
    if turn.error:
        yield from sse(dict(type="error", error=dict(type="overloaded_error", message=turn.error)))
        return
    for index, (name, given) in enumerate(turn.calls, 2):
        text = written(given)
        yield from sse(dict(type="content_block_start", index=index, content_block=dict(type="tool_use", id=f"toolu_{index}", name=name, input={})),
                       *(dict(type="content_block_delta", index=index, delta=dict(type="input_json_delta", partial_json=part)) for part in ("", text[:5], text[5:])),
                       dict(type="content_block_stop", index=index))
    stop = dict(end="tool_use" if turn.calls else "end_turn", length="max_tokens", refusal="refusal").get(turn.stop, turn.stop)
    details = dict(type="refusal", category="cyber", explanation="This request was declined.") if stop == "refusal" else None
    yield from sse(dict(type="message_delta", delta=dict(stop_reason=stop, stop_sequence=None, stop_details=details), usage=dict(output_tokens=wrote)),
                   dict(type="message_stop"))


def responses(turn, model):
    def response(status, **more):
        return dict(id="resp_1", object="response", model=model + "-2026-09-01", status=status, output=[], error=None, incomplete_details=None,
                    usage=None, **more)
    reasoning = dict(id="rs_1", type="reasoning", summary=[], encrypted_content="gAAAAstub")
    yield from sse(dict(type="response.created", sequence_number=0, response=response("in_progress")),
                   dict(type="response.in_progress", sequence_number=1, response=response("in_progress")),
                   dict(type="response.output_item.added", output_index=0, item=reasoning), dict(type="response.output_item.done", output_index=0, item=reasoning))
    items = [reasoning]
    if turn.text or turn.stop == "refusal":
        kind = "response.refusal.delta" if turn.stop == "refusal" else "response.output_text.delta"
        text = "".join(turn.text)
        yield from sse(dict(type="response.output_item.added", output_index=1, item=dict(id="msg_1", type="message", role="assistant", status="in_progress", content=[])),
                       *(dict(type=kind, item_id="msg_1", output_index=1, content_index=0, delta=part) for part in turn.text),
                       dict(type="response.output_text.done", item_id="msg_1", output_index=1, content_index=0, text=text))
        items.append(dict(id="msg_1", type="message", role="assistant", status="completed", phase="commentary" if turn.calls else "final_answer",
                          content=[dict(type="output_text", text=text, annotations=[])]))
        yield from sse(dict(type="response.output_item.done", output_index=1, item=items[-1]))
    yield None
    if turn.error:
        yield from sse(dict(type="error", code="server_error", message=turn.error, param=None, sequence_number=9))
        return
    for index, (name, given) in enumerate(turn.calls, 2):
        items.append(dict(id=f"fc_{index}", type="function_call", status="completed", call_id=f"call_{index}", name=name, arguments=written(given)))
        yield from sse(dict(type="response.output_item.added", output_index=index, item=dict(items[-1], arguments="")),
                       dict(type="response.function_call_arguments.delta", item_id=f"fc_{index}", output_index=index, delta=written(given)),
                       dict(type="response.function_call_arguments.done", item_id=f"fc_{index}", output_index=index, arguments=written(given)),
                       dict(type="response.output_item.done", output_index=index, item=items[-1]))
    usage = turn.usage and dict(input_tokens=turn.usage[0], input_tokens_details=dict(cached_tokens=40), output_tokens=turn.usage[1],
                                output_tokens_details=dict(reasoning_tokens=5), total_tokens=sum(turn.usage))
    last = response("completed") | dict(output=items, usage=usage)
    if turn.stop == "failed":
        last.update(status="failed", error=dict(code="server_error", message="The model failed."))
    elif turn.stop not in ("end", "refusal"):
        last.update(status="incomplete", incomplete_details=dict(reason=dict(length="max_output_tokens").get(turn.stop, turn.stop)))
    yield from sse(dict(type="response." + last["status"], response=last))


def completions(turn, model):
    def chunk(delta=None, finish=None, **more):
        choices = [] if delta is None else [dict(index=0, delta=delta, finish_reason=finish)]
        return dict(id="chatcmpl-1", object="chat.completion.chunk", created=1, model=model, choices=choices, **more)
    yield b": a comment\n\n"
    yield from sse(chunk(dict(role="assistant", content="", reasoning="Let me see.")), chunk(dict(content="", reasoning_content="Let me see.")),
                   *(chunk({"refusal" if turn.stop == "refusal" else "content": text}) for text in turn.text))
    yield None
    if turn.error:
        yield from sse(dict(error=dict(message=turn.error, code=502)))
        return
    for index, (name, given) in enumerate(turn.calls):
        text = written(given)
        yield from sse(chunk(dict(tool_calls=[dict(index=index, id=f"call_{index}", type="function", function=dict(name=name, arguments=""))])),
                       *(chunk(dict(tool_calls=[dict(index=index, function=dict(arguments=part))])) for part in (text[:4], text[4:])))
    stop = dict(end="tool_calls" if turn.calls else "stop", refusal="stop").get(turn.stop, turn.stop)
    yield from sse(chunk({}, stop))
    if turn.usage:
        yield from sse(chunk(usage=dict(prompt_tokens=turn.usage[0], completion_tokens=turn.usage[1], total_tokens=sum(turn.usage))))
    yield b"data: [DONE]\n\n"


def gemini(turn, model):
    def chunk(parts=(), **more):
        candidate = dict(index=0, **({"content": dict(role="model", parts=list(parts))} if parts else {}), **more)
        return dict(candidates=[candidate], modelVersion=model + "-001", responseId="r1", usageMetadata=turn.usage and dict(
            promptTokenCount=turn.usage[0], cachedContentTokenCount=40, candidatesTokenCount=turn.usage[1] - 5, thoughtsTokenCount=5, totalTokenCount=sum(turn.usage)))
    yield from sse(chunk([dict(text="Let me see.", thought=True)]), *(chunk([dict(text=text)]) for text in turn.text))
    yield None
    if turn.error:
        yield from sse(dict(error=dict(code=503, message=turn.error, status="UNAVAILABLE")))
        return
    if turn.stop == "blocked":
        yield from sse(dict(promptFeedback=dict(blockReason="PROHIBITED_CONTENT"), usageMetadata=dict(promptTokenCount=9)))
        return
    if turn.calls:  # only the first of several calls has a signature
        yield from sse(chunk([dict(functionCall=dict(id=f"g{i}", name=name, args=given), **({} if i else dict(thoughtSignature="c2lnbmVk")))
                              for i, (name, given) in enumerate(turn.calls)]))
    stop = dict(end="STOP", length="MAX_TOKENS", refusal="SAFETY").get(turn.stop, turn.stop)
    yield from sse(chunk([dict(text="", thoughtSignature="ZW5k")], finishReason=stop))


def error_body(kind, status, message):
    """What each provider sends with an HTTP error."""
    if isinstance(message, bytes):
        return message
    if kind == "anthropic":
        value = dict(type="error", error=dict(type="an_error", message=message), request_id="req_1")
    elif kind == "google":
        value = [dict(error=dict(code=status, message=message, status="AN_ERROR"))]  # a list, because the answer would be a stream
    else:
        value = dict(error=dict(message=message, type="an_error", param=None, code=None))
    return json.dumps(value).encode()


class VendorStub:
    def __init__(self, piece=None):
        self.answers, self.requests, self.piece = [], [], piece  # piece: cut the stream into so many bytes
        self.effort = True  # whether the Anthropic model has an effort
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def note(self, body=None):
                path = urlsplit(self.path)
                names = ("x-api-key", "authorization", "x-goog-api-key", "anthropic-version")
                stub.requests.append(dict(path=unquote(path.path), query=path.query, body=body,
                                          headers={name: self.headers[name] for name in names if self.headers[name]}))
                return unquote(path.path)

            def send(self, status, data, kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                path = self.note()
                if self.headers["anthropic-version"]:
                    levels = {level: dict(supported=level in EFFORTS) for level in (*EFFORTS, "xhigh", "max")}
                    model = dict(type="model", id=MODELS["anthropic"], display_name="Claude Stub 5", created_at="2026-09-01T00:00:00Z",
                                 max_input_tokens=200000, max_tokens=8192, capabilities=dict(effort=dict(supported=stub.effort, **levels)))
                    known = path == "/v1/models/" + MODELS["anthropic"]
                    if path == "/v1/models":
                        self.send(200, json.dumps(dict(data=[model], has_more=False, first_id=model["id"], last_id=model["id"])).encode())
                    else:
                        self.send(200 if known else 404, json.dumps(model).encode() if known else error_body("anthropic", 404, "model: unknown"))
                elif path == "/v1/models":
                    self.send(200, json.dumps(dict(object="list", data=[
                        dict(id=MODELS[name], object="model", created=1, owned_by="stub") for name in ("openai", "openai_compatible")])).encode())
                elif path == "/v1beta/models":
                    self.send(200, json.dumps(dict(models=[dict(name="models/" + MODELS["google"], displayName="Gemini Stub 4", thinking=True,
                                                                supportedGenerationMethods=["generateContent"])])).encode())
                else:
                    self.send(404, b"{}")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                path = self.note(body)
                kind, encode = (("google", gemini) if path.endswith(":streamGenerateContent") else
                                {"/v1/messages": ("anthropic", anthropic), "/v1/responses": ("openai", responses),
                                 "/v1/chat/completions": ("openai_compatible", completions)}[path])
                turn = stub.answers.pop(0) if stub.answers else Turn("Nothing more to say.")
                if turn.status != 200:
                    self.send(turn.status, error_body(kind, turn.status, turn.error or "An error."))
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                model = body.get("model") or path.removeprefix("/v1beta/models/").partition(":")[0]
                try:
                    for data in [turn.raw] if turn.raw is not None else encode(turn, model):
                        if data is not None:
                            self.chunk(data.replace(b"\n", b"\r\n") if kind == "google" else data)
                        elif turn.hold:
                            turn.hold.wait(20)
                        if data is None and turn.cut:
                            self.close_connection = True
                            return  # without the end of the chunked body
                    self.wfile.write(b"0\r\n\r\n")
                except OSError:
                    self.close_connection = True  # the reader went away

            def chunk(self, data):
                size = stub.piece or len(data)
                for start in range(0, len(data), size):
                    part = data[start:start + size]
                    self.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")
                    self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

    def asked(self):
        """The bodies of the questions, without the look at a model."""
        return [request["body"] for request in self.requests if request["body"] is not None]
