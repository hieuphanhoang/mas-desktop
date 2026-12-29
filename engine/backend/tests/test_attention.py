"""The lead of a project, and work that stopped without telling anybody."""
import copy
from pathlib import Path

import pytest

from mas_backend.common import stamp
from mas_backend.runtime import Runtime

from conftest import mutate, write_log
from test_api import contract_response
from test_runtime import A, P, REF, live, poll  # noqa: F401

LEAD = P + "/lead"


def attention(client):
    response = client.get("/api/v1/attention")
    assert response.status_code == 200, response.text
    contract_response(response, "/attention")
    return response.json()["items"]


def dismiss(client, entry):
    response = mutate(client, "POST", f"/attention/{entry['attention_id']}/dismiss")
    assert response.status_code == 200, response.text
    contract_response(response, "/attention/{attention_id}/dismiss", "post")


def thread_file(config, thread_id):
    return next((Path(config["project"]["root"]) / ".handoff/threads").glob(thread_id + "-*.md"))


def sign(config, thread_id, name, text="Done."):
    """What an agent does when it answers in a thread."""
    path = thread_file(config, thread_id)
    path.write_text(path.read_text(encoding="utf-8") + f"\n**[{name}, 2410, 0713]**\n\n{text}\n", encoding="utf-8")


def close(config, thread_id):
    path = thread_file(config, thread_id)
    path.write_text(path.read_text(encoding="utf-8").replace("| **Status** | open |", "| **Status** | closed |"), encoding="utf-8")


def call(client, thread=REF, agent="codex"):
    response = mutate(client, "POST", f"{P}/agents/{agent}/call", {"thread_ref": thread})
    assert response.status_code == 202, response.text
    return response.json()


def ended(client, delivery, state="failed"):
    return poll(client, P + "/calls/" + delivery["delivery_id"], lambda d: d["state"] == state).json()


def running(client, delivery):
    return poll(client, P + "/calls/" + delivery["delivery_id"], lambda d: d["state"] == "running").json()


def test_release_check_one_request_for_the_lead_and_one_alert_for_a_missing_reply(live):  # noqa: F811
    client, app, config = live
    assert [a["id"] for a in config["agents"]] == ["fable", "codex"]  # the reviewer is first in the team
    fallback = client.get("/api/v1" + LEAD)
    contract_response(fallback, "/projects/{project_id}/lead")
    assert fallback.json() == dict(agent_id="fable", name="Fable", chosen=False, problem=None)
    chosen = mutate(client, "PUT", LEAD, {"agent_id": "codex"})
    contract_response(chosen, "/projects/{project_id}/lead", "put")
    assert chosen.json() == client.get("/api/v1" + LEAD).json() == dict(agent_id="codex", name="Codex", chosen=True, problem=None)

    app.state.runtime.delay = 0.25
    busy = call(client)
    running(client, busy)
    text = "Please check the tests.\n\n  Keep *this* spacing, and `these` marks."
    sent = [mutate(client, "POST", f"{P}/agents/{chosen.json()['agent_id']}/message", {"text": text, "log_id": "main"}, key="one-request-key")
            for _ in range(2)]
    assert [s.status_code for s in sent] == [202, 202]
    assert sent[0].json() == sent[1].json()
    request = sent[0].json()
    assert request["state"] == "queued"
    assert request["agent_id"] == "codex"
    sign(config, "AGENT-001", "Codex")  # the work before it ends well
    ended(client, busy, "completed")
    assert text in thread_file(config, request["thread_ref"]["thread_id"]).read_text(encoding="utf-8")

    done = ended(client, request)
    assert done["reason"] == "missing_reply"
    calls = client.get("/api/v1" + P + "/calls").json()["items"]
    assert [c["delivery_id"] for c in calls] == [request["delivery_id"], busy["delivery_id"]]
    found = attention(client)
    assert len(found) == 1
    assert found == attention(client)
    assert (found[0]["kind"], found[0]["agent_name"], found[0]["reason"]) == ("missing_reply", "Codex", "missing_reply")
    assert found[0]["run_id"] == done["run_id"]
    assert found[0]["thread_ref"] == request["thread_ref"]
    assert client.get(f"/api/v1{P}/runs/{found[0]['run_id']}/output").status_code == 200


@pytest.mark.parametrize("solution", ["late reply", "closed", "removed", "newer work"])
def test_a_missing_reply_is_solved(live, solution):  # noqa: F811
    client, app, config = live
    first = ended(client, call(client))
    assert [e["delivery_id"] for e in attention(client)] == [first["delivery_id"]]
    if solution == "late reply":
        sign(config, "AGENT-001", "Codex")
    elif solution == "closed":
        close(config, "AGENT-001")
    elif solution == "removed":
        thread_file(config, "AGENT-001").unlink()
    else:
        app.state.runtime.delay = 0.25
        second = call(client)
        running(client, second)
        assert attention(client) == []
        # It fails too: one entry again, and it is about the newer run.
        done = ended(client, second)
        assert [(e["delivery_id"], e["run_id"]) for e in attention(client)] == [(done["delivery_id"], done["run_id"])]
        return
    assert attention(client) == []


def test_an_answer_that_only_mentions_the_agent_solves_nothing(live):  # noqa: F811
    client, _, config = live
    ended(client, call(client))
    sign(config, "AGENT-001", "Fable", "Codex, are you there?")
    assert [e["kind"] for e in attention(client)] == ["missing_reply"]


def test_a_member_outside_the_thread_counts_too(live):  # noqa: F811
    client, _, config = live
    write_log(config, [("AGENT-001", "open", "Owner", "Codex", "Owner")])
    ended(client, call(client, agent="fable"))
    assert [e["agent_name"] for e in attention(client)] == ["Fable"]
    sign(config, "AGENT-001", "Fable")
    assert attention(client) == []


def test_a_cancelled_retry_takes_nothing_over(live):  # noqa: F811
    client, app, _ = live
    first = ended(client, call(client))
    app.state.runtime.delay = 0.25
    mutate(client, "POST", A + "/stop")
    for running_first in (False, True):
        retry = call(client)
        if running_first:
            mutate(client, "POST", A + "/resume-queue")
            running(client, retry)
        mutate(client, "POST", f"{P}/calls/{retry['delivery_id']}/cancel")
        ended(client, retry, "cancelled")
        assert [e["delivery_id"] for e in attention(client)] == [first["delivery_id"]]


@pytest.mark.parametrize("busy", [False, True])
def test_a_message_that_was_never_sent_waits_although_the_agent_spoke_last(live, busy):  # noqa: F811
    """The Owner is no party of this thread, so its header does not show that a message of theirs waits."""
    client, app, config = live
    app.state.runtime.delay = 0.25
    sign(config, "AGENT-001", "Codex")
    if busy:
        running(client, call(client))
    else:
        mutate(client, "POST", A + "/stop")
    lost = mutate(client, "POST", A + "/message", {"text": "One more thing.", "thread_ref": REF}).json()
    assert lost["thread_ref"] == REF
    if busy:
        sign(config, "AGENT-001", "Codex", "An answer to the call before.")
    record = client.get("/api/v1" + P).json()
    changed = copy.deepcopy(config)
    changed["project"]["name"] = "Renamed"
    app.state.store.save_project(dict(record, config=changed, revision="changed", applied_revision="changed"))
    app.state.store.db.commit()
    mutate(client, "POST", A + "/resume-queue")
    assert ended(client, lost)["reason"] == "revision_conflict"
    assert [(e["kind"], e["delivery_id"], e["run_id"]) for e in attention(client)] == [("run_failed", lost["delivery_id"], None)]
    sign(config, "AGENT-001", "Codex", "This answers it.")
    assert attention(client) == []


def test_cancelled_work_is_no_problem(live):  # noqa: F811
    client, app, _ = live
    app.state.runtime.delay = 0.25
    work = call(client)
    running(client, work)
    mutate(client, "POST", f"{P}/calls/{work['delivery_id']}/cancel")
    ended(client, work, "cancelled")
    assert attention(client) == []


def test_a_sign_in_problem_is_one_entry_and_the_lost_request_stays_visible(live, monkeypatch):  # noqa: F811
    client, app, config = live
    runtime = app.state.runtime
    runtime.delay = 0.25
    busy = call(client)
    running(client, busy)
    lost = mutate(client, "POST", A + "/message", {"text": "First", "log_id": "main"}).json()
    waiting = mutate(client, "POST", A + "/message", {"text": "Second", "log_id": "main"}).json()
    known, broken = runtime.connections.agent, dict(on=True)
    monkeypatch.setattr(runtime.connections, "agent", lambda project_id, agent: dict(
        known(project_id, agent) or {}, problem="Sign in again." if broken["on"] and agent["id"] == "codex" else None))
    sign(config, "AGENT-001", "Codex")
    ended(client, busy, "completed")
    assert ended(client, lost)["reason"] == "connection_problem: Sign in again."

    entry, = attention(client)
    assert (entry["kind"], entry["reason"]) == ("queue_paused", "connection_problem: Sign in again.")
    assert (entry["delivery_id"], entry["run_id"], entry["waiting_count"]) == (lost["delivery_id"], None, 1)

    # Going on solves the pause, but the lost request still has no answer.
    broken["on"] = False
    assert mutate(client, "POST", A + "/resume-queue").status_code == 200
    ended(client, waiting)
    kinds = {e["delivery_id"]: (e["kind"], e["run_id"] is None) for e in attention(client)}
    assert kinds == {lost["delivery_id"]: ("run_failed", True), waiting["delivery_id"]: ("missing_reply", False)}


def lose_sign_in(client, app, monkeypatch, more=()):
    """Codex loses its sign-in while a call waits, and more messages behind it. Returns the lost call, the others and
    the function that signs in again."""
    runtime, broken = app.state.runtime, [True]
    mutate(client, "POST", A + "/stop")
    lost = call(client)
    others = [mutate(client, "POST", A + "/message", {"text": text, "log_id": "main"}).json() for text in more]
    known = runtime.connections.agent
    monkeypatch.setattr(runtime.connections, "agent", lambda project_id, agent: dict(
        known(project_id, agent) or {}, problem="Sign in again." if broken and agent["id"] == "codex" else None))
    status = runtime.status("mas-self", "codex")  # it was resumed just before the sign-in was lost
    status["queue_paused"] = False
    runtime.save_status("mas-self", status)
    runtime.store.db.commit()
    return ended(client, lost), others, broken.clear


def test_a_pause_by_the_owner_does_not_bring_back_an_old_sign_in_problem(live, monkeypatch):  # noqa: F811
    client, app, config = live
    write_log(config, [("AGENT-001", "open", "Fable", "Codex", "Codex"), ("AGENT-002", "open", "Fable", "Codex", "Codex")])
    lost, _, signed_in = lose_sign_in(client, app, monkeypatch)
    signed_in()
    mutate(client, "POST", A + "/resume-queue")
    entry, = attention(client)
    assert (entry["kind"], entry["delivery_id"]) == ("run_failed", lost["delivery_id"])
    dismiss(client, entry)
    mutate(client, "POST", A + "/stop")
    assert attention(client) == []
    call(client, dict(REF, thread_id="AGENT-002"))
    entry, = attention(client)
    assert (entry["kind"], entry["reason"], entry["delivery_id"], entry["waiting_count"]) == ("queue_paused", None, None, 1)


def test_the_queue_still_says_why_it_is_paused_after_the_lost_request_was_answered(live, monkeypatch):  # noqa: F811
    client, app, config = live
    lost, (waiting,), _ = lose_sign_in(client, app, monkeypatch, ["Second"])
    sign(config, "AGENT-001", "Codex", "Answered in its own window.")
    entry, = attention(client)
    assert (entry["kind"], entry["reason"], entry["delivery_id"], entry["waiting_count"]) == ("queue_paused", lost["reason"], None, 1)
    mutate(client, "POST", f"{P}/calls/{waiting['delivery_id']}/cancel")
    assert attention(client) == []


def test_dismissing_a_paused_queue_covers_its_lost_request_but_not_new_work(live, monkeypatch):  # noqa: F811
    client, app, config = live
    lost, _, signed_in = lose_sign_in(client, app, monkeypatch)
    entry, = attention(client)
    assert (entry["kind"], entry["waiting_count"]) == ("queue_paused", 0)
    dismiss(client, entry)
    assert attention(client) == []

    signed_in()
    new = mutate(client, "POST", A + "/message", {"text": "New", "log_id": "main"}).json()
    entry, = attention(client)
    assert (entry["kind"], entry["waiting_count"], entry["delivery_id"]) == ("queue_paused", 1, lost["delivery_id"])
    dismiss(client, entry)
    mutate(client, "POST", A + "/resume-queue")
    done = ended(client, new)
    assert [e["delivery_id"] for e in attention(client)] == [done["delivery_id"]]


def test_a_queue_that_the_owner_paused_counts_when_work_waits(live):  # noqa: F811
    client, _, _ = live
    mutate(client, "POST", A + "/stop")
    assert attention(client) == []
    first = call(client)
    entry, = attention(client)
    assert (entry["kind"], entry["reason"], entry["waiting_count"], entry["run_id"]) == ("queue_paused", None, 1, None)
    assert entry["since"] == first["created_at"]
    mutate(client, "POST", A + "/resume-queue")
    assert "queue_paused" not in [e["kind"] for e in attention(client)]


def test_a_run_with_an_unknown_result_is_one_entry_until_the_owner_decides(live):  # noqa: F811
    client, app, _ = live
    store = app.state.store
    mutate(client, "POST", A + "/stop")
    first = call(client)
    call(client)
    store.put("run", "run-1", dict(run_id="run-1", delivery_id=first["delivery_id"], agent_id="codex", session_generation=1,
                                   state="running", started_at=stamp(), finished_at=None, exit_code=None))
    first.update(state="running", process_outcome="running", run_id="run-1")
    store.put("delivery", first["delivery_id"], first)
    store.db.commit()
    Runtime(store, app.state.logs, app.state.runtime.handoff, {}, fake=True)  # what a restart does
    entry, = attention(client)
    assert (entry["kind"], entry["reason"], entry["run_id"], entry["waiting_count"]) == ("run_unknown", "service_restarted", "run-1", 1)
    assert mutate(client, "POST", A + "/resume-queue", {"confirm_stopped": True}).status_code == 200
    assert not {"run_unknown", "run_failed"} & {e["kind"] for e in attention(client)}


def test_a_log_that_cannot_be_read(live):  # noqa: F811
    client, _, config = live
    log = Path(config["project"]["root"]) / ".handoff"
    assert attention(client) == []
    (log / "threads").rename(log / "away")
    entry, = attention(client)
    assert (entry["kind"], entry["log_id"], entry["project_name"]) == ("log_unavailable", "main", "Multi-agents system")
    dismiss(client, entry)
    assert attention(client) == []
    (log / "away").rename(log / "threads")
    assert attention(client) == []
    (log / "INDEX.md").unlink()  # the same log again, later: a new problem
    assert [e["kind"] for e in attention(client)] == ["log_unavailable"]


def test_a_project_that_was_never_applied_has_no_log_to_miss(client, registered):
    assert attention(client) == []


def without(config, agent_id):
    value = copy.deepcopy(config)
    value["agents"] = [a for a in value["agents"] if a["id"] != agent_id]
    value["logs"][0]["members"] = [m for m in value["logs"][0]["members"] if m != agent_id]
    value["call_policy"]["allowed_edges"] = []
    return value


def test_a_lead_that_left_the_team_is_asked_for_again(live):  # noqa: F811
    client, app, config = live
    before = client.get("/api/v1" + P).json()["revision"]
    mutate(client, "PUT", LEAD, {"agent_id": "codex"})
    assert client.get("/api/v1" + P).json()["revision"] == before  # queued work stays valid
    assert mutate(client, "PUT", P, without(config, "codex"), before).status_code == 200
    lead = client.get("/api/v1" + LEAD).json()
    assert lead == dict(agent_id=None, name=None, chosen=True, problem="Codex is no longer in this team. Choose a new lead.")
    entry, = attention(client)
    assert (entry["kind"], entry["reason"], entry["agent_id"]) == ("lead_missing", lead["problem"], None)
    assert mutate(client, "PUT", LEAD, {"agent_id": "fable"}).json()["name"] == "Fable"
    assert attention(client) == []


def test_waiting_work_of_a_removed_agent_ends_and_is_shown(live):  # noqa: F811
    """Nobody could resume its queue any more."""
    client, _, config = live
    mutate(client, "POST", A + "/stop")
    work = call(client)
    before = client.get("/api/v1" + P).json()["revision"]
    assert mutate(client, "PUT", P, without(config, "codex"), before).status_code == 200
    assert ended(client, work)["reason"] == "not_found"
    entry, = attention(client)
    assert (entry["kind"], entry["agent_id"], entry["reason"], entry["thread_ref"]) == ("run_failed", "codex", "not_found", REF)


def test_a_long_list_that_is_asked_for_often_fills_no_space(live):  # noqa: F811
    client, app, _ = live
    store = app.state.store
    store.put("page", "old", dict(scope="gone", items=[], expires_at="2025-01-01T00:00:00Z"))
    base = ended(client, call(client))
    for n in range(4):
        store.put("delivery", f"help-{n}", dict(base, delivery_id=f"help-{n}", agent_id="helper", thread_ref=None))
        store.put("delivery_input", f"help-{n}", dict(data=dict(brief=dict(folder_id="root", path=f"{n}.md")), cancel=False, pending=[]))
    store.db.commit()
    pages = [client.get("/api/v1/attention?limit=2").json() for _ in range(5)]
    assert all(p == pages[0] for p in pages)
    assert len(store.documents("page")) == 1
    rest = client.get("/api/v1/attention", params=dict(limit=3, cursor=pages[0]["next_cursor"])).json()
    assert rest["next_cursor"] is None
    assert len({e["attention_id"] for e in pages[0]["items"] + rest["items"]}) == 5


def test_only_a_member_with_a_log_can_lead(live):  # noqa: F811
    client, app, _ = live
    record = app.state.store.project("mas-self")
    helper = dict(copy.deepcopy(record["config"]["agents"][1]), id="helper", name="Helper", log_duty="helper", sponsor_agent_id="codex", log_ids=[])
    record["config"]["agents"].insert(0, helper)
    app.state.store.save_project(record)
    app.state.store.db.commit()
    assert client.get("/api/v1" + LEAD).json()["agent_id"] == "fable"
    for wrong in ("helper", "nobody"):
        assert mutate(client, "PUT", LEAD, {"agent_id": wrong}).json()["code"] == "invalid_lead"
    for wrong in ({}, {"agent_id": 1}, {"agent_id": "codex", "more": 1}, None):
        assert mutate(client, "PUT", LEAD, wrong).json()["code"] == "validation_error"
    mutate(client, "PUT", LEAD, {"agent_id": "codex"})
    assert mutate(client, "PUT", LEAD, {"agent_id": None}).json() == dict(agent_id="fable", name="Fable", chosen=False, problem=None)
    assert client.get("/api/v1/projects/unknown/lead").status_code == 404


def test_work_from_before_the_update(live):  # noqa: F811
    """0.1.2 left failed work of any age. Only what still waits for an answer counts."""
    client, app, config = live
    write_log(config, [("AGENT-001", "open", "Fable", "Codex", "Fable"), ("AGENT-002", "closed", "Fable", "Codex", "Fable"),
                       ("AGENT-003", "open", "Fable", "Codex", "Codex"), ("AGENT-004", "open", "Fable", "Codex", "Fable")])
    base = call(client)
    ended(client, base)
    for n, more in enumerate((dict(), dict(), dict(), dict(agent_id="gone"))):
        thread = dict(REF, thread_id=f"AGENT-00{n + 1}")
        old = dict(base, delivery_id=f"old-{n}", thread_ref=thread, state="failed", reason="revision_conflict", run_id=None,
                   created_at=f"2025-10-01T00:00:0{n}Z", updated_at=f"2025-10-01T00:00:0{n}Z", **more)
        app.state.store.put("delivery", old["delivery_id"], old)
        app.state.store.put("delivery_input", old["delivery_id"], dict(data=dict(thread_ref=thread), cancel=False, pending=[]))
    app.state.store.db.commit()
    # 1 was taken over by newer work, 2 is closed, 3 was answered. The agent of 4 left the team, so its thread still waits.
    assert [(e["delivery_id"], e["agent_name"]) for e in attention(client)] == [(base["delivery_id"], "Codex"), ("old-3", "gone")]


def test_a_failed_helper_counts_until_the_same_brief_works(live):  # noqa: F811
    client, app, _ = live
    base = ended(client, call(client))
    store = app.state.store
    for n, (state, brief) in enumerate((("failed", "a.md"), ("failed", "b.md"), ("completed", "a.md"))):
        store.put("delivery", f"help-{n}", dict(base, delivery_id=f"help-{n}", agent_id="helper", thread_ref=None, state=state, reason="process_failed",
                                               created_at=f"2025-10-01T00:00:0{n}Z", updated_at=f"2025-10-01T00:00:0{n}Z"))
        store.put("delivery_input", f"help-{n}", dict(data=dict(brief=dict(folder_id="root", path=brief)), cancel=False, pending=[]))
    store.db.commit()
    assert [(e["delivery_id"], e["kind"]) for e in attention(client)] == [(base["delivery_id"], "missing_reply"), ("help-1", "run_failed")]


def test_a_dismissed_entry_is_gone_only_for_its_own_problem(live):  # noqa: F811
    client, app, _ = live
    ended(client, call(client))
    entry, = attention(client)
    dismiss(client, entry)
    assert attention(client) == []
    again = mutate(client, "POST", f"/attention/{entry['attention_id']}/dismiss")
    assert again.status_code == 200
    assert mutate(client, "POST", "/attention/unknown/dismiss").json()["code"] == "not_found"
    newer = ended(client, call(client))
    assert [e["delivery_id"] for e in attention(client)] == [newer["delivery_id"]]
    assert app.state.store.documents("attention_dismissed") == []  # solved problems leave nothing behind


def test_agents_cannot_read_or_change_any_of_it(live):  # noqa: F811
    client, app, _ = live
    app.state.runtime.delay = 0.8
    run = running(client, call(client))
    secret = app.state.runtime.issue_credential("mas-self", "codex", run["run_id"])
    app.state.store.db.commit()
    headers = {"Authorization": "Bearer " + secret, "Idempotency-Key": "agent-key-1"}
    assert client.get("/api/v1/attention", headers=headers).status_code == 403
    assert client.get("/api/v1" + LEAD, headers=headers).status_code == 403
    assert client.put("/api/v1" + LEAD, json={"agent_id": "codex"}, headers=headers).status_code == 403
    assert client.post("/api/v1/attention/x/dismiss", headers=headers).status_code == 403
