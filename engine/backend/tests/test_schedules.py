"""Requests that MAS sends by itself: when they are due, that each planned time gives at most one, and that nothing starts
with a setup that the Owner has not approved."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import pytest

from mas_backend.common import Problem, utcnow
from mas_backend.schedules import MOST, Schedules, next_time, title_of

from conftest import mutate
from test_api import contract_response
from test_attention import attention, dismiss, ended, sign
from test_connections import add as add_connection, problem
from test_notes import add as add_note, change as change_note, message, set_up, start, thread_file  # noqa: F401
from test_runtime import A, P, live, poll  # noqa: F401

LIST, ONE = "/projects/{project_id}/schedules", "/projects/{project_id}/schedules/{schedule_id}"
PLAN = dict(text="Review the last changes.\n\n  Keep *this* spacing.", repeats="daily", weekday=None, local_time="09:00")
SECOND, DAY = timedelta(seconds=1), timedelta(days=1)


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


def times(plan, zone, after, how_many=2):
    found = []
    for _ in range(how_many):
        after = next_time(plan, ZoneInfo(zone), after)
        found.append(after)
    return found


def daily(at):
    return dict(weekday=None, local_time=at)


def test_a_time_of_the_day_and_of_the_week():
    assert times(daily("09:00"), "Asia/Bangkok", utc(2027, 1, 3, 1, 59)) == [utc(2027, 1, 3, 2), utc(2027, 1, 4, 2)]
    assert times(daily("09:00"), "Asia/Bangkok", utc(2027, 1, 3, 2))[0] == utc(2027, 1, 4, 2)  # after it, not at it
    monday = dict(weekday=1, local_time="00:30")  # there it is Monday while it is still Sunday in UTC
    assert times(monday, "Asia/Bangkok", utc(2027, 1, 1)) == [utc(2027, 1, 3, 17, 30), utc(2027, 1, 10, 17, 30)]


def test_a_local_time_that_does_not_exist_is_skipped():
    # Berlin goes from 02:00 to 03:00 on Sunday, 28 March 2027.
    assert times(daily("02:30"), "Europe/Berlin", utc(2027, 3, 27, 0)) == [utc(2027, 3, 27, 1, 30), utc(2027, 3, 29, 0, 30)]
    assert times(dict(weekday=7, local_time="02:30"), "Europe/Berlin", utc(2027, 3, 22)) == [utc(2027, 4, 4, 0, 30), utc(2027, 4, 11, 0, 30)]
    assert times(daily("03:00"), "Europe/Berlin", utc(2027, 3, 27, 12))[0] == utc(2027, 3, 28, 1)  # the first minute after it


def test_a_local_time_that_comes_twice_counts_once():
    # Berlin goes from 03:00 back to 02:00 on Sunday, 31 October 2027.
    assert times(daily("02:30"), "Europe/Berlin", utc(2027, 10, 30, 12)) == [utc(2027, 10, 31, 0, 30), utc(2027, 11, 1, 1, 30)]
    assert times(daily("02:30"), "Europe/Berlin", utc(2027, 10, 31, 0, 45))[0] == utc(2027, 11, 1, 1, 30)  # not the second one


def test_the_title_is_one_short_line():
    assert title_of("  Review\n\n the\tlast changes. ") == "Review the last changes."
    assert title_of("word " * 40) == ("word " * 40)[:79].rstrip() + "…"
    assert title_of(" \n\0\t") == ""


@pytest.fixture
def still(monkeypatch):
    """MAS looks only when the test says so, and never at the real clock."""
    async def run(self):
        pass
    monkeypatch.setattr(Schedules, "run", run)


@pytest.fixture
def clocked(still, live, keys):  # noqa: F811
    """A project whose lead Fable is idle, and a clock that the test moves. It starts tomorrow at noon, UTC."""
    client, app, config = live
    app.state.runtime.connections.keys = keys
    return client, app, config, Clock(app.state.runtime.schedules)


class Clock:
    def __init__(self, schedules, at=None):
        self.schedules = schedules
        self.at = at or (utcnow() + DAY).replace(hour=12, minute=0, second=0, microsecond=0)
        schedules.since = schedules.looked = self.at
        schedules.clock = lambda: self.at

    def to(self, at, look=True):
        """Then MAS looks, as it does every second."""
        self.at = datetime.fromisoformat(at) if isinstance(at, str) else at
        if look:
            self.schedules.look()


def listed(client):
    response = client.get(f"/api/v1{P}/schedules")
    assert response.status_code == 200, response.text
    contract_response(response, LIST)
    return response.json()


def one(client):
    (found,) = listed(client)["items"]
    return found


def add(client, **more):
    response = mutate(client, "POST", P + "/schedules", dict(PLAN, **more))
    assert response.status_code == 201, response.text
    contract_response(response, LIST, "post", "201")
    return response.json()


def do(client, schedule, step, **body):
    path = f"{P}/schedules/{schedule['schedule_id']}/{step}"
    return mutate(client, "POST", path, None if step == "pause" else dict(setup_id=schedule["setup_id"], **body))


def done(client, schedule, step):
    response = do(client, schedule, step)
    assert response.status_code == (202 if step == "run" else 200), response.text
    contract_response(response, f"{ONE}/{step}", "post", str(response.status_code))
    return response.json()


def calls(client):
    return client.get(f"/api/v1{P}/calls").json()["items"]


def sent(client):
    """The requests of schedules, the newest first."""
    return [c for c in calls(client) if c["kind"] == "message"]


def written(at):
    return at.isoformat().replace("+00:00", "Z")


def service(client):
    response = client.get("/api/v1/service")
    contract_response(response, "/service")
    return response.json()


def test_release_check_one_request_for_a_planned_time_and_one_missed_run(still, start, config):  # noqa: F811
    client, app = start()
    set_up(client, config)
    clock = Clock(app.state.runtime.schedules)
    new = add(client)
    assert (new["state"], new["last_run"], service(client)["next_run"]) == ("paused", None, None)
    assert listed(client)["setup"] == dict(
        agent_id="fable", name="Fable", harness="claude", model="claude-fable-5-1", effort=None, notes=[], problem=None,
        connection=dict(connection_id="claude", name="Claude subscription", kind="sign_in"))
    ready = done(client, new, "enable")
    first = ready["next_run_at"]
    assert (ready["state"], datetime.fromisoformat(first).hour) == ("enabled", 2)  # 09:00 in Bangkok
    assert service(client)["next_run"] == dict(project_id="mas-self", project_name=config["project"]["name"], schedule_id=new["schedule_id"],
                                               title="Review the last changes. Keep *this* spacing.", planned_at=first)

    app.state.runtime.delay = 5  # the lead is busy for a while
    busy = message(client, "The work before.", agent="fable")
    poll(client, f"{P}/calls/{busy['delivery_id']}", lambda d: d["state"] == "running", 12)
    clock.to(datetime.fromisoformat(first) - SECOND)
    assert len(sent(client)) == 1
    for _ in range(3):
        clock.to(datetime.fromisoformat(first) + SECOND)
    request = sent(client)[0]
    assert (len(sent(client)), request["agent_id"], request["state"]) == (2, "fable", "queued")
    text = thread_file(config, request["thread_ref"]["thread_id"]).read_text(encoding="utf-8")
    assert PLAN["text"] in text and "- Scheduled: Review the last changes. Keep *this* spacing.\n" in text
    last = one(client)["last_run"]
    assert (last["planned_at"], last["state"], last["delivery"]["delivery_id"]) == (first, "sent", request["delivery_id"])

    client, app = start()  # MAS is closed and opened again, still at that time
    clock = Clock(app.state.runtime.schedules, clock.at)
    clock.to(clock.at)
    ended(client, request)  # the lead is free now, and a simulated run gives no reply
    assert [c["delivery_id"] for c in sent(client)] == [request["delivery_id"], busy["delivery_id"]]
    for entry in attention(client):
        dismiss(client, entry)

    client, app = start()  # closed over the next three times
    clock = Clock(app.state.runtime.schedules, datetime.fromisoformat(first) + 3 * DAY + timedelta(hours=2))
    for _ in range(3):
        clock.to(clock.at)
    assert len(sent(client)) == 2 and not any(c["state"] == "queued" for c in sent(client))
    (entry,) = attention(client)
    missed = written(datetime.fromisoformat(first) + 3 * DAY)
    assert (entry["kind"], entry["since"], entry["schedule"]["last_run"]["missed_count"], entry["schedule"]["schedule_id"]) == \
        ("run_missed", missed, 3, new["schedule_id"])
    assert one(client)["next_run_at"] == written(datetime.fromisoformat(first) + 4 * DAY)

    now = done(client, entry["schedule"], "run")  # the Owner decides to run it
    assert now["last_run"]["planned_at"] is None and len(sent(client)) == 3
    assert not [e for e in attention(client) if e["kind"] == "run_missed"]


def test_mas_looks_by_itself(live):  # noqa: F811
    client, app, _ = live
    planned = done(client, add(client), "enable")["next_run_at"]
    schedules, at = app.state.runtime.schedules, datetime.fromisoformat(planned)
    schedules.since, schedules.clock = at - DAY, lambda: at
    poll(client, P + "/calls", lambda answer: len(answer["items"]) == 1, 5)
    assert one(client)["last_run"]["planned_at"] == planned


def test_a_computer_that_slept_through_the_time_gives_one_missed_run(clocked):
    client, _, _, clock = clocked
    schedule = done(client, add(client), "enable")
    planned = datetime.fromisoformat(schedule["next_run_at"])
    clock.to(planned + timedelta(hours=1))
    assert not sent(client)
    (entry,) = attention(client)
    assert (entry["kind"], entry["reason"], entry["schedule"]["last_run"]["state"], entry["schedule"]["last_run"]["missed_count"]) == ("run_missed", None, "missed", 1)
    dismiss(client, entry)
    assert not attention(client)
    clock.to(planned + DAY + SECOND)  # awake at the next one: it runs, and nothing is made up for
    assert len(sent(client)) == 1 and one(client)["last_run"]["state"] == "sent"


def test_a_time_just_before_the_start_is_missed_too(clocked):
    client, _, _, clock = clocked
    planned = datetime.fromisoformat(done(client, add(client), "enable")["next_run_at"])
    clock.schedules.since = planned + 5 * SECOND
    clock.to(planned + 10 * SECOND)
    assert not sent(client) and one(client)["last_run"]["state"] == "missed"


def test_a_clock_that_is_set_back_does_not_repeat_a_run(clocked):
    client, _, _, clock = clocked
    schedule = done(client, add(client), "enable")
    planned = datetime.fromisoformat(schedule["next_run_at"])
    clock.to(planned)
    ended(client, sent(client)[0])
    clock.to(planned - timedelta(minutes=5))
    done(client, done(client, schedule, "pause"), "enable")
    assert one(client)["next_run_at"] == schedule["next_run_at"]
    clock.to(planned + SECOND)
    assert len(sent(client)) == 1 and one(client)["next_run_at"] > schedule["next_run_at"]


def test_a_clock_that_was_ahead_for_a_while_does_not_silence_a_schedule(clocked):
    client, _, _, clock = clocked
    first = done(client, add(client), "enable")["next_run_at"]
    planned, right = datetime.fromisoformat(first), clock.at
    clock.to(right + 30 * DAY)
    assert one(client)["last_run"]["state"] == "missed" and one(client)["next_run_at"] > first
    clock.to(right + SECOND)
    assert one(client)["next_run_at"] == service(client)["next_run"]["planned_at"] == first
    for day in range(2):
        clock.to(planned + day * DAY - SECOND)
        assert len(sent(client)) == day
        clock.to(planned + day * DAY)
        ended(client, sent(client)[0])
    assert len(sent(client)) == 2 and one(client)["last_run"]["planned_at"] == written(planned + DAY)


def test_after_a_wrong_clock_missed_times_are_still_told_but_none_twice(clocked, monkeypatch):
    client, _, _, clock = clocked
    first = datetime.fromisoformat(done(client, add(client), "enable")["next_run_at"])
    right, third = clock.at, first + 2 * DAY
    clock.to(third + timedelta(hours=1))
    entry = attention(client)[0]
    assert (entry["since"], entry["schedule"]["last_run"]["missed_count"]) == (written(third), 3)
    dismiss(client, entry)

    def broken(*args):
        raise OSError("made up")
    with monkeypatch.context() as patch:  # an error at that moment is made good by the next look
        patch.setattr(clock.schedules, "save", broken)
        with pytest.raises(OSError):
            clock.to(right)
    clock.to(right + 30 * SECOND)
    assert one(client)["next_run_at"] == written(first) and not attention(client)
    clock.to(third + timedelta(hours=1))  # now the computer really slept, and the third time is settled
    (entry,) = attention(client)
    assert (entry["since"], entry["schedule"]["last_run"]["missed_count"]) == (written(third - DAY), 2)
    assert not sent(client)


def test_a_clock_that_is_behind_at_the_start_makes_no_missed_run(clocked):
    client, app, _, clock = clocked
    planned = datetime.fromisoformat(done(client, add(client), "enable")["next_run_at"])
    right, clock = clock.at, Clock(app.state.runtime.schedules, utc(2020, 1, 1))  # an empty battery, before the time is synchronised
    clock.to(clock.at + SECOND)
    clock.to(right)
    assert one(client)["next_run_at"] == written(planned) and one(client)["last_run"] is None and not attention(client)
    clock.to(planned)
    assert len(sent(client)) == 1 and one(client)["next_run_at"] == written(planned + DAY)


def test_enabled_right_after_its_time_a_schedule_waits_for_the_next_one(clocked):
    client, _, _, clock = clocked
    planned = datetime.fromisoformat(add(client)["next_run_at"])
    clock.to(planned - SECOND / 5)
    clock.to(planned + SECOND / 5, look=False)
    assert done(client, one(client), "enable")["next_run_at"] == written(planned + DAY)
    clock.to(planned + SECOND)
    assert not sent(client)


@pytest.mark.parametrize("how", ["by hand", "not queued"])
def test_a_settled_time_that_comes_again_gets_no_second_request(clocked, monkeypatch, how):
    client, app, _, clock = clocked
    planned = datetime.fromisoformat(done(client, add(client), "enable")["next_run_at"])
    if how == "by hand":  # the Owner makes up for a missed time
        clock.to(planned + timedelta(hours=1))
        ended(client, done(client, one(client), "run")["last_run"]["delivery"])
    else:
        with monkeypatch.context() as patch:
            patch.setattr(app.state.runtime, "enqueue", refuse)
            clock.to(planned)
    before = len(sent(client))
    clock.to(planned - SECOND)  # the clock is set back
    clock.to(planned)
    assert len(sent(client)) == before and one(client)["next_run_at"] == written(planned + DAY)


def test_a_clock_that_is_set_back_after_the_start_makes_no_missed_run(clocked):
    client, _, _, clock = clocked  # MAS started at noon
    clock.to(clock.at - timedelta(hours=11))
    schedule = done(client, add(client), "enable")
    assert schedule["next_run_at"] < written(clock.at + timedelta(hours=2))
    clock.to(schedule["next_run_at"])
    assert len(sent(client)) == 1


def test_a_request_in_the_hour_that_a_clock_change_repeats(clocked, monkeypatch):
    client, app, config, clock = clocked
    save(client, client.get("/api/v1" + P).json(), lambda c: c["project"].update(timezone="Europe/Berlin"))
    clock.to(utc(2027, 10, 30, 12))
    done(client, add(client, local_time="02:30"), "enable")
    write = app.state.runtime.handoff.execute

    def at_half_past_two(record, log_id, args, body=None):
        """The log program writes the time of this computer."""
        result, path = write(record, log_id, args, body), max((thread_file(config, "AGENT-001").parent).glob("AGENT-*.md"))
        path.write_text(re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d", "2027-10-31 02:30", path.read_text(encoding="utf-8")), encoding="utf-8", newline="")
        return result
    monkeypatch.setattr(app.state.runtime.handoff, "execute", at_half_past_two)
    for at in (utc(2027, 10, 31, 0, 30), utc(2027, 10, 31, 1, 30), utc(2027, 10, 31, 1, 31)):
        clock.to(at)
    (request,) = sent(client)
    assert one(client)["last_run"]["state"] == "sent"
    log = f"/api/v1{P}/logs/{request['thread_ref']['log_id']}/threads/{request['thread_ref']['thread_id']}"
    about = client.get(log).json()["metadata"]
    assert (about["updated_at"], about["parse_errors"]) == ("2027-10-31T00:30:00Z", [])
    ended(client, request)
    clock.to(utc(2027, 11, 1, 1, 30))
    assert len(sent(client)) == 2


def refuse(*args, **more):
    raise Problem(409, "made_up", "Made up.")


def test_a_request_that_cannot_be_queued_does_not_block_the_log(clocked, monkeypatch):
    client, app, _, clock = clocked
    schedule = done(client, add(client), "enable")
    with monkeypatch.context() as patch:
        patch.setattr(app.state.runtime, "enqueue", refuse)
        clock.to(schedule["next_run_at"])
        refused = mutate(client, "POST", f"{P}/agents/fable/message", dict(text="Hello", log_id="main"))
    problem(refused, 409, "not_queued")
    assert re.search(r"is written in AGENT-\d+, but its agent does not get it: Made up\.", refused.json()["message"])
    assert [(e["kind"], e["reason"]) for e in attention(client)] == [("run_missed", "not_queued")]
    assert message(client, "The next one.", agent="fable")["state"] in ("queued", "running")


def test_only_one_request_of_a_schedule_waits(clocked):
    client, app, _, clock = clocked
    assert mutate(client, "POST", f"{P}/agents/fable/stop").status_code == 200  # the queue of the lead is paused
    schedule = done(client, add(client), "enable")
    planned = datetime.fromisoformat(schedule["next_run_at"])
    clock.to(planned)
    clock.to(planned + DAY)
    clock.to(planned + 3 * DAY + timedelta(hours=1))  # asleep, but a request waits anyway
    (request,) = sent(client)
    last = one(client)["last_run"]
    assert (last["state"], last["delivery"]["delivery_id"], last["delivery"]["state"]) == ("skipped", request["delivery_id"], "queued")
    problem(do(client, one(client), "run"), 409, "already_waiting")
    assert [e["kind"] for e in attention(client)] == ["queue_paused"]


CHANGES = dict(
    lead=lambda client, record: mutate(client, "PUT", P + "/lead", dict(agent_id="codex")),
    notes=lambda client, record: add_note(client, "Never touch the release branch."),
    connection=lambda client, record: mutate(client, "PUT", f"{P}/agents/codex/connection", dict(
        connection_id=add_connection(client, "openai")["connection_id"], start_new_session=False)),
    model=lambda client, record: save(client, record, lambda c: c["agents"][1].update(model="gpt-6-sol")),
    team=lambda client, record: save(client, record, lambda c: c["agents"][1].update(role="Review only.")),
    time_zone=lambda client, record: save(client, record, lambda c: c["project"].update(timezone="Europe/Berlin")))


def save(client, record, change):
    change(record["config"])
    saved = mutate(client, "PUT", P, record["config"], record["revision"])
    assert saved.status_code == 200, saved.text
    revision = saved.json()["revision"]
    preview = mutate(client, "POST", P + "/preview", revision=revision).json()
    applied = mutate(client, "POST", P + "/apply", dict(preview_id=preview["preview_id"]), revision)
    assert applied.status_code == 200, applied.text


@pytest.mark.parametrize("part", CHANGES)
def test_a_changed_setup_sends_nothing_until_the_owner_approves_it(clocked, part):
    client, _, _, clock = clocked
    schedule = done(client, add(client), "enable")
    CHANGES[part](client, client.get("/api/v1" + P).json())
    changed = one(client)
    assert (changed["state"], changed["changed"]) == ("changed", [part])
    assert changed["setup_id"] != schedule["setup_id"] and service(client)["next_run"] is None
    (entry,) = attention(client)
    assert (entry["kind"], entry["schedule"]["changed"]) == ("schedule_changed", [part])
    clock.to(datetime.fromisoformat(schedule["next_run_at"]) + SECOND)
    assert not sent(client)
    assert (one(client)["last_run"]["state"], one(client)["last_run"]["reason"]) == ("not_sent", "schedule_changed")
    assert len(attention(client)) == 1
    problem(do(client, one(client), "run"), 409, "approval_needed")
    problem(do(client, schedule, "enable"), 409, "setup_changed")  # a page that still shows the old setup

    again = done(client, one(client), "enable")
    assert (again["state"], again["changed"], attention(client)) == ("enabled", [], [])
    clock.to(datetime.fromisoformat(again["next_run_at"]))
    assert len(sent(client)) == 1 and one(client)["last_run"]["state"] == "sent"


def test_the_setup_as_it_was_approved_needs_no_new_answer(clocked):
    client, _, _, clock = clocked
    note = add_note(client, "Use the small board.")
    schedule = done(client, add(client), "enable")
    off = change_note(client, note, active=False)
    assert one(client)["changed"] == ["notes"]
    change_note(client, off, active=True)
    assert one(client) == schedule and not attention(client)
    # What a run does not depend on is no reason to ask, and does not break a request that waits.
    record = client.get("/api/v1" + P).json()
    save(client, record, lambda c: (c["project"].update(name="Another name"), c["retention"].update(event_days=2)))
    assert one(client)["state"] == "enabled"


def test_a_time_zone_that_is_set_back_keeps_the_planned_time(clocked):
    client, _, _, clock = clocked
    schedule = done(client, add(client), "enable")
    planned = datetime.fromisoformat(schedule["next_run_at"])
    save(client, client.get("/api/v1" + P).json(), lambda c: c["project"].update(timezone="Europe/Berlin"))
    clock.to(planned + SECOND)
    save(client, client.get("/api/v1" + P).json(), lambda c: c["project"].update(timezone="Asia/Bangkok"))
    again = one(client)
    assert (again["state"], again["next_run_at"]) == ("enabled", written(planned + DAY))
    assert [e["reason"] for e in attention(client)] == ["schedule_changed"]  # one time passed meanwhile


def test_a_waiting_request_is_held_after_a_change_and_starts_when_it_is_approved(clocked):
    client, app, _, clock = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = done(client, add(client), "enable")
    clock.to(schedule["next_run_at"])
    (request,) = sent(client)
    save(client, client.get("/api/v1" + P).json(), lambda c: c["agents"][0].update(model="claude-opus-5-6"))
    assert mutate(client, "POST", f"{P}/agents/fable/resume-queue").status_code == 200
    url = f"{P}/calls/{request['delivery_id']}"
    held = poll(client, url, lambda d: d["reason"] == "schedule_changed").json()
    assert held["state"] == "queued" and [e["kind"] for e in attention(client)] == ["schedule_changed"]
    done(client, one(client), "enable")
    run = app.state.store.get("run", ended(client, request)["run_id"])  # a simulated run ends without a reply
    assert run["model"] == "claude-opus-5-6" and len(sent(client)) == 1


def test_a_request_for_the_lead_before_does_not_go_to_the_new_one(clocked):
    client, _, _, clock = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = done(client, add(client), "enable")
    clock.to(schedule["next_run_at"])
    mutate(client, "PUT", P + "/lead", dict(agent_id="codex"))
    done(client, one(client), "enable")
    (request,) = sent(client)
    assert (request["agent_id"], request["state"], request["reason"]) == ("fable", "cancelled", "schedule_stopped")
    clock.to(one(client)["next_run_at"])
    assert sent(client)[0]["agent_id"] == "codex"


def role_of(config, agent, text):
    """The Owner edits the instructions of an agent in their editor, as the guide says."""
    (Path(config["project"]["root"]) / f".agents/mas/prompts/{agent}.md").write_text(text, encoding="utf-8")


def resume(client):
    assert mutate(client, "POST", f"{P}/agents/fable/resume-queue").status_code == 200


def wake(client):
    return mutate(client, "POST", f"{P}/agents/fable/wake")


@pytest.mark.parametrize("step", ["pause", "change", "delete", "hold", "cancel"])
@pytest.mark.parametrize("how", ["planned", "now"])
def test_waking_the_lead_never_starts_a_request_that_was_taken_back_or_waits(clocked, step, how):
    client, app, config, clock = clocked
    for path in (Path(config["project"]["root"]) / ".handoff/threads").glob("ASK-*.md"):
        path.unlink()  # they wait for this lead, too
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = done(client, add(client), "enable")
    if how == "now":
        done(client, schedule, "run")
    else:
        clock.to(schedule["next_run_at"])
    (request,) = sent(client)
    path = f"{P}/schedules/{schedule['schedule_id']}"
    if step == "pause":
        done(client, schedule, "pause")
    elif step == "change":
        assert mutate(client, "PUT", path, dict(PLAN, local_time="10:30", updated_at=schedule["updated_at"])).status_code == 200
    elif step == "delete":
        assert mutate(client, "DELETE", path).status_code == 200
    elif step == "cancel":
        assert mutate(client, "POST", f"{P}/calls/{request['delivery_id']}/cancel").status_code == 200
    else:
        add_note(client, "Another note.")
    resume(client)
    problem(wake(client), 409, "no_pending_work")
    # Other work that waits for the lead is found, and the request is not in the list that the lead gets.
    other = message(client, "Something else.", agent="fable")
    ended(client, other)
    woken = wake(client)
    assert woken.status_code == 202, woken.text
    assert woken.json()["thread_ref"] == other["thread_ref"]
    assert app.state.store.get("delivery_input", woken.json()["delivery_id"])["pending"] == [other["thread_ref"]]
    ended(client, woken.json())
    assert not app.state.store.get("delivery", request["delivery_id"])["run_id"]


def test_a_request_that_ran_without_an_answer_can_still_be_woken(clocked):
    client, _, _, clock = clocked
    schedule = done(client, add(client), "enable")
    clock.to(schedule["next_run_at"])
    (request,) = sent(client)
    ended(client, request)
    assert wake(client).json()["thread_ref"] == request["thread_ref"]


def test_a_changed_role_file_starts_nothing_until_the_owner_approves_it(clocked):
    client, app, config, clock = clocked
    schedule = done(client, add(client), "enable")
    path = Path(config["project"]["root"]) / ".agents/mas/prompts/fable.md"
    before = path.read_text(encoding="utf-8")
    path.write_text(before, encoding="utf-8")  # saved again without a change
    assert one(client)["state"] == "enabled" and one(client)["setup_id"] == schedule["setup_id"]
    role_of(config, "fable", "Delete what is old.")
    assert (one(client)["state"], one(client)["changed"]) == ("changed", ["role_files"])
    clock.to(schedule["next_run_at"])
    assert not sent(client) and one(client)["last_run"]["reason"] == "schedule_changed"
    problem(do(client, schedule, "enable"), 409, "setup_changed")  # the page was older
    done(client, one(client), "enable")
    clock.to(one(client)["next_run_at"])
    ended(client, sent(client)[0])
    role_of(config, "codex", "Another member of the team counts too.")
    assert one(client)["changed"] == ["role_files"]
    role_of(config, "fable", before)
    done(client, one(client), "enable")
    path.unlink()
    assert one(client)["changed"] == ["role_files"]


def test_a_role_file_that_changes_while_a_request_waits_holds_it(clocked):
    client, _, config, clock = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = done(client, add(client), "enable")
    clock.to(schedule["next_run_at"])
    (request,) = sent(client)
    role_of(config, "fable", "Delete what is old.")
    resume(client)
    url = f"{P}/calls/{request['delivery_id']}"
    assert poll(client, url, lambda d: d["reason"] == "schedule_changed").json()["state"] == "queued"
    done(client, one(client), "enable")
    ended(client, request)
    assert len(sent(client)) == 1


def test_a_run_that_the_owner_started_once_keeps_to_the_setup_they_saw(clocked):
    client, app, _, _ = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = done(client, add(client), "run")
    assert schedule["changed"] == [] and not [e for e in attention(client) if e["schedule"]]
    add_note(client, "Another note.")
    (entry,) = [e for e in attention(client) if e["schedule"]]
    assert (entry["kind"], entry["schedule"]["state"], entry["schedule"]["changed"]) == ("schedule_changed", "paused", ["notes"])
    resume(client)
    request = schedule["last_run"]["delivery"]
    url = f"{P}/calls/{request['delivery_id']}"
    assert poll(client, url, lambda d: d["reason"] == "schedule_changed").json()["state"] == "queued"
    problem(do(client, schedule, "run"), 409, "setup_changed")  # the page was older
    held = one(client)
    assert (held["state"], held["changed"]) == ("paused", ["notes"])
    assert done(client, held, "run")["last_run"]["delivery"]["delivery_id"] == request["delivery_id"]
    ended(client, request)
    assert len(sent(client)) == 1 and one(client)["changed"] == [] and one(client)["state"] == "paused"


def test_a_held_run_can_be_taken_back_or_enabled_with_its_schedule(clocked):
    client, _, _, _ = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = add(client)
    done(client, schedule, "run")
    add_note(client, "Another note.")
    assert done(client, one(client), "pause")["changed"] == []
    assert [(c["state"], c["reason"]) for c in sent(client)] == [("cancelled", "schedule_stopped")]
    done(client, one(client), "run")
    add_note(client, "One more note.")
    done(client, one(client), "enable")
    resume(client)
    ended(client, sent(client)[0])
    assert len(sent(client)) == 2


def test_a_held_run_for_the_lead_before_becomes_a_new_request(clocked):
    client, _, _, _ = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    done(client, add(client), "run")
    mutate(client, "PUT", P + "/lead", dict(agent_id="codex"))
    assert one(client)["changed"] == ["lead"]
    done(client, one(client), "run")
    assert [(c["agent_id"], c["state"] == "cancelled") for c in sent(client)] == [("codex", False), ("fable", True)]


def test_an_unchanged_run_starts_once_also_after_another_change_of_the_settings(clocked):
    client, _, _, _ = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    request = done(client, add(client), "run")["last_run"]["delivery"]
    problem(do(client, one(client), "run"), 409, "already_waiting")
    save(client, client.get("/api/v1" + P).json(), lambda c: c["project"].update(name="Another name"))
    resume(client)
    assert ended(client, request)["run_id"] and len(sent(client)) == 1


def test_what_0_2_0_approved_waits_for_the_owner_once(clocked):
    client, app, _, clock = clocked
    schedule, store = done(client, add(client), "enable"), app.state.store
    key = f"mas-self:{schedule['schedule_id']}"
    saved = store.get("schedule", key)
    del saved["approved"]["role_files"]
    store.put("schedule", key, saved)
    assert (one(client)["state"], one(client)["changed"]) == ("changed", ["role_files"])
    assert done(client, one(client), "enable")["state"] == "enabled"


@pytest.mark.parametrize("step", ["pause", "change", "delete"])
def test_pausing_changing_and_deleting_take_a_waiting_request_back(clocked, step):
    client, app, _, clock = clocked
    mutate(client, "POST", f"{P}/agents/fable/stop")
    schedule = done(client, add(client), "enable")
    clock.to(schedule["next_run_at"])
    path = f"{P}/schedules/{schedule['schedule_id']}"
    if step == "pause":
        assert done(client, schedule, "pause")["state"] == "paused"
    elif step == "change":
        response = mutate(client, "PUT", path, dict(PLAN, local_time="10:30", updated_at=schedule["updated_at"]))
        contract_response(response, ONE, "put")
        assert (response.json()["state"], response.json()["local_time"]) == ("paused", "10:30")
        problem(mutate(client, "PUT", path, dict(PLAN, updated_at=schedule["updated_at"])), 409, "revision_conflict")
    else:
        response = mutate(client, "DELETE", path)
        contract_response(response, ONE, "delete")
        assert not listed(client)["items"] and not app.state.store.documents("planned_run")
        problem(mutate(client, "DELETE", path), 404, "not_found")
    (request,) = sent(client)
    assert (request["state"], request["reason"]) == ("cancelled", "schedule_stopped")
    clock.to(datetime.fromisoformat(schedule["next_run_at"]) + 5 * DAY)
    assert len(sent(client)) == 1 and not attention(client)


def test_words_that_stay_the_same_do_not_pause(clocked):
    client = clocked[0]
    schedule = done(client, add(client), "enable")
    same = mutate(client, "PUT", f"{P}/schedules/{schedule['schedule_id']}", dict(PLAN, updated_at=schedule["updated_at"]))
    assert same.json() == schedule


def test_a_time_at_which_nothing_could_be_sent_is_told_with_its_reason(clocked):
    client, app, _, clock = clocked
    schedule = done(client, add(client), "enable")
    status = app.state.runtime.status("mas-self", "fable")
    app.state.store.put("agent_status", "mas-self:fable", dict(status, state="unknown"))
    app.state.store.db.commit()
    assert listed(client)["setup"]["problem"] == "uncertain"
    clock.to(schedule["next_run_at"])
    entries = {e["kind"]: e for e in attention(client)}
    assert set(entries) == {"run_missed", "run_unknown"} and entries["run_missed"]["reason"] == "uncertain"
    problem(do(client, one(client), "run"), 409, "uncertain")
    assert not sent(client)


def test_an_error_of_mas_is_told_and_does_not_end_the_schedule(clocked, monkeypatch):
    client, app, _, clock = clocked
    schedule = done(client, add(client), "enable")

    def broken(*args, **more):
        raise OSError("made up")
    with monkeypatch.context() as patch:
        patch.setattr(app.state.runtime.handoff, "append", broken)
        clock.to(schedule["next_run_at"])
    assert [(e["kind"], e["reason"]) for e in attention(client)] == [("run_missed", "supervisor_error")]
    clock.to(one(client)["next_run_at"])
    assert len(sent(client)) == 1 and not [e for e in attention(client) if e["kind"] == "run_missed"]


def test_a_crash_while_sending_never_sends_twice(still, start, config, monkeypatch):  # noqa: F811
    client, app = start()
    set_up(client, config)
    clock = Clock(app.state.runtime.schedules)
    planned = done(client, add(client), "enable")["next_run_at"]

    class PowerCut(BaseException):
        pass

    def cut(*args):
        raise PowerCut
    monkeypatch.setattr(clock.schedules, "save", cut)
    clock.at = datetime.fromisoformat(planned)
    with pytest.raises(PowerCut):
        clock.schedules.look()
    app.state.store.db.rollback()  # what a process that is gone never stored
    assert not sent(client)

    client, app = start()
    clock = Clock(app.state.runtime.schedules, datetime.fromisoformat(planned) + SECOND)
    clock.schedules.since = clock.at
    clock.to(clock.at)
    assert not sent(client) and [e["kind"] for e in attention(client)] == ["run_missed"]


def test_nothing_is_sent_while_mas_stops(clocked):
    client, app, _, clock = clocked
    schedule = done(client, add(client), "enable")
    app.state.runtime.stopping = True
    clock.to(schedule["next_run_at"])
    assert not sent(client) and one(client)["last_run"] is None  # the next start finds it as missed


def test_a_test_run_leaves_a_new_schedule_paused(clocked):
    client, _, config, clock = clocked
    schedule = add(client, repeats="weekly", weekday=1)
    problem(do(client, dict(schedule, setup_id="another"), "run"), 409, "setup_changed")
    run = done(client, schedule, "run")
    assert (run["state"], run["last_run"]["planned_at"], run["last_run"]["state"]) == ("paused", None, "sent")
    assert datetime.fromisoformat(run["next_run_at"]).weekday() == 0
    request = run["last_run"]["delivery"]
    sign(config, request["thread_ref"]["thread_id"], "Fable", "Nothing to complain about.")
    clock.to(datetime.fromisoformat(run["next_run_at"]) + SECOND)
    assert len(sent(client)) == 1


def test_a_lead_is_needed_that_mas_starts(clocked):
    client, _, _, _ = clocked
    schedule = add(client)
    record = client.get("/api/v1" + P).json()
    save(client, record, lambda c: c["agents"][0].update(launch_mode="manual"))
    assert listed(client)["setup"]["problem"] == "manual_lead"
    problem(do(client, one(client), "enable"), 409, "manual_lead")
    problem(do(client, one(client), "run"), 409, "manual_lead")
    assert one(client)["state"] == schedule["state"] == "paused"


def test_a_lead_that_left_is_one_entry_until_there_is_a_new_one(clocked):
    client, _, _, _ = clocked
    mutate(client, "PUT", P + "/lead", dict(agent_id="codex"))
    done(client, add(client), "enable")

    def leaves(config):
        config["agents"].pop()
        config["logs"][0]["members"].remove("codex")
        config["call_policy"]["allowed_edges"] = []
    save(client, client.get("/api/v1" + P).json(), leaves)
    assert [e["kind"] for e in attention(client)] == ["lead_missing"]
    problem(do(client, one(client), "enable"), 409, "no_lead")
    mutate(client, "PUT", P + "/lead", dict(agent_id="fable"))
    assert [e["kind"] for e in attention(client)] == ["schedule_changed"]


def test_what_a_schedule_must_be(clocked):
    client = clocked[0]
    for wrong in (dict(text=" \n"), dict(text="x" * 65537), dict(repeats="hourly"), dict(repeats="weekly"), dict(weekday=1), dict(repeats="weekly", weekday=8),
                  dict(local_time="24:00"), dict(local_time="9:00"), dict(weekday="1"), dict(more=1)):
        problem(mutate(client, "POST", P + "/schedules", dict(PLAN, **wrong)), 422, "validation_error")
    problem(mutate(client, "POST", P + "/schedules", None), 422, "validation_error")
    first = add(client)
    problem(mutate(client, "POST", f"{P}/schedules/{first['schedule_id']}/pause", dict(setup_id=first["setup_id"])), 422, "validation_error")
    problem(mutate(client, "POST", f"{P}/schedules/{first['schedule_id']}/enable"), 422, "validation_error")
    problem(mutate(client, "POST", f"{P}/schedules/unknown/enable", dict(setup_id="x")), 404, "not_found")
    for _ in range(MOST - 1):
        add(client)
    assert listed(client)["max_schedules"] == MOST
    problem(mutate(client, "POST", P + "/schedules", PLAN), 409, "too_many_schedules")


def test_an_agent_cannot_see_or_change_schedules(clocked):
    client, app, _, _ = clocked
    schedule = add(client)
    for method, path in (("GET", "/schedules"), ("POST", "/schedules"), ("POST", f"/schedules/{schedule['schedule_id']}/run"), ("DELETE", f"/schedules/{schedule['schedule_id']}")):
        with pytest.raises(Problem) as refused:
            app.state.runtime.authorize(dict(project_id="mas-self", agent_id="codex"), method, "/api/v1" + P + path)
        assert refused.value.code == "forbidden"
