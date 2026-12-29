"""Closed runs and the login check before anything is sent. Fake CLIs only."""
import asyncio
import json
from pathlib import Path
import time

import pytest

from mas_backend.adapters import Adapter, AdapterError, Request, clean_environment
from mas_backend.closed_runs import MAX_NOTES, codex_options, note_folders, project_notes
from mas_backend.connections import Login, sign_in
from conftest import mutate
from test_adapters import fake, real_runtime, turn
from test_resume_window import SESSION
from test_runtime import A, P, REF, poll

KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
        "CODEX_ACCESS_TOKEN", "GEMINI_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "OPENROUTER_API_KEY")
PROVIDER = dict(claude="anthropic", codex="openai", opencode="google")
VARIABLE = dict(claude="ANTHROPIC_API_KEY", codex="CODEX_API_KEY", opencode="OPENCODE_AUTH_CONTENT")
HARNESSES = list(PROVIDER)


def started(directory, harness):
    path = directory / (harness + ".jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def one_run(adapter, directory, **options):
    request = Request("google/exact" if adapter.harness == "opencode" else "exact", directory, state_dir=directory / "state", **options)
    events, output = [], []
    result = asyncio.run(adapter.run(request, prompt="Question", timeout=5, cancelled=lambda: False, on_session=lambda _: None,
                                     on_output=lambda _, text: output.append(text), on_event=events.append))
    return result, events, "".join(output)


@pytest.mark.parametrize("harness", HARNESSES)
def test_only_the_key_of_the_connection_reaches_a_run(harness, tmp_path, monkeypatch):
    for name in KEYS:
        monkeypatch.setenv(name, "key-of-this-computer")
    for name in ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "OLLAMA_HOST"):
        monkeypatch.setenv(name, "http://elsewhere.invalid")
    assert not {*KEYS, "ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "OLLAMA_HOST"} & clean_environment().keys()
    result, _, _ = one_run(fake(harness, tmp_path), tmp_path)
    assert result.reason is None and result.login in ("Claude max", "ChatGPT", "opencode's own logins")
    login = Login("one", "My key", "api_key", PROVIDER[harness], None, "fake-key-of-the-connection")
    result, _, output = one_run(fake(harness, tmp_path), tmp_path, login=login)
    assert result.reason is None and result.login == "API key ...tion" and login.key not in output
    subscription, key = started(tmp_path, harness)
    assert subscription["keys"] == [] and key["keys"] == [VARIABLE[harness]]
    assert login.key not in str(key["argv"])


@pytest.mark.parametrize("name,text", [
    (".opencode/plugin/a.js", ""), (".opencode/plugins/a.ts", ""), ("opencode.json", '{"plugin": ["./a.js"]}'),
    (".opencode/opencode.jsonc", '{"plugins": ["a"]}'), ("opencode.json", '{"pl\\u0075gin": ["a"]}'),
])
def test_opencode_does_not_start_where_the_project_brings_plugins(name, text, tmp_path):
    (tmp_path / ".git").mkdir()
    path, below = tmp_path / name, tmp_path / "below"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    below.mkdir()
    for folder in (tmp_path, below):
        result, _, _ = one_run(fake("opencode", folder), folder)
        assert result.reason.startswith("unsupported_configuration: ") and path.name in result.reason
        assert not started(folder, "opencode")


def test_opencode_starts_with_harmless_project_settings_and_an_empty_home(tmp_path):
    (tmp_path / "opencode.json").write_text('{"model": "a/b"}', encoding="utf-8")
    (tmp_path / ".opencode/agent").mkdir(parents=True)
    adapter = fake("opencode", tmp_path)
    assert one_run(adapter, tmp_path)[0].reason is None
    env = adapter.environment(Request("a/b", tmp_path, state_dir=tmp_path / "state"))
    assert env["OPENCODE_TEST_HOME"] == str(tmp_path / "state/opencode-home")
    assert env["NoDefaultCurrentDirectoryInExePath"] == "1"


@pytest.mark.parametrize("harness,scenario,code", [
    ("claude", "signed_out", "sign_in_needed"), ("claude", "key_login", "login_unclear"), ("claude", "elsewhere", "login_unclear"),
    ("codex", "signed_out", "sign_in_needed"), ("codex", "key_login", "login_unclear"), ("opencode", "key_login", "login_unclear"),
])
def test_nothing_is_sent_with_another_login(harness, scenario, code, tmp_path):
    result, events, _ = one_run(fake(harness, tmp_path, scenario), tmp_path)
    assert result.reason.startswith(code + ": ") and result.reason.endswith("Nothing was sent.")
    assert not result.uncertain and result.session_id is None
    assert not started(tmp_path, harness) and not events  # the prompt never arrived


def test_a_key_connection_is_refused_when_claude_would_use_something_else(tmp_path):
    login = Login("one", "My key", "api_key", "anthropic", None, "fake-key-of-the-connection")
    result, _, _ = one_run(fake("claude", tmp_path, "key_login"), tmp_path, login=login)
    assert result.reason.startswith("login_unclear: Claude would not use the API key") and not started(tmp_path, "claude")


def test_stop_and_time_limit_work_during_the_login_check(tmp_path):
    began = time.monotonic()
    result, _, _ = turn(fake("claude", tmp_path, "silent_gate"), tmp_path, cancelled=lambda: time.monotonic() - began > 1)
    assert result.cancelled and time.monotonic() - began < 5
    result, _, _ = turn(fake("claude", tmp_path, "silent_gate"), tmp_path, timeout=1)
    assert result.reason == "run_timeout" and not result.uncertain and not started(tmp_path, "claude")


@pytest.mark.parametrize("harness", HARNESSES)
def test_login_check_alone_starts_no_turn(harness, tmp_path):
    check = lambda scenario: asyncio.run(fake(harness, tmp_path, scenario).check_login(sign_in(harness), state_dir=tmp_path / "state"))
    assert check("success")
    with pytest.raises(AdapterError, match="^login_unclear: "):
        check("key_login")
    assert not started(tmp_path, harness)
    with pytest.raises(AdapterError, match="^not_installed: "):
        asyncio.run(Adapter(harness, []).check_login(sign_in(harness), state_dir=tmp_path))


def test_every_claude_run_is_closed(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
    adapter = Adapter("claude", ["claude.exe"])
    for profile, sources, notes in (("default", "user", True), ("member", "user", True), ("read_only", "", False)):
        argv = adapter.argv(Request("exact", tmp_path, permission_profile=profile, state_dir=tmp_path / "state"), "id")
        assert "--strict-mcp-config" in argv and argv[argv.index("--mcp-config") + 1] == '{"mcpServers":{}}'
        assert argv[argv.index("--setting-sources") + 1] == sources
        assert ("--append-system-prompt-file" in argv) is notes
        if notes:
            text = Path(argv[argv.index("--append-system-prompt-file") + 1]).read_text(encoding="utf-8")
            assert "Use tabs." in text and (tmp_path / "AGENTS.md").as_posix() in text
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep" and "--settings" not in argv
    smoke = adapter.argv(Request("exact", tmp_path, smoke=True, permission_profile="member", state_dir=tmp_path / "state"), "id")
    assert smoke[smoke.index("--tools") + 1] == "" and "--settings" not in smoke


def test_every_codex_run_is_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "home"))
    adapter = Adapter("codex", ["codex.exe"])
    for profile, sandbox in (("default", "workspace-write"), ("member", "workspace-write"), ("read_only", "read-only")):
        argv = adapter.argv(Request("exact", tmp_path, effort="low", permission_profile=profile))
        assert argv[1] == "exec" and argv[-1] == "-" and argv[argv.index("--sandbox") + 1] == sandbox
        assert {"--ignore-user-config", "--no-subagents"} <= set(argv) and argv[argv.index("--effort") + 1] == "low"
        assert [argv[i + 1] for i, arg in enumerate(argv) if arg == "--disable"] == ["apps", "plugins"]
        assert ("project_doc_max_bytes=0" in argv) is (profile == "read_only")
        assert not any("windows.sandbox" in arg for arg in argv)
        # Codex takes this choice only for a new session, which then keeps it.
        continued = adapter.argv(Request("exact", tmp_path, SESSION, effort="low", permission_profile=profile))
        assert continued[-3:] == ["resume", SESSION, "-"] and continued[:-3] == [arg for arg in argv[:-1] if arg != "--no-subagents"]


def test_one_value_of_the_codex_settings_is_used(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    (home / "config.toml").write_text('model_provider = "elsewhere"\n[windows]\nsandbox = "elevated"\n', encoding="utf-8")
    assert 'windows.sandbox="elevated"' in codex_options() and "elsewhere" not in str(codex_options())
    for text in ('[windows]\nsandbox = "off; rm"', 'windows = "x"', "not toml ["):
        (home / "config.toml").write_text(text, encoding="utf-8")
        assert not any("windows" in arg for arg in codex_options())


def test_codex_terminal_switches_off_the_servers_codex_names(tmp_path):
    adapter = fake("codex", tmp_path)
    request = Request("exact", tmp_path, SESSION, effort="high")
    argv, _ = asyncio.run(adapter.terminal(request, {}))
    options = argv[len(adapter.command):]
    assert [arg for arg in options if arg.startswith("mcp_servers.")] == ["mcp_servers.mail.enabled=false", "mcp_servers.odd-1.enabled=false"]
    assert options[-4:] == ["resume", SESSION, "-C", str(tmp_path)] and "exec" not in options and "--json" not in options
    adapter.command += ["--servers", "mail,with space"]
    with pytest.raises(AdapterError, match='cannot switch off the MCP server "with space"'):
        asyncio.run(adapter.terminal(request, {}))
    with pytest.raises(AdapterError, match="could not list"):
        asyncio.run(Adapter("codex", ["no-such-program"]).terminal(request, {}))


def test_project_notes_from_the_top_of_the_project_down(tmp_path):
    outside, root = tmp_path, tmp_path / "root"
    work = root / "apps/one"
    work.mkdir(parents=True)
    (outside / "AGENTS.md").write_text("Not of this project", encoding="utf-8")
    (root / "AGENTS.md").write_bytes("\ufeffRules caf\u00e9\r\n".encode("utf-8"))
    (root / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    (work / "CLAUDE.md").write_text("Rules of one", encoding="utf-8")
    (work / "AGENTS.md").write_text("Rules of one", encoding="utf-8")
    notes = project_notes(root, work)
    assert [(path.parent, text) for path, text in notes] == [(root, "Rules caf\u00e9"), (work, "Rules of one")]
    assert note_folders(None, work) == [work]  # a folder without project and repository stands for itself
    (outside / ".git").mkdir()  # the project is a part of a repository
    assert [text for _, text in project_notes(root, work)][0] == "Not of this project"
    (root / ".git").write_text("gitdir: elsewhere", encoding="utf-8")  # its own repository again
    assert note_folders(None, work)[0] == root
    (work / "AGENTS.md").write_text("x" * (MAX_NOTES + 1), encoding="utf-8")
    assert "too long" in project_notes(root, work)[-2][1]


def test_a_login_problem_keeps_the_waiting_work(real_runtime, tmp_path):
    client, app, _, adapters = real_runtime
    adapters["codex"] = fake("codex", tmp_path, "signed_out")
    calls = [mutate(client, "POST", A + "/call", dict(thread_ref=REF)).json() for _ in range(2)]
    done = poll(client, P + "/calls/" + calls[0]["delivery_id"], lambda d: d["state"] == "failed").json()
    assert done["reason"].startswith("sign_in_needed: Codex is not signed in.")
    status = app.state.runtime.status("mas-self", "codex")
    assert status["queue_paused"] and status["state"] == "error"
    assert client.get("/api/v1" + P + "/calls/" + calls[1]["delivery_id"]).json()["state"] == "queued"
    adapters["codex"] = fake("codex", tmp_path)
    mutate(client, "POST", A + "/resume-queue")
    poll(client, P + "/calls/" + calls[1]["delivery_id"], lambda d: d["state"] == "failed" and d["reason"] == "missing_reply")
    rows = client.get("/api/v1" + P + "/calls").json()["items"]
    assert {row["run_connection"]["connection_id"] for row in rows} == {"codex"}
    assert {row["run_connection"]["kind"] for row in rows} == {"sign_in"}


def test_agent_with_a_key_and_a_new_session_after_the_change(real_runtime, tmp_path, keys):
    client, app, _, _ = real_runtime
    runtime = app.state.runtime
    runtime.connections.keys = keys
    created = mutate(client, "POST", "/connections", dict(name="Work key", provider="openai", key="fake-openai-key-9876")).json()
    path = A + "/connection"
    first = mutate(client, "POST", A + "/call", dict(thread_ref=REF)).json()
    poll(client, P + "/calls/" + first["delivery_id"], lambda d: d["state"] == "failed")
    session = runtime.status("mas-self", "codex")["session_id"]
    refused = mutate(client, "PUT", path, dict(connection_id=created["connection_id"]))
    assert refused.status_code == 409 and refused.json()["code"] == "new_session_needed"
    assert runtime.status("mas-self", "codex")["session_id"] == session
    changed = mutate(client, "PUT", path, dict(connection_id=created["connection_id"], start_new_session=True))
    assert changed.status_code == 200 and changed.json()["connection"]["name"] == "Work key"
    status = runtime.status("mas-self", "codex")
    assert status["session_id"] is None and status["session_generation"] == 2
    second = mutate(client, "POST", A + "/call", dict(thread_ref=REF)).json()
    poll(client, P + "/calls/" + second["delivery_id"], lambda d: d["state"] == "failed" and d["reason"] == "missing_reply")
    before, after = started(tmp_path, "codex")
    assert before["keys"] == ["MAS_AGENT_TOKEN"] and after["keys"] == ["CODEX_API_KEY", "MAS_AGENT_TOKEN"]
    assert "resume" not in after["argv"] and "fake-openai-key-9876" not in json.dumps(after)
    keys.saved.clear()  # removed in Windows by hand
    third = mutate(client, "POST", A + "/call", dict(thread_ref=REF)).json()
    done = poll(client, P + "/calls/" + third["delivery_id"], lambda d: d["state"] == "failed").json()
    assert done["reason"].startswith("key_missing: ") and len(started(tmp_path, "codex")) == 2
