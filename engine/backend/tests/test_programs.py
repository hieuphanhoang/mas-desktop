"""Finding the CLIs without starting anything: made-up folders, PATH values and registry values."""
import os
from pathlib import Path
import sys

import pytest

from mas_backend import programs
from mas_backend.adapters import clean_environment, executable

windows = pytest.mark.skipif(os.name != "nt", reason="Windows folders")
CODEX = "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"


def program(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o755)
    return str(path)


def joined(*folders):
    return os.pathsep.join(map(str, folders))


@windows
def test_path_then_user_then_machine_then_installer_folders(tmp_path):
    env = dict(PATH=str(tmp_path / "process"), USERPROFILE=str(tmp_path / "home"))
    registry = [str(tmp_path / "user"), str(tmp_path / "machine")]

    def found():
        return programs.find("claude", env=env, registry=registry)

    assert found() is None
    for place in ("home/.local/bin", "machine", "user", "process"):  # each one wins over those before it
        assert found() != (made := program(tmp_path / place / "claude.exe"))
        assert found() == made


@windows
@pytest.mark.parametrize("name,base,below", [
    ("claude", "USERPROFILE", ".local/bin/claude.exe"),
    ("claude", "LOCALAPPDATA", "Microsoft/WinGet/Links/claude.exe"),
    ("claude", "APPDATA", "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe"),
    ("codex", "CODEX_INSTALL_DIR", "codex.exe"),
    ("codex", "LOCALAPPDATA", "Programs/OpenAI/Codex/bin/codex.exe"),
    ("codex", "APPDATA", "npm/" + CODEX),
    ("codex", "APPDATA", "npm/" + CODEX.replace("/bin/", "/codex/")),
    ("agy", "LOCALAPPDATA", "agy/bin/agy.EXE"),
    ("opencode", "USERPROFILE", ".opencode/bin/opencode.exe"),
    ("opencode", "APPDATA", "npm/node_modules/opencode-ai/bin/opencode.exe"),
    ("git", "PROGRAMFILES", "Git/cmd/git.exe"),
    ("git", "LOCALAPPDATA", "Programs/Git/cmd/git.exe"),
])
def test_known_places_when_no_path_has_them(tmp_path, name, base, below):
    made = program(tmp_path / below)
    found = programs.find(name, env={base: str(tmp_path)}, registry=[])
    assert os.path.samefile(found, made) and found.lower() == made.lower()
    assert programs.find(name, env={base: str(tmp_path), "MAS_PATH_ONLY": "1"}, registry=[]) is None


@windows
def test_npm_wrappers_lead_to_the_program_behind_them(tmp_path):
    npm = tmp_path / "npm"
    for wrapper in ("codex", "codex.cmd", "codex.ps1", "gemini.cmd"):
        program(npm / wrapper)
    env = dict(PATH=str(npm))
    assert programs.find("codex", env=env, registry=[]) is None
    made = program(npm / CODEX)
    assert programs.find("codex", env=env, registry=[]) == made
    assert programs.find("gemini", env=env, registry=[]) is None
    # Two builds: MAS does not guess, and goes on to the next folder.
    program(npm / CODEX.replace("win32-x64", "win32-arm64"))
    other = program(tmp_path / "other/codex.exe")
    assert programs.find("codex", env=env, registry=[str(tmp_path / "other")]) == other


@windows
def test_only_absolute_folders_and_never_a_project(tmp_path, monkeypatch):
    project = tmp_path / "project"
    planted = program(project / "tools/claude.exe")
    monkeypatch.chdir(project / "tools")
    for text in ("", ".", ";", "tools", r"..\tools", "\\", "%NOT_SET%", "C:"):
        assert programs.find("claude", env=dict(PATH=text), registry=[text]) is None, text
    env = dict(PATH=str(project / "tools"))
    assert programs.find("claude", env=env, registry=[]) == planted  # the Owner's own PATH says so
    assert programs.find("claude", env=env, registry=[], exclude=[project]) is None
    good = program(tmp_path / "good/claude.exe")
    env = dict(PATH=joined(project / "tools", tmp_path / "good"))
    assert programs.find("claude", env=env, registry=[], exclude=[tmp_path / "other", project]) == good
    assert programs.find("claude", env=env, registry=[], exclude=[tmp_path / "goo"]) == planted  # not a prefix of a name
    # A link outside the project that leads into it.
    import _winapi
    _winapi.CreateJunction(str(project / "tools"), str(tmp_path / "link"))
    env = dict(PATH=joined(tmp_path / "link", tmp_path / "good"))
    assert programs.find("claude", env=env, registry=[], exclude=[project]) == good


@windows
def test_path_values_with_names_quotes_and_repeats(tmp_path):
    env = {"Path": joined(f'"{tmp_path}\\a b"', "%Base%\\c", "%base%\\C\\", " ", "relative"), "BASE": str(tmp_path)}
    assert programs.search_folders(env, [joined("%BASE%\\d", tmp_path / "a b")]) == [tmp_path / "a b", tmp_path / "c", tmp_path / "d"]


@windows
def test_registry_is_read_without_the_test_switch(monkeypatch):
    monkeypatch.delenv("MAS_PATH_ONLY", raising=False)
    values = programs.registry_paths()
    assert values and all(isinstance(value, str) for value in values)
    assert Path(os.environ["SYSTEMROOT"], "System32") in programs.search_folders(dict(os.environ, PATH=""), values)
    monkeypatch.setenv("MAS_PATH_ONLY", "1")
    assert programs.registry_paths() == []


@windows
def test_adapters_use_this_search(tmp_path, monkeypatch):
    monkeypatch.setenv("MAS_PATH_ONLY", "1")
    monkeypatch.setenv("PATH", str(tmp_path / "npm"))
    program(tmp_path / "npm/codex.cmd")
    made = program(tmp_path / "npm" / CODEX)
    assert executable("codex") == made and executable("claude") is None


# --- the folder of the mas command ---------------------------------------

@pytest.fixture
def bundle(tmp_path, monkeypatch):
    """The layout of an installed MAS Desktop."""
    folder = tmp_path / "MAS é/engine"
    (folder / "python").mkdir(parents=True)
    (folder / "bundle.json").write_text('{"engine_commit": "c0ffee"}')
    monkeypatch.setattr(sys, "prefix", str(folder / "python"))
    monkeypatch.setattr(sys, "base_prefix", str(folder / "python"))
    return folder


def test_checkout_gives_agents_its_scripts_folder(monkeypatch):
    import sysconfig
    scripts = sysconfig.get_path("scripts")
    assert programs.bundle_folder() is None and programs.mas_folder() == Path(scripts)
    assert programs.agent_path("") == scripts
    assert programs.agent_path(joined("relative", "x")) == joined(scripts, "relative", "x")


@windows
def test_installed_mas_gives_agents_only_its_command(bundle, tmp_path, monkeypatch):
    from mas_backend.guard_paths import mas_commands
    monkeypatch.setattr(programs, "registry_paths", lambda: [joined(tmp_path / "uv", tmp_path / "git")])
    monkeypatch.setenv("PATH", joined("", tmp_path / "git", "relative", tmp_path / "GIT"))
    assert programs.mas_folder() == bundle / "bin"
    # The Owner's own tools stay visible, the engine's Python does not appear, and nothing is relative.
    assert clean_environment()["PATH"] == joined(bundle / "bin", tmp_path / "git", tmp_path / "uv")
    assert clean_environment(dict(PATH=str(tmp_path / "x")))["PATH"] == joined(bundle / "bin", tmp_path / "x", tmp_path / "uv", tmp_path / "git")
    assert f'"{bundle}\\bin\\mas.exe" handoff' in mas_commands()
    # A virtual environment made with this Python is not the installed MAS.
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
    assert programs.bundle_folder() is None
