"""What the events of the CLIs become: text, steps, usage and reasons."""
import asyncio

import pytest

from mas_backend.adapters import Outcome, Request
from mas_backend.chat_cli import READERS, SessionGone, ask_cli, conversation, inner_command, run
from mas_backend.chats import Answer
from mas_backend.vendor_http import VendorError


def read(harness, root, *events, outcome=None, errors="", session=None):
    """Give events to a reader through an adapter that only replays them."""
    async def work():
        message = dict(text="", steps=[], version=0, model="chosen", effort=None, usage=None, reason=None, login=None, state="running")
        answer = Answer({}, message, None, None)

        class Replay:
            async def run(self, request, *, on_event, on_output, **_):
                on_output("stderr", errors)
                for event in events:
                    on_event(event)
                return outcome or Outcome(0, "s1", login="Claude Max")
        Replay.harness = harness
        try:
            return message, await run(Replay(), Request("m", root, session), "Question", answer)
        except (VendorError, SessionGone) as error:
            return message, error
    return asyncio.run(work())


def delta(text):
    return dict(type="stream_event", event=dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=text)))


def assistant(*blocks, model="claude-x"):
    return dict(type="assistant", message=dict(model=model, content=list(blocks)))


START = dict(type="stream_event", event=dict(type="message_start", message={}))


def test_claude_whole_blocks_count_and_a_new_start_drops_the_half(tmp_path):
    message, session = read("claude", tmp_path, dict(type="system", subtype="init", model="claude-x"), START, delta("Half "), START, delta("Fir"), delta("st"),
                            assistant(dict(type="text", text="First.")), START, delta("Second"), assistant(dict(type="text", text="Second one.")),
                            dict(type="result", subtype="success", is_error=False, usage=dict(input_tokens=1, cache_read_input_tokens=2, output_tokens=3)))
    assert session == "s1" and message["text"] == "First.\n\nSecond one." and message["model"] == "claude-x" and message["login"] == "Claude Max"
    assert message["usage"] == dict(input_tokens=3, output_tokens=3)


def test_claude_steps(tmp_path):
    def use(ident, name, **given):
        return assistant(dict(type="tool_use", id=ident, name=name, input=given))

    def result(ident, text="ok", wrong=False):
        return dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id=ident, is_error=wrong, content=text)]))
    message, _ = read(
        "claude", tmp_path, use("1", "Read", file_path=str(tmp_path / "src/a.c"), offset=10, limit=5), result("1"), use("2", "Glob", pattern="*.h", path=str(tmp_path)),
        result("2"), use("3", "Grep", pattern="tick", path=str(tmp_path / "src")), result("3", "File does not exist", True),
        use("4", "Read", file_path="C:/Windows/win.ini"), result("4", "Claude requested permissions to read, but you haven't granted it yet.", True),
        use("5", "Bash", command="x"), dict(type="result", subtype="success", permission_denials=[dict(tool_use_id="5", tool_name="Bash")]),
        dict(type="assistant"), dict(type="stream_event", event=5), dict(type="of_tomorrow"))
    assert [(step["kind"], step["label"], step["state"]) for step in message["steps"]] == [
        ("read", "src/a.c, lines 10-14", "done"), ("find", "*.h", "done"), ("search", '"tick" in src', "done"),
        ("read", "C:/Windows/win.ini", "refused"), ("other", "Bash", "refused")]


def test_codex(tmp_path):
    def item(state, **values):
        return dict(type="item." + state, item=dict(id=values.pop("ident", "1"), **values))
    message, session = read(
        "codex", tmp_path, dict(type="thread.started", thread_id="s1"), item("completed", type="reasoning", text="Hidden"),
        item("completed", type="agent_message", text="First."), item("completed", ident="8", type="tool_call", tool="exec"),
        item("started", ident="2", type="command_execution", command="rg \"tick\"", status="in_progress"),
        item("completed", ident="2", type="command_execution", command="rg \"tick\"", status="failed"),
        item("completed", ident="3", type="command_execution", command="bash -lc 'rm x'", status="declined"),
        item("completed", ident="4", type="file_change", status="failed"), item("completed", ident="5", type="web_search", query="tick"),
        item("completed", ident="6", type="error", message="model rerouted: gpt-a -> gpt-b (Safety)"), dict(type="error", message="Reconnecting... 1/5"),
        item("completed", ident="7", type="agent_message", text="Second."), dict(type="turn.completed", usage=dict(input_tokens=9, output_tokens=4)),
        outcome=Outcome(0, "s1", "provider_error", login="ChatGPT"))
    assert session == "s1" and message["text"] == "First.\n\nSecond." and message["model"] == "gpt-b" and message["usage"]["input_tokens"] == 9
    assert [(step["kind"], step["label"], step["state"]) for step in message["steps"]] == [
        ("command", 'rg "tick"', "done"), ("command", "rm x", "refused"), ("other", "Change files", "refused"), ("other", "Web search: tick", "done")]


def test_agy(tmp_path):
    def update(name_of_update, **values):
        return dict(sessionId="s1", update=dict(sessionUpdate=name_of_update, **values))

    def said(text, ident):
        return update("agent_message_chunk", content=dict(type="text", text=text), messageId=ident)
    path = "/" + (tmp_path / "src/a.c").as_posix()
    message, _ = read(
        "agy", tmp_path, update("available_commands_update", availableCommands=[]), said("One ", "step-1"), said("two.", "step-1"),
        update("tool_call", toolCallId="c1", name="read_file", status="in_progress", kind="read", title="File " + path, locations=[dict(path=path)]),
        update("tool_call_update", toolCallId="c1", status="completed"),
        update("tool_call", toolCallId="c2", name="run_command", status="failed", kind="execute", title="echo hello > made.txt", rawOutput="user denied permission to run command"),
        dict(method="session/update", params=said("Three.", "step-4")),
        update("usage_update", used=5, size=9, _meta=dict(antigravity=dict(turnUsage=dict(inputTokens=14, outputTokens=8)))))
    assert message["text"] == "One two.\n\nThree." and message["usage"] == dict(input_tokens=14, output_tokens=8)
    assert [(step["kind"], step["label"], step["state"]) for step in message["steps"]] == [("read", "src/a.c", "done"), ("command", "echo hello > made.txt", "refused")]


@pytest.mark.parametrize("reason,code,words", [
    ("login_unclear: Claude would use another login. Nothing was sent.", "login_unclear", "Nothing was sent."), ("run_timeout", "run_timeout", "30 minutes"),
    ("process_failed", "process_failed", "It said: the last words"), ("something_new", "something_new", "something_new")])
def test_reasons_become_sentences(reason, code, words, tmp_path):
    for harness in READERS:
        _, error = read(harness, tmp_path, outcome=Outcome(1, None, reason), errors="the last\nwords")
        assert error.code == code and words in error.message and "{" not in error.message


def test_a_limit_is_named_with_the_words_of_the_cli(tmp_path):
    message, error = read("claude", tmp_path, assistant(dict(type="text", text="Limit reached"), model="<synthetic>"),
                          dict(type="result", subtype="success", is_error=True, result="Limit reached, resets 3pm"), outcome=Outcome(0, "s1", "provider_error"))
    assert error.message == "Claude reported an error. It said: Limit reached, resets 3pm" and not message["text"] and message["model"] == "chosen"


def test_only_a_lost_session_counts_as_gone(tmp_path):
    lost = Outcome(1, None, "process_failed")
    assert isinstance(read("claude", tmp_path, outcome=lost, session="old")[1], SessionGone)
    assert isinstance(read("claude", tmp_path, outcome=lost)[1], VendorError)
    assert isinstance(read("claude", tmp_path, delta("Text"), outcome=lost, session="old")[1], VendorError)  # it had begun to answer
    limit = Outcome(1, None, "provider_error")
    assert isinstance(read("codex", tmp_path, dict(type="error", message="Usage limit"), outcome=limit, session="old")[1], VendorError)
    assert isinstance(read("codex", tmp_path, dict(type="error", message="no rollout found for thread id 5"), outcome=limit, session="old")[1], SessionGone)


def test_one_text_for_a_cli_that_knows_nothing():
    assert conversation("Rules.", [("user", "Q")]) == "Rules.\n\nQ"
    text = conversation("Rules.", [("user", "Q1"), ("assistant", "A1"), ("user", "Q2")])
    assert text.startswith("Rules.") and text.index("Q1") < text.index("A1") < text.index("THE NEW QUESTION:\nQ2") and text.endswith("Q2")


@pytest.mark.parametrize("command,inner", [
    ('"C:\\Program Files\\PowerShell\\7\\pwsh.exe" -Command "Get-Content -Raw a.c"', "Get-Content -Raw a.c"),
    ("pwsh.exe -NoProfile -Command 'rg \"tick\"'", 'rg "tick"'), ("/bin/bash -lc \"cat x\"", "cat x"), ("bash -lc cat", "cat"),
    ('rg "a b"', 'rg "a b"'), ("git show", "git show"), ("", "")])
def test_the_command_without_its_shell(command, inner):
    assert inner_command(command) == inner
