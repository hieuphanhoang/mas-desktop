"""What each CLI is told about the chosen MCP servers. The same options were tried with the installed CLIs."""
import json
import tomllib

import pytest

from mas_backend.adapters import Adapter, AdapterError, Request
from mas_backend.mcp_options import (ChosenServer, acp_servers, allows, claude_rules, claude_servers, codex_servers, opencode_rules,
                                     opencode_servers, run_environment, secrets_of)

SECRET = 'made-up "4711"\\value'
NOTES = ChosenServer("notes", ["look", "note.add"], ["wipe"], program="C:\\a b\\notes.exe", arguments=["it's", "two words"], folder="D:\\work",
                     values={"PLAIN": "1"}, secrets={"NOTES_TOKEN": SECRET})
MAPS = ChosenServer("maps", address="https://maps.invalid/mcp", values={"X-Team": "blue"}, secrets={"Authorization": "Bearer made-up-4711"})


def codex(servers, **more):
    """The options as Codex reads them."""
    options, found = codex_servers(servers, **more), {}
    assert options[::2] == ["-c"] * (len(options) // 2)
    for option in options[1::2]:
        name, value = option.split("=", 1)
        *path, last = name.split(".")
        place = found
        for part in path:
            place = place.setdefault(part, {})
        place[last] = tomllib.loads("x = " + value)["x"]
    return found


def test_no_option_shows_a_secret():
    servers = [NOTES, MAPS]
    texts = [claude_servers(servers), str(claude_rules(servers)), str(codex_servers(servers)), json.dumps(opencode_servers(servers)), repr(servers)]
    assert not any("4711" in text for text in texts)


def test_claude():
    found = json.loads(claude_servers([NOTES, MAPS]))["mcpServers"]
    assert found["notes"]["command"] == "C:\\a b\\notes.exe" and found["notes"]["args"] == ["it's", "two words"]
    env = found["notes"]["env"]
    assert env["PLAIN"] == "1" and env["NOTES_TOKEN"] == "${MAS_MCP_TOKEN_1}"
    assert env["ANTHROPIC_API_KEY"] == env["MAS_AGENT_TOKEN"] == env["MAS_MCP_TOKEN_1"] == env["MAS_MCP_TOKEN_2"] == ""
    assert found["maps"] == dict(type="http", url="https://maps.invalid/mcp", headers={"X-Team": "blue", "Authorization": "${MAS_MCP_TOKEN_2}"})
    assert claude_rules([NOTES, MAPS]) == (["mcp__notes__look", "mcp__notes__note_add", "mcp__maps__*"], ["mcp__notes__wipe"])
    assert run_environment("claude", [NOTES, MAPS]) == dict(MCP_TIMEOUT="60000", MAS_MCP_TOKEN_1=SECRET, MAS_MCP_TOKEN_2="Bearer made-up-4711")


def test_codex():
    found = codex([NOTES, MAPS])
    notes, maps = found["mcp_servers"]["notes"], found["mcp_servers"]["maps"]
    assert notes == dict(startup_timeout_sec=60, default_tools_approval_mode="approve", enabled_tools=["look", "note.add"], command="C:\\a b\\notes.exe",
                         args=["it's", "two words"], env={"PLAIN": "1"}, env_vars=["NOTES_TOKEN"], cwd="D:\\work")
    assert maps["env_http_headers"] == {"Authorization": "MAS_MCP_TOKEN_2"} and "enabled_tools" not in maps
    assert found["shell_environment_policy"]["filters"] == dict(NOTES_TOKEN="exclude", MAS_MCP_TOKEN_2="exclude")
    assert set(codex([NOTES], taken=["notes"])["mcp_servers"]) == {"notes-mas"}
    assert run_environment("codex", [NOTES, MAPS]) == dict(NOTES_TOKEN=SECRET, MAS_MCP_TOKEN_2="Bearer made-up-4711")
    assert codex_servers([]) == []


def test_opencode():
    found = opencode_servers([NOTES, MAPS])
    assert found["notes"]["command"] == ["C:\\a b\\notes.exe", "it's", "two words"] and found["notes"]["cwd"] == "D:\\work"
    assert found["notes"]["environment"]["NOTES_TOKEN"] == "{env:MAS_MCP_TOKEN_1}" and found["notes"]["environment"]["OPENCODE_AUTH_CONTENT"] == ""
    assert found["maps"]["headers"]["Authorization"] == "{env:MAS_MCP_TOKEN_2}" and found["maps"]["oauth"] is False
    assert opencode_rules([NOTES, MAPS]) == {"notes_look": "allow", "notes_note_add": "allow", "maps_*": "allow"}
    # opencode replaces the reference in the text of its settings, before it reads them as JSON
    assert json.loads('"' + run_environment("opencode", [NOTES])["MAS_MCP_TOKEN_1"] + '"') == SECRET


def test_agy():
    local, remote = acp_servers([ChosenServer("notes", program="notes.exe", secrets={"NOTES_TOKEN": SECRET}), MAPS])
    env = {item["name"]: item["value"] for item in local["env"]}
    assert "type" not in local and env["NOTES_TOKEN"] == SECRET and env["GEMINI_API_KEY"] == ""
    assert remote["type"] == "http" and dict(name="Authorization", value="Bearer made-up-4711") in remote["headers"]
    assert allows([NOTES, MAPS], "notes", "look") and allows([NOTES, MAPS], "maps", "anything")
    assert run_environment("agy", [NOTES, MAPS]) == {}
    assert not allows([NOTES, MAPS], "notes", "wipe") and not allows([NOTES, MAPS], "other", "look")


def test_secrets_to_hide():
    assert secrets_of([NOTES, MAPS])[:2] == [SECRET, "Bearer made-up-4711"]  # the longest first
    assert set(secrets_of([NOTES, MAPS])) == {SECRET, '"4711"\\value', "Bearer made-up-4711", "made-up-4711"}
    assert secrets_of([ChosenServer("short", secrets={"PIN": "1"})]) == []  # hiding every 1 would spoil the output


@pytest.mark.parametrize("harness", ["claude", "codex", "opencode"])
def test_chats_and_smoke_runs_never_get_servers(harness, tmp_path):
    adapter = Adapter(harness, ["cli"])
    for more in (dict(permission_profile="read_only"), dict(smoke=True)):
        with pytest.raises(AdapterError):
            adapter.argv(Request("a/model", tmp_path, state_dir=tmp_path, servers=[NOTES], **more))
