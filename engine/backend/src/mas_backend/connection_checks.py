"""Is a connection ready, does its key work, and which models does it offer?

Nothing here asks a model, so nothing here costs anything. The CLIs are asked in a folder of MAS
itself, with the same clean environment and login check as a run.
"""
import asyncio
from collections import defaultdict
from dataclasses import replace
import json
import os
import re
import time

import httpx

from .adapters import clean_environment
from .closed_runs import opencode_environment, own_folder
from .common import Problem, stamp
from .connections import sign_in
from .logins import AdapterError, ask
from .platform.terminal_windows import launch, script
from .vendor_http import VendorError, client, refused, unreachable

WINDOWS = os.name == "nt"
STATUS_SECONDS, MODELS_SECONDS, LIST_SECONDS = 5, 600, 45
MAX_LIST = 16 * 1024 * 1024
SIGN_IN = dict(claude=["auth", "login", "--claudeai"], codex=["login"], agy=["login"], opencode=["auth", "login"])
MODEL_LIST = dict(codex=["debug", "models"], opencode=["models", "--pure"], agy=["models"])
# Where each provider lists its models: https://platform.claude.com/docs/en/api/models-list,
# https://developers.openai.com/api/reference/resources/models, https://ai.google.dev/api/models
PROVIDER_LIST = dict(anthropic=("v1/models", dict(limit=1000)), openai=("v1/models", {}),
                     google=("v1beta/models", dict(pageSize=1000)), openai_compatible=("models", {}))
# These lists also hold models for speech, pictures and search. A model that is missing can still be typed.
NOT_FOR_CHAT = dict(
    openai=re.compile("embedding|moderation|whisper|tts|transcribe|translate|audio|realtime|dall-e|image|sora|davinci|babbage|instruct"),
    google=re.compile("embedding|tts|audio|live|image|veo|aqa"), openai_compatible=re.compile("embed|rerank|whisper"))


def option(model, label=None, efforts=(), description=None):
    return dict(model=model, label=str(label or model)[:200], efforts=list(efforts), description=str(description)[:300] if description else None)


SIMULATED = [option("simulated-large", "Simulated large model", ("low", "medium", "high"), "For complex work"),
             option("simulated-small", "Simulated small model", (), "Fast, for simple tasks")]


def options(found):
    """Only names the rest of MAS accepts, each of them once."""
    return list({o["model"]: o for o in found if isinstance(o["model"], str) and re.fullmatch(r"[^\s-]\S{0,199}", o["model"])}.values())


# What the CLIs say

def claude_models(found):
    """Exact names instead of "opus" or "default", which mean another model after an update. What "default" means now comes first."""
    found = [dict(m, name=m.get("resolvedModel") or m["value"]) for m in found]
    named, first = {m["name"] for m in found if m["value"] != "default"}, {m["name"] for m in found if m["value"] == "default"}
    return [option(m["name"], m.get("displayName"), m.get("supportedEffortLevels") or (), m.get("description"))
            for m in sorted(found, key=lambda m: m["name"] not in first) if m["value"] != "default" or m["name"] not in named]


def codex_models(text):
    found = [m for m in json.loads(text)["models"] if m.get("visibility") == "list"]
    return [option(m["slug"], m.get("display_name"), [level["effort"] for level in m.get("supported_reasoning_levels") or ()], m.get("description"))
            for m in sorted(found, key=lambda m: m.get("priority", 0))]


def opencode_models(text):
    return [option(line.strip()) for line in text.splitlines() if re.fullmatch(r"[^/\s]+/\S+", line.strip())]


def agy_models(text):
    return [option(*line.split("\t")[:2]) for line in text.splitlines() if "\t" in line]


# What the providers say

def provider_options(provider, value):
    if provider == "google":
        found = [option(m["name"].removeprefix("models/"), m.get("displayName")) for m in value["models"]
                 if "generateContent" in m.get("supportedGenerationMethods", ())]
    else:  # some services send the list itself
        found = [option(m["id"], m.get("display_name") or m.get("name"), efforts(m.get("capabilities")))
                 for m in (value if isinstance(value, list) else value["data"])]
    skip = NOT_FOR_CHAT.get(provider)
    return options(o for o in found if not skip or not skip.search(str(o["model"]).lower()))


def efforts(capabilities):
    """Anthropic names each level it accepts. The others do not say."""
    levels = capabilities.get("effort") if isinstance(capabilities, dict) else None
    return [name for name, level in levels.items() if isinstance(level, dict) and level.get("supported")] if isinstance(levels, dict) else []


def said(data):
    """The provider's own words in an error answer."""
    try:
        error = json.loads(data)["error"]
        return str(error["message"] if isinstance(error, dict) else error)
    except (ValueError, KeyError, TypeError):
        return ""


async def provider_models(login):
    """The models a key can use, or a VendorError. The request goes only to the address of the connection."""
    path, params = PROVIDER_LIST[login.provider]
    data = bytearray()
    try:
        async with asyncio.timeout(LIST_SECONDS), client(login, read=30) as web, web.stream("GET", path, params=params) as response:
            async for part in response.aiter_bytes():
                data += part
                if len(data) > MAX_LIST:
                    raise VendorError("provider_error", f"{login.name} sent far more than a list of models. Check the address.")
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError) as error:
        raise unreachable(login, error) from None
    if response.status_code != 200:
        raise refused(login, response.status_code, said(data))
    try:
        return provider_options(login.provider, json.loads(data))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise VendorError("provider_error", f"{login.name} answered, but not with a list of models. Check the address.") from None


class ConnectionChecks:
    def __init__(self, runtime, launcher=launch):
        self.runtime, self.connections, self.launcher = runtime, runtime.connections, launcher
        self.locks, self.answers = defaultdict(asyncio.Lock), {}

    async def once(self, kind, connection_id, seconds, work):
        """One at a time for each connection. Who had to wait gets the answer of the one before."""
        key = kind, connection_id
        async with self.locks[key]:
            found = self.answers.get(key)
            if found is None or time.monotonic() - found[0] > seconds:
                value = await work()
                self.answers[key] = found = time.monotonic(), value
            return found[1]

    def forget(self, connection_id):
        """After a new key, address or sign-in."""
        for kind in ("status", "models"):
            self.answers.pop((kind, connection_id), None)
        self.runtime.store.remove("quota", connection_id)  # it may be another account now

    def adapter(self, harness):
        """The installed CLI, or a Problem that says why MAS cannot use it."""
        adapter = self.runtime.adapters.get(harness)
        if adapter is None:
            raise Problem(422, "unsupported", f"This version of MAS cannot use {harness} yet." if self.runtime.adapters else
                          f"This MAS was started without --real-adapters, so it does not use {harness}.")
        if not adapter.command:
            raise Problem(422, "not_installed", f"MAS did not find the command {harness}. Install it, then start MAS again.")
        return adapter

    # Ready?

    async def status(self, connection_id):
        value = self.connections.find(connection_id)
        if value["kind"] == "api_key":
            return self.key_status(connection_id)
        return await self.once("status", connection_id, STATUS_SECONDS, lambda: self.ask_cli(connection_id))

    def key_status(self, connection_id):
        state, detail = "ready", "The key is in Windows Credential Manager."
        try:
            if self.connections.login(connection_id).key is None:
                detail = "This address needs no key."
        except Problem as error:
            state, detail = "key_missing" if error.code == "key_missing" else "unclear", error.message
        return self.answer(connection_id, state, detail)

    @staticmethod
    def answer(connection_id, state, detail, version=None, account=None):
        return dict(connection_id=connection_id, state=state, version=version, account=account, detail=detail[:2000], checked_at=stamp())

    async def ask_cli(self, harness):
        if self.runtime.fake:
            return self.answer(harness, "ready", "Simulated: MAS did not ask the CLI.", "simulated", "Simulated account")
        version = None
        try:
            adapter = self.adapter(harness)
            version, reason = await asyncio.to_thread(adapter.probe)
            if version is None:
                raise Problem(422, "unsupported", reason)
            account = await adapter.check_login(sign_in(harness), state_dir=self.runtime.store.directory)
        except Problem as error:
            return self.answer(harness, error.code, error.message)
        except AdapterError as error:
            code, _, text = error.reason.partition(": ")
            if code == "sign_in_needed":
                return self.answer(harness, code, "No login is stored for this CLI.", version)
            text = text.removesuffix(" Nothing was sent.") or f"{harness} did not say which login it would use ({code})."
            return self.answer(harness, "unclear", text, version)
        except OSError as error:
            return self.answer(harness, "unclear", f"MAS could not start {harness}: {error.strerror or error}", version)
        return self.answer(harness, "ready", "MAS checks this again before each run.", version, account[:200])

    # Does the key work?

    async def test(self, connection_id):
        if self.connections.find(connection_id)["kind"] == "sign_in":
            raise Problem(422, "unsupported_capability", "A sign-in has no key to test. Ask for its status instead.")
        if self.runtime.fake:
            return self.result(True, "Simulated: MAS sent nothing.", len(SIMULATED))
        login = self.connections.login(connection_id)
        try:
            found = await provider_models(login)
        except VendorError as error:
            hint = " Most addresses end with /v1." if error.code == "not_found" and login.provider == "openai_compatible" else ""
            return self.result(False, error.message + hint)
        count = "1 model" if len(found) == 1 else f"{len(found)} models"
        if login.key is None:
            return self.result(True, f"The address answers and offers {count}.", len(found))
        try:
            await provider_models(replace(login, key=None))
        except VendorError as error:
            if error.code == "key_refused":
                return self.result(True, f"The key works and can use {count}.", len(found), True)
            return self.result(True, f"The address answers and offers {count}. MAS could not find out whether it checks the key.", len(found))
        return self.result(True, f"The address answers and offers {count}, but it lists them without a key too. "
                           "Only the first question shows whether the key is right.", len(found), False)

    @staticmethod
    def result(ok, detail, count=None, key_checked=None):
        return dict(ok=ok, free=True, key_checked=key_checked, model_count=count, detail=detail[:2000], checked_at=stamp())

    # The vendor's own sign-in

    def open_sign_in(self, connection_id):
        if self.connections.find(connection_id)["kind"] == "api_key":
            raise Problem(422, "unsupported_capability", "An API key has no sign-in.")
        command = " ".join([connection_id, *SIGN_IN[connection_id]])
        if not self.runtime.fake:
            adapter = self.adapter(connection_id)
            if not WINDOWS:
                raise Problem(422, "unsupported_capability", f"Run this in a terminal of your own: {command}")
            folder = own_folder(self.runtime.store.directory, "checks")
            text = script([*adapter.command, *SIGN_IN[connection_id]], folder) + (
                "; Write-Host ''; Write-Host 'The sign-in has ended. Close this window, then press Check again in MAS.'")
            try:
                self.launcher(text, clean_environment(), folder)
            except OSError as error:
                raise Problem(503, "window_failed", f"Windows could not open the window: {error.strerror or error}") from error
        self.forget(connection_id)
        return dict(opened=True, command=command)

    # Which models?

    async def models(self, connection_id):
        value = self.connections.find(connection_id)
        if self.runtime.fake:
            return dict(items=SIMULATED)
        work = self.key_models if value["kind"] == "api_key" else self.cli_models
        return dict(items=await self.once("models", connection_id, MODELS_SECONDS, lambda: work(connection_id)))

    async def key_models(self, connection_id):
        try:
            return await provider_models(self.connections.login(connection_id))
        except VendorError as error:
            raise Problem(502, error.code, error.message) from None

    async def cli_models(self, harness):
        adapter, state_dir = self.adapter(harness), self.runtime.store.directory
        try:
            if harness == "claude":
                _, answer = await adapter.introduce(sign_in(harness), state_dir=state_dir)
                return options(claude_models(answer["models"]))
            env = clean_environment(opencode_environment(state_dir) if harness == "opencode" else None)
            answer = await ask([*adapter.command, *MODEL_LIST[harness]], env, own_folder(state_dir, "checks"), 30)
            listed = answer[1] if answer and answer[0] == 0 else ""
            found = options(dict(codex=codex_models, opencode=opencode_models, agy=agy_models)[harness](listed))
        except AdapterError as error:
            code, _, text = error.reason.partition(": ")
            raise Problem(409, code, text or f"{harness} did not answer ({code}).") from None
        except (OSError, ValueError, KeyError, TypeError):
            found = []
        if not found:
            raise Problem(502, "models_unavailable", f"{harness} did not list its models. You can still type a model name.")
        return found
