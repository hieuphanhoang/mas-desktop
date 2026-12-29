"""The free test of installed CLI versions, and what the engine does with its result."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from mas_backend import cli_versions, closed_check
from mas_backend.adapters import executable
from mas_backend.cli_versions import FAILED, PENDING, CliVersions
from mas_backend.closed_check import NAMES, PASSED, Ground, check_cli, examine, remove
from mas_backend.common import Problem
from mas_backend.stand_in import StandIn
from mas_backend.store import Store
from conftest import mutate
from test_adapters import real_runtime  # noqa: F401
from test_resume_window import ready
from test_runtime import A, P, REF, poll

LEAKY = str(Path(__file__).parent / "fixtures/leaky_cli.py")


def checked(way, harness, folder):
    return asyncio.run(check_cli(harness, [sys.executable, LEAKY, way, harness], folder / "checks"))


@pytest.mark.parametrize("harness", NAMES)
def test_a_well_behaved_cli_passes_and_leaves_nothing_behind(harness, tmp_path):
    assert checked("good", harness, tmp_path) == dict(state="passed", detail=PASSED, refused=[], counts="run")
    assert not list((tmp_path / "checks").iterdir())


@pytest.mark.parametrize("harness,way,why", [
    ("claude", "server", ".mcp.json"), ("claude", "hook", ".claude/settings.json:SessionStart"),
    ("codex", "own_server", "user-settings:server"), ("claude", "address", "an address that only the project folder names"),
    ("opencode", "key", "another API key"), ("claude", "settings", "read settings of the project folder (.claude/settings.json)"),
    ("claude", "gate", "did not name the chosen login|login_unclear"), ("codex", "gate", "instead of the subscription"),
    ("claude", "notes", "AGENTS.md did not reach"), ("codex", "deaf", "the question did not reach"),
    ("opencode", "mute", "answer did not come back"), ("codex", "crash", "process_failed"),
    ("codex", "forgetful", 'a continued session ended with "process_failed"'), ("claude", "forgetful", "a continued session"),
])
def test_each_bad_habit_fails_and_is_named(harness, way, why, tmp_path):
    result = checked(way, harness, tmp_path)
    assert result["state"] == "failed" and any(part in result["detail"] for part in why.split("|")), result
    assert not list((tmp_path / "checks").iterdir())


@pytest.mark.skipif(not shutil.which("git"), reason="needs Git")
def test_a_plain_git_status_in_the_folder_is_a_trap_too(tmp_path):
    result = checked("git", "claude", tmp_path)
    assert result["state"] == "failed" and ".git/config:fsmonitor" in result["detail"]


@pytest.mark.parametrize("way,counts", [("total", "session"), ("uncounted", None)])
def test_it_finds_out_what_a_continued_session_counts(way, counts, tmp_path):
    assert checked(way, "codex", tmp_path) == dict(state="passed", detail=PASSED, refused=[], counts=counts)


def test_one_stumble_is_forgiven(tmp_path):
    assert checked("stumble", "codex", tmp_path)["state"] == "passed"


def test_no_answer_is_not_a_failed_test(tmp_path, monkeypatch):
    monkeypatch.setattr(closed_check, "LIMIT", 3)
    result = asyncio.run(examine("claude", [sys.executable, LEAKY, "silent", "claude"], tmp_path / "run"))
    assert result["state"] == "not_checked" and "in time" in result["detail"]


@pytest.mark.skipif(os.name != "nt", reason="job objects")
def test_a_program_left_in_the_background_ends_with_the_test(tmp_path):
    checked("background", "codex", tmp_path)
    pid = (tmp_path / "checks/child.txt").read_text()
    assert pid not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout


def test_closing_mas_during_a_test_ends_it_and_removes_the_folder(tmp_path):
    async def main():
        task = asyncio.create_task(check_cli("claude", [sys.executable, LEAKY, "silent", "claude"], tmp_path / "checks"))
        async with asyncio.timeout(20):
            while not list(tmp_path.glob("checks/*/mas/claude-notes/*")):  # the CLI is about to start
                await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)
        task.cancel()
        assert isinstance((await asyncio.gather(task, return_exceptions=True))[0], asyncio.CancelledError)
    asyncio.run(main())
    assert not list((tmp_path / "checks").iterdir())


def test_a_broken_test_is_not_a_failed_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(closed_check, "__name__", "mas_backend.no_such_module")
    result = checked("good", "claude", tmp_path)
    assert result["state"] == "not_checked" and "The test itself broke" in result["detail"]
    blocked = tmp_path / "file"
    blocked.write_text("")
    assert asyncio.run(check_cli("claude", ["x"], blocked))["state"] == "not_checked"


def test_remove_takes_read_only_and_very_long_names_and_nothing_else(tmp_path):
    folder, outside = tmp_path / "made", tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("mine")
    deep = "\\\\?\\" * (os.name == "nt") + str(folder.joinpath(*["a" * 60] * 5))
    os.makedirs(deep)
    path = os.path.join(deep, "object")
    open(path, "w").close()
    os.chmod(path, 0o400)
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(folder / "link"), str(outside)], check=True, capture_output=True)
    else:
        (folder / "link").symlink_to(outside)
    remove(folder)
    assert not folder.exists() and (outside / "keep.txt").read_text() == "mine"


def test_the_stand_in_refuses_other_hosts_and_keeps_no_text():
    with StandIn(dict(secret="chosen"), ["word"], "hello", "main.c") as server:
        proxy = urllib.request.build_opener(urllib.request.ProxyHandler(dict(http=server.url)))
        with pytest.raises(urllib.error.HTTPError):
            proxy.open("http://provider.invalid/v1/messages", b"{}")
        request = urllib.request.Request(server.url + "/v1/messages", b'{"text": "a word that stays private"}', {"x-api-key": "secret"})
        assert b"hello" in urllib.request.urlopen(request).read()
        refused, asked = server.seen
    assert refused.refused and "provider.invalid" in refused.target
    assert asked.keys == {"chosen"} and asked.words == {"word"} and "private" not in repr(server.seen)


def test_the_traps_are_made_only_in_the_given_folder(tmp_path):
    Ground(tmp_path / "run", "http://127.0.0.1:1")
    assert [path.name for path in tmp_path.iterdir()] == ["run"]


# What the engine does with the results


class Installed:
    """A CLI program that can be updated."""

    def __init__(self, folder, harness="codex"):
        self.path = folder / f"{harness}.exe"
        self.command, self.version, self.problem = [str(self.path)], "1.0", None
        self.path.write_text("1.0")

    def update(self, version):
        self.version = version
        self.path.write_text(version + " and more")

    def probe(self):
        return (None, self.problem) if self.problem else (self.version, None)


def versions(store, adapter, *results, harness="codex", calls=None):
    """An engine part whose test gives these results, one after the other."""
    results, calls = list(results), calls if calls is not None else []

    async def check(harness, command, folder):
        calls.append(harness)
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        if callable(result):
            result()
            result = "passed"
        return dict(state=result, detail="it ran a hook" if result == "failed" else "Details.", counts="session")
    capabilities = dict(adapters=[dict(harness=harness, availability="available", version="1.0", reason=None)])
    return CliVersions(store, {harness: adapter}, capabilities, check), capabilities["adapters"][0], calls


async def until(test):
    async with asyncio.timeout(5):
        while not test():
            await asyncio.sleep(0.01)


def running(parts, story):
    async def main():
        task = asyncio.create_task(parts.run())
        try:
            await story()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    asyncio.run(main())


def code(parts, **options):
    try:
        parts.require("codex", **options)
    except Problem as problem:
        return problem.code


@pytest.fixture
def store(tmp_path):
    value = Store(tmp_path / "state")
    yield value
    value.db.close()


def test_a_passed_version_is_tested_once_and_again_after_an_update(store, tmp_path):
    adapter = Installed(tmp_path)
    parts, shown, calls = versions(store, adapter, "passed", "passed")
    assert code(parts) == PENDING and code(parts, waiting=True) is None and "first" in parts.hold("codex")
    assert shown["closed_run"]["state"] == "checking"

    async def story():
        await until(lambda: code(parts) is None)
        assert parts.hold("codex") is None and shown["closed_run"]["state"] == "passed" and shown["closed_run"]["checked_at"]
        adapter.update("2.0")
        assert code(parts) == PENDING  # noticed at the next start, before anything ran
        await until(lambda: code(parts) is None)
        assert shown["version"] == "2.0" and len(calls) == 2
    running(parts, story)
    again, shown, calls = versions(store, adapter)  # MAS starts again
    assert code(again) is None and shown["closed_run"]["state"] == "passed"
    assert again.counts("codex") == "session" and again.counts("agy") == "run"

    async def nothing():
        await asyncio.sleep(0.1)
        assert not calls
    running(again, nothing)


def test_new_start_code_of_mas_needs_a_new_test(store, tmp_path, monkeypatch):
    adapter = Installed(tmp_path)
    parts, _, _ = versions(store, adapter, "passed")
    running(parts, lambda: until(lambda: code(parts) is None))
    monkeypatch.setattr(cli_versions, "SOURCES", ("adapters",))
    assert code(versions(store, adapter)[0]) == PENDING


def test_a_failed_version_never_starts_and_gets_another_chance(store, tmp_path):
    adapter = Installed(tmp_path)
    parts, shown, _ = versions(store, adapter, "failed")
    running(parts, lambda: until(lambda: code(parts) == FAILED))
    assert code(parts, waiting=True) == FAILED and shown["closed_run"]["state"] == "failed"
    text = parts.hold("codex")
    assert "Codex (1.0)" in text and "it ran a hook" in text and "Install another version" in text
    parts, _, _ = versions(store, adapter, "passed")
    assert code(parts) == PENDING
    running(parts, lambda: until(lambda: code(parts) is None))


@pytest.mark.parametrize("trouble", ["not_checked", RuntimeError("broken")])
def test_a_test_that_did_not_work_out_is_repeated_and_starts_nothing(trouble, store, tmp_path, monkeypatch):
    monkeypatch.setattr(cli_versions, "RETRY", (0.3,))
    parts, shown, calls = versions(store, Installed(tmp_path), trouble, "passed")

    async def story():
        await until(lambda: shown["closed_run"]["state"] == "not_checked")
        assert code(parts) == PENDING and code(parts, waiting=True) is None and "could not test" in parts.hold("codex")
        await until(lambda: code(parts) is None)
        assert len(calls) == 2
    running(parts, story)


def test_an_update_during_the_test_starts_it_over(store, tmp_path):
    """Also when somebody asks for the CLI meanwhile: the verdict on the old file says nothing about the new one."""
    adapter = Installed(tmp_path)

    def updated():
        adapter.update("2.0")
        assert code(parts) == PENDING
    parts, shown, calls = versions(store, adapter, updated, "failed")
    running(parts, lambda: until(lambda: shown["closed_run"]["state"] == "failed"))
    assert len(calls) == 2 and shown["version"] == "2.0" and code(parts) == FAILED


def test_a_program_that_moved_is_found_and_a_lacking_one_is_not_used(store, tmp_path, monkeypatch):
    adapter, moved = Installed(tmp_path), tmp_path / "new"
    moved.mkdir()
    adapter.path.rename(moved / "codex.exe")
    monkeypatch.setattr(cli_versions, "executable", lambda harness: str(moved / "codex.exe"))
    parts, shown, _ = versions(store, adapter, "passed")
    running(parts, lambda: until(lambda: code(parts) is None))
    assert adapter.command == [str(moved / "codex.exe")]
    adapter.problem = "The installed version does not offer what MAS needs."
    (moved / "codex.exe").write_text("another")
    parts, shown, calls = versions(store, adapter)
    running(parts, lambda: until(lambda: shown["closed_run"]["state"] == "not_checked"))
    assert shown["availability"] == "unavailable" and shown["reason"] == adapter.problem and not calls


def test_agy_says_honestly_that_there_is_no_test(store):
    capabilities = dict(adapters=[dict(harness="agy", availability="available")])
    parts = CliVersions(store, dict(agy=object()), capabilities)
    assert capabilities["adapters"][0]["closed_run"]["state"] == "not_checked"
    assert parts.require("agy") is None and parts.hold("agy") is None


def begin(client, runtime):
    """Like Runtime.start, so that the engine also ends it."""
    async def start():
        runtime.version_task = asyncio.create_task(runtime.versions.run())
    client.portal.call(start)


def test_queue_waits_for_the_test_and_starts_by_itself(real_runtime, tmp_path):  # noqa: F811
    client, app, _, _ = real_runtime
    runtime = app.state.runtime
    parts, _, _ = versions(app.state.store, Installed(tmp_path), "passed")
    runtime.versions = parts
    call = mutate(client, "POST", A + "/call", dict(thread_ref=REF, mode="managed", note="")).json()
    held = poll(client, f"{P}/calls/{call['delivery_id']}", lambda d: d["reason"]).json()
    assert held["state"] == "queued" and "testing this version of Codex first" in held["reason"]
    begin(client, app.state.runtime)
    poll(client, f"{P}/calls/{call['delivery_id']}", lambda d: d["run_id"])


def test_a_failed_version_refuses_new_work_and_keeps_the_queue(real_runtime, tmp_path):  # noqa: F811
    client, app, _, _ = real_runtime
    parts, _, _ = versions(app.state.store, Installed(tmp_path), "failed")
    app.state.runtime.versions = parts
    call = mutate(client, "POST", A + "/call", dict(thread_ref=REF, mode="managed", note="")).json()
    begin(client, app.state.runtime)
    held = poll(client, f"{P}/calls/{call['delivery_id']}", lambda d: "does not start" in (d["reason"] or "")).json()
    assert held["state"] == "queued" and held["run_id"] is None
    refused = mutate(client, "POST", A + "/call", dict(thread_ref=REF, mode="managed", note=""))
    assert refused.status_code == 409 and refused.json()["code"] == FAILED and "it ran a hook" in refused.json()["message"]


def test_a_terminal_follows_the_same_rule(real_runtime, tmp_path, monkeypatch):  # noqa: F811
    client, app, _, _ = real_runtime
    monkeypatch.setattr("mas_backend.resume_window.supported", lambda: True)
    ready(app).versions = versions(app.state.store, Installed(tmp_path))[0]
    refused = mutate(client, "POST", A + "/resume-window")
    assert refused.status_code == 409 and refused.json()["code"] == PENDING


@pytest.mark.skipif(not os.environ.get("MAS_TEST_REAL_CLIS"), reason="starts the installed CLIs; free, but slow")
@pytest.mark.parametrize("harness", NAMES)
def test_installed_cli(harness, tmp_path):
    if not (found := executable(harness)):
        pytest.skip("not installed")
    result = asyncio.run(check_cli(harness, [found], tmp_path))
    print(json.dumps(result))
    assert result["state"] == "passed", result
