"""The list of MCP servers: approval, secrets, import and the choice of each agent, through the API."""
import json
from pathlib import Path
import sys

import pytest

from conftest import MemoryKeys, mutate
from mas_backend.app import create_app
from mas_backend.mcp_servers import looks_secret, secret_argument
from mas_backend.platform.key_store import KeyStoreUnavailable
from test_adapters import real_runtime  # noqa: F401
from test_api import CONTRACT, contract_response
from test_closed_runs import started
from test_mcp_client import SERVER, HttpServer
from test_runtime import A, P, REF, live, poll  # noqa: F401

SECRET = "made-up-secret-value-4711"
CHOICE = A + "/mcp-servers"


def notes(tmp_path, *arguments, **more):
    return dict(dict(name="notes", kind="local", command=sys.executable, arguments=[str(SERVER), "--log", str(tmp_path / "log"), *arguments],
                     values=[dict(name="PLAIN", secret=False, value="1"), dict(name="NOTES_TOKEN", secret=True, value=SECRET)]), **more)


def add(client, data, status=201):
    response = mutate(client, "POST", "/mcp-servers", data)
    assert response.status_code == status, response.text
    contract_response(response, "/mcp-servers", "post", str(status) if status == 201 else "default")
    return response.json()


def approve(client, server):
    response = mutate(client, "POST", f"/mcp-servers/{server['server_id']}/approve", dict(digest=server["digest"]))
    assert response.status_code == 200, response.text
    contract_response(response, "/mcp-servers/{server_id}/approve", "post")
    return response.json()


def listed(client):
    response = client.get("/api/v1/mcp-servers")
    contract_response(response, "/mcp-servers")
    return response.json()["items"]


def code(response):
    return response.status_code, response.json()["code"]


def everything_stored(app):
    return "\n".join(app.state.store.db.iterdump())


def test_nothing_starts_before_the_exact_definition_is_approved(client, app, keys, tmp_path):
    server = add(client, notes(tmp_path))
    path = "/mcp-servers/" + server["server_id"]
    assert server["approved_at"] is None and server["program"] == sys.executable
    assert server["values"] == [dict(name="PLAIN", secret=False, value="1", hint=None), dict(name="NOTES_TOKEN", secret=True, value=None, hint="4711")]
    assert SECRET not in everything_stored(app) and [value for _, value in keys.saved.values()] == [SECRET]

    assert code(mutate(client, "POST", path + "/test")) == (409, "approval_needed")
    assert code(mutate(client, "POST", path + "/approve", dict(digest="0" * 64))) == (409, "definition_changed")
    assert not (tmp_path / "log").exists()
    assert approve(client, server)["approved_at"]

    response = mutate(client, "POST", path + "/test")
    contract_response(response, "/mcp-servers/{server_id}/test", "post")
    tested = response.json()
    assert tested["last_test"]["ok"] and tested["last_test"]["server_name"] == "notes"
    assert [tool["effect"] for tool in tested["tools"]] == ["reads", "adds", "changes"]

    # Another secret value or name is the same definition, another argument is not.
    renamed = mutate(client, "PUT", path, notes(tmp_path, name="diary")).json()
    assert renamed["approved_at"] and renamed["tools"] and renamed["name"] == "diary"
    changed = mutate(client, "PUT", path, notes(tmp_path, "--era", "both")).json()
    assert changed["approved_at"] is None and changed["last_test"] is None and changed["tools"] == []
    assert code(mutate(client, "POST", path + "/test")) == (409, "approval_needed")
    # Going back to what was approved once needs a new approval too.
    assert mutate(client, "PUT", path, notes(tmp_path)).json()["approved_at"] is None
    assert SECRET not in everything_stored(app)


def test_a_test_that_fails_says_why(client, tmp_path):
    server = approve(client, add(client, notes(tmp_path, "--fault", "exits")))
    found = mutate(client, "POST", f"/mcp-servers/{server['server_id']}/test").json()
    assert not found["last_test"]["ok"] and "exit code 3" in found["last_test"]["detail"]
    assert "no licence for [secret]" in found["last_test"]["stderr"] and found["tools"] == []


@pytest.mark.parametrize("change,problem", [
    (dict(name="no_underscore"), "validation_error"), (dict(name="workspace"), "validation_error"), (dict(command="no-such-program-4711"), "program_not_found"),
    (dict(command="tools\\x.exe"), "program_not_found"), (dict(command="${HOME}/x"), "reference_not_supported"),
    (dict(folder="relative"), "folder_not_found"), (dict(arguments=["{env:KEY}"]), "reference_not_supported"), (dict(arguments=["a\u202eb"]), "validation_error"),
    (dict(address="https://a.invalid/mcp"), "validation_error"), (dict(values=[dict(name="MAS_AGENT_TOKEN", secret=False, value="x")]), "validation_error"),
    (dict(values=[dict(name="A", secret=False, value="1"), dict(name="a", secret=False, value="2")]), "validation_error"),
    (dict(values=[dict(name="KEY", secret=True)]), "secret_required"), (dict(values=[dict(name="A B", secret=False, value="1")]), "validation_error"),
    (dict(kind="remote"), "validation_error")])
def test_refused_definitions(client, tmp_path, change, problem):
    assert add(client, notes(tmp_path, **change), 422)["code"] == problem
    assert listed(client) == []


@pytest.mark.parametrize("address,header,problem", [
    ("http://example.com/mcp", None, "invalid_address"), ("https://user:pass@example.com/mcp", None, "invalid_address"),
    ("https://example.com/mcp?key=1", None, "invalid_address"), ("https://example.com/mcp", "Host", "validation_error"), ("https://example.com/mcp", "a:b", "validation_error")])
def test_refused_addresses(client, address, header, problem):
    values = [dict(name=header, secret=False, value="x")] if header else []
    assert add(client, dict(name="maps", kind="remote", address=address, values=values), 422)["code"] == problem


@pytest.mark.skipif(sys.platform != "win32", reason="batch files")
def test_windows_programs(client, tmp_path):
    batch, script = tmp_path / "tool.cmd", tmp_path / "tool.ps1"
    batch.write_text("@exit"), script.write_text("exit")
    assert add(client, dict(name="one", kind="local", command=str(batch), arguments=["a&calc"], values=[]), 422)["code"] == "validation_error"
    assert add(client, dict(name="two", kind="local", command=str(script), values=[]), 422)["code"] == "program_not_found"
    assert add(client, dict(name="three", kind="local", command="tool", folder=str(tmp_path), values=[]), 422)["code"] == "program_not_found"
    assert add(client, dict(name="four", kind="local", command=".\\tool", folder=str(tmp_path), values=[]))["program"] == str(batch)


def test_a_secret_stays_with_its_address(client, keys):
    data = dict(name="maps", kind="remote", address="https://maps.example.com/mcp", values=[dict(name="Authorization", secret=True, value=SECRET)])
    server = add(client, data)
    path, kept = "/mcp-servers/" + server["server_id"], [dict(name="Authorization", secret=True)]
    assert mutate(client, "PUT", path, dict(data, values=kept)).json()["values"][0]["hint"] == "4711"
    moved = mutate(client, "PUT", path, dict(data, values=kept, address="https://other.example.com/mcp"))
    assert code(moved) == (422, "secret_required") and "again" in moved.json()["message"]
    assert mutate(client, "PUT", path, dict(data, values=[])).json()["values"] == [] and keys.saved == {}


def test_names_are_unique_and_a_broken_key_store_saves_nothing(client, keys, tmp_path):
    add(client, notes(tmp_path))
    assert add(client, notes(tmp_path, name="NOTES"), 409)["code"] == "name_taken"
    keys.broken = True
    refused = mutate(client, "POST", "/mcp-servers", notes(tmp_path, name="more"))
    assert code(refused) == (503, "key_store_unavailable") and [server["name"] for server in listed(client)] == ["notes"]


def test_invalid_input_is_not_echoed(client, app, tmp_path):
    response = mutate(client, "POST", "/mcp-servers", notes(tmp_path, values=[dict(name="KEY", secret=[1], value=SECRET)]))
    assert code(response) == (422, "validation_error") and SECRET not in response.text and SECRET not in everything_stored(app)


def test_warnings_about_open_secrets(client, tmp_path):
    server = add(client, notes(tmp_path, "--api-key", "abcd1234efgh", values=[dict(name="API_KEY", secret=False, value="abcd1234efgh")]))
    assert len(server["warnings"]) == 2
    remote = add(client, dict(name="maps", kind="remote", address="https://a.example.com/s/a1b2c3d4e5f6a7b8c9/mcp", values=[]))
    assert len(remote["warnings"]) == 1


def test_what_looks_like_a_secret():
    for name, value in [("GITHUB_TOKEN", "x"), ("x", "sk-abc"), ("Authorization", "Bearer x"), ("key", "abc"), ("x", "a1b2c3d4e5f6a7b8c9")]:
        assert looks_secret(name, value), (name, value)
    for name, value in [("AUTHOR", "Ann"), ("PORT", "8080"), ("KEY_FILE", "C:\\keys\\a.pem"), ("MODE", "production"), ("x", "@scope/server-filesystem"), ("AUTH", "false")]:
        assert not looks_secret(name, value), (name, value)
    assert secret_argument("--token", "abc") == "abc" and secret_argument("", "--api-key=abc") == "abc" and secret_argument("-y", "some-package") is None
    assert secret_argument("", "postgres://user:pass@host/db") and not secret_argument("", "https://example.com/mcp")


# Agents

def choose(client, *items):
    return mutate(client, "PUT", CHOICE, dict(items=[dict(server_id=server["server_id"], tools=tools) for server, tools in items]))


def test_the_choice_of_an_agent(client, registered, keys, tmp_path):
    server = add(client, notes(tmp_path))
    assert code(choose(client, (server, None))) == (409, "approval_needed")
    approve(client, server)
    response = choose(client, (server, ["look"]))
    contract_response(response, "/projects/{project_id}/agents/{agent_id}/mcp-servers", "put")
    assert response.json()["items"] == [dict(server_id=server["server_id"], name="notes", tools=["look"], problem=None)]
    assert client.get("/api/v1" + CHOICE).json() == response.json()
    assert client.get("/api/v1" + P + "/agents/fable/mcp-servers").json() == dict(items=[])
    assert [agent["agent_id"] for agent in listed(client)[0]["agents"]] == ["codex"]
    assert server["server_id"] not in client.get("/api/v1" + P).text  # not in the project's JSON

    mutate(client, "PUT", "/mcp-servers/" + server["server_id"], notes(tmp_path, "--era", "both"))
    assert "approval" in client.get("/api/v1" + CHOICE).json()["items"][0]["problem"]
    assert mutate(client, "DELETE", "/mcp-servers/" + server["server_id"]).json() == dict(server_id=server["server_id"], deleted=True)
    assert client.get("/api/v1" + CHOICE).json() == dict(items=[]) and keys.saved == {}


def test_servers_that_a_cli_cannot_start(client, registered, tmp_path):
    own = approve(client, add(client, notes(tmp_path, folder=str(tmp_path))))
    twin = approve(client, add(client, notes(tmp_path, name="diary")))
    critical = approve(client, add(client, notes(tmp_path, name="odd", values=[dict(name="CODEX_HOME", secret=True, value=SECRET)])))
    assert code(choose(client, (own, None), (twin, None))) == (422, "unsupported_server")  # the same secret name twice
    assert code(choose(client, (critical, None))) == (422, "unsupported_server")
    assert choose(client, (own, None)).status_code == 200
    refused = mutate(client, "PUT", P + "/agents/fable/mcp-servers", dict(items=[dict(server_id=own["server_id"], tools=None)]))
    assert code(refused) == (422, "unsupported_server") and "Claude starts every server in the same folder" in refused.json()["message"]


def test_agents_themselves_cannot_reach_the_servers(live, tmp_path):
    client, app, _ = live
    app.state.runtime.delay = 0.8
    app.state.runtime.connections.keys = MemoryKeys()
    server = add(client, notes(tmp_path))
    call = mutate(client, "POST", A + "/call", dict(thread_ref=REF)).json()
    active = poll(client, P + "/calls/" + call["delivery_id"], lambda d: d["state"] == "running").json()
    secret = app.state.runtime.issue_credential("mas-self", "codex", active["run_id"])
    app.state.store.db.commit()
    headers = {"Authorization": "Bearer " + secret, "Idempotency-Key": "agent-mcp-key"}
    path = "/api/v1/mcp-servers/" + server["server_id"]
    for method, url, data in [("GET", "/api/v1/mcp-servers", None), ("GET", "/api/v1/mcp-servers/import", None), ("POST", path + "/test", None),
                              ("POST", path + "/approve", dict(digest=server["digest"])), ("GET", "/api/v1" + CHOICE, None), ("PUT", "/api/v1" + CHOICE, dict(items=[]))]:
        assert client.request(method, url, json=data, headers=headers).status_code == 403, (method, url)


def test_a_run_gets_the_chosen_server_or_does_not_start(real_runtime, tmp_path):
    client, app, _, _ = real_runtime
    keys = app.state.runtime.connections.keys = MemoryKeys()
    server = approve(client, add(client, notes(tmp_path)))
    choose(client, (server, ["look"]))

    def call():
        return mutate(client, "POST", A + "/call", dict(thread_ref=REF))

    first = call().json()
    poll(client, P + "/calls/" + first["delivery_id"], lambda d: d["state"] == "failed" and d["reason"] == "missing_reply")
    run, = started(tmp_path, "codex")
    assert "mcp_servers.notes.enabled_tools=['look']" in run["argv"] and "NOTES_TOKEN" in run["keys"] and SECRET not in str(run)

    keys.saved.clear()  # removed in Windows by hand
    second = call().json()
    done = poll(client, P + "/calls/" + second["delivery_id"], lambda d: d["state"] == "failed").json()
    assert done["reason"].startswith('mcp_server_problem: "notes" cannot start. The value of NOTES_TOKEN')
    assert app.state.runtime.status("mas-self", "codex")["queue_paused"]
    mutate(client, "PUT", "/mcp-servers/" + server["server_id"], notes(tmp_path, "--era", "both"))
    refused = call()
    assert code(refused) == (409, "mcp_server_problem") and "not approved" in refused.json()["message"]
    assert len(started(tmp_path, "codex")) == 1

    choose(client)  # without the server the agent works again
    mutate(client, "POST", A + "/resume-queue")
    third = call().json()
    poll(client, P + "/calls/" + third["delivery_id"], lambda d: d["state"] == "failed" and d["reason"] == "missing_reply")
    assert "mcp_servers" not in str(started(tmp_path, "codex")[1]["argv"])


# Import: only made-up settings files

@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    (folder / ".codex").mkdir(parents=True)
    return folder


@pytest.fixture
def importing(tmp_path, home, keys):
    from fastapi.testclient import TestClient
    from conftest import open_session
    app = create_app(tmp_path / "state", CONTRACT, capabilities={}, keys=keys, settings_home=home)
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        open_session(client, app)
        yield client, app
    app.state.store.db.close()


def sources(client):
    response = client.get("/api/v1/mcp-servers/import")
    assert response.status_code == 200, response.text
    contract_response(response, "/mcp-servers/import")
    return response.json()["items"]


def test_import(importing, home, keys, config):
    client, app = importing
    assert sources(client) == []
    claude = home / ".claude.json"
    claude.write_text(json.dumps(dict(
        oauthAccount=dict(accessToken="must-never-appear"),
        mcpServers={
            "My notes_": dict(command=sys.executable, args=["server.py"], env=dict(NOTES_TOKEN=SECRET, MODE="fast", LATER="${LATER}")),
            "maps": dict(type="http", url="https://maps.example.com/mcp", headers={"Authorization": "Bearer " + SECRET}),
            "old": dict(type="sse", url="https://old.example.com/sse"),
            "argument": dict(command=sys.executable, args=["--api-key", SECRET]),
            "query": dict(type="http", url="https://q.example.com/mcp?key=" + SECRET),
            "gone": dict(command="no-such-program-4711"), "odd": "text", "wrong": dict(command=["a", SECRET])},
        projects={"D:/one": dict(mcpServers=dict(maps=dict(type="http", url="https://two.example.com/mcp"))), "D:/two": dict(history=[])})), encoding="utf-8")
    codex = home / ".codex/config.toml"
    codex.write_text(f'''model = "x"
[mcp_servers.git_hub]
url = "https://git.example.com/mcp"
bearer_token_env_var = "GITHUB_TOKEN"
[mcp_servers.tools]
command = '{sys.executable}'
env_vars = ["TOOL_KEY"]
''', encoding="utf-8")
    Path(config["project"]["root"], ".mcp.json").write_text('{"mcpServers": {"broken": ', encoding="utf-8")
    assert mutate(client, "POST", "/projects", config).status_code == 201
    before = [path.read_bytes() for path in (claude, codex)]

    found = sources(client)
    assert [source["label"] for source in found] == ["Claude, all projects", "Claude, only in D:/one", "Project Multi-agents system", "Codex"]
    assert found[2]["problem"] == "The file is not valid JSON."
    text = json.dumps(found)
    assert SECRET not in text and "must-never-appear" not in text
    items = {item["original_name"]: item for item in found[0]["items"]}
    assert items["My notes_"]["name"] == "My-notes" and items["My notes_"]["problem"] is None
    assert items["My notes_"]["values"] == [
        dict(name="NOTES_TOKEN", secret=True, value=None, hint="4711"), dict(name="MODE", secret=False, value="fast", hint=None),
        dict(name="LATER", secret=True, value=None, hint=None)]
    assert all(items[name]["problem"] for name in ("old", "argument", "query", "gone", "odd", "wrong"))
    assert items["argument"]["arguments"] == ["--api-key", "[secret]"] and items["query"]["address"].endswith("?[hidden]")
    assert found[1]["items"][0]["name"] == "maps-2"
    github, tools = found[3]["items"]
    assert github["name"] == "git-hub" and github["values"] == [dict(name="Authorization", secret=True, value=None, hint=None)]
    assert tools["values"][0]["name"] == "TOOL_KEY"

    chosen = [dict(import_id=items["My notes_"]["import_id"], secret=["MODE"]), dict(import_id=items["maps"]["import_id"])]
    keys.broken = True
    assert code(mutate(client, "POST", "/mcp-servers/import", dict(items=chosen))) == (503, "key_store_unavailable") and listed(client) == []
    keys.broken = False
    response = mutate(client, "POST", "/mcp-servers/import", dict(items=chosen))
    assert response.status_code == 201, response.text
    contract_response(response, "/mcp-servers/import", "post", "201")
    copied, maps = response.json()["items"]
    assert copied["approved_at"] is None and copied["problem"] == "Enter the value of LATER." and maps["problem"] is None
    assert {value["name"]: value["secret"] for value in copied["values"]} == dict(NOTES_TOKEN=True, MODE=True, LATER=True)
    assert sorted(value for _, value in keys.saved.values()) == sorted([SECRET, "fast", "Bearer " + SECRET])
    assert SECRET not in everything_stored(app)
    assert [path.read_bytes() for path in (claude, codex)] == before
    assert {item["original_name"]: item["already_listed"] for item in sources(client)[0]["items"]}["maps"]
    approve(client, copied)
    assert code(mutate(client, "POST", f"/mcp-servers/{copied['server_id']}/test")) == (409, "mcp_server_problem")

    claude.write_text("{}", encoding="utf-8")
    assert code(mutate(client, "POST", "/mcp-servers/import", dict(items=[dict(import_id=items["maps"]["import_id"])]))) == (409, "import_changed")


def test_a_failed_import_leaves_no_secret_behind(importing, home, keys):
    client, _ = importing
    (home / ".claude.json").write_text(json.dumps(dict(mcpServers={
        name: dict(command=sys.executable, env=dict(TOKEN=SECRET)) for name in ("one", "two")})), encoding="utf-8")
    put, count = keys.put, []

    def second_fails(*given):
        count.append(1)
        if len(count) == 2:
            raise KeyStoreUnavailable("Windows Credential Manager is full.")
        put(*given)
    keys.put = second_fails
    chosen = [dict(import_id=item["import_id"]) for item in sources(client)[0]["items"]]
    assert code(mutate(client, "POST", "/mcp-servers/import", dict(items=chosen))) == (503, "key_store_unavailable")
    assert keys.saved == {} and listed(client) == []


def test_a_remote_server_through_the_api(client, registered):
    with HttpServer(key="Bearer " + SECRET) as http:
        server = approve(client, add(client, dict(name="maps", kind="remote", address=http.url, values=[dict(name="Authorization", secret=True, value="Bearer " + SECRET)])))
        found = mutate(client, "POST", f"/mcp-servers/{server['server_id']}/test").json()
        assert found["last_test"]["ok"] and len(found["tools"]) == 3
