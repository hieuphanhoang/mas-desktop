"""Answers from the Owner's signed-in CLIs: what their events say, as text and steps for the page.

Claude streams parts of its text and then sends the whole block, which counts. Codex sends whole
messages only. agy sends the updates of the Agent Client Protocol.
"""
import asyncio
from pathlib import Path
import re

from .vendor_http import VendorError

ANSWER_SECONDS = 1800
NAMES = dict(claude="Claude", codex="Codex", agy="agy")
ENDINGS = dict(
    process_failed="{name} ended with an error.",
    provider_error="{name} reported an error.",
    run_timeout="{name} did not finish within 30 minutes, so MAS stopped it.",
    session_or_result_missing="{name} ended before the answer was complete.",
    spawn_or_io_failed="MAS could not start {name}, or lost the connection to it.",
    output_limit="{name} sent more output than MAS accepts for one answer.",
    protocol_line_limit="{name} sent more output than MAS accepts for one answer.",
    command_too_long="The question is too long for {name}.",
)
LOST = ("process_failed", "session_or_result_missing", "session_mismatch", "invalid_session_id")
GONE = re.compile(r"(?i)(conversation|session|thread|rollout)\b.{0,60}\bnot (be )?found|no (conversation|session|thread|rollout) found")
DENIED = re.compile(r"(?i)permission|denied|not allowed|rejected")
SHELL = re.compile(r"""(?is)^("[^"]*|\S*?)\b(pwsh|powershell|cmd|bash|zsh|sh)(\.exe)?"?\s+(-(?!c\b|command\b|lc\b)\S+\s+)*(-command|-lc|-c|/c)\s+""")


def inner_command(command):
    """What Codex really ran, without the shell around it."""
    inner = SHELL.sub("", command)
    if inner != command and len(inner) > 1 and inner[0] in "\"'" and inner[-1] == inner[0]:
        return inner[1:-1]
    return inner


class SessionGone(Exception):
    """The CLI does not know its old session any more, and nothing was answered."""


class Reader:
    def __init__(self, answer, root):
        self.answer, self.root = answer, root
        self.start = None  # where the block begins that is still being written
        self.steps, self.problem, self.complete = {}, None, False

    def add(self, text):
        if self.start is None:
            self.start = self.answer.paragraph()
        self.answer.write(text)

    def settle(self, text):
        """The whole block. It replaces the parts that came before it."""
        if self.start is None:
            self.start = self.answer.paragraph()
        self.answer.replace(self.start, text)
        self.start = None

    def step(self, ident, kind, label):
        if ident not in self.steps:
            self.steps[ident] = self.answer.step(kind, label)

    def end(self, ident, refused):
        if ident in self.steps:
            self.answer.end(self.steps[ident], "refused" if refused else "done")

    def short(self, path):
        """Relative to the opened folder, as the pages show paths."""
        path = re.sub(r"^/(?=[A-Za-z]:)", "", str(path))
        try:
            return Path(path).relative_to(self.root).as_posix()
        except ValueError:
            return path


class Claude(Reader):
    def read(self, event):
        kind = event.get("type")
        if kind == "stream_event":
            self.part(event["event"])
        elif kind == "assistant":
            self.message(event["message"])
        elif kind == "user" and isinstance(event["message"].get("content"), list):
            for block in event["message"]["content"]:
                if block.get("type") == "tool_result":
                    self.end(block["tool_use_id"], block.get("is_error") and DENIED.search(str(block.get("content"))))
        elif kind == "system" and event.get("subtype") == "init":
            self.answer.named(event.get("model"))
        elif kind == "result":
            self.complete = event.get("subtype") == "success" and not event.get("is_error")
            if not self.complete:
                self.problem = event.get("result") or "; ".join(event.get("errors") or []) or event.get("subtype")
            usage = event.get("usage") or {}
            read = [usage.get(name) for name in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")]
            if usage:
                self.answer.used(sum(filter(None, read)), usage.get("output_tokens"))
            for denial in event.get("permission_denials") or []:
                self.end(denial.get("tool_use_id"), True)

    def part(self, event):
        if event["type"] == "message_start" and self.start is not None:
            self.settle("")  # Claude starts this message again
        elif event["type"] == "content_block_delta" and event["delta"]["type"] == "text_delta":
            self.add(event["delta"]["text"])

    def message(self, message):
        if message.get("model") == "<synthetic>":
            return  # an error of the CLI in the form of an answer; the result names it
        self.answer.named(message.get("model"))
        for block in message["content"]:
            if block["type"] == "text":
                self.settle(block["text"])
            elif block["type"] == "tool_use":
                self.step(block["id"], *self.described(block["name"], block.get("input") or {}))

    def described(self, name, given):
        path = self.short(given.get("file_path") or given.get("path") or "")
        within = f" in {path}" if path and path != "." else ""
        if name == "Read":
            first, count = given.get("offset"), given.get("limit")
            return "read", path + (f", lines {first or 1}-{(first or 1) + count - 1}" if count else f", from line {first}" if first else "")
        if name == "Glob":
            return "find", str(given.get("pattern")) + within
        if name == "Grep":
            return "search", f"\"{given.get('pattern')}\"" + within
        return "other", name


class Codex(Reader):
    def read(self, event):
        kind = event.get("type")
        if kind in ("item.started", "item.updated", "item.completed"):
            self.item(event["item"], kind == "item.completed")
        elif kind == "turn.completed":
            self.complete = True
            usage = event.get("usage") or {}
            if usage:
                self.answer.used(usage.get("input_tokens"), usage.get("output_tokens"))
        elif kind == "turn.failed":
            self.problem = (event.get("error") or {}).get("message")
        elif kind == "error":  # also "Reconnecting... 1/5", after which it goes on
            self.problem = event.get("message")

    def item(self, item, done):
        kind = item["type"]
        if kind == "agent_message":
            if done and item["text"].strip():
                self.settle(item["text"])
            return
        if kind == "error":
            moved = re.match(r"model rerouted: \S+ -> (\S+)", item.get("message") or "")
            if moved:
                self.answer.named(moved[1])
            return
        described = dict(command_execution=("command", inner_command(item.get("command") or "")),
                         web_search=("other", f"Web search: {item.get('query')}"), file_change=("other", "Change files"),
                         mcp_tool_call=("other", f"{item.get('server')}: {item.get('tool')}"), tool_call=("other", str(item.get("tool")))).get(kind)
        if described and described != ("other", "exec"):  # only the cover of the commands, which follow as steps of their own
            self.step(item["id"], *described)
            if done:
                self.end(item["id"], item.get("status") == "declined" or kind == "file_change" and item.get("status") != "completed")


class Agy(Reader):
    message = None
    KINDS = dict(list_dir="list", find_by_name="find", grep_search="search", view_file="read", read_file="read",
                 read="read", search="search", execute="command")

    def read(self, event):
        update = event.get("update") or (event.get("params") or {}).get("update") or {}
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk" and update["content"].get("type") == "text":
            if update.get("messageId") != self.message:
                self.start, self.message = None, update.get("messageId")
            self.add(update["content"]["text"])
        elif kind in ("tool_call", "tool_call_update"):
            ident, state = update["toolCallId"], update.get("status")
            if kind == "tool_call":
                step = self.KINDS.get(update.get("name")) or self.KINDS.get(update.get("kind"), "other")
                places = [self.short(place["path"]) for place in update.get("locations") or []]
                self.step(ident, step, ", ".join(places) if places and step != "command" else update.get("title") or str(update.get("name")))
            if state in ("completed", "failed"):
                self.end(ident, state == "failed" and DENIED.search(str(update.get("rawOutput") or update.get("content"))))
        elif kind == "usage_update":
            usage = ((update.get("_meta") or {}).get("antigravity") or {}).get("turnUsage")
            if usage:
                self.answer.used(usage.get("inputTokens"), usage.get("outputTokens"))


READERS = dict(claude=Claude, codex=Codex, agy=Agy)


def conversation(instructions, turns):
    """One text for a CLI that does not know the conversation yet."""
    *earlier, (_, question) = turns
    if not earlier:
        return f"{instructions}\n\n{question}"
    told = "\n\n".join(("THE QUESTION WAS:\n" if role == "user" else "YOUR ANSWER WAS:\n") + text for role, text in earlier)
    return f"{instructions}\n\nThe conversation so far:\n\n{told}\n\nTHE NEW QUESTION:\n{question}"


async def ask_cli(adapter, request, instructions, turns, answer):
    """Go on in the CLI's own session, or start one with the conversation as text. Returns the ID of the session."""
    if request.session_id:
        try:
            return await run(adapter, request, turns[-1][1], answer)
        except SessionGone:
            request.session_id = None
    return await run(adapter, request, conversation(instructions, turns), answer)


async def run(adapter, request, prompt, answer):
    reader, errors = READERS[adapter.harness](answer, request.cwd), []

    def follow(event):
        try:
            reader.read(event)
        except (KeyError, IndexError, TypeError, AttributeError):
            pass  # a newer version writes this event differently

    def output(stream, text):
        if stream == "stderr":
            errors[:] = [*errors[-20:], text]

    outcome = await adapter.run(request, prompt=prompt, timeout=ANSWER_SECONDS, cancelled=lambda: False,
                                on_session=lambda _: None, on_output=output, on_event=follow)
    if outcome.login:
        answer.signed_in(outcome.login)
    if outcome.cancelled:
        raise asyncio.CancelledError
    if outcome.reason is None or outcome.reason == "provider_error" and reader.complete:
        return outcome.session_id
    code, _, sentence = outcome.reason.partition(": ")
    said = " ".join(str(reader.problem or "".join(errors)).split())[-500:]
    if request.session_id and answer.empty() and (code in LOST or GONE.search(sentence or said)):
        raise SessionGone
    if not sentence:
        sentence = ENDINGS.get(code, "{name} did not finish the answer ({code}).").format(name=NAMES[adapter.harness], code=code)
        sentence += f" It said: {said}" if said else ""
    raise VendorError(code, sentence)
