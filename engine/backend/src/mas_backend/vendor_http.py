"""One way to reach a provider's API with the key of a connection."""
import asyncio
import json
import re
import ssl

import httpx

ADDRESSES = dict(anthropic="https://api.anthropic.com", openai="https://api.openai.com",
                 google="https://generativelanguage.googleapis.com")
MAX_EVENT = 16 * 1024 * 1024
IN_TROUBLE = (408, 500, 502, 503, 504, 529)
PAUSES = (1.0, 4.0)  # before the second and the third try, while the provider is in trouble
TOO_LONG = re.compile(r"(?i)too long|too large|too many tokens|context.{0,24}(length|window|size)|input token count")


class VendorError(Exception):
    """A short text for the Owner. It never holds the key."""

    def __init__(self, code, message, said=""):
        self.code, self.message, self.said = code, message, said
        super().__init__(message)


def headers(login):
    if login.provider == "anthropic":
        return {"anthropic-version": "2026-10-21", **({"x-api-key": login.key} if login.key else {})}
    if login.provider == "google":
        return {"x-goog-api-key": login.key} if login.key else {}
    return {"authorization": "Bearer " + login.key} if login.key else {}


def client(login, *, connect=10.0, read=60.0):
    """Windows' own certificates and no redirect: it could carry the key elsewhere.

    The proxy settings of this computer count for https only. A plain http address is in this
    computer or its network, and a proxy would read the key.
    """
    address = login.base_url or ADDRESSES[login.provider]
    return httpx.AsyncClient(base_url=address, headers=headers(login), timeout=httpx.Timeout(read, connect=connect),
                             verify=ssl.create_default_context(), follow_redirects=False, trust_env=address.startswith("https:"))


def without_key(login, text):
    return text.replace(login.key, "[key]") if login.key else text


def refused(login, status, text=""):
    """Turn an HTTP error answer into words. `text` is what the provider said."""
    text = " ".join(without_key(login, text).split())[:300]
    said = f" It said: {text}" if text else ""
    if status in (401, 403) or status == 400 and "api key" in text.lower():  # Google says 400
        return VendorError("key_refused", f"{login.name} did not accept the key (HTTP {status}).{said}", text)
    if status == 404:
        return VendorError("not_found", f"{login.name} does not know this model or address (HTTP 404).{said}", text)
    if status in (402, 429):
        return VendorError("limit_reached", f"{login.name} refused the request because a limit or the credit is used up (HTTP {status}).{said}", text)
    if status == 413 or status == 400 and TOO_LONG.search(text):
        return VendorError("too_long", f"This is more text than the model takes. Start a new chat or send fewer files.{said}", text)
    return VendorError("provider_error", f"{login.name} answered with HTTP {status}.{said}", text)


def unreachable(login, error):
    return VendorError("not_reachable", f"MAS could not reach {login.name}: {without_key(login, str(error)) or type(error).__name__}")


def unreadable(login):
    return VendorError("provider_error", f"{login.name} sent an answer that MAS cannot read.")


def cut_off(login):
    return VendorError("cut_off", f"{login.name} stopped sending before the answer was complete.")


def said(text):
    """The provider's own words in an error answer, such as {"error": {"message": "..."}}."""
    try:
        value = json.loads(text)
    except ValueError:
        return "" if text.lstrip().startswith("<") else text  # a web page
    value = value[0] if isinstance(value, list) and value else value
    for name in ("error", "message", "detail"):
        if isinstance(value, dict) and value.get(name):
            value = value[name]
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


async def read_error(response, limit=65536):
    data = b""
    async for part in response.aiter_bytes():
        data += part
        if len(data) >= limit:
            break
    return said(data[:limit].decode("utf-8", "replace"))


async def fetch(http, login, address):
    """A short JSON answer, for example about one model."""
    try:
        response = await http.get(address, timeout=30)
        if response.status_code != 200:
            raise refused(login, response.status_code, said(response.text[:65536]))
        value = response.json()
    except httpx.RequestError as error:
        raise unreachable(login, error) from None
    except ValueError:
        raise unreadable(login) from None
    if not isinstance(value, dict):
        raise unreadable(login)
    return value


async def stream(http, login, address, body):
    """The events of a streamed answer. Another try only while the provider is in trouble and has sent nothing."""
    for pause in (*PAUSES, None):
        try:
            async with http.stream("POST", address, json=body) as response:
                if response.status_code == 200:
                    async for event in events(login, response):
                        yield event
                    return
                text = await read_error(response)
        except httpx.RequestError as error:
            raise unreachable(login, error) from None
        if pause is None or response.status_code not in IN_TROUBLE:
            raise refused(login, response.status_code, text)
        await asyncio.sleep(pause)


async def events(login, response):
    """The JSON objects of a server-sent event stream. Splits bytes, because a text may hold other line ends."""
    rest, data, any_event = b"", [], False
    try:
        async for part in response.aiter_bytes():
            *lines, rest = (rest + part).split(b"\n")
            if len(rest) > MAX_EVENT:
                raise unreadable(login)
            for line in lines:
                line = line.removesuffix(b"\r")
                if line.startswith(b"data:"):
                    data.append(line[5:].strip())
                elif not line and data:
                    event, data, any_event = b"\n".join(data), [], True
                    if event == b"[DONE]":
                        return
                    yield parsed(login, event)
    except httpx.RequestError:
        raise cut_off(login) from None
    if not any_event:  # some other kind of answer
        raise unreadable(login)


def parsed(login, data):
    try:
        value = json.loads(data)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise unreadable(login)
    return value
