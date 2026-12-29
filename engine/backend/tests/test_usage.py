"""What agents and chats used: read in one way, counted once, and never made up."""
from datetime import datetime, timedelta, timezone
import time
from types import SimpleNamespace

import pytest

from mas_backend import connection_checks, usage
from mas_backend.adapters import Adapter, Outcome, Request, Turn
from mas_backend.common import stamp, utcnow
from mas_backend.connections import sign_in
from mas_backend.platform.base import UncertainLaunch
from mas_backend.store import Store

from conftest import mutate
from test_adapters import fake, real_runtime, turn  # noqa: F401
from test_agy import fake as fake_agy, one_run, project, record, request as agy_request  # noqa: F401
from test_api import contract_response
from test_attention import call, ended, running
from test_chats import ask
from test_connections import problem
from test_runtime import A, P, REF, live, poll  # noqa: F401

CHATS = "/projects/mas-self/folders/root/chats"
SAME = dict(input_tokens=1000, cached_input_tokens=600, output_tokens=70)


def report(client, period="week"):
    response = client.get("/api/v1/usage", params=dict(period=period))
    assert response.status_code == 200, response.text
    contract_response(response, "/usage")
    return response.json()


def chat(client, connection="claude", model="sonnet"):
    created = mutate(client, "POST", CHATS, dict(connection_id=connection, model=model))
    assert created.status_code == 201, created.text
    return CHATS + "/" + created.json()["chat_id"]


def test_release_check_a_chat_with_tokens_and_a_run_without(live):  # noqa: F811
    client, app, config = live
    assert report(client)["items"] == []
    answer = ask(client, chat(client), "What is here?")
    assert answer["usage"] == dict(input_tokens=1200, cached_input_tokens=None, output_tokens=90, charge=None)
    ended(client, call(client))  # a simulated agent reports nothing
    for period in ("today", "week"):
        items = {item["runs"]: item for item in report(client, period)["items"]}
        assert set(items) == {0, 1}
        talk, run = items[0], items[1]
        assert (talk["chat_turns"], talk["complete"], talk["input_tokens"], talk["output_tokens"], talk["cached_input_tokens"]) == (1, 1, 1200, 90, None)
        assert (run["chat_turns"], run["complete"], run["running"], run["input_tokens"], run["output_tokens"]) == (0, 0, 0, None, None)
        assert run["model"] == config["agents"][1]["model"] and run["connection"]["connection_id"] == "codex" and run["project_name"] == config["project"]["name"]
        assert all(item["charges"] == [] and item["charged"] == 0 for item in items.values())  # nobody named one


@pytest.mark.parametrize("source,said", [
    ("claude", dict(input_tokens=100, cache_creation_input_tokens=300, cache_read_input_tokens=600, output_tokens=70, output_tokens_details=dict(thinking_tokens=20))),
    ("codex", dict(input_tokens=1000, cached_input_tokens=600, cache_write_input_tokens=0, output_tokens=70, reasoning_output_tokens=20)),
    ("opencode", dict(total=1070, input=400, output=50, reasoning=20, cache=dict(write=0, read=600))),
    ("agy", dict(inputTokens=400, outputTokens=70, cachedReadTokens=600, cachedWriteTokens=0, thoughtTokens=20, totalTokens=1070)),
    ("anthropic", dict(input_tokens=100, cache_creation_input_tokens=300, cache_read_input_tokens=600, output_tokens=70)),
    ("openai", dict(input_tokens=1000, input_tokens_details=dict(cached_tokens=600), output_tokens=70, output_tokens_details=dict(reasoning_tokens=20))),
    ("openai_compatible", dict(prompt_tokens=1000, prompt_tokens_details=dict(cached_tokens=600), completion_tokens=70)),
    ("openai_compatible", dict(prompt_tokens=1000, prompt_cache_hit_tokens=600, prompt_cache_miss_tokens=400, completion_tokens=70)),  # DeepSeek
    ("google", dict(promptTokenCount=1000, cachedContentTokenCount=600, candidatesTokenCount=50, thoughtsTokenCount=20, totalTokenCount=1070)),
])
def test_everybody_counts_differently_and_mas_in_one_way(source, said):
    """The first four are what the installed programs wrote on 2026-12-29 about the same answer of a stand-in."""
    assert usage.read(source, said) == SAME


def test_what_is_missing_stays_missing_and_a_new_format_breaks_nothing():
    for source in usage.READERS:
        for said in (None, {}, [], "12", 7, dict(input_tokens="12", input=True, inputTokens=-1, prompt_tokens=1.5, promptTokenCount=[]),
                     dict(cache="x", input=1), dict(input_tokens_details=3, input_tokens=1, prompt_tokens_details=3)):
            found = usage.read(source, said)
            assert found is None or found["cached_input_tokens"] is None and found["output_tokens"] is None, (source, said)
    assert usage.read("codex", dict(input_tokens=5)) == dict(input_tokens=5, cached_input_tokens=None, output_tokens=None)
    assert usage.plus(None, None) is None and usage.plus(SAME, None) == SAME
    assert usage.plus(SAME, dict(input_tokens=5, cached_input_tokens=None, output_tokens=None)) == dict(SAME, input_tokens=1005)


@pytest.mark.parametrize("harness", ["claude", "codex", "opencode"])
def test_a_run_reports_what_it_used(harness, tmp_path):
    adapter = fake(harness, tmp_path)
    first = turn(adapter, tmp_path)[0]
    assert first.usage == SAME and first.model == ("fake-model-1" if harness == "claude" else None)
    again = turn(adapter, tmp_path, first.session_id)[0]
    assert again.usage == (dict(input_tokens=2000, cached_input_tokens=1200, output_tokens=140) if harness == "codex" else SAME)
    if harness == "claude":
        assert {name: window["used_percent"] for name, window in first.quota.items()} == dict(five_hour=9.0, seven_day=15.5)
    else:
        assert not first.quota
    assert turn(fake(harness, tmp_path, "crash"), tmp_path)[0].usage is None


def test_wrong_counts_of_older_chats_are_left_out(app, client, registered):
    """MAS 0.1 noted the total of the whole session for Codex, and left out what agy read from its cache."""
    for n, connection in enumerate(("codex", "agy", "claude")):
        chat_id = f"old{n}"
        app.state.store.put("chat", chat_id, dict(chat_id=chat_id, project_id="mas-self"))
        app.state.store.put("chat_message", f"{chat_id}-000001", dict(
            message_id=f"{chat_id}-000001", role="answer", state="done", model="m", created_at=usage.stamp(),
            connection=dict(connection_id=connection, name=connection, kind="sign_in"), usage=dict(input_tokens=500, output_tokens=5)))
    found = {item["connection"]["connection_id"]: (item["chat_turns"], item["input_tokens"], item["cached_input_tokens"]) for item in report(client)["items"]}
    assert found == dict(codex=(1, None, None), agy=(1, None, None), claude=(1, 500, None))


def test_agy_adds_up_the_turns_of_one_run(project, tmp_path):  # noqa: F811
    """After a refusal MAS asks it to go on, and each of these turns has a count of its own."""
    refused = [[["write_file", dict(Path=str(tmp_path / "outside.txt"), Content="x")]]]
    result = one_run(fake_agy(tmp_path, steps=refused), agy_request(project))[0]
    assert len(record(tmp_path)["prompts"]) == 2 and result.reason is None
    assert result.usage == dict(input_tokens=2000, cached_input_tokens=1200, output_tokens=140)


def test_a_stopped_turn_of_agy_keeps_what_was_reported_so_far(project, tmp_path):  # noqa: F811
    begun = time.monotonic()
    result = one_run(fake_agy(tmp_path, "sleep"), agy_request(project), cancelled=lambda: time.monotonic() - begun > 1.5)[0]
    assert result.cancelled and result.usage == SAME


@pytest.fixture
def store(tmp_path):
    value = Store(tmp_path / "state")
    yield value
    value.db.close()


def used(read, written=None):
    return dict(input_tokens=read, cached_input_tokens=0, output_tokens=read // 10 if written is None else written)


def ran(store, counts, session, found, continued=True):
    request = Request("m", login=sign_in("codex"), session_id=session if continued else None)
    return usage.settle(store, counts, request, Outcome(0, session, usage=found))


def test_the_total_of_a_session_is_split_into_its_runs(store):
    assert ran(store, "session", "s1", used(1000), continued=False) == used(1000)
    assert ran(store, "session", "s1", used(2500)) == used(1500)
    assert ran(store, "session", "s2", used(400), continued=False) == used(400)  # another session has its own total
    assert ran(store, "session", "s1", used(2600)) == used(100)
    # A run that was stopped says nothing. What it used is part of the next difference.
    assert ran(store, "session", "s1", None) is None
    assert ran(store, "session", "s1", used(4000)) == used(1400)
    assert ran(store, "session", "s3", None, continued=False) is None and ran(store, "session", "s3", used(900)) == used(900)


def test_an_unknown_part_is_not_guessed(store):
    assert ran(store, "session", "old", used(9000)) is None  # began before MAS noted totals
    assert ran(store, "session", "old", used(9500)) == used(500)
    usage.forget_session(store, "old")  # the Owner went on in a terminal
    assert ran(store, "session", "old", used(20000)) is None and ran(store, "session", "old", used(20100)) == used(100)
    assert ran(store, "session", "old", used(30)) is None  # Codex began to count anew
    assert ran(store, None, "s1", used(1000), continued=False) == used(1000) and ran(store, None, "s1", used(2000)) is None
    assert ran(store, "run", "s1", used(700)) == used(700)


def finished(client, delivery):
    return poll(client, f"{P}/calls/{delivery['delivery_id']}", lambda d: d["process_outcome"] in ("succeeded", "failed")).json()


def test_runs_of_one_codex_session_and_its_chat_are_counted_once(real_runtime, tmp_path):  # noqa: F811
    client, app, config, adapters = real_runtime
    app.state.runtime.versions = SimpleNamespace(counts=lambda harness: "session" if harness == "codex" else "run", hold=lambda _: None,
                                                 require=lambda *_: None)
    runs = [finished(client, call(client)) for _ in range(3)]
    stored = [app.state.store.get("run", run["run_id"]) for run in runs]
    assert [run["usage"] for run in stored] == [SAME] * 3
    assert {run["model"] for run in stored} == {config["agents"][1]["model"]}
    adapters["codex"] = fake("codex", tmp_path / "project", "chat")  # with a record of its own
    talk = chat(client, "codex", "gpt-chat")
    assert [ask(client, talk, text)["usage"]["input_tokens"] for text in ("One?", "Two?", "Three?")] == [100, 100, 100]
    items = {item["model"]: item for item in report(client)["items"]}
    assert (items["gpt-chat"]["chat_turns"], items["gpt-chat"]["input_tokens"]) == (3, 300)
    assert (items[config["agents"][1]["model"]]["runs"], items[config["agents"][1]["model"]]["input_tokens"]) == (3, 3000)


def test_the_model_that_the_cli_names_and_the_limits_of_the_plan(real_runtime, monkeypatch):  # noqa: F811
    client, app, config, _ = real_runtime
    run = app.state.store.get("run", finished(client, call(client, agent="fable"))["run_id"])
    assert run["model"] == "fake-model-1" and run["usage"] == SAME and run["effort"] == config["agents"][0].get("effort")
    quota, = report(client)["quotas"]
    assert quota["connection"]["connection_id"] == "claude" and [window["name"] for window in quota["windows"]] == ["five_hour", "seven_day"]
    # A limit that was reset since then says nothing any more.
    saved = app.state.store.get("quota", "claude")
    saved["windows"]["five_hour"]["resets_at"] = stamp(utcnow() - timedelta(minutes=1))
    app.state.store.put("quota", "claude", saved)
    assert [window["name"] for window in report(client)["quotas"][0]["windows"]] == ["seven_day"]
    # The next sign-in may be another account. No window opens for this.
    opened = []
    monkeypatch.setattr(connection_checks, "WINDOWS", True)
    app.state.connection_checks.launcher = lambda *arguments: opened.append(arguments)
    assert mutate(client, "POST", "/connections/codex/sign-in").status_code == 202 and report(client)["quotas"]
    assert mutate(client, "POST", "/connections/claude/sign-in").status_code == 202 and report(client)["quotas"] == []
    assert len(opened) == 2


def test_of_each_limit_the_newest_word_counts(store):
    def said(minute, **windows):
        quota = {name: dict(used_percent=percent, seen_at=f"2026-12-29T10:{minute:02}:00Z", resets_at=None) for name, percent in windows.items()}
        usage.settle(store, "run", Request("m", login=sign_in("claude")), Outcome(0, "s", quota=quota))
        return {name: window["used_percent"] for name, window in store.get("quota", "claude")["windows"].items()}
    assert said(5, five_hour=60) == dict(five_hour=60)
    assert said(1, five_hour=20) == dict(five_hour=60)  # began earlier and ended later
    assert said(6, seven_day=81) == dict(five_hour=60, seven_day=81)  # an older Claude names one limit at a time
    turn = Turn("claude", Request("m"), None, [], None, None, None)
    for kind, part in (("five_hour", 0.95), ("seven_day", 0.81)):
        Adapter("claude", ["claude"]).follow(turn, dict(type="rate_limit_event", rate_limit_info=dict(rateLimitType=kind, utilization=part, resetsAt=1893456000)))
    assert {name: window["used_percent"] for name, window in turn.quota.items()} == dict(five_hour=95, seven_day=81)


def test_an_update_of_the_cli_during_a_run_loses_no_count(real_runtime, monkeypatch):  # noqa: F811
    client, app, _, adapters = real_runtime
    known = dict(codex="run")
    app.state.runtime.versions = SimpleNamespace(counts=known.get, hold=lambda _: None, require=lambda *_: None)
    finished(client, call(client))
    working = adapters["codex"].run

    async def updated(*args, **more):
        known.clear()  # MAS sees a new program and has not tested it yet
        return await working(*args, **more)
    monkeypatch.setattr(adapters["codex"], "run", updated)
    run = app.state.store.get("run", finished(client, call(client))["run_id"])
    assert run["state"] == "succeeded" and run["usage"]["input_tokens"] == 2000  # the made-up Codex names its total


@pytest.mark.parametrize("opens", [True, False])
def test_a_terminal_of_the_owner_is_not_counted_for_the_next_run(real_runtime, monkeypatch, opens):  # noqa: F811
    from test_resume_window import SESSION, Window, ready
    client, app, _, _ = real_runtime
    client.portal.call(ready, app)
    app.state.store.put("session_usage", SESSION, SAME)
    monkeypatch.setattr("mas_backend.resume_window.supported", lambda: True)

    def launch(*_):
        if opens:
            return Window()
        raise UncertainLaunch("It may have opened.")
    monkeypatch.setattr("mas_backend.resume_window.launch", launch)
    assert mutate(client, "POST", A + "/resume-window").status_code == (202 if opens else 409)
    assert app.state.store.get("session_usage", SESSION) is None


def test_a_session_that_is_open_elsewhere_is_not_counted_for_the_next_run(real_runtime):  # noqa: F811
    from test_resume_window import SESSION, ready
    client, app, _, _ = real_runtime
    runtime = client.portal.call(ready, app)
    app.state.store.put("session_usage", SESSION, SAME)
    runtime.external_reason = lambda *_: "session liveness unavailable"
    delivery = call(client)
    poll(client, f"{P}/calls/{delivery['delivery_id']}", lambda d: d["reason"] == "session liveness unavailable")
    assert app.state.store.get("session_usage", SESSION) == SAME
    runtime.external_reason = lambda *_: "session open elsewhere"
    poll(client, f"{P}/calls/{delivery['delivery_id']}", lambda d: d["reason"] == "session open elsewhere")
    assert app.state.store.get("session_usage", SESSION) is None


@pytest.mark.parametrize("said", [None, {}, 5, dict(unifiedWindows=[]), dict(unifiedWindows=dict(five_hour=dict(utilization="9"))),
                                  dict(status="allowed", rateLimitType="five_hour", resetsAt=1790578200), dict(unifiedWindows=dict(a=dict(utilization=52)))])
def test_limits_that_say_nothing_usable_are_left_out(said):
    assert usage.quota(said) == {}


def test_an_older_claude_names_only_one_limit():
    said = usage.quota(dict(status="allowed_warning", rateLimitType="seven_day", utilization=0.81, resetsAt=1790578200))
    assert said == dict(seven_day=dict(used_percent=81.0, resets_at="2026-09-28T06:50:00Z", seen_at=said["seven_day"]["seen_at"]))


# The report

def put_run(store, number, begun, state="succeeded", **more):
    store.put("delivery", f"d{number}", dict(delivery_id=f"d{number}", project_id="mas-self"))
    store.put("run", f"r{number}", dict(run_id=f"r{number}", delivery_id=f"d{number}", state=state, started_at=stamp(begun), **more))


def test_days_begin_at_midnight_on_this_computer(client, app, registered):
    now = datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    store, moment = app.state.store, timedelta(milliseconds=1)
    put_run(store, 1, midnight.astimezone(timezone.utc))
    put_run(store, 2, (midnight - moment).astimezone(timezone.utc))
    put_run(store, 3, (midnight + moment).astimezone(timezone.utc))
    put_run(store, 4, (midnight - timedelta(days=6)).astimezone(timezone.utc))
    put_run(store, 5, (midnight - timedelta(days=6) - moment).astimezone(timezone.utc))
    counted = {period: usage.report(store, app.state.runtime.connections, set(), period, now) for period in ("today", "week")}
    assert [counted[period]["items"][0]["runs"] for period in ("today", "week")] == [2, 4]
    assert counted["today"]["since"] == stamp(midnight.astimezone(timezone.utc))
    problem(client.get("/api/v1/usage", params=dict(period="year")), 422, "validation_error")


def test_runs_from_before_have_no_counts_and_no_zeros(client, app, registered):
    """In 0.1.2 a run noted neither its model nor its tokens, and before 0.9.0 not even its connection."""
    put_run(app.state.store, 1, utcnow())
    put_run(app.state.store, 2, utcnow(), connection=dict(connection_id="claude", name="Claude", kind="sign_in"))
    put_run(app.state.store, 3, utcnow(), state="running", connection=dict(connection_id="claude", name="Claude", kind="sign_in"), model="opus", usage=None)
    old, known, working = report(client)["items"]
    assert old["connection"] is None and old["model"] is None and known["connection"]["name"].startswith("Claude")
    for item in (old, known, working):
        assert item["input_tokens"] is None and item["output_tokens"] is None and item["complete"] == 0 and item["runs"] == 1
    assert working["running"] == 1 and known["running"] == 0


def test_a_failed_run_keeps_its_tokens_but_the_sum_is_partial(client, app, registered):
    store, claude = app.state.store, dict(connection_id="claude", name="Claude", kind="sign_in")
    for number, state in enumerate(("succeeded", "failed", "cancelled", "unknown")):
        put_run(store, number, utcnow(), state=state, connection=claude, model="opus", usage=SAME)
    item, = report(client)["items"]
    assert (item["runs"], item["complete"], item["input_tokens"], item["cached_input_tokens"], item["cached_reported"]) == (4, 1, 4000, 2400, 4)


def test_a_deleted_chat_leaves_only_its_counts(live):  # noqa: F811
    client, app, _ = live
    talk = chat(client)
    ask(client, talk, "My secret question")
    before = report(client)["items"]
    assert mutate(client, "DELETE", talk).status_code == 200
    assert report(client)["items"] == before and before[0]["chat_turns"] == 1
    kept, = app.state.store.documents("chat_usage")
    assert set(kept) == {"message_id", "state", "connection", "model", "usage", "created_at", "project_id"} and "secret" not in str(kept)
    # And these go as soon as no report can show them.
    app.state.store.put("chat_usage", kept["message_id"], dict(kept, created_at=stamp(utcnow() - timedelta(days=9))))
    another = chat(client)
    mutate(client, "DELETE", another)
    assert app.state.store.documents("chat_usage") == []


def test_a_charge_is_shown_only_when_the_provider_names_it(client, app, registered):
    assert usage.charge("https://openrouter.ai/api/v1", dict(cost=0.0125)) == dict(amount=0.0125, unit="credits")
    assert usage.charge("http://127.0.0.1:11434/v1", dict(cost=0.0125)) is None  # nobody knows in which unit
    assert usage.charge("https://openrouter.ai.example.com/v1", dict(cost=1)) is usage.charge(None, dict(cost=1)) is None
    for cost in (None, "1", True, -1, dict(total_cost=1)):
        assert usage.charge("https://openrouter.ai/api/v1", dict(cost=cost)) is None
    router = dict(connection_id="gone", name="Router", kind="api_key")
    for number, more in enumerate((dict(charge=dict(amount=0.5, unit="credits")), dict(charge=dict(amount=0.25, unit="credits")), {})):
        put_run(app.state.store, number, utcnow(), connection=router, model="x", usage=dict(SAME, **more))
    item, = report(client)["items"]
    assert item["charges"] == [dict(amount=0.75, unit="credits")] and item["charged"] == 2 and item["connection"]["name"] == "Router"


def test_agents_cannot_read_it(live):  # noqa: F811
    client, app, _ = live
    app.state.runtime.delay = 0.8
    run = running(client, call(client))
    secret = app.state.runtime.issue_credential("mas-self", "codex", run["run_id"])
    app.state.store.db.commit()
    assert client.get("/api/v1/usage", headers={"Authorization": "Bearer " + secret}).status_code == 403
