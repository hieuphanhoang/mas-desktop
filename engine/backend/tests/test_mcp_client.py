"""The test button's own MCP client, against small servers of this test."""
import asyncio
import json
from pathlib import Path
import sys
import time

import pytest

from mas_backend import mcp_client
from mas_backend.mcp_client import McpError, look_at
from mas_backend.mcp_options import ChosenServer

SERVER = Path(__file__).parent / "fixtures/mcp_server.py"
sys.path.insert(0, str(SERVER.parent))
from mcp_server import HttpServer  # noqa: E402

SECRET = "Bearer made-up-4711-value"


def local(tmp_path, *arguments, **more):
    return ChosenServer("notes", program=sys.executable, arguments=[str(SERVER), "--log", str(tmp_path / "log"), *arguments], **more)


def log(tmp_path):
    return [json.loads(line) for line in (tmp_path / "log").read_text(encoding="utf-8").splitlines()]


def test(server, folder):
    return asyncio.run(look_at(server, folder))


test.__test__ = False


def alive(pid):
    if sys.platform != "win32":
        return Path(f"/proc/{pid}").exists()
    import ctypes
    handle = ctypes.windll.kernel32.OpenProcess(0x100000, False, pid)
    if not handle:
        return False
    waiting = ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102
    ctypes.windll.kernel32.CloseHandle(handle)
    return waiting


@pytest.mark.parametrize("era,version", [("legacy", "2025-11-25"), ("both", "2025-11-25"), ("modern", "2026-07-28")])
def test_a_program_shows_its_name_and_tools(tmp_path, era, version):
    found = test(local(tmp_path, "--era", era, "--fault", "noise"), tmp_path)
    assert (found["server_name"], found["server_version"], found["protocol_version"]) == ("notes", "1.2.3", version)
    assert [(tool["name"], tool["title"], tool["effect"]) for tool in found["tools"]] == [
        ("look", None, "reads"), ("note.add", "Add a note", "adds"), ("wipe", None, "changes")]
    assert "offers 3 tools" in found["detail"] and ("only the protocol version" in found["detail"]) == (era == "modern")
    assert found["stderr"] == "notes server is ready"
    events = log(tmp_path)
    assert events[-1]["event"] == "input ended" and not any(event["event"] == "called" for event in events)


def test_a_program_gets_its_own_variables_and_none_of_this_process(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    monkeypatch.setenv("SOMETHING_ELSE", "made-up")
    folder = tmp_path / "a folder"
    folder.mkdir()
    test(local(tmp_path, "--watch", "NOTES_TOKEN", "Path", "--", "two words", 'quote " and \\', folder=str(folder),
               values={"PLAIN": "1"}, secrets={"NOTES_TOKEN": SECRET}), tmp_path)
    started = log(tmp_path)[0]
    assert started["watched"]["NOTES_TOKEN"] == SECRET and Path(started["folder"]) == folder
    assert {"PLAIN", "NOTES_TOKEN"} <= set(started["names"]) and not {"ANTHROPIC_API_KEY", "SOMETHING_ELSE"} & set(started["names"])


@pytest.mark.skipif(sys.platform != "win32", reason="batch files")
def test_a_batch_file_in_a_folder_with_spaces(tmp_path):
    program = tmp_path / "my tools" / "notes server.cmd"
    program.parent.mkdir()
    program.write_text(f'@"{sys.executable}" "{SERVER}" --log "{tmp_path / "log"}" %*\n')
    found = test(ChosenServer("notes", program=str(program), arguments=["--", "two words", "a,b", "end\\"]), tmp_path)
    assert len(found["tools"]) == 3
    assert log(tmp_path)[0]["arguments"][-3:] == ["two words", "a,b", "end\\"]


def test_a_program_that_ends_says_why_without_its_secret(tmp_path):
    with pytest.raises(McpError) as error:
        test(local(tmp_path, "--fault", "exits", secrets={"NOTES_TOKEN": SECRET}), tmp_path)
    assert "exit code 3" in error.value.message
    assert "no licence for [secret]" in error.value.stderr and "4711" not in error.value.stderr


def test_time_and_size_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_client, "START_SECONDS", 2)
    with pytest.raises(McpError, match="within 2 seconds") as error:
        test(local(tmp_path, "--fault", "silent"), tmp_path)
    assert error.value.stderr == "notes server is ready"
    monkeypatch.setattr(mcp_client, "START_SECONDS", 30)
    monkeypatch.setattr(mcp_client, "MAX_MESSAGE", 1024 * 1024)
    with pytest.raises(McpError, match="more than 1 MB"):
        test(local(tmp_path, "--fault", "endless"), tmp_path)


@pytest.mark.parametrize("fault", ["child", "stays"])
def test_nothing_keeps_running(tmp_path, fault):
    assert test(local(tmp_path, "--fault", fault), tmp_path)["tools"]
    events = log(tmp_path)
    pids = [events[0]["pid"], *(event["child"] for event in events if event["event"] == "child")]
    assert len(pids) == (2 if fault == "child" else 1)
    end = time.monotonic() + 3
    while any(map(alive, pids)) and time.monotonic() < end:
        time.sleep(0.05)
    assert not any(map(alive, pids))


def test_a_program_that_windows_cannot_start(tmp_path):
    (tmp_path / "broken.exe").write_text("this is text")
    with pytest.raises(McpError, match="could not start|did not start"):
        test(ChosenServer("notes", program=str(tmp_path / "broken.exe")), tmp_path)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("era", ["legacy", "both", "modern"])
def test_an_address_shows_its_name_and_tools(tmp_path, era, stream):
    with HttpServer(era, stream, key=SECRET) as http:
        found = test(ChosenServer("notes", address=http.url, values={"X-Team": "blue"}, secrets={"Authorization": SECRET}), tmp_path)
    assert found["server_name"] == "notes" and len(found["tools"]) == 3
    assert found["protocol_version"] == ("2026-07-28" if era == "modern" else "2025-11-25")
    assert not http.calls and not http.sessions  # no tool was called, and the session is closed
    assert all({name.lower(): value for name, value in request["headers"].items()}["x-team"] == "blue" for request in http.requests)


@pytest.mark.parametrize("fault,secrets,text", [
    ("moved", {}, "moved to https://elsewhere.invalid/mcp"), ("broken", {}, "HTTP 500.$"), ("old", {}, "no MCP server"),
    ("sign_in", {}, "sign-in in the browser"), (None, {}, "wants a key"), (None, {"Authorization": "wrong-value"}, "did not accept the value of Authorization")])
def test_an_address_that_refuses(tmp_path, fault, secrets, text):
    with HttpServer(key=SECRET, fault=fault) as http, pytest.raises(McpError, match=text):
        test(ChosenServer("notes", address=http.url, secrets=secrets), tmp_path)
    assert len(http.requests) == 1


def test_an_address_where_nobody_answers(tmp_path):
    with HttpServer() as http:
        address = http.url
    with pytest.raises(McpError, match="could not reach"):
        test(ChosenServer("notes", address=address), tmp_path)


def test_what_a_server_says_is_kept_short_and_readable():
    made = mcp_client.tool(dict(name="a.b", description="one\n\x1b[31mtwo " + "x" * 5000, annotations=dict(readOnlyHint="yes")))
    assert made["description"].startswith("one [31mtwo") and len(made["description"]) == 2000 and made["effect"] == "changes"
    assert mcp_client.tool(dict(name="a b")) is None and mcp_client.tool("text") is None
