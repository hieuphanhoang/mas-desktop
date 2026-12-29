import asyncio
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import secrets
import sys
import threading

from fastapi.testclient import TestClient
import pytest

from mas_backend import connection_checks, vendor_http
from mas_backend.app import create_app
from mas_backend.common import Problem
from mas_backend.connection_checks import ConnectionChecks, agy_models, claude_models, codex_models, opencode_models, options
from mas_backend.connections import Login, check_address, key_hint
from mas_backend.logins import AdapterError
from mas_backend.platform.key_store import KeyStoreUnavailable, NoKeyStore, WindowsKeyStore

from conftest import CONTRACT, mutate, open_session
from test_api import contract_response
from test_runtime import A, P, REF, live, poll  # noqa: F401

KEY = "fake-key-0123456789-abcdWXYZ"
OTHER = "fake-key-9876543210-abcd4321"


def add(client, provider="anthropic", name="Work key", key=KEY, **more):
    response = mutate(client, "POST", "/connections", dict(name=name, provider=provider, **({"key": key} if key else {}), **more))
    assert response.status_code == 201, response.text
    return response.json()


def problem(response, status, code):
    assert (response.status_code, response.json().get("code")) == (status, code), response.text
    return response.json()["message"]


def get(client, path):
    response = client.get("/api/v1/connections" + path)
    assert response.status_code == 200, response.text
    return response


class Stub:
    """A provider on this computer. It notes what it is sent."""

    def __init__(self, answer):
        self.seen, self.answer = [], answer
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                stub.seen.append(dict(path=self.path, headers={name.lower(): value for name, value in self.headers.items()}))
                status, value, *headers = stub.answer(stub.seen[-1]["headers"])
                data = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.send_response(status)
                for name, text in [("Content-Length", str(len(data))), *headers]:
                    self.send_header(name, text)
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass  # MAS stopped reading

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stub():
    made = []

    def make(answer):
        made.append(Stub(answer))
        return made[-1]
    yield make
    for one in made:
        one.close()


def needs_key(models=("small", "large")):
    """An address that checks the key, like the real providers."""
    return lambda headers: ((200, {"data": [{"id": name} for name in models]}) if headers.get("authorization") == "Bearer " + KEY
                            else (401, {"error": {"message": f"Wrong key: {headers.get('authorization')}"}}))


# Names, addresses and keys

def test_sign_ins_come_first_and_keys_follow_by_name(client):
    add(client, "openai", "zebra")
    add(client, "google", "Apple")
    response = get(client, "")
    contract_response(response, "/connections")
    items = response.json()["items"]
    assert [item["connection_id"] for item in items[:4]] == ["claude", "codex", "agy", "opencode"]
    assert [item["name"] for item in items[4:]] == ["Apple", "zebra"]
    assert [item["chat"] for item in items] == [True, True, True, False, True, True]
    assert items[4]["agent_harnesses"] == ["agy", "opencode"]


def test_a_stored_key_is_never_shown_again(client, keys):
    response = mutate(client, "POST", "/connections", dict(name="  Work   key ", provider="anthropic", key=KEY))
    contract_response(response, "/connections", "post", "201")
    saved = response.json()
    assert (saved["name"], saved["key_hint"], saved["base_url"]) == ("Work key", "WXYZ", None)
    assert KEY not in response.text and KEY not in get(client, "").text
    (name, (label, key)), = keys.saved.items()
    assert name.startswith("MAS Desktop/") and name.endswith("/" + saved["connection_id"])
    assert (label, key) == ("Anthropic WXYZ", KEY)


def test_a_short_key_has_no_hint(client):
    assert key_hint("ollama") == "" and key_hint("123456789012") == "9012"
    saved = add(client, "openai_compatible", "Local", "ollama", base_url="http://127.0.0.1:9/v1")
    assert saved["key_hint"] == ""
    assert Login("x", "Local", "api_key", key="ollama").key_text == "API key"
    assert Login("x", "Work", "api_key", key=KEY).key_text == "API key ...WXYZ" and KEY not in repr(Login("x", "Work", "api_key", key=KEY))


@pytest.mark.parametrize("name", ["work KEY", "claude subscription"])
def test_names_are_unique(client, name):
    add(client)
    problem(mutate(client, "POST", "/connections", dict(name=name, provider="openai", key=KEY)), 409, "name_taken")


@pytest.mark.parametrize("data,code", [
    (dict(name="x", provider="anthropic"), "key_required"),
    (dict(name="x", provider="openai_compatible", key=KEY), "validation_error"),
    (dict(name="x", provider="openai", key=KEY, base_url="https://example.com/v1"), "validation_error"),
    (dict(name="   ", provider="openai", key=KEY), "validation_error"),
    (dict(name="a\u0007b", provider="openai", key=KEY), "validation_error"),
    (dict(name="x", provider="openai", key=KEY + " x"), "validation_error"),
    (dict(name="x", provider="openai", key=KEY * 60), "validation_error"),
    (dict(name="x", provider="openai", key=KEY, extra=KEY), "validation_error"),
    (dict(name="x", provider="other", key=KEY), "validation_error"),
    ([KEY], "validation_error"),
])
def test_refused_entries_save_nothing_and_do_not_echo_the_key(client, keys, data, code):
    response = mutate(client, "POST", "/connections", data)
    problem(response, 422, code)
    assert KEY not in response.text and not keys.saved and len(get(client, "").json()["items"]) == 4


@pytest.mark.parametrize("address", ["https://models.example.com/v1/", "http://127.0.0.1:11434/v1", "http://localhost:1234/v1",
                                     "http://192.168.1.20:8000/v1", "http://[::1]:8000/v1", "http://10.0.0.7"])
def test_accepted_addresses(address):
    assert check_address(address) == address.rstrip("/")


@pytest.mark.parametrize("address", ["http://models.example.com/v1", "http://8.8.8.8/v1", "http://localhost.example.com/v1", "ftp://127.0.0.1/v1",
                                     "https://me:secret@example.com/v1", "https://example.com/v1?key=1", "https://example.com/v1#x",
                                     "https:///v1", "http://127.0.0.1:99999/v1", "models.example.com"])
def test_refused_addresses(address):
    with pytest.raises(Problem) as error:
        check_address(address)
    assert error.value.code == "invalid_address"


def test_a_stored_key_stays_with_its_address(client, keys):
    saved = add(client, "openai_compatible", "Local", base_url="http://127.0.0.1:9/v1")
    path = "/connections/" + saved["connection_id"]
    message = problem(mutate(client, "PUT", path, dict(name="Local", base_url="https://elsewhere.example.com/v1")), 422, "key_required")
    assert "only to the address it was entered for" in message
    assert get(client, "").json()["items"][-1]["base_url"] == "http://127.0.0.1:9/v1"
    response = mutate(client, "PUT", path, dict(name="Local 2", base_url="http://127.0.0.1:9/v1/"))
    contract_response(response, "/connections/{connection_id}", "put")
    assert (response.json()["name"], response.json()["key_hint"]) == ("Local 2", "WXYZ")
    moved = mutate(client, "PUT", path, dict(name="Local 2", base_url="https://elsewhere.example.com/v1", key=OTHER)).json()
    assert (moved["base_url"], moved["key_hint"]) == ("https://elsewhere.example.com/v1", "4321")
    assert list(keys.saved.values()) == [("OpenAI-compatible 4321", OTHER)]


def test_what_cannot_be_changed(client):
    saved = add(client)
    problem(mutate(client, "PUT", "/connections/" + saved["connection_id"], dict(name="x", base_url="https://example.com")), 422, "validation_error")
    problem(mutate(client, "PUT", "/connections/claude", dict(name="x")), 422, "unsupported_capability")
    problem(mutate(client, "DELETE", "/connections/claude"), 422, "unsupported_capability")
    problem(mutate(client, "PUT", "/connections/gone", dict(name="x")), 404, "not_found")
    problem(mutate(client, "DELETE", "/connections/gone"), 404, "not_found")
    assert mutate(client, "PUT", "/connections/" + saved["connection_id"], dict(name="WORK key")).json()["name"] == "WORK key"


def test_without_a_working_key_store_nothing_changes(client, keys):
    saved = add(client)
    keys.broken = True
    message = problem(mutate(client, "POST", "/connections", dict(name="Second", provider="openai", key=OTHER)), 503, "key_store_unavailable")
    assert "Nothing was saved" in message
    path = "/connections/" + saved["connection_id"]
    problem(mutate(client, "PUT", path, dict(name="Renamed", key=OTHER)), 503, "key_store_unavailable")
    items = get(client, "").json()["items"]
    assert len(items) == 5 and (items[-1]["name"], items[-1]["key_hint"]) == ("Work key", "WXYZ")


def test_a_repeated_request_is_answered_once(client, keys):
    data = dict(name="Work key", provider="anthropic", key=KEY)
    first = mutate(client, "POST", "/connections", data, key="same-request")
    again = mutate(client, "POST", "/connections", data, key="same-request")
    assert first.json() == again.json() and len(keys.saved) == 1
    problem(mutate(client, "POST", "/connections", dict(data, key=OTHER), key="same-request"), 409, "idempotency_conflict")


def test_an_agent_cannot_touch_connections(app, client, registered):
    app.state.runtime.authenticate = lambda _: dict(project_id="mas-self", agent_id="codex")
    for method, path in [("GET", "/connections"), ("POST", "/connections"), ("GET", "/connections/claude/status"),
                         ("GET", "/connections/claude/models"), ("POST", "/connections/claude/sign-in"), ("PUT", A + "/connection")]:
        response = client.request(method, "/api/v1" + path, json={}, headers={"Authorization": "Bearer agent", "Idempotency-Key": "agent-request"})
        problem(response, 403, "forbidden")


# Where a key goes

def test_the_key_is_only_in_the_key_store(app, client, stub, tmp_path, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    local = stub(needs_key())
    saved = add(client, "openai_compatible", "Local", base_url=local.address + "/v1")
    path = "/connections/" + saved["connection_id"]
    answers = [mutate(client, "POST", path + "/test"), client.get("/api/v1" + path + "/models"), client.get("/api/v1" + path + "/status"),
               mutate(client, "PUT", path, dict(name="Local", key=KEY)), mutate(client, "PUT", path, dict(name="Local", key=KEY + "\n"))]
    assert [answer.status_code for answer in answers] == [200, 200, 200, 200, 422]
    local.answer = lambda headers: (400, {"error": {"message": "You sent " + headers.get("authorization", "nothing")}})
    answers.append(mutate(client, "POST", path + "/test"))
    assert "You sent Bearer [key]" in answers[-1].json()["detail"]
    app.state.store.db.commit()
    files = [file for file in tmp_path.rglob("*") if file.is_file()]
    assert any(b"Local" in file.read_bytes() for file in files)
    seen = "".join(answer.text for answer in answers) + caplog.text + "".join(capfd.readouterr())
    for text in (KEY, KEY[:-4]):
        assert text not in seen and not any(text.encode() in file.read_bytes() for file in files)


def test_a_redirect_does_not_get_the_key(client, stub):
    thief = stub(needs_key())
    local = stub(lambda headers: (307, {}, ("Location", thief.address + "/v1/models")))
    saved = add(client, "openai_compatible", "Local", base_url=local.address + "/v1")
    result = mutate(client, "POST", f"/connections/{saved['connection_id']}/test").json()
    assert result["ok"] is False and "HTTP 307" in result["detail"] and not thief.seen


def test_a_plain_address_never_goes_through_a_proxy(client, stub, monkeypatch):
    proxy, local = stub(needs_key()), stub(needs_key())
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, proxy.address)
    monkeypatch.delenv("NO_PROXY", raising=False)
    saved = add(client, "openai_compatible", "Local", base_url=local.address + "/v1")
    assert mutate(client, "POST", f"/connections/{saved['connection_id']}/test").json()["ok"] is True
    assert not proxy.seen and len(local.seen) == 2


# Deleting

def test_delete_names_the_agents_that_still_use_it(client, keys, registered):
    saved = add(client, "openai")
    path = "/connections/" + saved["connection_id"]
    assert mutate(client, "PUT", A + "/connection", dict(connection_id=saved["connection_id"])).status_code == 200
    assert get(client, "").json()["items"][-1]["agents"] == [dict(
        project_id="mas-self", project_name=registered["config"]["project"]["name"], agent_id="codex", agent_name="Codex")]
    assert "Codex (" in problem(mutate(client, "DELETE", path), 409, "connection_in_use")
    assert keys.saved
    assert mutate(client, "PUT", A + "/connection", dict(connection_id="codex")).json()["connection"]["name"] == "ChatGPT subscription (Codex)"
    response = mutate(client, "DELETE", path)
    contract_response(response, "/connections/{connection_id}", "delete")
    assert not keys.saved and len(get(client, "").json()["items"]) == 4


def change_codex(client, **values):
    record = client.get("/api/v1" + P).json()
    agent = next(agent for agent in record["config"]["agents"] if agent["id"] == "codex")
    before = copy.deepcopy(agent)
    agent.update(values)
    response = mutate(client, "PUT", P, record["config"], record["revision"])
    assert response.status_code == 200, response.text
    return before


def connection_of_codex(client):
    return next(view for view in client.get("/api/v1" + P + "/agents").json()["items"] if view["config"]["id"] == "codex")["connection"]


def test_an_agent_never_falls_back_to_a_sign_in(client, registered):
    """A manual entry uses no connection, so its old one can be deleted. Managed again, the agent has to ask."""
    saved = add(client, "openai")
    mutate(client, "PUT", A + "/connection", dict(connection_id=saved["connection_id"]))
    before = change_codex(client, launch_mode="manual")
    assert connection_of_codex(client) is None
    problem(mutate(client, "PUT", A + "/connection", dict(connection_id="codex")), 422, "unsupported_connection")
    assert mutate(client, "DELETE", "/connections/" + saved["connection_id"]).status_code == 200
    change_codex(client, **before)
    found = connection_of_codex(client)
    assert found["name"] == "Deleted connection" and "Choose another one" in found["problem"]


def test_a_new_session_can_be_asked_for_without_another_connection(app, client, registered):
    runtime = app.state.runtime
    runtime.save_status("mas-self", dict(runtime.status("mas-self", "codex"), session_id="old-session", session_generation=1))
    kept = mutate(client, "PUT", A + "/connection", dict(connection_id="codex")).json()["status"]
    assert kept["session_id"] == "old-session"
    status = mutate(client, "PUT", A + "/connection", dict(connection_id="codex", start_new_session=True)).json()["status"]
    assert (status["session_id"], status["session_generation"], status["reason"]) == (None, 2, "The next run starts a new session.")


def test_a_connection_that_does_not_fit_a_changed_agent(client, registered):
    saved = add(client, "openai")
    chosen = dict(connection_id=saved["connection_id"])
    mutate(client, "PUT", A + "/connection", chosen)
    assert connection_of_codex(client) == dict(chosen, name="Work key", kind="api_key", problem=None)
    change_codex(client, harness="claude", model="opus", permission_profile="default")
    assert "cannot be used by an agent of type claude" in connection_of_codex(client)["problem"]
    problem(mutate(client, "DELETE", "/connections/" + saved["connection_id"]), 409, "connection_in_use")
    problem(mutate(client, "PUT", A + "/connection", dict(connection_id="codex")), 422, "unsupported_connection")
    assert mutate(client, "PUT", A + "/connection", dict(connection_id="claude")).json()["connection"]["problem"] is None

    # An opencode agent names the provider in its model.
    change_codex(client, harness="opencode", model="google/gemini-4-neon")
    assert mutate(client, "PUT", A + "/connection", dict(connection_id="opencode")).status_code == 200
    message = problem(mutate(client, "PUT", A + "/connection", chosen), 422, "unsupported_connection")
    assert message == 'With "Work key" the model of an opencode agent must start with openai/, but it is google/gemini-4-neon.'
    change_codex(client, model="openai/gpt-6")
    assert mutate(client, "PUT", A + "/connection", chosen).json()["connection"]["problem"] is None
    change_codex(client, model="opencode/big-pickle")
    assert "must start with openai/" in connection_of_codex(client)["problem"]


# Agents

@pytest.fixture
def simulated(live, keys):  # noqa: F811
    client, app, _ = live
    app.state.runtime.connections.keys = keys
    return client, app.state.runtime


def test_a_session_does_not_move_to_another_connection(simulated):
    client, runtime = simulated

    def paid():
        """What each run used, the newest first."""
        return [call["run_connection"] for call in client.get("/api/v1" + P + "/calls").json()["items"]]
    saved = add(client, "openai")
    change = dict(connection_id=saved["connection_id"])
    runtime.delay = 0.5
    call = mutate(client, "POST", A + "/call", {"thread_ref": REF}).json()["delivery_id"]
    poll(client, P + "/calls/" + call, lambda d: d["state"] == "running")
    problem(mutate(client, "PUT", A + "/connection", change), 409, "agent_busy")
    runtime.delay = 0.05
    poll(client, P + "/calls/" + call, lambda d: d["state"] == "failed")
    subscription = dict(connection_id="codex", name="ChatGPT subscription (Codex)", kind="sign_in")
    assert paid() == [subscription]

    assert "does not remember" in problem(mutate(client, "PUT", A + "/connection", change), 409, "new_session_needed")
    assert connection_of_codex(client)["connection_id"] == "codex"
    response = mutate(client, "PUT", A + "/connection", dict(change, start_new_session=True))
    contract_response(response, "/projects/{project_id}/agents/{agent_id}/connection", "put")
    status = response.json()["status"]
    assert response.json()["connection"]["name"] == "Work key"
    assert (status["session_id"], status["session_generation"]) == (None, 2)
    # The same choice again asks nothing and changes nothing.
    assert mutate(client, "PUT", A + "/connection", change).json()["status"]["session_generation"] == 2

    call = mutate(client, "POST", A + "/call", {"thread_ref": REF}).json()["delivery_id"]
    poll(client, P + "/calls/" + call, lambda d: d["state"] == "failed")
    # History keeps the name, also after the connection is gone.
    mutate(client, "PUT", A + "/connection", dict(connection_id="codex", start_new_session=True))
    assert mutate(client, "DELETE", "/connections/" + saved["connection_id"]).status_code == 200
    assert paid() == [dict(change, name="Work key", kind="api_key"), subscription]


def test_refused_choices(client, registered):
    saved = add(client)
    problem(mutate(client, "PUT", A + "/connection", dict(connection_id=saved["connection_id"])), 422, "unsupported_connection")
    problem(mutate(client, "PUT", A + "/connection", dict(connection_id="gone")), 404, "not_found")
    problem(mutate(client, "PUT", P + "/agents/nobody/connection", dict(connection_id="codex")), 404, "not_found")
    for data in (None, [], {}, dict(connection_id=1), dict(connection_id="codex", start_new_session="yes"), dict(connection_id="codex", more=1)):
        problem(mutate(client, "PUT", A + "/connection", data), 422, "validation_error")


# Ready?

class Cli:
    """Stands in for an installed CLI: what its version check and its login check say."""

    def __init__(self, login="Claude Max", command=("cli",), version="cli 1.0"):
        self.login, self.command, self.version, self.asked = login, list(command), version, []

    def probe(self):
        return (self.version, None) if self.version else (None, "The installed version does not offer what MAS needs: --x.")

    async def check_login(self, login, *, state_dir, cwd=None):
        self.asked.append(login)
        await asyncio.sleep(0.02)
        if isinstance(self.login, Exception):
            raise self.login
        return self.login

    async def introduce(self, login, *, state_dir, cwd=None):
        return await self.check_login(login, state_dir=state_dir), dict(models=CLAUDE_MODELS, account=dict(email="me@example.com"))


@pytest.mark.parametrize("cli,state,account,detail", [
    (Cli(), "ready", "Claude Max", "checks this again"),
    (Cli(AdapterError("sign_in_needed: Claude is not signed in. Nothing was sent.")), "sign_in_needed", None, "No login is stored"),
    (Cli(AdapterError("login_unclear: Claude would use an API key. Nothing was sent.")), "unclear", None, "Claude would use an API key."),
    (Cli(AdapterError("process_failed")), "unclear", None, "did not say which login it would use (process_failed)"),
    (Cli(FileNotFoundError(2, "No such file")), "unclear", None, "could not start claude: No such file"),
    (Cli(version=None), "unsupported", None, "does not offer what MAS needs: --x"),
    (Cli(command=()), "not_installed", None, "did not find the command claude"),
])
def test_status_of_a_sign_in(app, client, cli, state, account, detail):
    app.state.runtime.adapters = dict(claude=cli)
    response = get(client, "/claude/status")
    contract_response(response, "/connections/{connection_id}/status")
    value = response.json()
    assert (value["state"], value["account"]) == (state, account) and detail in value["detail"]
    assert "Nothing was sent" not in value["detail"]
    if cli.asked:
        assert value["version"] == "cli 1.0" and [(login.connection_id, login.kind) for login in cli.asked] == [("claude", "sign_in")]


def test_status_of_a_cli_that_this_engine_does_not_use(app, client):
    value = get(client, "/agy/status").json()
    assert value["state"] == "unsupported" and "--real-adapters" in value["detail"]
    app.state.connection_checks.forget("agy")
    app.state.runtime.adapters = dict(claude=Cli())
    value = get(client, "/agy/status").json()
    assert (value["state"], value["detail"]) == ("unsupported", "This version of MAS cannot use agy yet.")


def test_status_asks_a_cli_once_at_a_time(app, monkeypatch):
    cli = Cli()
    app.state.runtime.adapters = dict(claude=cli, codex=Cli("ChatGPT"))
    checks = ConnectionChecks(app.state.runtime)

    async def together():
        return await asyncio.gather(*(checks.status(name) for name in ("claude", "claude", "codex", "claude")))
    answers = asyncio.run(together())
    assert [answer["account"] for answer in answers] == ["Claude Max", "Claude Max", "ChatGPT", "Claude Max"] and len(cli.asked) == 1
    monkeypatch.setattr(connection_checks, "STATUS_SECONDS", -1)
    asyncio.run(ConnectionChecks(app.state.runtime).status("claude"))
    assert len(cli.asked) == 2


def test_status_of_a_stored_key(client, keys):
    saved, free = add(client), add(client, "openai_compatible", "Local", None, base_url="http://127.0.0.1:9/v1")
    path = f"/{saved['connection_id']}/status"
    contract_response(get(client, path), "/connections/{connection_id}/status")
    assert get(client, path).json()["state"] == "ready"
    assert (get(client, f"/{free['connection_id']}/status").json()["state"], free["key_hint"]) == ("ready", None)

    def fail(_):
        raise KeyStoreUnavailable("Windows Credential Manager could not read the key (error 5).")
    keys.get, original = fail, keys.get
    assert (get(client, path).json()["state"], "error 5" in get(client, path).json()["detail"]) == ("unclear", True)
    keys.get = original
    keys.saved.clear()
    assert get(client, path).json()["state"] == "key_missing"
    problem(mutate(client, "POST", f"/connections/{saved['connection_id']}/test"), 409, "key_missing")
    problem(client.get(f"/api/v1/connections/{saved['connection_id']}/models"), 409, "key_missing")


# Does the key work?

def run_test(client, saved):
    response = mutate(client, "POST", f"/connections/{saved['connection_id']}/test")
    contract_response(response, "/connections/{connection_id}/test", "post")
    assert response.json()["free"] is True
    return response.json()


@pytest.mark.parametrize("answer,ok,key_checked,count,detail", [
    (needs_key(), True, True, 2, "The key works and can use 2 models."),
    (needs_key(["one"]), True, True, 1, "can use 1 model."),
    (lambda headers: (200, {"data": [{"id": "a"}]}), True, False, 1, "without a key too"),
    (lambda headers: (200, [{"id": "a", "capabilities": ["tools"]}]), True, False, 1, "without a key too"),
    (lambda headers: (200, {"data": [{"id": "a"}]}) if headers.get("authorization") else (500, {}), True, None, 1, "could not find out"),
    (lambda headers: (401, {"error": {"message": "Bad key"}}), False, None, None, "did not accept the key (HTTP 401). It said: Bad key"),
    (lambda headers: (404, b"<html>"), False, None, None, "Most addresses end with /v1."),
    (lambda headers: (429, {"error": "slow down"}), False, None, None, "It said: slow down"),
    (lambda headers: (200, b"<html>Welcome</html>"), False, None, None, "not with a list of models"),
    (lambda headers: (200, {"data": ["a"]}), False, None, None, "not with a list of models"),
    (lambda headers: (200, b"x" * 2_000_000), False, None, None, "far more than a list of models"),
])
def test_testing_an_address(client, stub, monkeypatch, answer, ok, key_checked, count, detail):
    monkeypatch.setattr(connection_checks, "MAX_LIST", 1_000_000)
    local = stub(answer)
    result = run_test(client, add(client, "openai_compatible", "Local", base_url=local.address + "/v1"))
    assert (result["ok"], result["key_checked"], result["model_count"]) == (ok, key_checked, count) and detail in result["detail"]
    assert [request["path"] for request in local.seen] == ["/v1/models"] * (2 if ok else 1)
    assert [request["headers"].get("authorization") for request in local.seen] == ["Bearer " + KEY, None][:len(local.seen)]


def test_an_address_without_a_key_and_one_that_is_off(client, stub):
    local = stub(lambda headers: (200, {"data": [{"id": "llama"}, {"id": "nomic-embed-text"}]}))
    saved = add(client, "openai_compatible", "Local", None, base_url=local.address + "/v1")
    result = run_test(client, saved)
    assert (result["ok"], result["key_checked"], result["model_count"], len(local.seen)) == (True, None, 1, 1)
    off = add(client, "openai_compatible", "Off", None, base_url="http://127.0.0.1:9/v1")
    result = run_test(client, off)
    assert result["ok"] is False and "could not reach Off" in result["detail"]


def test_a_sign_in_has_no_key_to_test(client):
    problem(mutate(client, "POST", "/connections/claude/test"), 422, "unsupported_capability")


# Models

ANTHROPIC = {"data": [
    {"type": "model", "id": "claude-opus-5-6", "display_name": "Claude Opus 5.6", "capabilities": {"effort": {
        "supported": True, "low": {"supported": True}, "medium": {"supported": True}, "xhigh": {"supported": False}, "max": {"supported": True}}}},
    {"type": "model", "id": "claude-haiku-4-5", "display_name": "Claude Haiku 4.5", "capabilities": {"effort": {"supported": False}}},
    {"type": "model", "id": "claude-old", "display_name": "Claude Old", "capabilities": None}]}
GOOGLE = {"models": [
    {"name": "models/gemini-4-neon", "displayName": "Gemini 4 Neon", "supportedGenerationMethods": ["generateContent", "countTokens"]},
    {"name": "models/gemini-4-neon-preview-tts", "displayName": "TTS", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-embedding-001", "displayName": "Embedding", "supportedGenerationMethods": ["embedContent"]}]}
OPENAI = {"data": [{"id": name} for name in (
    "gpt-6", "gpt-6-mini", "o4-mini", "text-embedding-3-small", "whisper-1", "gpt-4o-realtime-preview", "gpt-image-1", "tts-1", "sora-2")]}


@pytest.mark.parametrize("provider,answer,header,value,path,models", [
    ("anthropic", ANTHROPIC, "x-api-key", KEY, "/v1/models?limit=1000", [
        ("claude-opus-5-6", "Claude Opus 5.6", ["low", "medium", "max"]), ("claude-haiku-4-5", "Claude Haiku 4.5", []), ("claude-old", "Claude Old", [])]),
    ("google", GOOGLE, "x-goog-api-key", KEY, "/v1beta/models?pageSize=1000", [("gemini-4-neon", "Gemini 4 Neon", [])]),
    ("openai", OPENAI, "authorization", "Bearer " + KEY, "/v1/models", [("gpt-6", "gpt-6", []), ("gpt-6-mini", "gpt-6-mini", []), ("o4-mini", "o4-mini", [])]),
])
def test_models_of_the_providers(client, stub, monkeypatch, provider, answer, header, value, path, models):
    local = stub(lambda headers: (200, answer) if headers.get(header) == value else (401, {"error": {"message": "No"}}))
    monkeypatch.setitem(vendor_http.ADDRESSES, provider, local.address)
    saved = add(client, provider)
    for _ in range(2):  # the second answer comes from memory
        response = get(client, f"/{saved['connection_id']}/models")
        contract_response(response, "/connections/{connection_id}/models")
        assert [(item["model"], item["label"], item["efforts"]) for item in response.json()["items"]] == models
    assert [request["path"] for request in local.seen] == [path]
    assert run_test(client, saved)["key_checked"] is True
    # A new key asks again, and a refused one says so.
    mutate(client, "PUT", "/connections/" + saved["connection_id"], dict(name="Work key", key=OTHER))
    message = problem(client.get(f"/api/v1/connections/{saved['connection_id']}/models"), 502, "key_refused")
    assert "did not accept the key" in message and OTHER not in message


CLAUDE_MODELS = [
    dict(value="default", resolvedModel="claude-opus-5-6", displayName="Default (recommended)", supportedEffortLevels=["low", "max"]),
    dict(value="claude-haiku-4-5", resolvedModel="claude-haiku-4-5", displayName="Haiku 4.5"),
    dict(value="opus", resolvedModel="claude-opus-5-6", displayName="Opus 5.6", supportedEffortLevels=["low", "max"], description="For complex work")]


def test_models_the_clis_list():
    assert options(claude_models(CLAUDE_MODELS)) == [
        dict(model="claude-opus-5-6", label="Opus 5.6", efforts=["low", "max"], description="For complex work"),
        dict(model="claude-haiku-4-5", label="Haiku 4.5", efforts=[], description=None)]
    assert claude_models(CLAUDE_MODELS[:1])[0]["model"] == "claude-opus-5-6"
    assert codex_models(json.dumps(dict(models=[
        dict(slug="gpt-b", display_name="GPT B", description="Fast.", visibility="list", priority=5, supported_reasoning_levels=[dict(effort="low"), dict(effort="high")]),
        dict(slug="hidden", display_name="Hidden", visibility="hide", priority=0),
        dict(slug="gpt-a", display_name="GPT A", visibility="list", priority=1)]))) == [
        dict(model="gpt-a", label="GPT A", efforts=[], description=None), dict(model="gpt-b", label="GPT B", efforts=["low", "high"], description="Fast.")]
    assert opencode_models("opencode/big-pickle\r\nA notice of the CLI\r\ngoogle/gemini-4-neon\r\n") == [
        dict(model=name, label=name, efforts=[], description=None) for name in ("opencode/big-pickle", "google/gemini-4-neon")]
    assert agy_models("Fetching available models...\r\ngemini-4-neon-low\tGemini 4 Neon (Low)\r\n") == [
        dict(model="gemini-4-neon-low", label="Gemini 4 Neon (Low)", efforts=[], description=None)]
    assert options([dict(model=name) for name in ("a", "a", "-x", "a b", "", "b" * 201, None)]) == [dict(model="a")]


def test_models_of_a_sign_in(app, client, tmp_path):
    listing = tmp_path / "list.py"
    listing.write_text("import json, os, sys\nprint('a warning', file=sys.stderr)\n"
                       "print(json.dumps(dict(models=[dict(slug='-'.join(sys.argv[1:]), visibility='list',"
                       " display_name=os.path.basename(os.getcwd()))])))\n", encoding="utf-8")
    broken = Cli(command=[sys.executable, "-c", "raise SystemExit(3)"])
    app.state.runtime.adapters = dict(claude=Cli(), codex=Cli(command=[sys.executable, str(listing)]), agy=broken,
                                      opencode=Cli(command=[str(tmp_path / "missing.exe")]))
    for name, model in (("claude", "claude-opus-5-6"), ("codex", "debug-models")):
        response = get(client, f"/{name}/models")
        contract_response(response, "/connections/{connection_id}/models")
        assert response.json()["items"][0]["model"] == model and "@" not in response.text
    assert response.json()["items"][0]["label"] == "checks"
    for name in ("agy", "opencode"):
        assert "type a model name" in problem(client.get(f"/api/v1/connections/{name}/models"), 502, "models_unavailable")
    app.state.runtime.adapters["claude"].login = AdapterError("sign_in_needed: Claude is not signed in.")
    get(client, "/claude/models")  # still known
    app.state.connection_checks.forget("claude")
    assert problem(client.get("/api/v1/connections/claude/models"), 409, "sign_in_needed") == "Claude is not signed in."


# Signing in

@pytest.mark.parametrize("harness,command", [("claude", "claude auth login --claudeai"), ("codex", "codex login"),
                                             ("agy", "agy login"), ("opencode", "opencode auth login")])
def test_the_sign_in_of_the_cli_opens_in_its_own_window(app, client, monkeypatch, harness, command):
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_BASE_URL"):
        monkeypatch.setenv(name, KEY)
    monkeypatch.setattr(connection_checks, "WINDOWS", True)
    opened = []
    app.state.connection_checks.launcher = lambda *arguments: opened.append(arguments)
    app.state.runtime.adapters = {harness: Cli(command=["C:/Program Files/it's here/cli.exe"])}
    response = mutate(client, "POST", f"/connections/{harness}/sign-in", key="one-window")
    contract_response(response, "/connections/{connection_id}/sign-in", "post", "202")
    assert response.json() == dict(opened=True, command=command)
    assert mutate(client, "POST", f"/connections/{harness}/sign-in", key="one-window").json() == response.json()
    (text, env, folder), = opened
    assert "& 'C:/Program Files/it''s here/cli.exe' " + " ".join(f"'{part}'" for part in command.split()[1:]) + ";" in text
    assert KEY not in env.values() and folder.name == "checks" and folder.is_dir() and not list(folder.iterdir())


def test_no_window_opens_without_a_cli(app, client, monkeypatch):
    app.state.connection_checks.launcher = lambda *_: pytest.fail("A window opened.")
    app.state.runtime.adapters = dict(claude=Cli(command=()))
    problem(mutate(client, "POST", "/connections/claude/sign-in"), 422, "not_installed")
    problem(mutate(client, "POST", "/connections/codex/sign-in"), 422, "unsupported")
    problem(mutate(client, "POST", f"/connections/{add(client)['connection_id']}/sign-in"), 422, "unsupported_capability")
    app.state.runtime.adapters = dict(claude=Cli())
    monkeypatch.setattr(connection_checks, "WINDOWS", False)
    assert "claude auth login --claudeai" in problem(mutate(client, "POST", "/connections/claude/sign-in"), 422, "unsupported_capability")


def test_a_window_that_does_not_open_is_an_error(app, client, monkeypatch):
    def fail(*_):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(connection_checks, "WINDOWS", True)
    app.state.connection_checks.launcher, app.state.runtime.adapters = fail, dict(claude=Cli())
    assert "Access is denied" in problem(mutate(client, "POST", "/connections/claude/sign-in"), 503, "window_failed")


def test_the_simulated_engine_answers_without_asking_anyone(tmp_path, keys):
    app = create_app(tmp_path / "fake", CONTRACT, capabilities={}, fake_adapter=True, keys=keys)
    app.state.connection_checks.launcher = lambda *_: pytest.fail("A window opened.")
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        open_session(client, app)
        saved = add(client)
        for ident in ("claude", "codex", "agy", "opencode", saved["connection_id"]):
            for part in ("status", "models"):
                contract_response(get(client, f"/{ident}/{part}"), "/connections/{connection_id}/" + part)
            assert get(client, f"/{ident}/status").json()["state"] == "ready"
        assert run_test(client, saved)["ok"] is True
        contract_response(mutate(client, "POST", "/connections/claude/sign-in"), "/connections/{connection_id}/sign-in", "post", "202")
    app.state.store.db.close()


# The real key store

@pytest.mark.skipif(os.name != "nt", reason="Windows Credential Manager")
def test_windows_credential_manager():
    """One random entry of its own, always removed again. No other entry is read or listed."""
    store, name = WindowsKeyStore(), "MAS Desktop test/" + secrets.token_hex(16)
    try:
        assert store.get(name) is None
        store.put(name, "Übung WXYZ", KEY)
        assert store.get(name) == KEY
        long = secrets.token_hex(500)
        store.put(name, "Übung", long)
        assert store.get(name) == long
        with pytest.raises(KeyStoreUnavailable) as error:
            store.put(name, "Übung", "x" * 3000)
        assert "xxx" not in str(error.value) and store.get(name) == long
    finally:
        store.delete(name)
    assert store.get(name) is None
    store.delete(name)  # nothing left is no error


def test_other_systems_refuse_to_keep_a_key():
    store = NoKeyStore()
    assert store.get("x") is None
    with pytest.raises(KeyStoreUnavailable):
        store.put("x", "x", KEY)
    with pytest.raises(KeyStoreUnavailable):
        store.delete("x")
