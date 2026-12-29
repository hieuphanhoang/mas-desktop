"""Chats through the HTTP service: with keys against a local stub, with fake CLIs, and simulated."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time

import pytest
from fastapi.testclient import TestClient

from mas_backend import chats, vendor_http
from mas_backend.app import create_app
from mas_backend.chats import title_of
from conftest import CONTRACT, mutate, open_session
from test_adapters import fake, real_runtime  # noqa: F401
from test_api import contract_response
from test_closed_runs import started
from vendor_stub import Turn, VendorStub

BASE = "/projects/mas-self/folders/root/chats"
ROUTE = "/projects/{project_id}/folders/{folder_id}/chats"


@pytest.fixture
def stub(monkeypatch):
    monkeypatch.setattr(vendor_http, "PAUSES", (0.01, 0.01))
    with VendorStub() as value:
        yield value


def connect(client, stub, name="Local", **more):
    created = mutate(client, "POST", "/connections", dict(name=name, provider="openai_compatible", base_url=stub.address + "/v1", **more))
    assert created.status_code == 201, created.text
    return created.json()["connection_id"]


@pytest.fixture
def key_chat(client, registered, config, stub):
    Path(config["project"]["root"], "main.c").write_bytes(b"int main(void);\n")
    return new_chat(client, connect(client, stub))


def new_chat(client, connection_id):
    created = mutate(client, "POST", BASE, dict(connection_id=connection_id, model="local-stub:latest"))
    assert created.status_code == 201, created.text
    contract_response(created, ROUTE, "post", "201")
    return BASE + "/" + created.json()["chat_id"]


def send(client, chat, text="What is it?", **more):
    sent = mutate(client, "POST", chat + "/messages", dict(text=text, **more))
    assert sent.status_code == 202, sent.text
    contract_response(sent, ROUTE + "/{chat_id}/messages", "post", "202")
    new = sent.json()["answer"]
    assert new["state"] == "running" and new["reason"] is None and new["version"] < 100, new  # not taken for an interrupted one
    return chat + "/messages/" + sent.json()["answer"]["message_id"]


def follow(client, answer, until=lambda message: message["state"] != "running"):
    """Ask as the page does, always for something newer."""
    versions, after, end = [], 0, time.monotonic() + 15
    while time.monotonic() < end:
        reply = client.get("/api/v1" + answer, params=dict(after=after))
        contract_response(reply, ROUTE + "/{chat_id}/messages/{message_id}")
        message = reply.json()
        versions.append(message)
        if until(message):
            return message, versions
        after = message["version"]
    pytest.fail(f"No end: {message}")


def ask(client, chat, text="What is it?", **more):
    return follow(client, send(client, chat, text, **more))[0]


def refusal(response, status, code):
    assert (response.status_code, response.json()["code"]) == (status, code), response.text


def test_a_whole_chat(client, key_chat, stub):
    empty = client.get("/api/v1" + key_chat)
    contract_response(empty, ROUTE + "/{chat_id}")
    document = empty.json()
    assert document["messages"] == [] and document["chat"]["title"] == "New chat" and document["chat"]["state"] == "idle"
    stub.answers = [Turn("I look.", calls=[("read_file", dict(path="main.c", first_line=1, last_line=0))]), Turn("It is ", "main.c:1."), Turn("Yes.")]
    text = "What is in\nthe file?\n\nmain.c\n\U0001f680int main(void);"
    start = len("What is in\nthe file?\n\n")
    part = dict(path="main.c", first_line=None, last_line=None, start=start, end=start + len("main.c\n\U0001f680int main(void);") + 1)
    answer = ask(client, key_chat, text, attachments=[part])
    assert answer["text"] == "I look.\n\nIt is main.c:1." and answer["state"] == "done" and answer["reason"] is None and answer["finished_at"]
    assert answer["login"] == "no key" and answer["connection"]["name"] == "Local" and answer["usage"] == dict(input_tokens=200, cached_input_tokens=None, output_tokens=40, charge=None)
    assert answer["steps"] == [dict(kind="read", label="main.c, lines 1-1", state="done")]
    ask(client, key_chat, "Sure?")
    document = client.get("/api/v1" + key_chat).json()
    assert [message["role"] for message in document["messages"]] == ["question", "answer"] * 2 and document["messages"][0]["text"] == text
    assert document["messages"][0]["attachments"] == [part] and document["chat"]["message_count"] == 4
    assert document["chat"]["title"] == "What is in the file?"
    system, *turns = stub.asked()[-1]["messages"]
    assert system["content"] == document["instructions"] and "main.c:42" in system["content"]
    assert [turn["content"] for turn in turns] == [text, answer["text"], "Sure?"]
    listed = client.get("/api/v1" + BASE)
    contract_response(listed, ROUTE)
    assert [chat["message_count"] for chat in listed.json()["items"]] == [4]


def test_the_model_reads_only_if_the_owner_allows_it(client, key_chat, stub):
    changed = mutate(client, "PUT", key_chat, dict(read_files=False))
    contract_response(changed, ROUTE + "/{chat_id}", "put")
    ask(client, key_chat)
    assert "tools" not in stub.asked()[0] and "cannot open its files" in client.get("/api/v1" + key_chat).json()["instructions"]
    mutate(client, "PUT", key_chat, dict(read_files=True))
    ask(client, key_chat)
    assert "tools" in stub.asked()[1]


def test_pages_see_growing_versions_at_a_calm_pace(client, key_chat, stub):
    hold = threading.Event()
    stub.answers = [Turn(*["word "] * 300, hold=hold)]
    answer = send(client, key_chat)
    with ThreadPoolExecutor(2) as pool:
        pages = [pool.submit(follow, client, answer) for _ in range(2)]
        time.sleep(0.8)
        assert client.get("/api/v1" + key_chat).json()["chat"]["state"] == "answering"
        waiting = client.get("/api/v1" + answer).json()
        assert waiting["state"] == "running" and waiting["text"].startswith("word word")
        hold.set()
        results = [page.result() for page in pages]
    for last, versions in results:
        assert last["text"] == ("word " * 300).strip() and last["state"] == "done"
        numbers = [message["version"] for message in versions]
        assert numbers == sorted(set(numbers)) and len(versions) < 14
    texts = {}
    for message in results[0][1] + results[1][1]:
        assert texts.setdefault(message["version"], message["text"]) == message["text"]


def test_a_page_waits_only_so_long(client, key_chat, stub, app, monkeypatch):
    monkeypatch.setattr(chats, "WAIT", 0.6)
    hold = threading.Event()
    stub.answers = [Turn("Half", hold=hold)]
    answer = send(client, key_chat)
    message, _ = follow(client, answer, lambda message: message["text"] == "Half")
    began = time.monotonic()
    same = client.get("/api/v1" + answer, params=dict(after=message["version"] + 5)).json()
    assert same["state"] == "running" and 0.4 < time.monotonic() - began < 2
    monkeypatch.setattr(chats, "WAIT", 20)
    app.state.events.closing = lambda: True  # a leaving server lets nobody wait
    began = time.monotonic()
    client.get("/api/v1" + answer, params=dict(after=99))
    assert time.monotonic() - began < 1
    app.state.events.closing = lambda: False
    hold.set()
    follow(client, answer)


def test_stop_keeps_the_text_and_the_next_question_sees_it(client, key_chat, stub):
    hold = threading.Event()
    stub.answers = [Turn("Half of it", hold=hold), Turn("More.")]
    answer = send(client, key_chat, "Tell me")
    follow(client, answer, lambda message: message["text"])
    for refused in (mutate(client, "POST", key_chat + "/messages", dict(text="Too early")), mutate(client, "DELETE", key_chat), mutate(client, "PUT", key_chat, dict(title="x"))):
        refusal(refused, 409, "chat_busy")
    stopped = mutate(client, "POST", answer + "/stop")
    contract_response(stopped, ROUTE + "/{chat_id}/messages/{message_id}/stop", "post")
    assert stopped.json()["state"] == "stopped" and stopped.json()["text"] == "Half of it" and stopped.json()["reason"] is None
    hold.set()
    again = mutate(client, "POST", answer + "/stop").json()
    assert again == stopped.json() == client.get("/api/v1" + answer).json()
    ask(client, key_chat, "Go on")
    assert [turn["content"] for turn in stub.asked()[-1]["messages"][1:]] == ["Tell me", "Half of it", "Go on"]


def test_a_failure_keeps_the_question_and_a_refused_one_is_left_out(client, key_chat, stub):
    stub.answers = [Turn(status=429, error="credit used up"), Turn("Half", stop="content_filter"), Turn("Fine.")]
    failed = ask(client, key_chat, "First")
    assert failed["state"] == "failed" and failed["reason"]["code"] == "limit_reached" and "credit used up" in failed["reason"]["message"]
    assert ask(client, key_chat, "Bad one")["reason"]["code"] == "refused"
    assert ask(client, key_chat, "Third")["state"] == "done"
    assert [turn["content"] for turn in stub.asked()[-1]["messages"][1:]] == ["First\n\nThird"]


def test_an_empty_answer_is_a_failure(client, key_chat, stub):
    stub.answers = [Turn("  ")]
    assert ask(client, key_chat)["reason"]["code"] == "no_answer"


def test_an_error_of_mas_itself_ends_the_answer(client, key_chat, app, monkeypatch):
    async def broken(*_):
        raise RuntimeError("private detail")
    monkeypatch.setattr(chats, "write_answer", broken)
    failed = ask(client, key_chat)
    assert failed["reason"]["code"] == "internal_error" and "private" not in failed["reason"]["message"] and not app.state.runtime.chats.running


@pytest.mark.parametrize("body", [
    dict(text=""), dict(text=" \n"), dict(text="a", more=1), dict(), [], dict(text=5), dict(text="a", attachments=None), dict(text="half \ud83d"),
    dict(text="abc", attachments=[dict(path="a.c", first_line=1, last_line=1, start=2, end=9)]),
    dict(text="abc", attachments=[dict(path="a.c", first_line=1, last_line=1, start=2, end=1)])])
def test_bad_questions(client, key_chat, body):
    headers = {"Idempotency-Key": "bad-question", "Content-Type": "application/json"}
    refusal(client.post("/api/v1" + key_chat + "/messages", content=json.dumps(body), headers=headers), 422, "validation_error")
    assert client.get("/api/v1" + key_chat).json()["messages"] == []


@pytest.mark.parametrize("body", [dict(), dict(title=None), dict(title="  "), dict(model="-x"), dict(model="a b"), dict(effort="a-b"), dict(read_files="yes"), dict(confirmed=1)])
def test_bad_changes(client, key_chat, body):
    refusal(mutate(client, "PUT", key_chat, body), 422, "validation_error")


def test_unknown_places(client, key_chat):
    for path in (BASE + "/none", BASE.replace("root", "none"), BASE.replace("mas-self", "none"), key_chat + "/messages/none",
                 key_chat.replace("folders/root", "folders/other")):
        assert client.get("/api/v1" + path).status_code == 404, path
    refusal(mutate(client, "POST", BASE, dict(connection_id="opencode", model="a/b")), 422, "unsupported_connection")
    refusal(mutate(client, "POST", BASE, dict(connection_id="none", model="a/b")), 409, "connection_missing")


def test_settings_and_another_connection(client, key_chat, stub):
    changed = mutate(client, "PUT", key_chat, dict(title="  My \n chat ", model="other", effort="low")).json()
    assert (changed["title"], changed["model"], changed["effort"]) == ("My chat", "other", "low")
    ask(client, key_chat, "One")
    assert client.get("/api/v1" + key_chat).json()["chat"]["title"] == "My chat" and stub.asked()[0]["reasoning_effort"] == "low"
    assert mutate(client, "PUT", key_chat, dict(effort=None)).json()["effort"] is None
    other = connect(client, stub, "Second")
    refusal(mutate(client, "PUT", key_chat, dict(connection_id=other)), 409, "confirmation_needed")
    assert mutate(client, "PUT", key_chat, dict(connection_id=other, confirmed=True)).json()["connection"]["name"] == "Second"
    assert mutate(client, "DELETE", "/connections/" + other).status_code == 200
    assert client.get("/api/v1" + key_chat).json()["chat"]["connection"] is None
    refusal(mutate(client, "POST", key_chat + "/messages", dict(text="Two")), 409, "connection_missing")
    first = client.get("/api/v1" + key_chat).json()["messages"][1]
    assert first["connection"]["name"] == "Local"  # what answered stays known


def test_a_key_never_shows_and_a_lost_key_stops_the_question(client, registered, stub, keys, app):
    chat = new_chat(client, connect(client, stub, key="fake-secret-key-9876"))
    answer = ask(client, chat)
    assert answer["login"] == "API key ...9876" and stub.requests[0]["headers"]["authorization"] == "Bearer fake-secret-key-9876"
    keys.saved.clear()
    refusal(mutate(client, "POST", chat + "/messages", dict(text="Two")), 409, "key_missing")
    assert client.get("/api/v1" + chat).json()["chat"]["message_count"] == 2
    assert not any("fake-secret" in row[0] for row in app.state.store.db.execute("SELECT data FROM documents"))


def test_nothing_of_a_deleted_chat_stays(client, key_chat, stub, app):
    key = "the-same-key-again"
    sent = mutate(client, "POST", key_chat + "/messages", dict(text="A very private question"), key=key)
    answer = key_chat + "/messages/" + sent.json()["answer"]["message_id"]
    done, _ = follow(client, answer)
    again = mutate(client, "POST", key_chat + "/messages", dict(text="A very private question"), key=key)
    assert again.status_code == 202 and again.json()["answer"] == done and len(stub.asked()) == 1  # no second question
    deleted = mutate(client, "DELETE", key_chat, key="delete-it-please")
    contract_response(deleted, ROUTE + "/{chat_id}", "delete")
    assert client.get("/api/v1" + key_chat).status_code == client.get("/api/v1" + answer).status_code == 404
    left = " ".join(row[0] for row in app.state.store.db.execute("SELECT data FROM documents UNION ALL SELECT data FROM events"))
    assert "private question" not in left and "Nothing more to say" not in left
    assert mutate(client, "DELETE", key_chat, key="delete-it-please").json()["deleted"] is True
    assert mutate(client, "POST", key_chat + "/messages", dict(text="A very private question"), key=key).status_code == 404


def test_four_answers_at_a_time(client, registered, stub):
    hold, connection = threading.Event(), connect(client, stub)
    stub.answers = [Turn("Half", hold=hold) for _ in range(4)]
    answers = [send(client, new_chat(client, connection), f"Question {i}") for i in range(4)]
    fifth = new_chat(client, connection)
    refused = mutate(client, "POST", fifth + "/messages", dict(text="Too much"))
    refusal(refused, 409, "too_many_answers")
    service = client.get("/api/v1/service")
    contract_response(service, "/service")
    assert [entry["chat_title"] for entry in service.json()["answers"]] == [f"Question {i}" for i in range(4)]
    assert service.json()["answers"][0]["project_name"] == registered["config"]["project"]["name"]
    hold.set()
    for answer in answers:
        follow(client, answer)
    assert client.get("/api/v1/service").json()["answers"] == [] and ask(client, fifth)["state"] == "done"


def test_an_agent_has_no_chat(client, key_chat, app, monkeypatch):
    runtime = app.state.runtime
    monkeypatch.setattr(runtime, "authenticate", lambda secret: dict(project_id="mas-self", agent_id="codex"))
    for method, path in (("GET", BASE), ("GET", key_chat), ("POST", BASE), ("POST", key_chat + "/messages"), ("DELETE", key_chat)):
        reply = client.request(method, "/api/v1" + path, headers={"Authorization": "Bearer x", "Idempotency-Key": "agent-key-1"}, json={})
        assert reply.status_code == 403, path


def test_a_clean_stop_waits_for_the_answer_or_ends_it(client, key_chat, stub, app):
    left, hold = threading.Event(), threading.Event()
    app.state.shutdown = left.set
    stub.answers = [Turn("Half", hold=hold)]
    answer = send(client, key_chat)
    status = mutate(client, "POST", "/service/stop", dict(runs="finish")).json()
    assert len(status["answers"]) == 1 and not left.wait(0.5)
    hold.set()
    assert left.wait(5) and client.get("/api/v1" + answer).json()["state"] == "done"
    refusal(mutate(client, "POST", key_chat + "/messages", dict(text="Two")), 409, "service_stopping")


def test_an_interrupted_answer_after_the_next_start(tmp_path, config, keys, stub, monkeypatch):
    monkeypatch.setattr(chats, "SAVE", 0.05)
    hold = threading.Event()
    stub.answers = [Turn("Half of it", hold=hold)] * 2

    def service():
        return create_app(tmp_path / "state", CONTRACT, capabilities={}, keys=keys)
    app = service()
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        open_session(client, app)
        mutate(client, "POST", "/projects", config)
        chat = new_chat(client, connect(client, stub))
        answer = send(client, chat)
        seen, _ = follow(client, answer, lambda message: message["text"])
        time.sleep(0.3)
        crashed = app.state.store.get("chat_message", seen["message_id"])  # what a crash would leave behind
        assert crashed["state"] == "running" and crashed["text"] == "Half of it"
    ended = app.state.store.get("chat_message", seen["message_id"])
    assert ended["state"] == "failed" and ended["reason"]["code"] == "interrupted" and ended["text"] == "Half of it"
    app.state.store.put("chat_message", seen["message_id"], crashed)
    app.state.store.db.commit()
    app.state.store.db.close()
    hold.set()
    app = service()
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        open_session(client, app)
        began = time.monotonic()
        reply = client.get("/api/v1" + answer, params=dict(after=seen["version"] + 20))
        contract_response(reply, ROUTE + "/{chat_id}/messages/{message_id}")
        message = reply.json()
        assert message["state"] == "failed" and message["reason"]["code"] == "interrupted" and message["text"] == "Half of it"
        assert message["version"] > seen["version"] + 20 and time.monotonic() - began < 1
        assert ask(client, chat, "Again")["state"] == "done"
    app.state.store.db.close()


# CLI chats, with fake CLIs

@pytest.fixture
def cli(real_runtime, tmp_path):  # noqa: F811
    client, app, config, adapters = real_runtime
    root = tmp_path / "project"
    (root / "main.c").write_text("int main(void);\n", encoding="utf-8")
    for harness in ("claude", "codex"):
        adapters[harness] = fake(harness, tmp_path, "chat")
    return client, adapters, root, tmp_path


def cli_chat(client, harness):
    created = mutate(client, "POST", BASE, dict(connection_id=harness, model="fake-model", read_files=False)).json()
    assert created["read_files"] is True  # a CLI reads by itself
    return BASE + "/" + created["chat_id"]


@pytest.mark.parametrize("harness,login,step", [
    ("claude", "Claude max", dict(kind="read", label="main.c, lines 1-20", state="done")),
    ("codex", "ChatGPT", dict(kind="command", label="Get-Content main.c", state="done"))])
def test_a_cli_goes_on_in_its_session(cli, harness, login, step):
    client, adapters, root, directory = cli
    before = {path.name: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    chat = cli_chat(client, harness)
    answer = ask(client, chat, "Where?")
    assert answer["text"] == "I look at it.\n\nIt is in main.c:1." and answer["steps"] == [step] and answer["state"] == "done", answer["reason"]
    assert answer["login"] == login and answer["usage"] == dict(input_tokens=100, cached_input_tokens=80, output_tokens=20, charge=None)
    ask(client, chat, "Sure?")
    first, second = started(directory, harness)
    instructions = client.get("/api/v1" + chat).json()["instructions"]
    assert first["prompt"] == instructions + "\n\nWhere?" and second["prompt"] == "Sure?"
    assert first["session"] in second["argv"] and {"resume", "--resume"} & set(second["argv"]) and not {"resume", "--resume"} & set(first["argv"])
    assert first["folder"] == str(root) and first["keys"] == [] and not first["has_scoped_token"]
    assert ("Read,Glob,Grep" in first["argv"]) if harness == "claude" else ("read-only" in first["argv"])
    assert {path.name: path.read_bytes() for path in root.rglob("*") if path.is_file()} == before  # nothing new in the folder


def test_another_model_or_a_lost_session_gets_the_conversation_as_text(cli):
    client, adapters, _, directory = cli
    chat = cli_chat(client, "claude")
    ask(client, chat, "Where?")
    mutate(client, "PUT", chat, dict(model="other"))
    ask(client, chat, "Sure?")
    adapters["claude"] = fake("claude", directory, "gone")
    answer = ask(client, chat, "Really?")
    assert answer["state"] == "done", answer["reason"]
    refusal(mutate(client, "PUT", chat, dict(connection_id="codex")), 409, "confirmation_needed")
    mutate(client, "PUT", chat, dict(connection_id="codex", confirmed=True))
    ask(client, chat, "Last?")
    first, second, third = started(directory, "claude")
    for record in (second, third):
        assert "Where?" in record["prompt"] and "It is in main.c:1." in record["prompt"] and not {"resume", "--resume"} & set(record["argv"])
    assert third["prompt"].endswith("THE NEW QUESTION:\nReally?") and len({r["session"] for r in (first, second, third)}) == 3
    assert "Really?" in started(directory, "codex")[0]["prompt"]


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_stop_of_a_cli_and_a_new_session_after_it(cli, harness):
    client, adapters, _, directory = cli
    chat = cli_chat(client, harness)
    ask(client, chat, "First?")
    stored = lambda: client.app.state.store.get("chat", chat.rpartition("/")[2])["session"]
    assert stored()["connection_id"] == harness
    adapters[harness].command += ["--pause", "20"]
    answer = send(client, chat, "Where?")
    assert stored() is None  # a crash now must not lead back to a session that lacks this question
    follow(client, answer, lambda message: message["steps"] and message["steps"][0]["state"] == "done")
    began = time.monotonic()
    stopped = mutate(client, "POST", answer + "/stop").json()
    assert stopped["state"] == "stopped" and "I look at it." in stopped["text"] and time.monotonic() - began < 5
    adapters[harness] = fake(harness, directory, "chat")
    ask(client, chat, "Again?")
    assert "First?" in (last := started(directory, harness)[-1])["prompt"] and "Where?" in last["prompt"] and not {"resume", "--resume"} & set(last["argv"])


@pytest.mark.parametrize("harness,scenario,code,words", [
    ("claude", "signed_out", "sign_in_needed", "Nothing was sent."), ("claude", "key_login", "login_unclear", "Nothing was sent."),
    ("codex", "key_login", "login_unclear", "Nothing was sent."), ("claude", "limit", "provider_error", "You have hit your limit"),
    ("codex", "limit", "provider_error", "You have hit your limit"), ("claude", "crash", "process_failed", "Claude ended with an error.")])
def test_problems_of_a_cli_in_words(cli, harness, scenario, code, words):
    client, adapters, _, directory = cli
    adapters[harness] = fake(harness, directory, scenario)
    answer = ask(client, cli_chat(client, harness))
    assert answer["state"] == "failed" and answer["reason"]["code"] == code and words in answer["reason"]["message"] and not answer["text"]
    if words == "Nothing was sent.":
        assert not started(directory, harness)


def test_a_cli_that_is_not_there(cli):
    client, adapters, _, _ = cli
    chat = cli_chat(client, "agy")
    refusal(mutate(client, "POST", chat + "/messages", dict(text="Where?")), 409, "connection_unavailable")


def test_simulated_answers(tmp_path, config, keys):
    app = create_app(tmp_path / "state", CONTRACT, fake_adapter=True, fake_delay=0.05, keys=keys)
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        open_session(client, app)
        mutate(client, "POST", "/projects", config)
        (tmp_path / "project/clock.c").write_text("int clock;\n", encoding="utf-8")
        for connection in ("claude", "codex", "agy"):
            answer = ask(client, cli_chat(client, connection))
            assert answer["state"] == "done" and "simulated" in answer["text"] and "clock.c:1" in answer["text"] and answer["steps"][0]["state"] == "done"
    app.state.store.db.close()


def test_titles():
    part = dict(path="src/a.c", start=0, end=4)
    assert title_of("abcd", [part]) == "src/a.c" and title_of("abcd  Why\nthis?", [part]) == "Why this?" and title_of("  ", []) == "New chat"
    assert title_of("\U0001f680x\U0001f680 tail", [dict(path="a", start=0, end=2)]) == "x\U0001f680 tail"
    assert len(title_of("word " * 60, [])) <= 80 and len(title_of("w" * 500, [])) <= 80
