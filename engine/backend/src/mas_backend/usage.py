"""What runs and answers used, as the CLIs and providers report it. MAS estimates nothing and knows no prices.

Each of them counts in its own way. Here input_tokens is everything a model read, cached_input_tokens the part of it that
came from the provider's cache, and output_tokens everything it wrote, with its thinking. Checked on 2026-12-29 with a
stand-in for the models: Claude Code 2.1.355, Codex 0.180.0, opencode 1.19.6 and agy 1.6.5.
"""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

from .common import stamp, utcnow
from .generated import UsagePeriod, UsageReport

COUNTS = ("input_tokens", "cached_input_tokens", "output_tokens")
DAYS = dict(today=0, week=6)  # before today
KEPT = timedelta(days=8)  # so long the counts of a deleted chat stay
WRONG_BEFORE = ("codex", "agy")  # MAS 0.1 noted the total of the whole session for the one, and left out the cache for the other
CHARGES = {"openrouter.ai": "credits"}  # hosts that say in each answer what they charged, and in which unit


# One report

def number(value):
    """A count, or None for anything else that a newer version may write there."""
    return value if type(value) is int and value >= 0 else None


def total(first, *beside):
    """A number with the parts that this source counts beside it. None without the number itself."""
    return None if number(first) is None else first + sum(number(part) or 0 for part in beside)


def counted(given, cached, written):
    return None if given is written is None else dict(input_tokens=given, cached_input_tokens=number(cached), output_tokens=written)


def of_claude(value):  # the program and the API
    cached = value.get("cache_read_input_tokens")
    return counted(total(value.get("input_tokens"), cached, value.get("cache_creation_input_tokens")), cached, total(value.get("output_tokens")))


def of_codex(value):
    return counted(total(value.get("input_tokens")), value.get("cached_input_tokens"), total(value.get("output_tokens")))


def of_opencode(value):
    cache = value.get("cache") or {}
    return counted(total(value.get("input"), cache.get("read"), cache.get("write")), cache.get("read"), total(value.get("output"), value.get("reasoning")))


def of_agy(value):
    if "_meta" in value:  # said during the turn, after each request to the model
        value = value["_meta"]["antigravity"]["turnUsage"]
    cached = value.get("cachedReadTokens")
    return counted(total(value.get("inputTokens"), cached, value.get("cachedWriteTokens")), cached, total(value.get("outputTokens")))


def of_openai(value):
    return counted(total(value.get("input_tokens")), (value.get("input_tokens_details") or {}).get("cached_tokens"), total(value.get("output_tokens")))


def of_completions(value):
    cached = (value.get("prompt_tokens_details") or {}).get("cached_tokens", value.get("prompt_cache_hit_tokens"))  # the second one: DeepSeek
    return counted(total(value.get("prompt_tokens")), cached, total(value.get("completion_tokens")))


def of_gemini(value):
    written, thought = number(value.get("candidatesTokenCount")), number(value.get("thoughtsTokenCount"))
    return counted(total(value.get("promptTokenCount"), value.get("toolUsePromptTokenCount")), value.get("cachedContentTokenCount"),
                   None if written is thought is None else (written or 0) + (thought or 0))


READERS = dict(claude=of_claude, codex=of_codex, opencode=of_opencode, agy=of_agy,
               anthropic=of_claude, openai=of_openai, openai_compatible=of_completions, google=of_gemini)


def read(source, value):
    """What a CLI or provider said, in the words of MAS, or None. A change of its format never breaks a run."""
    try:
        return READERS[source](value)
    except (AttributeError, KeyError, TypeError):
        return None


def charge(address, value):
    """What this answer cost, if the provider says so. MAS never calculates it."""
    unit = CHARGES.get(urlsplit(address or "").hostname)
    amount = value.get("cost") if unit and isinstance(value, dict) else None
    return dict(amount=amount, unit=unit) if type(amount) in (int, float) and amount >= 0 else None


def quota(value):
    """Claude's rate_limit_event: how much of each limit of the subscription is used, as parts of 1. An older version names one limit at a time."""
    try:
        found = value.get("unifiedWindows") or {value.get("rateLimitType"): value}
        return {name[:60]: dict(used_percent=round(window["utilization"] * 100, 1), seen_at=stamp(),
                                resets_at=stamp(datetime.fromtimestamp(window["resetsAt"], timezone.utc)) if number(window.get("resetsAt")) else None)
                for name, window in found.items() if name and type(window.get("utilization")) in (int, float) and 0 <= window["utilization"] <= 2}
    except (AttributeError, TypeError, ValueError, OverflowError, OSError):
        return {}


def plus(first, second):
    """Two reports of the same work. A number that only one of them has counts as far as it is known."""
    if not first or not second:
        return first or second

    def known(name):
        return [value[name] for value in (first, second) if value.get(name) is not None]
    result = {name: sum(known(name)) if known(name) else None for name in COUNTS}
    if charges := known("charge"):
        result["charge"] = dict(charges[0], amount=sum(value["amount"] for value in charges))
    return result


def minus(after, before):
    """What came on top. None if that is not known, or if the CLI began to count anew."""
    if not before:
        return None
    rest = {name: None if None in (after[name], before[name]) else after[name] - before[name] for name in COUNTS}
    known = [value for value in rest.values() if value is not None]
    return rest if known and min(known) >= 0 else None


def settle(store, counts, request, result):
    """Keep what a CLI said about its use. Returns what this run used itself.

    Runs work side by side, so of each limit the newest word counts, not that of the run that ends last. counts says what the CLI counts when it goes on in a session (CliVersions.counts). Codex names the total since the
    session began, so MAS remembers that total. A run that ended without a report is part of the next one's difference."""
    if result.quota:
        windows = (store.get("quota", request.login.connection_id) or dict(windows={}))["windows"]
        windows.update((name, window) for name, window in result.quota.items() if name not in windows or window["seen_at"] >= windows[name]["seen_at"])
        store.put("quota", request.login.connection_id, dict(connection=request.login.ref, windows=windows))
    if counts == "run" or not result.session_id:
        return result.usage
    continued, total_key = request.session_id is not None, ("session_usage", result.session_id)
    if counts is None:
        return None if continued else result.usage
    before = store.get(*total_key) if continued else dict.fromkeys(COUNTS, 0)
    if result.usage or not continued:
        store.put(*total_key, result.usage or before)
    return result.usage and minus(result.usage, before)


def forget_session(store, session_id):
    """Somebody else goes on in this session, so its total says nothing about the next run any more."""
    if store.get("session_usage", session_id):
        store.remove("session_usage", session_id)


# All of them together

def beginning(period, now=None):
    """Midnight on this computer, today or six days ago."""
    day = (now or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None) - timedelta(days=DAYS[period])
    return day.astimezone(timezone.utc)


def keep_counts(store, chat, messages):
    """A deleted chat leaves nothing but what its answers used, and that only as long as the report can show it."""
    end = stamp(utcnow() - KEPT)
    for old in store.documents("chat_usage"):
        if old["created_at"] < end:
            store.remove("chat_usage", old["message_id"])
    for message in messages:
        if message["role"] == "answer" and message["created_at"] >= end:
            store.put("chat_usage", message["message_id"], dict(
                {name: message[name] for name in ("message_id", "state", "connection", "model", "usage", "created_at")}, project_id=chat["project_id"]))


def report(store, connections, answering, period, now=None):
    """answering: the IDs of the chats that are writing an answer."""
    since, rows = stamp(beginning(period, now)), {}
    begun = since.removesuffix("Z")  # so that the first second of the day belongs to it, with and without a fraction
    names = {record["config"]["project"]["id"]: record["config"]["project"]["name"] for record in store.projects()}

    def add(kind, project_id, value, running):
        connection, usage = value.get("connection"), value.get("usage") or {}
        if connection and connection["connection_id"] in WRONG_BEFORE and "cached_input_tokens" not in usage:
            usage = {}
        row = rows.setdefault((project_id, connection and connection["connection_id"], value.get("model")), dict(
            project_id=project_id, project_name=names.get(project_id, project_id), model=value.get("model"),
            connection=connection and (connections.ref(connection["connection_id"]) or connection),
            runs=0, chat_turns=0, running=0, complete=0, cached_reported=0, charges=[], charged=0, **dict.fromkeys(COUNTS)))
        row[kind] += 1
        row["running"] += running
        row["complete"] += value["state"] in ("succeeded", "done") and None not in (usage.get("input_tokens"), usage.get("output_tokens"))
        row["cached_reported"] += usage.get("cached_input_tokens") is not None
        for name in COUNTS:
            if usage.get(name) is not None:
                row[name] = (row[name] or 0) + usage[name]
        if usage.get("charge"):
            row["charged"] += 1
            same = next((charge for charge in row["charges"] if charge["unit"] == usage["charge"]["unit"]), None)
            if same:
                same["amount"] += usage["charge"]["amount"]
            else:
                row["charges"].append(dict(usage["charge"]))

    for run in store.documents_since("run", "started_at", begun):
        delivery = store.get("delivery", run["delivery_id"])
        if delivery:
            add("runs", delivery["project_id"], run, run["state"] == "running")
    chats = {chat["chat_id"]: chat["project_id"] for chat in store.documents("chat")}
    for message in store.documents_since("chat_message", "created_at", begun, without=("text", "steps", "attachments")):
        chat_id = message["message_id"].rpartition("-")[0]
        if message["role"] == "answer" and chat_id in chats:
            add("chat_turns", chats[chat_id], message, message["state"] == "running" and chat_id in answering)
    for kept in store.documents_since("chat_usage", "created_at", begun):
        add("chat_turns", kept["project_id"], kept, False)

    quotas = []
    for value in store.documents("quota"):
        connection = connections.ref(value["connection"]["connection_id"])
        windows = {name: window for name, window in value["windows"].items() if (
            window["resets_at"] > stamp() if window["resets_at"] else window["seen_at"] > stamp(utcnow() - KEPT))}
        if connection and windows:
            quotas.append(dict(connection=connection, seen_at=min(window.pop("seen_at") for window in windows.values()),
                               windows=[dict(window, name=name) for name, window in windows.items()]))
    order = sorted(rows.values(), key=lambda row: (row["project_name"].casefold(), row["connection"]["name"].casefold() if row["connection"] else "", row["model"] or ""))
    return dict(period=period, since=since, items=order, quotas=quotas)


def install_usage_routes(app, runtime):
    @app.get("/api/v1/usage")
    async def usage(period: UsagePeriod = UsagePeriod.today):
        value = report(runtime.store, runtime.connections, set(runtime.chats.running), period.value)
        return JSONResponse(UsageReport.model_validate(value).model_dump(mode="json"))
