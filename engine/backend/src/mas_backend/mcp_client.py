"""A small MCP client for one purpose: start or call a server, read its tools and stop it again.

It never calls a tool. Protocol: https://modelcontextprotocol.io/specification/2026-07-28 and, for
the older handshake that every installed CLI still speaks, .../2025-11-25.
"""
import asyncio
from contextlib import aclosing
import json
import os
import re
import ssl

import httpx

from .adapters import AdapterError, OwnedTree
from .mcp_options import START_SECONDS, secrets_of

MODERN, LEGACY = "2026-07-28", ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META = "io.modelcontextprotocol/"
CLIENT = dict(name="mcp-client", version="1.0")
LIST_SECONDS = 30
MAX_MESSAGE, MAX_PAGES, MAX_TOOLS = 8 * 1024 * 1024, 50, 1000
# What a local server gets besides its own variables: the names that Codex passes on, the shortest list of the CLIs.
KEPT = set("""PATH PATHEXT SHELL COMSPEC SYSTEMROOT SYSTEMDRIVE USERNAME USERDOMAIN USERPROFILE HOMEDRIVE HOMEPATH HOME
    PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432 PROGRAMDATA LOCALAPPDATA APPDATA TEMP TMP LANG LC_ALL""".split())


class McpError(Exception):
    """Why a server cannot be used, in words for the Owner. look_at takes the secrets out."""

    def __init__(self, message, stderr=None):
        self.message, self.stderr = message, stderr
        super().__init__(message)


class Refused(McpError):
    """The server answered, but not with what was asked for."""


def shown(value, length):
    """Text of a server, on one line and without control characters. None if there is none."""
    if not isinstance(value, str):
        return None
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())[:length] or None


class Link:
    """The messages, whatever carries them. deliver sends one and yields what comes back."""
    version = None

    def __init__(self):
        self.count = 0

    async def ask(self, method, **params):
        self.count += 1
        ident = self.count
        if self.version == MODERN:
            params["_meta"] = {META + "protocolVersion": MODERN, META + "clientInfo": CLIENT, META + "clientCapabilities": {}}
        async with aclosing(self.deliver(dict(jsonrpc="2.0", id=ident, method=method, params=params))) as messages:
            async for message in messages:
                if not isinstance(message, dict):
                    continue
                if "method" in message:
                    if message.get("id") is not None:  # a question of the server
                        known = message["method"] == "ping"
                        await self.tell(dict(jsonrpc="2.0", id=message["id"], **(
                            dict(result={}) if known else dict(error=dict(code=-32601, message="Method not found")))))
                elif isinstance(message.get("error"), dict) and message.get("id") in (ident, None):
                    raise Refused(f"The server refused {method}: {shown(message['error'].get('message'), 500) or 'no reason given'}")
                elif message.get("id") == ident and isinstance(message.get("result"), dict):
                    return message["result"]
        raise McpError(f"The server gave no answer to {method}.")

    async def tell(self, message):
        async for _ in self.deliver(message):
            pass


class Program(Link):
    """A local server. One message is one line on its standard input or output."""

    def __init__(self, process):
        super().__init__()
        self.process = process

    async def tell(self, message):
        try:
            self.process.stdin.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
            await self.process.stdin.drain()
        except (OSError, RuntimeError):
            pass  # it has ended; reading says so

    async def deliver(self, message):
        await self.tell(message)
        while True:
            try:
                line = await self.process.stdout.readline()
            except ValueError:
                raise McpError(f"The program wrote more than {MAX_MESSAGE // 1024 // 1024} MB without a line break. This is not an MCP server.") from None
            if not line:
                code = await self.process.wait()
                raise McpError(f"The program ended with exit code {code} before it answered.")
            try:
                yield json.loads(line)
            except ValueError:
                pass  # a server should not write anything else here, but some do


class Address(Link):
    """A remote server. One message is one POST; the answer is JSON or a stream of events."""

    def __init__(self, server):
        super().__init__()
        self.server, self.session = server, None
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(START_SECONDS, connect=10), verify=ssl.create_default_context(), follow_redirects=False,
            trust_env=server.address.startswith("https:"))  # http is only for near addresses, which need no proxy

    def headers(self, method=None):
        own = {"accept": "application/json, text/event-stream", "content-type": "application/json", "user-agent": "mcp-client"}
        if self.version:
            own["mcp-protocol-version"] = self.version
        if self.version == MODERN and method:
            own["mcp-method"] = method
        if self.session:
            own["mcp-session-id"] = self.session
        return {**{name.lower(): value for name, value in {**self.server.values, **self.server.secrets}.items()}, **own}

    async def deliver(self, message):
        try:
            async with self.http.stream("POST", self.server.address, content=json.dumps(message, ensure_ascii=False).encode(),
                                        headers=self.headers(message.get("method"))) as response:
                stream = response.headers.get("content-type", "").lower().startswith("text/event-stream")
                if response.is_success and message.get("method") == "initialize":
                    self.session = response.headers.get("mcp-session-id")
                if response.is_success and stream:
                    async for value in self.events(response):
                        yield value
                    return
                data = b"".join([part async for part in self.parts(response)])
                try:
                    value = json.loads(data)
                except ValueError:
                    value = None
                if not response.is_success and not (isinstance(value, dict) and "error" in value and "jsonrpc" in value):
                    raise McpError(self.refusal(response, data))
                if value is not None:
                    yield value
                elif data.strip():
                    raise McpError("The address answers, but not as an MCP server. Check the address; it often ends in /mcp.")
        except httpx.TimeoutException:
            raise McpError("The server did not answer in time.") from None
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise McpError(f"MAS could not reach the server: {shown(str(error), 500) or type(error).__name__}") from None

    @staticmethod
    async def parts(response):
        size = 0
        async for part in response.aiter_bytes():
            size += len(part)
            if size > MAX_MESSAGE:
                raise McpError(f"The answer of the server is longer than {MAX_MESSAGE // 1024 // 1024} MB.")
            yield part

    async def events(self, response):
        rest, data = b"", []
        async for part in self.parts(response):
            *lines, rest = (rest + part).split(b"\n")
            for line in lines:
                line = line.rstrip(b"\r")
                if line.startswith(b"data:"):
                    data.append(line[5:].removeprefix(b" "))
                elif not line and data:
                    text, data = b"\n".join(data), []
                    try:
                        yield json.loads(text)
                    except ValueError:
                        pass  # for example the empty first event

    def refusal(self, response, data):
        status = response.status_code
        if response.has_redirect_location:
            return f"The server moved to {shown(response.headers['location'], 300)}. Enter the new address if you trust it."
        if status in (401, 403):
            if self.server.secrets:
                return f"The server did not accept the value of {', '.join(self.server.secrets)} (HTTP {status})."
            if "resource_metadata" in response.headers.get("www-authenticate", ""):
                return (f"The server wants a sign-in in the browser (HTTP {status}), which MAS does not support. "
                        "If it accepts a key too, add the key as a secret header.")
            return f"The server wants a key (HTTP {status}). Add it as a secret header, often Authorization with the value Bearer and the key."
        if status in (404, 405):
            return (f"The address answers, but there is no MCP server (HTTP {status}). Check the address; it often ends in /mcp. "
                    "Servers that have only an address ending in /sse are too old for MAS.")
        said = None if b"<" in data[:200] else shown(data[:2000].decode("utf-8", "replace"), 300)
        return f"The server answered with HTTP {status}." + (f" It said: {said}" if said else "")

    async def close(self):
        if self.session:
            try:
                await self.http.delete(self.server.address, headers=self.headers(), timeout=3)
            except httpx.HTTPError:
                pass
        await self.http.aclose()


def tool(value):
    """The contract's McpTool, or None if MAS cannot use the name."""
    name = value.get("name") if isinstance(value, dict) else None
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_./:-]{1,128}", name):
        return None
    hints = value["annotations"] if isinstance(value.get("annotations"), dict) else {}
    effect = "reads" if hints.get("readOnlyHint") is True else "adds" if hints.get("destructiveHint") is False else "changes"
    return dict(name=name, title=shown(value.get("title") or hints.get("title"), 200), description=shown(value.get("description"), 2000) or "", effect=effect)


async def read(link):
    """The handshake and the list of tools. The older handshake first, because every CLI speaks it."""
    remarks = []
    try:
        async with asyncio.timeout(START_SECONDS):
            found = await link.ask("initialize", protocolVersion=LEGACY[0], capabilities={}, clientInfo=CLIENT)
        link.version, about = found.get("protocolVersion"), found.get("serverInfo")
        if link.version not in LEGACY:
            raise McpError(f"The server speaks a version of the protocol that MAS does not know: {shown(link.version, 40)}.")
        await link.tell(dict(jsonrpc="2.0", method="notifications/initialized"))
    except TimeoutError:
        raise McpError(f"The server did not answer within {START_SECONDS} seconds.") from None
    except Refused as first:
        link.version = MODERN
        try:
            found = await link.ask("server/discover")
        except McpError:
            raise first from None
        if MODERN not in (found.get("supportedVersions") or []):
            raise McpError("The server speaks only versions of the protocol that MAS does not know.") from None
        about = (found.get("_meta") or {}).get(META + "serverInfo")
        remarks.append(f"It speaks only the protocol version {MODERN}, which some CLIs do not know yet: Codex and opencode may start without it.")
    tools, left_out, more = {}, 0, {}
    try:
        async with asyncio.timeout(LIST_SECONDS):
            for _ in range(MAX_PAGES if "tools" in (found.get("capabilities") or {}) else 0):
                page = await link.ask("tools/list", **more)
                for value in page.get("tools") or []:
                    if (made := tool(value)) and len(tools) < MAX_TOOLS:
                        tools.setdefault(made["name"], made)
                    else:
                        left_out += 1
                if not isinstance(page.get("nextCursor"), str):
                    break
                more = dict(cursor=page["nextCursor"])
    except TimeoutError:
        raise McpError(f"The server started, but did not list its tools within {LIST_SECONDS} seconds.") from None
    if left_out:
        remarks.append(f"MAS cannot use {left_out} more, because of their names or their number.")
    about = about if isinstance(about, dict) else {}
    count = f"{len(tools)} tool{'' if len(tools) == 1 else 's'}" if tools else "no tools"
    return dict(server_name=shown(about.get("name"), 200), server_version=shown(about.get("version"), 100), protocol_version=link.version,
                detail=" ".join([f"The server works and offers {count}.", *remarks]), tools=list(tools.values()))


async def look_at_program(server, folder):
    given = {**server.values, **server.secrets}
    taken = {name.upper() for name in given}
    env = {name: value for name, value in os.environ.items() if name.upper() in KEPT - taken}
    try:
        process = await asyncio.create_subprocess_exec(
            server.program, *server.arguments, cwd=server.folder or folder, env={**env, **given}, limit=MAX_MESSAGE,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            creationflags=0x08000000 if os.name == "nt" else 0, start_new_session=os.name != "nt")  # no console window
    except OSError as error:
        raise McpError(f"Windows could not start {server.program}: {error.strerror or error}" if os.name == "nt" else f"{server.program} did not start: {error}") from None
    said = bytearray()

    async def listen():
        while part := await process.stderr.read(65536):
            said.extend(part)
            del said[:-65536]

    def last_lines():
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", without_secrets(server, said.decode("utf-8", "replace")))
        lines = [line for line in ("".join(c for c in line if c.isprintable() or c == "\t").rstrip() for line in text.splitlines()) if line]
        return "\n".join(lines[-20:])[-8000:] or None

    try:
        tree = OwnedTree(process)
    except AdapterError:
        process.kill()
        await process.wait()
        raise McpError("MAS could not keep control of the program and ended it.") from None
    listener = asyncio.create_task(listen())
    try:
        try:
            return dict(await read(Program(process)), stderr=last_lines())
        except McpError as error:
            await asyncio.wait([listener], timeout=0.5)  # the reason often comes last
            raise McpError(error.message, last_lines()) from None
    finally:
        try:
            await tree.stop()
        except TimeoutError:
            pass
        finally:
            tree.close()  # ends what the program left behind
            listener.cancel()


async def look_at_address(server):
    link = Address(server)
    try:
        return dict(await read(link), stderr=None)
    finally:
        await link.close()


def without_secrets(server, value):
    """Take the secrets out of everything a server said."""
    if isinstance(value, dict):
        return {name: without_secrets(server, item) for name, item in value.items()}
    if isinstance(value, list):
        return [without_secrets(server, item) for item in value]
    for secret in secrets_of([server]) if isinstance(value, str) else []:
        value = value.replace(secret, "[secret]")
    return value


async def look_at(server, folder):
    """Name, version, tools and last error lines of a server. folder: where a program without its own folder starts."""
    try:
        return without_secrets(server, await (look_at_address(server) if server.address else look_at_program(server, folder)))
    except McpError as error:
        raise McpError(without_secrets(server, error.message)[:2000], error.stderr) from None
