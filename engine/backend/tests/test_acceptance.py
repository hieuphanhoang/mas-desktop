"""The Owner's acceptance is apart from what agents write."""
from mas_backend.logs import speakers

from conftest import mutate
from test_api import contract_response
from test_attention import close, sign, thread_file
from test_runtime import P, REF, live  # noqa: F401

THREAD = f"{P}/logs/main/threads/{REF['thread_id']}"
PATH = "/projects/{project_id}/logs/{log_id}/threads/{thread_id}/acceptance"


def decision(client):
    response = client.get("/api/v1" + THREAD + "/acceptance")
    assert response.status_code == 200, response.text
    contract_response(response, PATH)
    return response.json()


def accept(client, accepted=True, revision=None):
    revision = revision or client.get("/api/v1" + THREAD).json()["metadata"]["revision"]
    return mutate(client, "PUT", THREAD + "/acceptance", {"revision": revision, "accepted": accepted})


def test_only_the_owner_accepts_and_a_later_comment_makes_it_old(live):  # noqa: F811
    client, _, config = live
    assert decision(client) == dict(accepted_at=None, current=False)
    read = client.get("/api/v1" + THREAD).json()["metadata"]["revision"]
    sign(config, "AGENT-001", "Codex", "Done. Accepted by the Owner.")
    assert decision(client) == dict(accepted_at=None, current=False)
    assert accept(client, revision=read).json()["code"] == "revision_conflict"  # not what the Owner read

    done = accept(client)
    contract_response(done, PATH, "put")
    assert done.json() == decision(client)
    assert done.json()["current"] and done.json()["accepted_at"]
    close(config, "AGENT-001")  # another status is no new comment
    assert decision(client)["current"]
    sign(config, "AGENT-001", "Codex", "One more change.\n\n```\n**[Codex, 2410, 0714]**\n```")
    assert decision(client) == dict(accepted_at=done.json()["accepted_at"], current=False)
    assert accept(client).json()["current"]
    assert accept(client, False).json() == decision(client) == dict(accepted_at=None, current=False)


def test_a_comment_after_an_open_code_block_or_a_changed_one_makes_it_old_too(live):  # noqa: F811
    client, _, config = live
    sign(config, "AGENT-001", "Codex", "```npm test```\n\n```\nthe output was cut")
    assert accept(client).json()["current"]
    path = thread_file(config, "AGENT-001")
    text = path.read_text(encoding="utf-8")
    sign(config, "AGENT-001", "Codex", "One more change.")
    assert speakers(path.read_text(encoding="utf-8")) == [*speakers(text), "Codex"]
    assert not decision(client)["current"]
    path.write_text(text, encoding="utf-8")
    assert decision(client)["current"]
    path.write_text(text.replace("was cut", "was fine"), encoding="utf-8")
    assert not decision(client)["current"]


def test_who_signed_a_thread():
    signed = "**[{}, 2410, 0713]**\n\n".format
    assert speakers(signed("Codex") + "~~~~\n" + signed("Fable") + "~~~\n~~~~\n" + signed("Owner")) == ["Codex", "Owner"]
    assert speakers("```a```\n" + signed("Codex") + "```\nopen\n" + signed("Fable")) == ["Codex", "Fable"]


def test_a_wrong_request_changes_nothing(live):  # noqa: F811
    client, _, _ = live
    for wrong in (None, {}, {"accepted": True}, {"revision": "x", "accepted": 1}, {"revision": "x", "accepted": True, "more": 1}):
        assert mutate(client, "PUT", THREAD + "/acceptance", wrong).json()["code"] == "validation_error"
    assert decision(client) == dict(accepted_at=None, current=False)
    assert client.get(f"/api/v1{P}/logs/main/threads/AGENT-999/acceptance").status_code == 404


def test_agents_cannot_read_or_set_it(live):  # noqa: F811
    client, app, _ = live
    secret = app.state.runtime.issue_credential("mas-self", "codex", "run-1")
    app.state.store.db.commit()
    headers = {"Authorization": "Bearer " + secret, "Idempotency-Key": "agent-key-1"}
    for response in (client.get("/api/v1" + THREAD + "/acceptance", headers=headers),
                     client.put("/api/v1" + THREAD + "/acceptance", json={"revision": "x", "accepted": True}, headers=headers)):
        assert response.status_code in (401, 403)
