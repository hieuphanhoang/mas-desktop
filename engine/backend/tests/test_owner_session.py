"""Owner session proof, clean stop, the pipe to MAS Desktop and a look at existing state."""
import asyncio
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from fastapi.testclient import TestClient
import psutil
import pytest

from conftest import CONTRACT, mutate, open_session, write_log
from mas_backend import cli
from mas_backend.app import create_app
from mas_backend.instance import PROBE_HEADER, state_lock
from mas_backend.owner import MAX_START_TOKENS
from mas_backend.runtime import Runtime
from mas_backend.state_backup import last_version
from mas_backend.store import Store
from test_api import contract_response
from test_phase4a_packaging import put, source, wait_until
from test_runtime import A, P, REF, live, poll

SESSION = "/api/v1/session"
SECRET = "5e" * 32


# --- session -------------------------------------------------------------

def test_session_needs_a_proof(app):
    owner = app.state.owner
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        for headers in ({}, {"X-MAS-Owner-Secret": "0" * 64}, {"X-MAS-Owner-Secret": ""}, {"X-MAS-Start-Token": "0" * 48},
                        {"X-MAS-Start-Token": ""}, {"X-MAS-Owner-Secret": b"\xff\xfe"}, {"Cookie": "mas_session=guess"}):
            response = client.get(SESSION, headers=headers)
            assert response.status_code == 401 and response.json()["code"] == "owner_session_required"
            assert "set-cookie" not in response.headers
        contract_response(response, "/session", status="default")
        token = owner.start_token()
        first = client.get(SESSION, headers={"X-MAS-Start-Token": token})
        assert first.status_code == 200 and owner.secret not in first.text
        assert client.get(SESSION).json() == first.json()
        assert client.get("/api/v1/projects").status_code == 200
        cookie = client.cookies["mas_session"]
        client.cookies.clear()
        assert client.get(SESSION, headers={"X-MAS-Start-Token": token}).status_code == 401  # used
    database = b"".join(path.read_bytes() for path in app.state.store.directory.glob("registry.sqlite3*"))
    assert cookie.encode() not in database and token.encode() not in database


def test_a_database_keeps_its_id_and_no_two_have_the_same(app, tmp_path):
    with TestClient(app, base_url="http://127.0.0.1:8766") as client:
        opened = client.get(SESSION, headers={"X-MAS-Start-Token": app.state.owner.start_token()})
        contract_response(opened, "/session")
    known = opened.json()["database_id"]
    assert Store(app.state.store.directory).database_id == known != Store(tmp_path / "another").database_id


def test_unused_start_tokens_are_limited(app):
    owner = app.state.owner
    tokens = [owner.start_token() for _ in range(MAX_START_TOKENS + 1)]
    assert not owner.proves(None, tokens[0])
    assert all(owner.proves(None, token) for token in tokens[1:])
    assert not owner.start_tokens


def test_old_browser_sessions_leave_the_database(tmp_path):
    store = Store(tmp_path)
    store.put("session", "cookie-in-plain-text", dict(csrf_token="x", expires_at="2999-01-01"))
    store.put("session", "mas-self:codex:1", dict(session_id="kept"))
    store.db.commit()
    store.db.close()
    store = Store(tmp_path)
    assert store.documents("session") == [dict(session_id="kept")]
    store.db.close()


def test_another_local_port_is_another_program(client):
    assert client.get("/api/v1/projects", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.get("/", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    allowed = {"Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:5173"}
    assert client.get("/api/v1/projects", headers=allowed).status_code == 200
    assert client.get("/api/v1/projects", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_retry_after_a_new_session_does_not_run_twice(client, app, config):
    created = mutate(client, "POST", "/projects", config, key="create-once")
    assert created.status_code == 201
    client.cookies.clear()
    assert mutate(client, "POST", "/projects", config, key="create-once").status_code == 401
    open_session(client, app)
    assert mutate(client, "POST", "/projects", config, key="create-once").json() == created.json()
    assert mutate(client, "POST", "/projects", config).status_code == 409


def test_expired_session_ends_requests_and_streams(client, app, registered):
    allowed = []

    async def follow():
        stream = app.state.events.stream("mas-self", 0, lambda: bool(allowed), disconnected)
        return [frame async for frame in stream]

    async def disconnected():
        return False

    assert asyncio.run(follow()) == []
    for session in app.state.owner.sessions.values():
        session["expires_at"] = "2000-01-01T00:00:00Z"
    assert client.get("/api/v1/projects").status_code == 401
    assert client.get("/api/v1" + P + "/events").status_code == 401


def test_only_files_of_the_app_may_run(client):
    for path in ("/", "/api/v1/projects"):
        policy = client.get(path).headers["content-security-policy"]
        assert "default-src 'none'" in policy and "script-src 'self';" in policy and "frame-ancestors 'none'" in policy


# --- service -------------------------------------------------------------

def test_service_routes_and_who_may_use_them(app, client, tmp_path):
    client.headers.pop("X-MAS-CSRF")
    assert mutate(client, "POST", "/service/stop", dict(runs="finish")).status_code == 403
    assert client.post("/api/v1/service/start-token").status_code == 403
    client.cookies.clear()
    assert client.get("/api/v1/service").status_code == 401

    app.state.instance_token = "i" * 48
    client.headers[PROBE_HEADER] = "i" * 48
    status = client.get("/api/v1/service")
    contract_response(status, "/service")
    assert status.json() == dict(state="running", started_by="command", runs=[], queued_count=0, terminals=[], answers=[], next_run=None)
    for path in ("/projects", "/capabilities", "/session", "/inbox"):
        assert client.get("/api/v1" + path).status_code == 401
    created = client.post("/api/v1/service/start-token")
    contract_response(created, "/service/start-token", "post", "201")
    assert client.get(SESSION, headers={"X-MAS-Start-Token": created.json()["start_token"]}).status_code == 200
    client.cookies.clear()
    assert client.post("/api/v1/service/stop", json=dict(runs="finish")).status_code == 422  # no key
    for bad in (None, {}, dict(runs="now"), dict(runs="finish", force=True)):
        assert mutate(client, "POST", "/service/stop", bad).status_code == 422
    client.headers[PROBE_HEADER] = "i" * 47
    assert client.get("/api/v1/service").status_code == 401

    desktop = create_app(tmp_path / "desktop", CONTRACT, capabilities={}, owner_secret=SECRET)
    desktop.state.instance_token = "i" * 48
    with TestClient(desktop, base_url="http://127.0.0.1:8766", headers={PROBE_HEADER: "i" * 48}) as window:
        assert window.get("/api/v1/health").headers["X-MAS-Instance-Match"] == "true"
        assert window.get("/api/v1/service").status_code == 401
        assert window.post("/api/v1/service/start-token").status_code == 401
        assert mutate(window, "POST", "/service/stop", dict(runs="cancel")).status_code == 401
        open_session(window, desktop)
        assert window.get("/api/v1/service").json()["started_by"] == "desktop"
    desktop.state.store.db.close()


def start_two_calls(client):
    """One runs and one waits: the same agent never runs twice at once."""
    first, second = (mutate(client, "POST", A + "/call", dict(thread_ref=REF)).json() for _ in range(2))
    poll(client, P + "/calls/" + first["delivery_id"], lambda d: d["state"] == "running")
    return first["delivery_id"], second["delivery_id"]


def test_stop_after_the_runs_finish(live):
    client, app, _ = live
    stopped = threading.Event()
    app.state.shutdown = stopped.set
    first, second = start_two_calls(client)
    assert client.get("/api/v1/projects").json()["items"][0]["active_run_count"] == 1
    response = mutate(client, "POST", "/service/stop", dict(runs="finish"))
    contract_response(response, "/service/stop", "post", "202")
    status = response.json()
    assert (status["state"], status["queued_count"]) == ("stopping", 1)
    assert [(run["delivery_id"], run["agent_name"]) for run in status["runs"]] == [(first, "Codex")]
    assert not stopped.is_set()
    assert mutate(client, "POST", A + "/resume-window").json()["code"] == "service_stopping"
    assert stopped.wait(5)
    # This fake writes no reply, so the finished run counts as "missing_reply".
    done = client.get(f"/api/v1{P}/calls/{first}").json()
    assert (done["state"], done["process_outcome"]) == ("failed", "succeeded")
    assert client.get(f"/api/v1{P}/calls/{second}").json()["state"] == "queued"
    assert client.get("/api/v1/projects").json()["items"][0]["active_run_count"] == 0


def test_stop_now_cancels_runs_and_leaves_nothing_unknown(live):
    client, app, _ = live
    stopped = threading.Event()
    app.state.shutdown = stopped.set
    first, second = start_two_calls(client)
    assert mutate(client, "POST", "/service/stop", dict(runs="cancel")).status_code == 202
    assert stopped.is_set()
    client.portal.call(app.state.runtime.close)  # what the server does next
    runtime = app.state.runtime
    after_restart = Runtime(app.state.store, runtime.logs, runtime.handoff, {}, fake=True)
    assert after_restart.delivery("mas-self", first)["state"] == "cancelled"
    assert after_restart.delivery("mas-self", second)["state"] == "queued"
    status = after_restart.status("mas-self", "codex")
    assert (status["state"], status["queue_paused"], status["active_run_id"]) == ("idle", False, None)


# --- the pipe to MAS Desktop ---------------------------------------------

@pytest.fixture
def desktop(tmp_path):
    """Start the engine as the window does, with real pipes."""
    started = []

    def start(*options, secret=SECRET, state="state"):
        env = dict(os.environ, PATH=os.path.join(os.environ.get("SYSTEMROOT", "/"), "System32") if os.name == "nt" else "/usr/bin:/bin",
                   MAS_PATH_ONLY="1")  # no real CLI is looked up or checked
        process = subprocess.Popen([sys.executable, "-m", "mas_backend", "serve", "--shell", "--port", "0",
                                    "--state-dir", str(tmp_path / state), *options],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        started.append(process)
        process.stdin.write(json.dumps(dict(secret=secret)).encode() + b"\n")
        process.stdin.flush()
        return process, json.loads(process.stdout.readline())

    yield start
    for process in started:
        if process.poll() is None:
            process.kill()
        process.communicate()


def ask(port, path, **headers):
    request = Request(f"http://127.0.0.1:{port}/api/v1{path}", headers={k.replace("_", "-"): v for k, v in headers.items()})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=5) as response:
            return response.status, response.headers
    except HTTPError as error:
        return error.code, error.headers


def test_engine_lives_and_ends_with_the_window(desktop, tmp_path):
    process, ready = desktop("--fake-adapter")
    assert ready["event"] == "ready"
    port = ready["port"]
    record = (tmp_path / "state/instance.json").read_text()
    assert json.loads(record)["pid"] == ready["pid"] and SECRET not in record
    assert ask(port, "/session")[0] == 401
    assert ask(port, "/service", **{PROBE_HEADER: json.loads(record)["token"]})[0] == 401
    status, headers = ask(port, "/session", X_MAS_Owner_Secret=SECRET)
    assert status == 200
    session = headers["Set-Cookie"].split(";")[0]
    assert ask(port, "/service", Cookie=session)[0] == 200
    db = sqlite3.connect(tmp_path / "state/registry.sqlite3")
    assert last_version(db)["version"] == version("mas-backend")  # noted at the first start
    db.close()
    # Agents and terminals inherit from this process, so its environment must not hold the secret.
    engine = psutil.Process(ready["pid"])
    assert SECRET not in str([engine.cmdline(), engine.environ()])

    # A second window, or mas web, finds the state directory in use.
    other, failed = desktop()
    assert (failed["event"], failed["code"]) == ("failed", "state_locked") and other.wait(10) == 2
    with pytest.raises(SystemExit):
        cli.main(["web", "--no-browser", "--state-dir", str(tmp_path / "state")])

    process.stdin.close()
    assert json.loads(process.stdout.readline()) == dict(event="stopped")
    assert process.wait(20) == 0
    assert not (tmp_path / "state/instance.json").exists()
    kept = process.stderr.read() + b"".join(path.read_bytes() for path in (tmp_path / "state").rglob("*") if path.is_file())
    assert b"SQLite format 3" in kept
    for value in (SECRET, session.split("=")[1]):
        assert value.encode() not in kept


def test_window_gone_during_the_start(tmp_path):
    process = subprocess.Popen([sys.executable, "-m", "mas_backend", "serve", "--shell", "--port", "0",
                                "--state-dir", str(tmp_path / "state")],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    process.communicate(json.dumps(dict(secret=SECRET)).encode() + b"\n", timeout=30)
    assert process.returncode == 0 and not (tmp_path / "state/instance.json").exists()


def test_failed_starts_say_why(desktop, tmp_path):
    process, failed = desktop(secret="too short")
    assert failed["code"] == "cannot_start" and "start secret" in failed["message"] and process.wait(10) == 2
    with socket.create_server(("127.0.0.1", 0)) as busy:
        process, failed = desktop("--port", str(busy.getsockname()[1]))
        assert failed["code"] == "port_unavailable" and process.wait(10) == 2
    (tmp_path / "moved").mkdir()
    (tmp_path / "moved/migrated.json").write_text(json.dumps(dict(migrated_to="D:/elsewhere")))
    process, failed = desktop(state="moved")
    assert failed["code"] == "cannot_start" and "D:/elsewhere" in failed["message"] and process.wait(10) == 2
    newer = Store(tmp_path / "newer")
    newer.put("engine", "version", dict(version="99.0.0", build=None))
    newer.db.commit()
    newer.db.close()
    process, failed = desktop(state="newer")
    assert failed["code"] == "cannot_start" and "last used by MAS 99.0.0" in failed["message"] and process.wait(10) == 2


# --- existing state ------------------------------------------------------

def snapshot(directory):
    return {path.relative_to(directory): (path.stat().st_mtime_ns, path.is_file() and path.read_bytes())
            for path in directory.rglob("*")}


def test_state_info_reads_without_writing(source, tmp_path, config, capsys):
    store = Store(source)
    store.register(config)
    store.db.commit()
    store.db.close()
    for kind, state in (("delivery", "queued"), ("resume_window", "open")):
        put(source, kind, state)
    # A crash leaves the last commits in the WAL.
    live = Store(source)
    live.put("delivery", "second", dict(state="uncertain"))
    live.db.commit()
    crashed = tmp_path / "crashed"
    shutil.copytree(source, crashed)
    live.db.close()
    assert (crashed / "registry.sqlite3-wal").stat().st_size
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "registry.sqlite3").write_bytes(b"not a database" * 100)
    before = snapshot(tmp_path)
    missing = tmp_path / "missing"
    with state_lock(tmp_path / "running"):
        cli.main(["state-info", *map(str, (crashed, missing, broken, tmp_path / "running"))])
    seen = json.loads(capsys.readouterr().out)
    known = dict(registry=True, in_use=False, projects=1, queued=1, unfinished=1, terminals=1, problem=None)
    assert seen[0] == dict(known, path=str(crashed))
    assert (seen[1]["registry"], seen[1]["in_use"], seen[1]["problem"]) == (False, False, None) and not missing.exists()
    assert "not a database" in seen[2]["problem"]
    assert seen[3]["in_use"] is True
    after = snapshot(tmp_path)
    assert {k: v for k, v in after.items() if k.parts[0] != "running"} == before


# --- Owner replies without uv --------------------------------------------

def test_owner_reply_needs_only_the_engines_python(client, app, config, monkeypatch):
    write_log(config)
    mutate(client, "POST", "/projects", config)
    monkeypatch.setenv("PATH", "")
    route = P + "/logs/main/threads/ASK-001"
    revision = client.get("/api/v1" + route).json()["metadata"]["revision"]
    body = dict(body="Approved", expected_revision=revision)
    handoff = app.state.runtime.handoff
    trusted, handoff.cli = handoff.cli, Path("missing.py")
    for _ in range(2):  # no write was tried, so the log stays usable
        assert mutate(client, "POST", route + "/reply", body).json()["code"] == "handoff_unavailable"
    handoff.cli = trusted
    reply = mutate(client, "POST", route + "/reply", body)
    assert reply.status_code == 201 and reply.json()["sync_state"] == "synced", reply.text
