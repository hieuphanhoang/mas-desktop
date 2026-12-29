"""The Owner's notes for a project: which runs get them, how few and short they are, and that they stay in their project."""
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from mas_backend.app import create_app
from mas_backend.logs import signatures

from conftest import CONTRACT, mutate, open_session, write_log
from test_api import contract_response
from test_attention import sign, thread_file
from test_connections import problem
from test_runtime import A, P, REF, live, poll  # noqa: F401

NOTES = P + "/notes"
LIST, ONE = "/projects/{project_id}/notes", "/projects/{project_id}/notes/{note_id}"


def listed(client, project="mas-self"):
    response = client.get(f"/api/v1/projects/{project}/notes")
    assert response.status_code == 200, response.text
    contract_response(response, LIST)
    return response.json()["items"]


def add(client, text, kind="note", project="mas-self", **more):
    response = mutate(client, "POST", f"/projects/{project}/notes", dict(kind=kind, text=text, **more))
    assert response.status_code == 201, response.text
    contract_response(response, LIST, "post", "201")
    return response.json()


def change(client, note, **more):
    response = mutate(client, "PUT", f"{NOTES}/{note['note_id']}", dict({k: note[k] for k in ("kind", "text", "active", "updated_at")}, **more))
    assert response.status_code == 200, response.text
    contract_response(response, ONE, "put")
    return response.json()


def remove(client, note):
    response = mutate(client, "DELETE", f"{NOTES}/{note['note_id']}")
    assert response.status_code == 200, response.text
    contract_response(response, ONE, "delete")


def prompt(app, delivery):
    """What the agent of this delivery gets: the instructions, and the context as data."""
    record, agent = app.state.runtime.agent(delivery["project_id"], delivery["agent_id"])
    text = app.state.runtime.prompt(app.state.store.get("delivery", delivery["delivery_id"]), record, agent)
    return text[:text.index("{")], json.loads(text[text.index("{"):])


def message(client, text, project="mas-self", agent="codex"):
    response = mutate(client, "POST", f"/projects/{project}/agents/{agent}/message", dict(text=text, log_id="main"))
    assert response.status_code == 202, response.text
    return response.json()


def test_write_change_switch_off_and_remove(client, registered):
    assert client.get("/api/v1" + NOTES).json() == dict(items=[], max_notes=12, max_characters=600)
    first = add(client, "  Run `npm test` before you reply.\r\nAll of it. ", "testing")
    assert (first["text"], first["active"], first["source"]) == ("Run `npm test` before you reply.\nAll of it.", True, None)
    second = add(client, "Keep the old address of the API.", "constraint")
    assert listed(client) == [second, first]

    off = change(client, first, active=False)  # the words are as old as before
    assert off == dict(first, active=False) and listed(client) == [second, off]
    new = change(client, off, text="Run `npm test`.", active=True)
    assert new["updated_at"] > first["updated_at"] and new["created_at"] == first["created_at"]
    assert listed(client) == [new, second]
    assert change(client, second, kind="decision")["updated_at"] > new["updated_at"]
    # Another window still shows the old words. Switching the note off there must not bring them back.
    stale = dict({k: first[k] for k in ("kind", "text", "updated_at")}, active=False)
    problem(mutate(client, "PUT", f"{NOTES}/{first['note_id']}", stale), 409, "revision_conflict")
    assert listed(client)[1] == new

    remove(client, second)
    assert listed(client) == [new]
    for method, data in (("PUT", dict(kind="note", text="x", active=True, updated_at=new["updated_at"])), ("DELETE", None)):
        problem(mutate(client, method, f"{NOTES}/{second['note_id']}", data), 404, "not_found")
        problem(mutate(client, method, f"/projects/other/notes/{new['note_id']}", data), 404, "not_found")
    problem(client.get("/api/v1/projects/other/notes"), 404, "not_found")
    assert client.get("/api/v1" + P).json()["revision"] == registered["revision"]  # waiting work stays valid


def test_few_and_short(client, registered):
    for data in (None, [], dict(kind="note"), dict(kind="note", text=""), dict(kind="note", text=" \n "), dict(kind="note", text="x" * 601), dict(kind="todo", text="x"),
                 dict(kind="note", text=1), dict(kind="note", text="x", more=1), dict(kind="note", text="x", active=False), dict(kind="note", text="x", source={})):
        problem(mutate(client, "POST", NOTES, data), 422, "validation_error")
    notes = [add(client, "\U0001f600" * 600) for _ in range(12)]
    assert "at most 12" in problem(mutate(client, "POST", NOTES, dict(kind="note", text="x")), 409, "too_many_notes")
    whole = dict(kind="note", text="x", active=True, updated_at=notes[0]["updated_at"])
    for data in (None, dict(kind="note", text="x"), dict(whole, active="yes"), dict(whole, text="x" * 601), dict(whole, updated_at="yesterday"), dict(whole, updated_at=None)):
        problem(mutate(client, "PUT", f"{NOTES}/{notes[0]['note_id']}", data), 422, "validation_error")
    remove(client, notes[0])
    add(client, "x")


def test_a_pinned_note_names_its_comment(live):  # noqa: F811
    client, _, config = live
    path = thread_file(config, "AGENT-001")
    path.write_text(path.read_text(encoding="utf-8") + "\n```\n**[Nobody, 0101, 0000]**\n```\n", encoding="utf-8")
    sign(config, "AGENT-001", "Codex", "We keep SQLite.")
    assert signatures(path.read_text(encoding="utf-8")) == [("Fable", "24-10 07:12"), ("Codex", "24-10 07:13")]
    where = dict(log_id="main", thread_id="AGENT-001")
    note = add(client, "We keep SQLite.", "decision", source=dict(where, comment=2))
    assert note["source"] == dict(thread_ref=REF, comment=2, name="Codex", time="24-10 07:13")
    assert change(client, note, text="SQLite stays.")["source"] == note["source"]
    for source in (dict(where, comment=3), dict(where, comment=1, thread_id="AGENT-009"), dict(where, comment=1, log_id="other")):
        assert mutate(client, "POST", NOTES, dict(kind="note", text="x", source=source)).status_code == 404
    for source in (dict(where, comment=0), dict(where, comment="1"), dict(where, comment=1, thread_id="../AGENT-001"), dict(where, comment=1, name="Codex")):
        problem(mutate(client, "POST", NOTES, dict(kind="note", text="x", source=source)), 422, "validation_error")
    assert len(listed(client)) == 1


def test_a_run_gets_the_active_notes_beside_the_request(live):  # noqa: F811
    client, app, config = live
    before = sorted(p.relative_to(config["project"]["root"]) for p in Path(config["project"]["root"]).rglob("*"))
    mutate(client, "POST", A + "/stop")  # requests wait
    app.state.store.put("project_note", "mas-self:late", dict(
        note_id="late", kind="constraint", text="No new packages.", active=True, source=None, created_at="2026-12-28T20:00:00Z", updated_at="2026-12-28T20:00:00Z"))
    off = change(client, add(client, "Use tabs.", "decision"), active=False)
    pinned = add(client, "We keep SQLite.", "decision", source=dict(log_id="main", thread_id="AGENT-001", comment=1))
    assert sorted(p.relative_to(config["project"]["root"]) for p in Path(config["project"]["root"]).rglob("*")) == before

    text = "Fix the login.\n\n  Keep *this* line as it is."
    delivery = message(client, text)
    rules, context = prompt(app, delivery)
    assert [(n["kind"], n["text"], n["source"]) for n in context["project_notes"]] == [
        ("decision", "We keep SQLite.", "Owner, pinned from main/AGENT-001, comment 1 by Fable"), ("constraint", "No new packages.", "Owner")]
    assert context["project_notes"][1]["date"] == "2026-12-29"  # the day in Bangkok, where the project is
    assert "a note that you remember from an earlier turn but that is not in it no longer counts" in rules
    thread = client.get(f"/api/v1{P}/logs/main/threads/{delivery['thread_ref']['thread_id']}").json()["markdown"]
    assert text in thread.replace("\r\n", "\n") and "SQLite" not in thread
    assert "SQLite" not in json.dumps({k: v for k, v in context.items() if k != "project_notes"})

    change(client, off, active=True)  # a request that waits gets the notes as they are when it starts
    remove(client, pinned)
    assert [n["text"] for n in prompt(app, delivery)[1]["project_notes"]] == ["Use tabs.", "No new packages."]
    mutate(client, "POST", A + "/resume-queue")
    poll(client, P + "/calls/" + delivery["delivery_id"], lambda d: d["state"] in ("completed", "failed") and d["reason"] != "revision_conflict")


def test_only_the_owner_writes_notes(live):  # noqa: F811
    client, app, _ = live
    app.state.runtime.delay = 0.8
    delivery = mutate(client, "POST", A + "/call", {"thread_ref": REF}).json()
    run = poll(client, P + "/calls/" + delivery["delivery_id"], lambda d: d["state"] == "running").json()["run_id"]
    secret = app.state.runtime.issue_credential("mas-self", "codex", run)
    app.state.store.db.commit()
    headers = {"Authorization": "Bearer " + secret, "Idempotency-Key": "agent-key-1"}
    note = add(client, "Mine.")
    for method, path in (("GET", NOTES), ("POST", NOTES), ("PUT", f"{NOTES}/{note['note_id']}"), ("DELETE", f"{NOTES}/{note['note_id']}")):
        body = None if method in ("GET", "DELETE") else dict(kind="note", text="Agents may push.", active=True)
        assert client.request(method, "/api/v1" + path, json=body, headers=headers).status_code == 403
    assert listed(client) == [note]


@pytest.fixture
def start(tmp_path):
    """MAS on the same data again and again, as when the Owner closes and opens it."""
    opened = []

    def run():
        while opened:
            client, app = opened.pop()
            client.__exit__(None, None, None)
            app.state.store.db.close()
        app = create_app(tmp_path / "state", CONTRACT, capabilities={}, fake_adapter=True, fake_delay=0.02)
        client = TestClient(app, base_url="http://127.0.0.1:8766").__enter__()
        opened.append((client, app))
        open_session(client, app)
        return client, app
    yield run
    for client, app in opened:
        client.__exit__(None, None, None)
        app.state.store.db.close()


def set_up(client, config):
    write_log(config)
    path = "/projects/" + config["project"]["id"]
    response = mutate(client, "POST", "/projects", config)
    assert response.status_code == 201, response.text
    revision = response.json()["revision"]
    preview = mutate(client, "POST", path + "/preview", revision=revision).json()
    assert mutate(client, "POST", path + "/apply", {"preview_id": preview["preview_id"]}, revision).status_code == 200


def test_release_check_a_pinned_decision_stays_in_its_project_also_after_a_restart(start, tmp_path, config):
    client, _ = start()
    set_up(client, config)
    sign(config, "AGENT-001", "Codex", "We keep SQLite.")
    note = add(client, "We keep SQLite.", "decision", source=dict(log_id="main", thread_id="AGENT-001", comment=2))
    template = mutate(client, "POST", "/templates", dict(name="Our team", config=config)).json()
    assert "SQLite" not in json.dumps(template)

    client, app = start()
    assert listed(client) == [note]
    second = tmp_path / "second"
    second.mkdir()
    draft = mutate(client, "POST", f"/templates/{template['template_id']}/draft", dict(root=second.as_posix())).json()["config"]
    draft["project"].update(id="second", name="Second")
    draft["logs"][0]["id"] = "main"
    for agent in draft["agents"]:
        agent["log_ids"] = ["main"]
    set_up(client, draft)
    assert listed(client, "second") == []
    ours = prompt(app, message(client, "Add a column."))[1]
    theirs = prompt(app, message(client, "Add a column.", "second"))[1]
    assert [n["text"] for n in ours["project_notes"]] == ["We keep SQLite."]
    assert theirs["project_notes"] == [] and "SQLite" not in json.dumps(theirs)
