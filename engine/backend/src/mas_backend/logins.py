"""Which login will this run really use? Checked just before anything is sent.

The CLIs' own status commands are not enough: with a key in the environment they can name
the wrong login. Each check here answers for exactly the environment and options of the run.
"""
import asyncio
import json
import os
import re
import subprocess

GATE_SECONDS = 60
# The first part of a model name of an opencode agent that uses a key, for example google/gemini-4-neon.
OPENCODE_PROVIDERS = dict(anthropic="anthropic", openai="openai", google="google", openai_compatible="compatible")


class AdapterError(Exception):
    def __init__(self, reason, uncertain=False):
        self.reason, self.uncertain = reason, uncertain
        super().__init__(reason)


def unclear(text):
    return AdapterError("login_unclear: " + text + " Nothing was sent.")


def login_environment(harness, login):
    """The one variable that hands the chosen key to this CLI. A sign-in needs none."""
    if login.kind == "sign_in":
        return {}
    if harness == "opencode":  # replaces the logins stored in opencode, also when this address needs no key
        logins = {OPENCODE_PROVIDERS[login.provider]: dict(type="api", key=login.key)} if login.key else {}
        return dict(OPENCODE_AUTH_CONTENT=json.dumps(logins))
    return {dict(claude="ANTHROPIC_API_KEY", codex="CODEX_API_KEY", agy="GEMINI_API_KEY")[harness]: login.key}


def claude_login(login, account):
    """Compare Claude's own answer with the chosen connection. Returns what to show the Owner."""
    token, key, provider = (account.get(name) for name in ("tokenSource", "apiKeySource", "apiProvider"))
    if provider not in (None, "firstParty"):
        raise unclear("Claude would send its requests to another provider than Anthropic.")
    if login.kind == "api_key":
        if key != "ANTHROPIC_API_KEY" or token not in (None, "none"):
            raise unclear("Claude would not use the API key of this connection.")
        return login.key_text
    if token == "none" and not key:
        raise AdapterError("sign_in_needed: Claude is not signed in. Sign in on the Connections page. Nothing was sent.")
    if token or key:
        raise unclear("Claude would use an API key or another token instead of your subscription. "
                      "A Console login is billed per use; sign in to Claude with the subscription account.")
    return "Claude " + str(account.get("subscriptionType") or "subscription").removeprefix("Claude ")


async def claude_gate(process, login):
    """Ask the running Claude which login it uses. The prompt goes out only after this returns."""
    process.stdin.write(b'{"type":"control_request","request_id":"mas-1","request":{"subtype":"initialize"}}\n')
    await process.stdin.drain()
    try:
        async with asyncio.timeout(GATE_SECONDS):
            while True:
                raw = await process.stdout.readline()
                if not raw:
                    raise AdapterError("process_failed")
                try:
                    event = json.loads(raw)
                except ValueError:
                    raise AdapterError("invalid_structured_output") from None
                if isinstance(event, dict) and event.get("type") == "control_response":
                    break
    except TimeoutError:
        raise unclear("Claude did not say in time which login it would use.") from None
    except ValueError:  # longer than the stream's own limit
        raise AdapterError("protocol_line_limit") from None
    answer = event.get("response") or {}
    account = (answer.get("response") or {}).get("account")
    if answer.get("subtype") != "success" or not isinstance(account, dict):
        raise unclear("Claude did not say which login it would use.")
    return claude_login(login, account), answer["response"]


def claude_message(text):
    return (json.dumps(dict(type="user", message=dict(role="user", content=text)), ensure_ascii=False) + "\n").encode("utf-8")


async def ask(argv, env, cwd, timeout=20):
    """Run a status command. Returns its exit code, output and errors, or None if it did not answer."""
    try:
        process = await asyncio.create_subprocess_exec(
            *argv, env=env, cwd=cwd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
    except OSError:
        return None
    try:
        output, errors = await asyncio.wait_for(process.communicate(), timeout)
        return process.returncode, output.decode("utf-8", "replace"), errors.decode("utf-8", "replace")
    except TimeoutError:
        return None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


async def codex_login(command, env, cwd, login):
    if login.kind == "api_key":
        return login.key_text  # `login status` does not know CODEX_API_KEY; MAS alone puts it into this environment
    answer = await ask([*command, "login", "status"], env, cwd)
    if answer is None:
        raise unclear("Codex did not say in time which login it would use.")
    code, *said = answer
    text = "".join(said)
    if "using ChatGPT" in text and code == 0:
        return "ChatGPT"
    if "API key" in text:
        raise unclear("Codex is signed in with an API key, which is billed per use, instead of your ChatGPT subscription.")
    if "Not logged in" in text:
        raise AdapterError("sign_in_needed: Codex is not signed in. Sign in on the Connections page. Nothing was sent.")
    raise unclear("Codex did not say clearly which login it would use.")


async def codex_servers(command, env, cwd):
    """The MCP servers in Codex's settings, as Codex itself sees them in this folder. It does not
    start when another name is switched off, and an odd name cannot be switched off at all."""
    answer = await ask([*command, "mcp", "list", "--json"], env, cwd)
    try:
        names = [server["name"] for server in json.loads(answer[1])]
    except (TypeError, ValueError, KeyError):
        raise AdapterError("unsupported_configuration: Codex could not list the MCP servers of its settings.") from None
    odd = [name for name in names if not re.fullmatch(r"[A-Za-z0-9_-]+", name)]
    if odd:
        raise AdapterError(f"unsupported_configuration: MAS cannot switch off the MCP server \"{odd[0]}\" of your Codex "
                           "settings for this terminal. Its name may only have letters, digits, - and _.")
    return names


async def opencode_login(command, env, cwd, login):
    """No key variable reaches opencode, so its own store or the one key given here is all it can use."""
    answer = await ask([*command, "auth", "list"], env, cwd)
    if answer is None or answer[0] != 0:
        raise unclear("opencode did not say which logins it would use.")
    text = answer[1] + answer[2]
    if "Environment" in text or login.kind == "api_key" and f"{1 if login.key else 0} credentials" not in text:
        raise unclear("opencode sees another login than the one of this connection.")
    return login.key_text if login.kind == "api_key" else "opencode's own logins"
