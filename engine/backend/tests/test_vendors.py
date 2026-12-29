"""The four providers' formats against a local stub: streams, file access and every kind of failure."""
import asyncio
import json
import threading
import time

import pytest

from mas_backend import chat_tools, vendor_http, vendors
from mas_backend.chat_tools import FolderTools
from mas_backend.chats import Answer
from mas_backend.connections import Login
from mas_backend.vendor_http import VendorError
from mas_backend.vendors import Question, write_answer
from mas_backend.vcs import Folder
from vendor_stub import MODELS, Turn, VendorStub

PROVIDERS = list(MODELS)
KEY = "fake-key-0123456789"
TURNS = [("user", "What is it?"), ("assistant", "A clock."), ("user", "Which file?")]


@pytest.fixture
def stub(monkeypatch):
    with VendorStub() as value:
        monkeypatch.setattr(vendor_http, "ADDRESSES", dict.fromkeys(vendor_http.ADDRESSES, value.address))
        monkeypatch.setattr(vendor_http, "PAUSES", (0.01, 0.01))
        yield value


@pytest.fixture
def folder(config, tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir()
    (root / "src/main.c").write_bytes(b"int main(void)\n{\n    return tick();\n}\n")
    (root / ".env").write_text("PASSWORD=hidden-in-env", encoding="utf-8")
    return Folder(config, "root")


def login(provider, stub, key=KEY):
    return Login("c1", "My key", "api_key", provider, stub.address + "/v1" if provider == "openai_compatible" else None, key)


def ask(provider, stub, folder=None, turns=TURNS, effort=None, model=None, act=None):
    """One answer. Returns its message, the VendorError or None, and the tools."""
    async def run():
        message = dict(text="", steps=[], version=0, model=None, effort=None, usage=None, reason=None, state="running")
        answer = Answer({}, message, None, None)
        tools = FolderTools(folder) if folder else None
        question = Question(model or MODELS[provider], effort, "Be brief.", list(turns))
        task = asyncio.create_task(write_answer(login(provider, stub), question, tools, answer))
        if act:
            await act(answer, task)
        try:
            await task
            return message, None
        except VendorError as error:
            return message, error
    return asyncio.run(run())


@pytest.mark.parametrize("provider", PROVIDERS)
def test_streamed_text_model_and_usage(provider, stub):
    stub.answers = [Turn("Hel", "lo **you**", " \U0001f680")]
    message, error = ask(provider, stub)
    assert error is None and message["text"] == "Hello **you** \U0001f680"
    assert message["model"].startswith(MODELS[provider]) and message["reason"] is None
    # Each provider counts in its own way. This is the same answer in all of them.
    cached = None if provider == "openai_compatible" else 40
    assert message["usage"] == dict(input_tokens=100, cached_input_tokens=cached, output_tokens=20)
    sent = stub.asked()[0]
    assert "tools" not in sent and "Be brief." in json.dumps(sent)
    assert not {"temperature", "top_p", "top_k", "thinking", "fallbacks", "tool_choice"} & set(sent)
    header = dict(anthropic="x-api-key", google="x-goog-api-key").get(provider, "authorization")
    assert {request["headers"][header].removeprefix("Bearer ") for request in stub.requests} == {KEY}


@pytest.mark.parametrize("piece", [1, 7])
@pytest.mark.parametrize("provider", PROVIDERS)
def test_any_cut_of_the_stream_reads_the_same(provider, piece, stub, folder):
    stub.piece = piece
    text = "Zeile\u2028zwei, \u85e4\u539f\x85 {\"data: \"} \U0001f680"  # line ends of Python, not of the protocol
    stub.answers = [Turn(calls=[("read_file", dict(path="src/main.c", first_line=1, last_line=2))]), Turn(text)]
    message, error = ask(provider, stub, folder)
    assert error is None and message["text"] == text and message["steps"][0]["state"] == "done"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_conversation_goes_out_as_text(provider, stub):
    ask(provider, stub, turns=[("user", "One"), ("user", "Two"), ("assistant", "Three"), ("user", "Four")])
    sent = stub.asked()[0]
    turns = sent.get("messages") or sent.get("input") or sent.get("contents")
    said = [(turn["role"], turn.get("content") or turn["parts"][0]["text"]) for turn in turns if turn["role"] != "system"]
    assert said == [("user", "One\n\nTwo"), ("model" if provider == "google" else "assistant", "Three"), ("user", "Four")]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_files_are_read_in_rounds(provider, stub, folder):
    stub.answers = [
        Turn("I look first.", calls=[("list_folder", dict(path="")), ("read_file", dict(path="src/main.c", first_line=1, last_line=0))]),
        Turn(calls=[("read_file", dict(path=".env", first_line=1, last_line=0))]),
        Turn("See src/main.c:3.")]
    message, error = ask(provider, stub, folder)
    assert error is None and message["text"] == "I look first.\n\nSee src/main.c:3."
    assert [(step["kind"], step["label"], step["state"]) for step in message["steps"]] == [
        ("list", "project", "done"), ("read", "src/main.c, lines 1-4", "done"), ("read", ".env", "refused")]
    assert {name: message["usage"][name] for name in ("input_tokens", "output_tokens")} == dict(input_tokens=300, output_tokens=60)
    first, second, third = map(json.dumps, stub.asked())
    assert "list_folder" in first and "return tick" not in first
    assert "3\\\\t    return tick();" in second or "3\\t    return tick();" in second
    assert "usually hold keys" in third and "hidden-in-env" not in third


def test_anthropic_request_and_thinking_go_back_as_they_came(stub, folder):
    stub.answers = [Turn("Look.", calls=[("list_folder", dict(path="src"))]), Turn("Done.")]
    message, _ = ask("anthropic", stub, folder, effort="high")
    first, second = stub.asked()
    assert first["output_config"] == dict(effort="high") and message["effort"] == "high" and first["max_tokens"] == 8192
    assert first["cache_control"] == dict(type="ephemeral") and first["system"] == "Be brief."
    assert set(first["tools"][0]) == {"name", "description", "input_schema"}
    assert second["messages"][-2:] == [
        dict(role="assistant", content=[dict(type="thinking", thinking="Let me see.", signature="c2lnbmVk"), dict(type="text", text="Look."),
                                        dict(type="tool_use", id="toolu_2", name="list_folder", input=dict(path="src"))]),
        dict(role="user", content=[dict(type="tool_result", tool_use_id="toolu_2", content="main.c  38 bytes", is_error=False)])]
    assert [request["path"] for request in stub.requests] == ["/v1/models/claude-stub-5", "/v1/messages", "/v1/messages"]


def test_openai_keeps_nothing_and_gets_its_reasoning_back(stub, folder):
    stub.answers = [Turn(calls=[("list_folder", dict(path="src"))]), Turn("Done.")]
    message, _ = ask("openai", stub, folder, effort="low")
    first, second = stub.asked()
    assert first["store"] is False and first["reasoning"] == dict(effort="low") and first["instructions"] == "Be brief."
    assert all(tool["strict"] and set(tool["parameters"]["required"]) == set(tool["parameters"]["properties"]) for tool in first["tools"])
    reasoning, call, result = second["input"][-3:]
    assert reasoning["encrypted_content"] == "gAAAAstub" and call["type"] == "function_call"
    assert result == dict(type="function_call_output", call_id=call["call_id"], output="main.c  38 bytes")


def test_gemini_gets_its_signatures_back(stub, folder):
    stub.answers = [Turn("Look.", calls=[("list_folder", dict(path="src")), ("find_files", dict(pattern="*.c"))]), Turn("Done.")]
    message, _ = ask("google", stub, folder, effort="low")
    first, second = stub.asked()
    assert first["generationConfig"] == dict(thinkingConfig=dict(thinkingLevel="LOW")) and "Let me see" not in message["text"]
    model, results = second["contents"][-2:]
    calls = [part for part in model["parts"] if "functionCall" in part]
    assert calls[0]["thoughtSignature"] == "c2lnbmVk" and "thoughtSignature" not in calls[1]
    assert dict(text="Look.") in model["parts"] and results["role"] == "user"
    assert [part["functionResponse"]["id"] for part in results["parts"]] == ["g0", "g1"]
    assert results["parts"][1]["functionResponse"]["response"] == dict(output="src/main.c")
    assert stub.requests[0]["path"].endswith("/gemini-stub-4:streamGenerateContent") and stub.requests[0]["query"] == "alt=sse"


def test_compatible_address_gets_its_thoughts_back(stub, folder):
    stub.answers = [Turn("Look.", calls=[("list_folder", dict(path="src"))]), Turn("Done.")]
    ask("openai_compatible", stub, folder, effort="none")
    first, second = stub.asked()
    assert first["reasoning_effort"] == "none" and first["stream_options"] == dict(include_usage=True)
    said, result = second["messages"][-2:]
    assert said["reasoning_content"] == "Let me see." and said["content"] == "Look."
    assert result == dict(role="tool", tool_call_id="call_0", content="main.c  38 bytes")


def test_calls_that_all_have_the_number_0_stay_apart(stub, folder):
    def chunk(delta, finish=None):
        return b"data: " + json.dumps(dict(model="m", choices=[dict(index=0, delta=delta, finish_reason=finish)])).encode() + b"\n\n"
    calls = [dict(index=0, id=f"c{i}", type="function", function=dict(name="list_folder", arguments='{"path": "%s"}' % path)) for i, path in enumerate(("", "src"))]
    stub.answers = [Turn(raw=chunk(dict(tool_calls=calls[:1])) + chunk(dict(tool_calls=calls[1:])) + chunk({}, "stop") + b"data: [DONE]\n\n"), Turn("Done.")]
    message, error = ask("openai_compatible", stub, folder)
    assert error is None and [step["label"] for step in message["steps"]] == ["project", "src"] and message["usage"]["input_tokens"] == 100


FAILURES = [
    (401, "bad key", "key_refused"), (403, "no access", "key_refused"), (402, "no credit", "limit_reached"), (429, "too fast", "limit_reached"),
    (404, "no such model", "not_found"), (400, "The prompt is too long: 210000 tokens", "too_long"), (413, "big", "too_long"),
    (400, "API key not valid. Please pass a valid API key.", "key_refused"), (400, "strange request", "provider_error"), (302, "", "provider_error"),
]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("status,said,code", FAILURES)
def test_http_errors_in_words(provider, status, said, code, stub):
    stub.answers = [Turn(status=status, error=f"{said} {KEY}")] * 3
    message, error = ask(provider, stub)
    assert error.code == code and said in error.message and KEY not in error.message and "{" not in error.message
    assert len(stub.asked()) == 1 and not message["text"]  # no second try, no other model


@pytest.mark.parametrize("provider", PROVIDERS)
def test_trouble_at_the_provider_gets_two_more_tries(provider, stub):
    stub.answers = [Turn(status=529, error="overloaded"), Turn(status=503, error=b"<html>Bad gateway</html>"), Turn("Fine.")]
    message, error = ask(provider, stub)
    assert error is None and message["text"] == "Fine." and len(stub.asked()) == 3
    stub.answers = [Turn(status=500, error=b"<html>Bad gateway</html>")] * 5
    message, error = ask(provider, stub)
    assert error.code == "provider_error" and error.message == "My key answered with HTTP 500." and len(stub.asked()) == 6


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_broken_stream_keeps_its_text_but_is_no_answer(provider, stub):
    stub.answers = [Turn("Half of", cut=True)]
    message, error = ask(provider, stub)
    assert error.code == "cut_off" and message["text"] == "Half of" and len(stub.asked()) == 1
    stub.answers = [Turn("Half of", error=f"Overloaded {KEY}")]
    message, error = ask(provider, stub)
    assert error.code == "provider_error" and "Overloaded" in error.message and KEY not in error.message


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("raw", [b'data: {"half": \n\n', b"data: [1]\n\n", b'{"choices": []}', b"", b'data: {"type": "content_block_delta", "candidates": 5, "choices": 7}\n\n'])
def test_nonsense_ends_the_answer(provider, raw, stub):
    stub.answers = [Turn(raw=raw)]
    _, error = ask(provider, stub)
    assert error.code in ("provider_error", "cut_off") and "My key" in error.message


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_answer_at_the_greatest_length(provider, stub, folder):
    stub.answers = [Turn("A long", calls=[("list_folder", '{"pa') if provider != "google" else ("list_folder", {})], stop="length")]
    message, error = ask(provider, stub, folder)
    assert error is None and message["text"] == "A long" and message["reason"]["code"] == "length_limit" and not message["steps"]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_refused_question(provider, stub, folder):
    stub.answers = [Turn("I look first.", calls=[("list_folder", dict(path=""))]), Turn("Half of", stop="refusal")]
    message, error = ask(provider, stub, folder)
    assert error.code == "refused" and "left out" in error.message and message["text"].strip() == "I look first."


@pytest.mark.parametrize("provider,stop", [("google", "blocked"), ("openai", "content_filter"), ("openai_compatible", "content_filter")])
def test_a_filtered_question(provider, stop, stub):
    stub.answers = [Turn("Half", stop=stop)]
    message, error = ask(provider, stub)
    assert error.code == "refused" and not message["text"]


@pytest.mark.parametrize("provider,stop", [("anthropic", "schema_enforcement_failed"), ("google", "MALFORMED_FUNCTION_CALL"), ("openai", "failed"), ("openai", "something_new")])
def test_an_early_end_runs_no_call(provider, stop, stub, folder):
    stub.answers = [Turn(calls=[("list_folder", dict(path=""))], stop=stop)]
    message, error = ask(provider, stub, folder)
    assert error.code == "provider_error" and not message["steps"] and len(stub.asked()) == 1


def test_a_pause_of_anthropic_goes_on(stub, folder):
    stub.answers = [Turn("Part one.", stop="pause_turn"), Turn("Part two.")]
    message, error = ask("anthropic", stub, folder)
    assert error is None and message["text"] == "Part one.\n\nPart two."
    assert stub.asked()[1]["messages"][-1]["role"] == "assistant"


@pytest.mark.parametrize("provider,effort,code", [("anthropic", "max", "unsupported_effort"), ("anthropic", "supported", "unsupported_effort")])
def test_an_effort_the_model_does_not_have(provider, effort, code, stub):
    _, error = ask(provider, stub, effort=effort)
    assert error.code == code and not stub.asked()  # the conversation did not leave


def test_anthropic_effort_is_always_named(stub):
    message, _ = ask("anthropic", stub)
    assert stub.asked()[0]["output_config"] == dict(effort="medium") and message["effort"] == "medium"
    stub.effort = False
    message, error = ask("anthropic", stub)
    assert error is None and "output_config" not in stub.asked()[1] and message["effort"] is None
    _, error = ask("anthropic", stub, effort="low")
    assert error.code == "unsupported_effort"
    _, error = ask("anthropic", stub, model="claude-gone")
    assert error.code == "not_found" and "model: unknown" in error.message and len(stub.asked()) == 2


@pytest.mark.parametrize("status,said", [(400, "registry.ollama.ai/library/old does not support tools"), (404, "No endpoints found that support tool use")])
def test_a_model_without_tools_is_named(status, said, stub, folder):
    stub.answers = [Turn(status=status, error=said)] * 2
    _, error = ask("openai_compatible", stub, folder)
    assert error.code == "tools_unsupported" and said in error.message and len(stub.asked()) == 1
    _, error = ask("openai_compatible", stub)
    assert error.code != "tools_unsupported"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_wrong_calls_are_answered_not_run(provider, stub, folder):
    broken = {} if provider == "google" else '{"path": '
    stub.answers = [Turn(calls=[("read_file", broken), ("run_command", dict(command="del *")), ("read_file", dict(path=5, first_line="x", last_line=0)),
                                ("read_file", dict(path="src/main.c", first_line=1, last_line=0, more=1))]), Turn("Sorry.")]
    message, error = ask(provider, stub, folder)
    assert error is None and [step["state"] for step in message["steps"]] == ["refused"] * 4
    sent = json.dumps(stub.asked()[1])
    assert "There is no tool run_command" in sent and "is not of type" in sent and "return tick" not in sent


def test_a_model_that_never_stops_reading(stub, folder, monkeypatch):
    monkeypatch.setattr(chat_tools, "MAX_CALLS", 6)
    monkeypatch.setattr(vendors, "MAX_CALLS", 6)
    stub.answers = [Turn(calls=[("list_folder", dict(path=""))] * 2) for _ in range(20)]
    message, error = ask("anthropic", stub, folder)
    assert error.code == "step_limit" and len(message["steps"]) == 6 and len(stub.asked()) < 8
    assert "no more file access" in json.dumps(stub.asked()[-1])


def test_a_call_without_the_offer(stub):
    stub.answers = [Turn(calls=[("list_folder", dict(path=""))])]
    message, error = ask("openai_compatible", stub)
    assert error.code == "provider_error" and not message["steps"]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_stop_in_the_middle_closes_the_connection(provider, stub):
    hold = threading.Event()
    stub.answers = [Turn("Half of", hold=hold)]

    async def act(answer, task):
        while not answer.message["text"]:
            await asyncio.sleep(0.01)
        began = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert time.monotonic() - began < 1 and answer.message["text"] == "Half of"
    with pytest.raises(asyncio.CancelledError):
        ask(provider, stub, act=act)
    hold.set()


def test_silence_ends_the_answer(stub, monkeypatch):
    monkeypatch.setattr(vendors, "SILENCE", 0.3)
    hold = threading.Event()
    stub.answers = [Turn("Half of", hold=hold)]
    message, error = ask("openai", stub)
    hold.set()
    assert error.code == "cut_off" and message["text"] == "Half of"


def test_nobody_at_the_address(stub):
    stub.address = "http://127.0.0.1:9"
    _, error = ask("openai_compatible", stub)
    assert error.code == "not_reachable" and "My key" in error.message


def test_endless_text_is_cut(stub, monkeypatch):
    monkeypatch.setattr("mas_backend.chats.MAX_TEXT", 1000)
    stub.answers = [Turn(*["again "] * 500)]
    message, error = ask("openai_compatible", stub)
    assert error.code == "answer_too_long" and len(message["text"]) < 1100


def test_a_plain_address_does_not_go_through_a_proxy(stub, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    message, error = ask("openai_compatible", stub)
    assert error is None and message["text"] == "Nothing more to say."
