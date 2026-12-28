"""Answers from the providers' own APIs, with the key of a connection: four stream formats, one loop.

https://platform.claude.com/docs/en/build-with-claude/streaming
https://developers.openai.com/api/docs/guides/streaming-responses (OpenAI) and
https://developers.openai.com/api/reference/resources/chat (every OpenAI-compatible address)
https://ai.google.dev/api/generate-content
"""
from contextlib import aclosing
from dataclasses import dataclass
import json
import re
from urllib.parse import quote

from .chat_tools import MAX_CALLS, TOOLS
from .vendor_http import VendorError, client, cut_off, fetch, stream, unreadable, without_key

SILENCE = 600.0  # a model may think that long without a sign, and a local one may first have to load
MAX_OUTPUT = 64000
DEFAULT_EFFORT = "medium"  # Anthropic's advice for its present models; the answer shows it


@dataclass
class Question:
    model: str
    effort: str | None
    instructions: str
    turns: list  # (role, text), role is user or assistant, the new question last


@dataclass
class Call:
    """One use of a folder tool, as the model asked for it."""
    ident: str
    name: str
    given: object  # None if the model did not write JSON

    @classmethod
    def written(cls, ident, name, text):
        try:
            return cls(ident, name, json.loads(text or "{}"))
        except ValueError:
            return cls(ident, name, None)


class Talk:
    """One answer: the request, the reading of its events, and what the model wants from the folder."""

    def __init__(self, login, question, tools, answer):
        self.login, self.question, self.tools, self.answer = login, question, tools, answer
        self.input = self.output = None  # tokens of the finished requests

    async def prepare(self, http):
        """What has to be known before the first request."""

    def begin(self):
        """Forget what belongs to one request."""

    def problem(self, error):
        """An error inside a stream that started well."""
        text = error.get("message") if isinstance(error, dict) else error
        return VendorError("provider_error", f"{self.login.name} reported an error: {without_key(self.login, str(text))[:500]}")

    def refused(self, why=None):
        return VendorError("refused", "The model refused to answer." + (f" It said: {why}" if why else "")
                           + " This question is left out when you ask the next one.")

    def count(self, given, written):
        """Add what one request used. A provider may leave numbers out."""
        self.input = given if self.input is None else self.input + (given or 0)
        self.output = written if self.output is None else self.output + (written or 0)
        self.answer.used(self.input, self.output)

    def cut_at_limit(self):
        self.answer.incomplete("length_limit", "The answer ends here because it reached the greatest length for this model.")


class Anthropic(Talk):
    address = "/v1/messages"

    async def prepare(self, http):
        """Free. It proves the key before the conversation leaves, and gives the limits of the model."""
        model = await fetch(http, self.login, "/v1/models/" + quote(self.question.model, safe=""))
        self.body = dict(
            model=self.question.model, max_tokens=min(model.get("max_tokens") or MAX_OUTPUT, MAX_OUTPUT), stream=True,
            system=self.question.instructions, messages=[dict(role=role, content=text) for role, text in self.question.turns],
            cache_control=dict(type="ephemeral"))  # each round sends everything again; cached text costs a tenth
        levels = (model.get("capabilities") or {}).get("effort") or {}
        if levels.get("supported"):
            effort = self.question.effort or DEFAULT_EFFORT
            if not isinstance(levels.get(effort), dict) or not levels[effort].get("supported"):
                raise VendorError("unsupported_effort", f"{self.question.model} does not have the effort \"{effort}\". Choose another one.")
            self.body["output_config"] = dict(effort=effort)
            self.answer.effort(effort)
        elif self.question.effort:
            raise VendorError("unsupported_effort", f"The effort of {self.question.model} cannot be chosen. Set it to the default.")
        if self.tools:
            self.body["tools"] = [dict(name=t["name"], description=t["description"], input_schema=t["schema"]) for t in TOOLS]

    def begin(self):
        self.blocks, self.stop, self.details, self.usage, self.complete = {}, None, {}, {}, False

    def read(self, event):
        kind = event.get("type")
        if kind == "message_start":
            self.answer.named(event["message"].get("model"))
            self.usage.update(event["message"].get("usage") or {})
        elif kind == "content_block_start":
            self.blocks[event["index"]] = dict(event["content_block"])
            if event["content_block"]["type"] == "tool_use":
                self.blocks[event["index"]]["input"] = ""
        elif kind == "content_block_delta":
            block, delta = self.blocks[event["index"]], event["delta"]
            if delta["type"] == "text_delta":
                block["text"] += delta["text"]
                self.answer.write(delta["text"])
            elif delta["type"] == "input_json_delta":
                block["input"] += delta["partial_json"]
            elif delta["type"] == "thinking_delta":
                block["thinking"] += delta["thinking"]
            elif delta["type"] == "signature_delta":
                block["signature"] = delta["signature"]
        elif kind == "message_delta":
            self.stop = event["delta"].get("stop_reason") or self.stop
            self.details = event["delta"].get("stop_details") or self.details
            self.usage.update((name, value) for name, value in (event.get("usage") or {}).items() if value is not None)
        elif kind == "message_stop":
            self.complete = True
        elif kind == "error":
            raise self.problem(event["error"])

    def finish(self):
        if not self.complete:
            raise cut_off(self.login)
        read = [self.usage.get(name) for name in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")]
        self.count(sum(filter(None, read)), self.usage.get("output_tokens"))
        if self.stop == "refusal":
            raise self.refused(self.details.get("explanation"))
        if self.stop == "tool_use":
            return [Call.written(block["id"], block["name"], block["input"]) for block in self.blocks.values() if block["type"] == "tool_use"]
        if self.stop == "pause_turn":
            return []  # the provider wants the same request again, with its own answer so far
        if self.stop in ("max_tokens", "model_context_window_exceeded"):
            self.cut_at_limit()
        elif self.stop not in ("end_turn", "stop_sequence"):
            raise VendorError("provider_error", f"{self.login.name} ended the answer early ({self.stop}). Ask again.")
        return None

    def results(self, results):
        content = []
        for block in self.blocks.values():  # thinking goes back exactly as it came
            if block["type"] == "tool_use":
                given = Call.written(block["id"], block["name"], block["input"]).given
                block["input"] = given if isinstance(given, dict) else {}
            if block["type"] != "text" or block["text"].strip():
                content.append(block)
        self.body["messages"].append(dict(role="assistant", content=content))
        if results:
            self.body["messages"].append(dict(role="user", content=[
                dict(type="tool_result", tool_use_id=call.ident, content=text, is_error=wrong) for call, text, wrong in results]))


class Responses(Talk):
    address = "/v1/responses"

    async def prepare(self, http):
        self.body = dict(model=self.question.model, instructions=self.question.instructions, stream=True, store=False,
                         input=[dict(role=role, content=text) for role, text in self.question.turns])
        if self.question.effort:
            self.body["reasoning"] = dict(effort=self.question.effort)
        if self.tools:
            self.body["tools"] = [dict(type="function", name=t["name"], description=t["description"], parameters=t["schema"], strict=True)
                                  for t in TOOLS]

    def begin(self):
        self.items, self.refusal, self.last = [], "", None

    def read(self, event):
        kind = event.get("type")
        if kind == "response.created":
            self.answer.named(event["response"].get("model"))
        elif kind == "response.output_text.delta":
            self.answer.write(event["delta"])
        elif kind == "response.refusal.delta":
            self.refusal += event["delta"]
        elif kind == "response.output_item.done":
            self.items.append(event["item"])
        elif kind in ("response.completed", "response.incomplete", "response.failed"):
            self.last = event["response"]
        elif kind == "error":
            raise self.problem(event.get("error") or event)

    def finish(self):
        if self.last is None:
            raise cut_off(self.login)
        usage = self.last.get("usage") or {}
        self.count(usage.get("input_tokens"), usage.get("output_tokens"))
        if self.last.get("error"):
            raise self.problem(self.last["error"])
        why = (self.last.get("incomplete_details") or {}).get("reason")
        if self.refusal or why == "content_filter":
            raise self.refused(self.refusal)
        if why == "max_output_tokens":
            self.cut_at_limit()
        elif why or self.last.get("status") != "completed":
            raise VendorError("provider_error", f"{self.login.name} ended the answer early ({why or self.last.get('status')}). Ask again.")
        else:
            return [Call.written(item["call_id"], item["name"], item["arguments"]) for item in self.items if item["type"] == "function_call"] or None
        return None

    def results(self, results):
        self.body["input"] += self.items  # with its encrypted reasoning, because nothing is stored at OpenAI
        self.body["input"] += [dict(type="function_call_output", call_id=call.ident, output=text) for call, text, _ in results]


class Completions(Talk):
    address = "/chat/completions"

    async def prepare(self, http):
        self.body = dict(model=self.question.model, stream=True, stream_options=dict(include_usage=True),
                         messages=[dict(role="system", content=self.question.instructions),
                                   *(dict(role=role, content=text) for role, text in self.question.turns)])
        if self.question.effort:
            self.body["reasoning_effort"] = self.question.effort
        if self.tools:
            self.body["tools"] = [dict(type="function", function=dict(name=t["name"], description=t["description"], parameters=t["schema"]))
                                  for t in TOOLS]

    def begin(self):
        self.text = self.thoughts = self.refusal = ""
        self.calls, self.stop, self.usage = [], None, {}

    def read(self, event):
        if event.get("error"):
            raise self.problem(event["error"])
        self.answer.named(event.get("model"))
        self.usage = event.get("usage") or self.usage
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            self.refusal += delta.get("refusal") or ""
            self.thoughts += delta.get("reasoning_content") or ""
            if delta.get("content"):
                self.text += delta["content"]
                self.answer.write(delta["content"])
            for part in delta.get("tool_calls") or []:
                self.add_call(part)
            self.stop = choice.get("finish_reason") or self.stop

    def add_call(self, part):
        """A call comes in pieces, or as a whole. Some servers number all of them 0."""
        known = next((c for c in reversed(self.calls) if c["index"] == part.get("index", 0)), None)
        function = part.get("function") or {}
        if known is None or part.get("id") and part["id"] != known["id"]:
            known = dict(index=part.get("index", 0), id=part.get("id") or f"call_{len(self.calls) + 1}", name="", arguments="")
            self.calls.append(known)
        known["name"] += function.get("name") or ""
        known["arguments"] += function.get("arguments") or ""

    def finish(self):
        if self.stop is None:
            raise cut_off(self.login)
        self.count(self.usage.get("prompt_tokens"), self.usage.get("completion_tokens"))
        if self.refusal or self.stop == "content_filter":
            raise self.refused(self.refusal)
        if self.stop == "length":
            self.cut_at_limit()
            return None
        return [Call.written(call["id"], call["name"], call["arguments"]) for call in self.calls] or None

    def results(self, results):
        said = dict(role="assistant", content=self.text, tool_calls=[
            dict(id=c["id"], type="function", function=dict(name=c["name"], arguments=c["arguments"] or "{}")) for c in self.calls])
        if self.thoughts:
            said["reasoning_content"] = self.thoughts  # DeepSeek refuses the next request without it
        self.body["messages"] += [said, *(dict(role="tool", tool_call_id=call.ident, content=text) for call, text, _ in results)]


class Gemini(Talk):
    async def prepare(self, http):
        model = quote(self.question.model.removeprefix("models/"), safe="")
        self.address = f"/v1beta/models/{model}:streamGenerateContent?alt=sse"
        self.body = dict(systemInstruction=dict(parts=[dict(text=self.question.instructions)]), contents=[
            dict(role="model" if role == "assistant" else role, parts=[dict(text=text)]) for role, text in self.question.turns])
        if self.question.effort:
            self.body["generationConfig"] = dict(thinkingConfig=dict(thinkingLevel=self.question.effort.upper()))
        if self.tools:
            self.body["tools"] = [dict(functionDeclarations=[
                dict(name=t["name"], description=t["description"], parametersJsonSchema=t["schema"]) for t in TOOLS])]

    def begin(self):
        self.parts, self.stop, self.note, self.usage = [], None, None, {}

    def read(self, event):
        if event.get("error"):
            raise self.problem(event["error"])
        self.answer.named(event.get("modelVersion"))
        self.usage = event.get("usageMetadata") or self.usage
        blocked = (event.get("promptFeedback") or {}).get("blockReason")
        if blocked:
            raise self.refused(blocked)
        for candidate in event.get("candidates") or []:
            for part in (candidate.get("content") or {}).get("parts") or []:
                self.parts.append(part)
                if part.get("text") and not part.get("thought"):
                    self.answer.write(part["text"])
            self.stop = candidate.get("finishReason") or self.stop
            self.note = candidate.get("finishMessage") or self.note

    def finish(self):
        if self.stop is None:
            raise cut_off(self.login)
        used = [self.usage.get(name) for name in ("promptTokenCount", "toolUsePromptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")]
        self.count(None if used[0] is None else used[0] + (used[1] or 0), None if used[2] is used[3] is None else (used[2] or 0) + (used[3] or 0))
        if self.stop in ("SAFETY", "RECITATION", "LANGUAGE", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"):
            raise self.refused(self.note or self.stop)
        if self.stop == "MAX_TOKENS":
            self.cut_at_limit()
        elif self.stop != "STOP":
            raise VendorError("provider_error", f"{self.login.name} ended the answer early ({self.note or self.stop}). Ask again.")
        else:
            return [Call(part["functionCall"].get("id"), part["functionCall"]["name"], part["functionCall"].get("args") or {})
                    for part in self.parts if "functionCall" in part] or None
        return None

    def results(self, results):
        self.body["contents"].append(dict(role="model", parts=self.parts))  # exactly as it came, with its signatures
        self.body["contents"].append(dict(role="user", parts=[
            dict(functionResponse=dict(name=call.name, response={"error" if wrong else "output": text}, **(dict(id=call.ident) if call.ident else {})))
            for call, text, wrong in results]))


def alternating(turns):
    """A question without an answer and the next one go out as one turn: not every model takes two in a row."""
    joined = []
    for role, text in turns:
        if joined and joined[-1][0] == role:
            text = joined.pop()[1] + "\n\n" + text
        joined.append((role, text))
    return joined


TALKS = dict(anthropic=Anthropic, openai=Responses, openai_compatible=Completions, google=Gemini)


async def write_answer(login, question, tools, answer):
    """Ask, carry out what the model wants from the folder, and ask again until the answer is complete.

    Never another model or connection. Raises a VendorError when there is no whole answer."""
    question.turns = alternating(question.turns)
    talk = TALKS[login.provider](login, question, tools, answer)
    async with client(login, read=SILENCE) as http:
        await talk.prepare(http)
        rounds = 0
        while True:
            talk.begin()
            start = answer.paragraph()
            try:
                async with aclosing(stream(http, login, talk.address, talk.body)) as events:
                    async for event in events:
                        try:
                            talk.read(event)
                        except (KeyError, IndexError, TypeError, AttributeError):
                            raise unreadable(login) from None
                calls = talk.finish()
            except VendorError as error:
                if error.code == "refused":
                    answer.replace(start, "")  # what came before a refusal is not an answer
                if tools and error.code in ("provider_error", "not_found") and re.search(r"(?i)\btools?\b|function.?call", error.said):
                    raise VendorError("tools_unsupported", f"{question.model} cannot read files by itself. Switch that off for this "
                                      f"chat, or choose another model. {login.name} said: {error.said}") from None
                raise
            if calls is None:
                return
            rounds += 1
            if calls and not tools:
                raise VendorError("provider_error", "The model asked for a file although this chat does not offer that. Ask again.")
            if rounds > MAX_CALLS or tools and tools.calls > MAX_CALLS + 5:
                raise VendorError("step_limit", "The model did not stop asking for more files, so MAS ended the answer.")
            talk.results([(call, *await tools.use(call.name, call.given, answer)) for call in calls])
