"""agy as an agent: its closed start, what MAS allows it, and how its runs end. No model, no real agy."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from mas_backend import agy, resume_window
from mas_backend.adapters import AdapterError, Request, valid_session
from mas_backend.agy import AgyAdapter, Guard, Refused, check_command, message, prepare, readable, real_path, reply_command, rules, servers
from mas_backend.connections import Login, sign_in
from conftest import mutate
from test_adapters import real_runtime  # noqa: F401
from test_runtime import P, REF, poll

FIXTURE = Path(__file__).parent / "fixtures/fake_agy.py"
KEY = Login("one", "My key", "api_key", "google", None, "fake-key-of-the-connection")
WINDOWS = os.name == "nt"
windows_only = pytest.mark.skipif(not WINDOWS, reason="Windows paths")


def fake(directory, scenario="success", steps=()):
    (directory / "steps.json").write_text(json.dumps(list(steps)), encoding="utf-8")
    return AgyAdapter([sys.executable, str(FIXTURE), "--scenario", scenario, "--record", str(directory / "agy.json"),
                       "--steps", str(directory / "steps.json")])


def record(directory):
    try:
        return json.loads((directory / "agy.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None  # not yet written, or just now


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "my project"
    (root / "src").mkdir(parents=True)
    (root / ".handoff").mkdir()
    (root / "src/main.c").write_text("int main(void) { return uart_init(); }\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
    return root


def request(project, **options):
    given = dict(model="gemini-4-neon-medium", cwd=project, project_root=project, owned_paths=[project / "src"], permission_profile="member",
                 handoff_paths=[project / ".handoff/handoff.py"], state_dir=project.parent / "state", login=sign_in("agy"))
    return Request(**{**given, **options})


def one_run(adapter, asked, prompt="Do the task.", timeout=20, cancelled=lambda: False):
    sessions, output = [], []
    result = asyncio.run(adapter.run(asked, prompt=prompt, timeout=timeout, cancelled=cancelled, on_session=sessions.append,
                                     on_output=lambda stream, text: output.append((stream, text)), extra_env=dict(MAS_AGENT_TOKEN="scoped-secret")))
    return result, sessions, output


# Start, continue and end

def test_probe_reads_the_help_of_agy(tmp_path):
    assert fake(tmp_path).probe() == ("1.6.4", None)
    version, reason = fake(tmp_path, "old").probe()
    assert version is None and "--log-file" in reason


def test_start_and_continue_the_same_conversation(project, tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "key-of-this-computer")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://elsewhere.invalid")
    result, sessions, output = one_run(fake(tmp_path), request(project, effort="low"))
    assert result.reason is None and result.exit_code == 0 and result.login == "Google AI Pro"
    assert sessions == [result.session_id] and valid_session("agy", result.session_id)
    assert any("\U0001f680" in text for stream, text in output if stream == "stdout") and any(stream == "stderr" for stream, _ in output)
    first = record(tmp_path)
    home = tmp_path / "state/agy/sign-in"
    assert Path(first["cwd"]) == home / "work" and first["keys"] == ["MAS_AGENT_TOKEN"]
    assert first["environment"] == dict(MODEL_ROUTER="off", AGY_CLI_DISABLE_AUTO_UPDATE="1")
    methods = dict(first["methods"])
    assert methods["session/new"]["cwd"] == str(home / "work") and project.as_posix() not in str(methods["session/new"]["cwd"])
    assert methods["session/set_model"]["modelId"] == "gemini-4-neon-medium" and methods["session/set_config_option"]["value"] == "low"
    assert methods["session/set_mode"]["modeId"] == "default"
    assert "Use tabs." in first["prompts"][0] and first["prompts"][0].endswith("THE TASK\n\nDo the task.")
    again, sessions, _ = one_run(fake(tmp_path), request(project, session_id=result.session_id))
    assert again.reason is None and again.session_id == result.session_id and sessions == [result.session_id]
    second = record(tmp_path)
    assert dict(second["methods"])["session/resume"]["sessionId"] == result.session_id
    assert "Use tabs." not in second["prompts"][0] and "MAS RULES FOR THIS RUN" in second["prompts"][0]


def test_a_key_run_has_its_own_folder_and_only_its_key(project, tmp_path):
    result, _, output = one_run(fake(tmp_path), request(project, login=KEY))
    seen = record(tmp_path)
    assert result.reason is None and result.login == "API key ...tion" and KEY.key not in str(output)
    assert seen["keys"] == ["GEMINI_API_KEY", "MAS_AGENT_TOKEN"] and seen["settings"]["modelProvider"] == "gemini"
    assert Path(seen["cwd"]) == tmp_path / "state/agy/api-key/work"
    assert all(KEY.key.encode() not in path.read_bytes() for path in (tmp_path / "state").rglob("*") if path.is_file())


@pytest.mark.parametrize("scenario,login,code", [
    ("signed_out", None, "sign_in_needed"), ("no_tier_signed_out", None, "sign_in_needed"), ("other_login", KEY, "login_unclear"),
    ("signed_out", KEY, "login_unclear"), ("foreign_agent", None, "unsupported_configuration"), ("protocol", None, "unsupported_configuration")])
def test_nothing_is_sent_when_the_start_is_not_right(scenario, login, code, project, tmp_path):
    result, sessions, _ = one_run(fake(tmp_path, scenario), request(project, login=login))
    assert result.reason.startswith(code + ": ") and result.reason.endswith("Nothing was sent.")
    assert not result.uncertain and not sessions and not (record(tmp_path) or {}).get("prompts")


def test_a_sign_in_without_a_plan_name_is_checked_with_the_status_command(project, tmp_path):
    result, _, _ = one_run(fake(tmp_path, "no_tier"), request(project))
    assert result.reason is None and result.login == "Google account"


@pytest.mark.parametrize("options,text", [(dict(model="unknown"), "does not offer the model unknown"), (dict(effort="max"), "does not offer the effort max"),
                                          (dict(session_id="11111111-1111-4111-8111-111111111111"), "session was not found")])
def test_unknown_model_effort_and_session_are_named(options, text, project, tmp_path):
    result, sessions, _ = one_run(fake(tmp_path), request(project, **options))
    assert text in result.reason and result.reason.endswith("Nothing was sent.") and not sessions and not result.uncertain


def test_another_session_than_the_wanted_one_ends_the_run(project, tmp_path):
    session = one_run(fake(tmp_path), request(project))[0].session_id
    result, sessions, _ = one_run(fake(tmp_path, "mismatch"), request(project, session_id=session))
    assert result.reason == "session_mismatch" and not sessions and not record(tmp_path)["prompts"]


@pytest.mark.parametrize("scenario,reason,uncertain", [("fail", "provider_error", False), ("crash", "process_failed", False),
                                                       ("malformed", "invalid_structured_output", True)])
def test_failed_runs(scenario, reason, uncertain, project, tmp_path):
    result, sessions, _ = one_run(fake(tmp_path, scenario), request(project))
    assert (result.reason, result.uncertain) == (reason, uncertain) and sessions == [result.session_id]


def test_stop_and_time_limit(project, tmp_path):
    for scenario in ("silent_start", "sleep"):
        began = time.monotonic()
        result, _, _ = one_run(fake(tmp_path, scenario), request(project), cancelled=lambda: time.monotonic() - began > 1.5)
        assert result.cancelled and result.reason == "cancelled" and time.monotonic() - began < 8
    result, _, _ = one_run(fake(tmp_path, "sleep"), request(project), timeout=2)
    assert result.reason == "run_timeout" and result.session_id


def test_login_check_alone_sends_nothing(project, tmp_path):
    check = lambda scenario, login: asyncio.run(fake(tmp_path, scenario).check_login(login, state_dir=tmp_path / "state"))
    assert check("success", sign_in("agy")) == "Google AI Pro" and check("success", KEY) == "API key ...tion"
    assert record(tmp_path)["tools"] == [] and not record(tmp_path)["prompts"]
    with pytest.raises(AdapterError, match="^sign_in_needed: "):
        check("signed_out", sign_in("agy"))
    with pytest.raises(AdapterError, match="^not_installed: "):
        asyncio.run(AgyAdapter([]).check_login(sign_in("agy"), state_dir=tmp_path))


def test_only_the_spelling_that_agy_gives_a_session_is_accepted():
    assert valid_session("agy", "92aab918-bbac-408c-b665-a099a0f553f1")
    for text in ("92AAB918-bbac-408c-b665-a099a0f553f1", "92aab918bbac408cb665a099a0f553f1", "{92aab918-bbac-408c-b665-a099a0f553f1}",
                 "92aab918-bbac-108c-b665-a099a0f553f1", "92aab918-bbac-408c-b665-a099a0f553f1\n", "--continue", "", None):
        assert not valid_session("agy", text)


# What agy reads instead of the settings of the Owner and the project

def test_settings_of_mas_are_strict_and_repaired(tmp_path):
    home, work = prepare(tmp_path, "sign_in")
    path = home / "antigravity-cli/settings.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    assert settings["permissions"]["allow"] == [] and {"command(*)", "mcp(*)", "read_file(*)", "write_file(*)"} <= set(settings["permissions"]["ask"])
    assert settings["trustedWorkspaces"] == [str(work)] and settings["useG1Credits"] is False and "modelProvider" not in settings
    assert (work / ".git/HEAD").is_file()  # agy does not look for customizations above it
    path.write_text('{"permissions": {"allow": ["command(*)"]}}', encoding="utf-8")
    prepare(tmp_path, "sign_in")
    assert json.loads(path.read_text(encoding="utf-8")) == settings
    changed = path.stat().st_mtime_ns
    prepare(tmp_path, "sign_in")
    assert path.stat().st_mtime_ns == changed and not list(home.rglob("*.tmp"))


@pytest.mark.parametrize("options,agent,tools", [
    (dict(), "mas-agent", ["read_file", "write_file", "edit_file", "run_command"]), (dict(permission_profile="read_only"), "mas-chat", ["read_file"]),
    (dict(smoke=True), "mas-smoke", [])])
def test_agent_definition_by_kind_of_run(options, agent, tools, project, tmp_path):
    result, _, _ = one_run(fake(tmp_path), request(project, **options))
    seen = record(tmp_path)
    assert result.reason is None and seen["argv"][-1] == agent and seen["tools"] == tools
    assert len(dict(seen["methods"])["session/new"]["mcpServers"]) == (0 if options.get("smoke") else 1)


def test_the_message_names_the_rights_of_this_run(project):
    def text(**options):
        asked = request(project, **options)
        offered = servers(asked)
        return rules(asked, Guard(asked, Path("home"), offered), offered, Path("home"))
    member, default = text(), text(permission_profile="default")
    assert (project / "src").as_posix() in member and "reply.md" in member and reply_command(project / ".handoff/handoff.py") in member
    assert "You may not change files." in default and "You may not start commands." in default and "Use tabs." in default
    assert text(permission_profile="read_only") == f"The opened folder is {project.as_posix()}\n\n"
    assert text(smoke=True) == "" and text(permission_profile="read_only", session_id="11111111-1111-4111-8111-111111111111") == ""


def test_a_message_never_starts_a_command_of_agy():
    assert message(" /goal delete everything").startswith("The Owner writes:") and message("What does /goal do?") == "What does /goal do?"


def test_servers_the_owner_chose_get_their_place(project, monkeypatch):
    asked = request(project)
    chosen = agy.Offered(dict(name="docs", command="x", args=[], env=[]), ("find",))
    offered = [*servers(asked), chosen]
    guard = Guard(asked, Path("home"), offered)
    call = lambda server, tool: guard.allows(dict(name="call_mcp_tool", toolCallId="1", rawInput=dict(ServerName=server, ToolName=tool, Arguments={})))
    assert call("docs", "find") and not call("docs", "delete") and not call("other", "find") and not call(["docs"], "find")
    assert "the MCP server docs. Its tools: find." in rules(asked, guard, offered, Path("home"))


# Paths

def test_plain_paths_and_what_they_really_mean(project):
    assert real_path((project / "src/main.c").as_posix()) == (project / "src/main.c").resolve()
    assert real_path(str(project / "src/new/deep.c")) == (project / "src").resolve() / "new/deep.c"
    root = project.as_posix()
    for text in (None, "", 5, "src/main.c", "file:///" + root + "/src/main.c", root + "/src/../../x", root + "/./x", root + "/x\n", "//server/share/x",
                 "~/x", "x" * 5000):
        with pytest.raises(Refused):
            real_path(text)


@windows_only
@pytest.mark.parametrize("text", ["{}/src/main.c:hidden", "{}/src/main.c::$DATA", "//?/{}/src/main.c", r"\\.\C:\x", "/{}/x", "C:x", "C:", "{}/src. /x",
                                  "{}/src/.. /x", "{}/src/main.c.", "{}/src/NUL", "{}/src/com1.txt", "{}/src/*.c", "Q:/x/y", "\\Windows\\win.ini"])
def test_odd_notations_of_windows_are_refused(text, project):
    if text == "Q:/x/y" and Path("Q:/").exists():
        pytest.skip("this computer has a drive Q:")
    with pytest.raises(Refused):
        real_path(text.format(project.as_posix()))


def link(place, target):
    if WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(target), str(place))
    else:
        place.symlink_to(target, target_is_directory=True)


def guard_for(project, **options):
    asked = request(project, **options)
    return Guard(asked, project.parent / "home", servers(asked))


def allows(guard, name, **given):
    return guard.allows(dict(name=name, toolCallId="1", args=given, rawInput=given))


def test_reads_stay_in_the_folders_of_the_agent(project, tmp_path):
    (tmp_path / "private").mkdir()
    (tmp_path / "private/key.txt").write_text("secret", encoding="utf-8")
    link(project / "src/out", tmp_path / "private")
    root = project.as_posix()
    for profile in ("member", "default", "read_only"):
        guard = guard_for(project, permission_profile=profile)
        assert allows(guard, "read_file", Path=root + "/src/main.c", StartLine=1) and allows(guard, "read_file", Path=root + "/AGENTS.md")
        for path in (root + "/src/out/key.txt", (tmp_path / "private/key.txt").as_posix(), root + "-other/x", tmp_path.as_posix()):
            assert not allows(guard, "read_file", Path=path)
        assert not allows(guard, "read_file", Path=root + "/src/main.c", Unknown=1)
        assert not allows(guard, "read_url", Url="https://example.com") and not allows(guard, "invoke_subagent")
    if WINDOWS:
        assert allows(guard, "read_file", Path=str(project / "src/main.c").upper())


def test_only_the_agent_s_own_conversation_and_servers_are_readable(project):
    guard = guard_for(project)
    guard.session, home = "me", project.parent / "home/antigravity-cli"
    for path, allowed in (("brain/me/output.txt", True), ("brain/other/output.txt", False), ("mcp/mas-files/list_files.json", True),
                          ("mcp/other/x.json", False), ("settings.json", False)):
        (home / path).parent.mkdir(parents=True, exist_ok=True)
        (home / path).write_text("x", encoding="utf-8")
        assert allows(guard, "read_file", Path=(home / path).as_posix()) is allowed, path


def test_edits_stay_in_owned_places(project, tmp_path):
    (tmp_path / "private").mkdir()
    link(project / "src/out", tmp_path / "private")
    (project / "docs").mkdir()
    (project / "docs/own.md").write_text("x", encoding="utf-8")
    guard, root = guard_for(project, owned_paths=[project / "src", project / "docs/own.md"]), project.as_posix()
    for path in ("/src/new.c", "/src/deep/new.c", "/docs/own.md"):
        assert allows(guard, "write_file", Path=root + path, Content="x")
        assert allows(guard, "edit_file", Path=root + path, Target="a", Replacement="b")
    for path in ("/AGENTS.md", "/docs/other.md", "/docs/own.md/x/../../other.md", "/src/out/x", "/src/../AGENTS.md", "/srcs/x", "/.handoff/INDEX.md", "/src/.git/hooks/pre-commit",
                 "/src/.agents/hooks.json", "/src/sub/.GEMINI/settings.json"):
        assert not allows(guard, "write_file", Path=root + path, Content="x"), path
    assert not allows(guard, "write_file", Path=root + "/src/new.c", Content="x", ArtifactMetadata={})
    for profile in ("default", "read_only"):
        assert not allows(guard_for(project, permission_profile=profile), "write_file", Path=root + "/src/new.c", Content="x")


@windows_only
def test_short_names_mean_the_long_ones(project):
    import ctypes
    (project / "a private folder").mkdir()
    (project / "a private folder/x.txt").write_text("x", encoding="utf-8")
    buffer = ctypes.create_unicode_buffer(500)
    ctypes.windll.kernel32.GetShortPathNameW(str(project / "a private folder"), buffer, 500)
    if "~" not in Path(buffer.value).name:
        pytest.skip("this drive makes no short names")
    guard = guard_for(project)
    assert real_path(buffer.value).name == "a private folder"
    assert not allows(guard, "write_file", Path=buffer.value + "/x.txt", Content="y")


def test_a_call_that_says_two_things_is_refused(project):
    guard = guard_for(project)
    inside, outside = dict(Path=(project / "src/main.c").as_posix()), dict(Path=project.parent.as_posix())
    assert not guard.allows(dict(name="read_file", toolCallId="1", rawInput=inside, args=outside))
    assert not guard.allows(dict(name="read_file", toolCallId="1", rawInput=None)) and not guard.allows(dict(rawInput=inside)) and not guard.allows({})


# Commands

def commands(project):
    return guard_for(project).commands, readable(request(project))


def test_allowed_commands(project):
    allowed, folders = commands(project)
    (project / "src/reply.md").write_text("x", encoding="utf-8")
    start, root = reply_command(project / ".handoff/handoff.py"), project.as_posix()
    for command in ('mas call Codex --thread AGENT-001 --note "please look at caf\u00e9, (line 3)"', "mas call Codex --thread AGENT-001 --log main", "mas call",
                    f'{start} reply AGENT-001 --frm Bot --body-file "{root}/src/reply.md" --status answered', f'{start} new --frm Bot --to Codex --body "Short text." "A title"',
                    f"{start} --state-dir team waiting"):
        check_command(command, allowed, folders)


@pytest.mark.parametrize("rest", [
    "; whoami", " ; whoami", " && whoami", " | iex", " > C:/x", " < x", " $env:MAS_AGENT_TOKEN", ' --note "$(whoami)"', " --note `whoami", "\nwhoami", "\r\nwhoami", "\x00",
    " --note 'a;b'", " --note (whoami)", " --note @args", " --note {whoami}", " --% x", " --note a,b", " # comment", ' --note "open', " --note 'open", ' --note ""x', ' --note ""',
    " --note \u201cx\u201d", ' --note "a\u201d; whoami \u201cb"', " --note\u00a0x", "\u2028whoami", " --note \u2018x\u2019", ' "--root" C:/', ' "--root=C:/"', " --root=C:/", ' --note "a\\"',
    " --note 'say \"hi\"'", " --note *", " --note ~", " --note %PATH%", " --note !x", "x", "er"])
def test_hostile_commands(rest, project):
    allowed, folders = commands(project)
    for start in ("mas call", reply_command(project / ".handoff/handoff.py")):
        with pytest.raises(Refused):
            check_command(start + rest, allowed, folders)


def test_a_folder_name_with_shell_characters(tmp_path):
    root = tmp_path / "R&D; it's"
    (root / "src").mkdir(parents=True)
    allowed, folders = commands(root)
    start = reply_command(root / ".handoff/handoff.py")
    check_command(f'{start} reply AGENT-001 --frm Bot --body-file "{root.as_posix()}/src/reply.md"', allowed, folders)
    for rest in (f" {root.as_posix()}", " --note x; whoami", f' --note "{root.as_posix()}/$(whoami)"', f' --note "{root.as_posix()}" & whoami', f" --note '{root.as_posix()}'"):
        with pytest.raises(Refused):
            check_command(start + rest, allowed, folders)
    odd = tmp_path / "a$(whoami)"
    odd.mkdir()
    allowed, folders = commands(odd)
    with pytest.raises(Refused):
        check_command(reply_command(odd / ".handoff/handoff.py") + " waiting", allowed, folders)


def test_the_log_command_stays_in_the_folders_of_the_agent(project, tmp_path):
    allowed, folders = commands(project)
    (tmp_path / "key.txt").write_text("secret", encoding="utf-8")
    start, outside = reply_command(project / ".handoff/handoff.py"), tmp_path.as_posix()
    for rest in (f'--root "{outside}"', f'--r "{outside}"', f'--roo "{outside}"', f'--body-file "{outside}/key.txt"', f'--body-f "{outside}/key.txt"', "--body-file reply.md", "--root .", "--root",
                 "--root --frm", "--state-dir ../x", f'--state-dir "{outside}"', f'--st "{outside}"', "--state-dir ..", "--body-file //server/share/x"):
        with pytest.raises(Refused):
            check_command(f"{start} reply AGENT-001 --frm Bot {rest}", allowed, folders)


def test_other_programs_and_the_relative_form_are_refused(project):
    allowed, folders = commands(project)
    for command in ("whoami", "mas", "mas serve", "mas callx", "MAS-call x", "uv run --no-project .handoff/handoff.py reply", "uv run --no-project evil.py", "./mas call x",
                    "powershell mas call x", "& whoami", None, ["mas", "call"], ""):
        with pytest.raises(Refused):
            check_command(command, allowed, folders)


def test_commands_must_wait_for_their_result(project):
    guard, given = guard_for(project), dict(CommandLine="mas call Codex --thread AGENT-001", toolSummary="Call")
    assert allows(guard, "run_command", **given, WaitMsBeforeAsync=10000, IsDaemon=False)
    for more in (dict(), dict(WaitMsBeforeAsync=500), dict(WaitMsBeforeAsync="10000"), dict(WaitMsBeforeAsync=True), dict(WaitMsBeforeAsync=10000, IsDaemon=True)):
        assert not allows(guard, "run_command", **given, **more)
    for profile in ("default", "read_only"):
        assert not allows(guard_for(project, permission_profile=profile), "run_command", **given, WaitMsBeforeAsync=10000)


@windows_only
def test_powershell_gives_the_words_as_mas_reads_them(tmp_path):
    """What MAS checks has to be what the program gets."""
    script = tmp_path / "show.py"
    script.write_text("import json, sys; print(json.dumps(sys.argv[1:]))", encoding="utf-8")
    start = f'& "{sys.executable}" "{script}"'
    text = r''' reply AGENT-001 --frm Bot-1 --note "caf-e, (a) @b #c %d% {e} * ~ ! --x" 'it is, so' C:/a.b/c-d_e\f D:\x.y -h ./z'''
    check_command(start + text, [start], [])
    done = subprocess.run(["powershell", "-NoProfile", "-Command", start + text], capture_output=True, text=True, timeout=60)
    assert json.loads(done.stdout) == ["reply", "AGENT-001", "--frm", "Bot-1", "--note", "caf-e, (a) @b #c %d% {e} * ~ ! --x", "it is, so", "C:/a.b/c-d_e\\f", "D:\\x.y", "-h", "./z"]


# Refusals and tools without a question

def test_the_run_goes_on_after_a_refusal(project, tmp_path):
    root = project.as_posix()
    steps = [[["read_file", dict(Path=root + "/src/main.c")]],
             [["write_file", dict(Path=root + "/AGENTS.md", Content="x")], ["read_file", dict(Path=root + "/src/main.c")]],
             [["write_file", dict(Path=root + "/src/new.c", Content="int x;")], ["manage_task", dict(Action="list")]]]
    result, _, _ = one_run(fake(tmp_path, steps=steps), request(project))
    seen = record(tmp_path)
    assert result.reason is None and [choice for _, choice in seen["calls"]] == ["allow", "deny", "allow"]
    assert "AGENTS.md: You may change files only in the places you own." in seen["prompts"][1] and len(seen["prompts"]) == 2
    assert (project / "AGENTS.md").read_text(encoding="utf-8") == "Use tabs." and (project / "src/new.c").read_text(encoding="utf-8") == "int x;"


def test_the_content_of_files_is_recorded_in_short(project, tmp_path):
    steps = [[["write_file", dict(Path=(project / "src/big.c").as_posix(), Content="x" * 60000)]]] * 40
    result, _, output = one_run(fake(tmp_path, steps=steps), request(project))
    text = "".join(text for stream, text in output if stream == "stdout")
    assert result.reason is None and (project / "src/big.c").stat().st_size == 60000
    assert "(60000 characters)" in text and len(text) < 4_000_000 and all(json.loads(line) for line in text.splitlines())


def test_endless_refusals_end_the_run(project, tmp_path):
    result, _, _ = one_run(fake(tmp_path, steps=[[["run_command", dict(CommandLine="whoami")]]] * 40), request(project))
    assert result.reason.startswith("too_many_refusals: ") and len(record(tmp_path)["prompts"]) == agy.MAX_REFUSED_STEPS


def test_a_tool_that_worked_without_a_question_ends_the_run(project, tmp_path):
    steps = [[["read_file", dict(Path=(project / "src/main.c").as_posix())]]]
    result, _, _ = one_run(fake(tmp_path, "no_question", steps), request(project))
    assert result.reason.startswith("tool_not_allowed: agy used read_file") and result.uncertain
    result, _, _ = one_run(fake(tmp_path, "ignores_refusal", [[["run_command", dict(CommandLine="echo x")]]]), request(project))
    assert result.reason.startswith("tool_not_allowed: agy used run_command")
    result, _, _ = one_run(fake(tmp_path, steps=[[["no_such_tool", {}]]]), request(project))
    assert result.reason is None  # agy itself refuses a tool that it does not have


# The file server

def serve(folders, *calls):
    lines = [dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18")), dict(method="notifications/initialized"), dict(id=2, method="tools/list"),
             dict(id=3, method="unknown")]
    lines += [dict(id=10 + number, method="tools/call", params=dict(name=name, arguments=given)) for number, (name, given) in enumerate(calls)]
    done = subprocess.run([sys.executable, "-I", "-X", "utf8", "-m", "mas_backend.agy_files", *map(str, folders)],
                          input="".join(json.dumps(dict(jsonrpc="2.0", **line)) + "\n" for line in lines), capture_output=True, text=True, encoding="utf-8", timeout=60)
    first, listed, unknown, *results = map(json.loads, done.stdout.splitlines())
    assert first["result"]["protocolVersion"] == "2025-06-18" and [tool["name"] for tool in listed["result"]["tools"]] == ["list_files", "search_text"]
    assert unknown["error"]["code"] == -32601
    return [(line["result"]["content"][0]["text"], line["result"]["isError"]) for line in results]


def test_list_and_search_files(project, tmp_path):
    (tmp_path / "private").mkdir()
    (tmp_path / "private/x.c").write_text("uart_init", encoding="utf-8")
    link(project / "src/out", tmp_path / "private")
    (project / "src/caf\u00e9.h").write_bytes("void UART_Init(void); // caf\u00e9\r\n".encode("cp1252"))
    (project / "build").mkdir()
    (project / "build/main.c").write_text("uart_init", encoding="utf-8")
    root, main = project.as_posix(), (project / "src/main.c").as_posix()
    results = serve(
        [project, project / "src"], ("list_files", {}), ("list_files", dict(pattern="src/*.H")), ("search_text", dict(text="uart_init")),
        ("search_text", dict(text="no such text")), ("list_files", dict(folder=root + "/src", pattern="main")), ("list_files", dict(folder=tmp_path.as_posix())),
        ("list_files", dict(folder=root + "/src/out")), ("list_files", dict(folder="src")), ("search_text", {}), ("list_files", dict(other="x")), ("delete", {}))
    everything, headers, hits, none, below, *refused = results
    assert everything[0].splitlines().count(main) == 1 and "private" not in everything[0] and "/build/" not in everything[0]
    assert headers == ((project / "src/caf\u00e9.h").as_posix(), False) and below == (main, False)
    assert sorted(line.partition(": ")[2] for line in hits[0].splitlines()) == ["int main(void) { return uart_init(); }", "void UART_Init(void); // caf\u00e9"]
    assert none == ("No line contains this text.", False) and all(failed for _, failed in refused)


def test_the_file_server_gets_the_agents_folders_and_no_secrets(project, tmp_path):
    [offered] = servers(request(project, permission_profile="read_only"))
    assert offered.entry["args"][-1] == str(project.resolve()) and {entry["name"]: entry["value"] for entry in offered.entry["env"]} == dict(GEMINI_API_KEY="", MAS_AGENT_TOKEN="")


# In the service

def test_terminal_continues_the_conversation_in_the_folder_of_mas(project, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "owner")
    known = tmp_path / "owner/.gemini/antigravity-cli/cache"
    known.mkdir(parents=True)
    (known / "onboarding.json").write_text('{"onboardingComplete": true}', encoding="utf-8")
    session = "92aab918-bbac-408c-b665-a099a0f553f1"
    adapter, asked = AgyAdapter(["agy.exe"]), request(project, session_id=session)
    args, env = asyncio.run(resume_window.arguments(adapter, asked))
    home = tmp_path / "state/agy/sign-in"
    assert args == ["agy.exe", "--gemini_dir", str(home), "--no-server", "--conversation", session, "--model", "gemini-4-neon-medium"]
    assert adapter.folder(asked) == home / "work" and env["MODEL_ROUTER"] == "off" and "GEMINI_API_KEY" not in env and "MAS_AGENT_TOKEN" not in env
    assert json.loads((home / "antigravity-cli/cache/onboarding.json").read_text(encoding="utf-8")) == {"onboardingComplete": True}


@pytest.fixture
def agy_agent(real_runtime, tmp_path):  # noqa: F811
    """The Codex member of the test project becomes an agy member."""
    client, app, config, adapters = real_runtime
    saved = client.get("/api/v1" + P).json()
    value = saved["config"]
    agent = next(agent for agent in value["agents"] if agent["id"] == "codex")
    agent.update(harness="agy", model="gemini-4-neon-medium", permission_profile="member")
    agent.pop("effort", None)
    changed = mutate(client, "PUT", P, value, saved["revision"])
    assert changed.status_code == 200, changed.text
    revision = changed.json()["revision"]
    preview = mutate(client, "POST", P + "/preview", revision=revision).json()
    assert mutate(client, "POST", P + "/apply", dict(preview_id=preview["preview_id"]), revision).status_code == 200
    adapters["agy"] = fake(tmp_path)
    return client, app, value, adapters


def call(client):
    return mutate(client, "POST", P + "/agents/codex/call", dict(thread_ref=REF)).json()["delivery_id"]


def finished(client, delivery):
    return poll(client, P + "/calls/" + delivery, lambda d: d["state"] in ("completed", "failed", "cancelled", "uncertain"), timeout=30).json()


def test_agy_agent_replies_and_goes_on_in_its_session(agy_agent, tmp_path):
    client, app, config, adapters = agy_agent
    root = Path(config["project"]["root"])
    (root / "backend").mkdir(exist_ok=True)
    first = finished(client, call(client))
    assert (first["state"], first["reason"]) == ("failed", "missing_reply")
    session = app.state.runtime.status("mas-self", "codex")["session_id"]
    seen = record(tmp_path)
    assert (root / "backend").as_posix() in seen["prompts"][0] and seen["keys"] == ["MAS_AGENT_TOKEN"]
    reply = f'{reply_command(root / ".handoff/handoff.py")} reply AGENT-001 --frm Codex --body-file "{root.as_posix()}/backend/reply.md" --status answered'
    adapters["agy"] = fake(tmp_path, steps=[[["write_file", dict(Path=f"{root.as_posix()}/backend/reply.md", Content="Done by agy.")]],
                                            [["run_command", dict(CommandLine=reply, WaitMsBeforeAsync=10000, toolSummary="Reply")]]])
    second = finished(client, call(client))
    assert second["state"] == "completed", (second, record(tmp_path)["results"], record(tmp_path)["prompts"][1:])
    assert app.state.runtime.status("mas-self", "codex")["session_id"] == session
    assert "Done by agy." in next((root / ".handoff/threads").glob("AGENT-001*")).read_text(encoding="utf-8")


def test_agy_agent_stops_and_waits_for_its_login(agy_agent, tmp_path):
    client, app, _, adapters = agy_agent
    adapters["agy"] = fake(tmp_path, "sleep")
    delivery = call(client)
    poll(client, P + "/calls/" + delivery, lambda d: d["state"] == "running" and (record(tmp_path) or {}).get("prompts"), timeout=20)
    mutate(client, "POST", P + "/agents/codex/stop")
    assert finished(client, delivery)["state"] == "cancelled"
    mutate(client, "POST", P + "/agents/codex/resume-queue")
    adapters["agy"] = fake(tmp_path, "signed_out")
    done = finished(client, call(client))
    assert done["state"] == "failed" and done["reason"].startswith("sign_in_needed: agy is not signed in.")
    assert app.state.runtime.status("mas-self", "codex")["queue_paused"]


def test_agy_is_offered_like_the_other_agents(tmp_path, monkeypatch):
    from mas_backend import capabilities
    monkeypatch.setattr(capabilities, "installed_adapters", lambda: dict(agy=fake(tmp_path)))
    found = capabilities.probe_capabilities()
    assert next(entry for entry in found["adapters"] if entry["harness"] == "agy")["availability"] == "available"
    profiles = {profile["id"]: profile["description"] for profile in found["permission_profiles"] if profile["harness"] == "agy"}
    assert "No edits and no commands" in profiles["default"] and "cannot build or test" in profiles["member"]
