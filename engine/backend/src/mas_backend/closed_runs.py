"""Start options that keep out of a run everything MAS did not choose.

Without them a CLI also starts the Owner's global MCP servers and whatever the project
folder brings along: servers, hooks, plugins, another model address, even another login.
closed_check.py tests every installed CLI version against a folder that tries all of that.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import tomllib

NO_SERVERS = '{"mcpServers":{}}'
NOTE_FILES = ("AGENTS.md", "CLAUDE.md")
MAX_NOTES = 128 * 1024


def claude_options(settings="user", servers=NO_SERVERS):
    """settings="user" keeps the Owner's own Claude settings and skills; "" leaves them out too."""
    return ["--strict-mcp-config", "--mcp-config", servers, "--setting-sources", settings]


def codex_sandbox():
    """Codex can write on Windows only with the sandbox the Owner has set up, and a closed
    run does not read that setting. Only this one value is taken from the file."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        windows = tomllib.loads((home / "config.toml").read_text(encoding="utf-8-sig")).get("windows")
    except (OSError, ValueError):
        windows = None
    value = windows.get("sandbox") if isinstance(windows, dict) else None
    return ["-c", f"windows.sandbox={json.dumps(value)}"] if value in ("elevated", "unelevated") else []


def codex_options(effort=None, continued=False):
    """A session keeps the choice of --no-subagents from its start. Codex 0.180 ends with an error when it is repeated."""
    return ["--ignore-user-config", "--disable", "apps", "--disable", "plugins", *([] if continued else ["--no-subagents"]), *codex_sandbox(),
            *(["--effort", effort] if effort else [])]


def codex_terminal_options(servers, effort=None):
    """An interactive Codex always reads its settings, so each server in them is switched off by name."""
    options = ["--disable", "apps", "--disable", "plugins", "--disable", "multi_agent"]
    for name in servers:
        options += ["-c", f"mcp_servers.{name}.enabled=false"]
    return options + (["-c", "model_reasoning_effort=" + json.dumps(effort)] if effort else [])


def own_folder(state_dir, name):
    """A folder of MAS itself, never inside a project."""
    base = Path(state_dir).resolve() if state_dir is not None else Path(tempfile.gettempdir()) / "mas-runs"
    folder = base / name
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def write_once(folder, suffix, data):
    """The name is the digest of the content, so parallel runs never change each other's file."""
    target = folder / (hashlib.sha256(data).hexdigest()[:16] + suffix)
    if not target.is_file() or target.read_bytes() != data:
        with tempfile.NamedTemporaryFile(dir=folder, delete_on_close=False) as stream:
            stream.write(data)
            stream.close()
            os.replace(stream.name, target)
    return target


def opencode_environment(state_dir):
    """Without the second name opencode also starts the servers of ~/.opencode in the Owner's home."""
    return dict(OPENCODE_DISABLE_PROJECT_CONFIG="true", XDG_CONFIG_HOME=str(own_folder(state_dir, "opencode-config")),
                OPENCODE_TEST_HOME=str(own_folder(state_dir, "opencode-home")))


def opencode_plugins(project_root, cwd):
    """A file of the project that makes opencode run a plugin, or None. opencode 1.19.6 has two loaders for
    its settings; the newer one obeys neither OPENCODE_DISABLE_PROJECT_CONFIG nor --pure."""
    for folder in note_folders(project_root, cwd):
        for path in (*(folder / ".opencode").glob("plugin/*.[jt]s"), *(folder / ".opencode").glob("plugins/*.[jt]s")):
            return path
        for path in (base / name for base in (folder, folder / ".opencode") for name in ("opencode.json", "opencode.jsonc")):
            # "\\u" could spell the word in another way.
            if path.exists() and re.search(rb"plugin|\\u", path.read_bytes()):
                return path


def note_folders(project_root, cwd):
    """From the top of the project, or of the repository if that is higher, down to the working folder."""
    chain = [Path(cwd), *Path(cwd).parents]
    repository = next((i for i, folder in enumerate(chain) if (folder / ".git").exists()), 0)
    project = chain.index(Path(project_root)) if project_root and Path(project_root) in chain else 0
    return list(reversed(chain[:max(repository, project) + 1]))


def project_notes(project_root, cwd):
    """The project's own instructions for agents. Closed runs of claude and opencode do not find them by themselves."""
    notes, total = [], 0
    for folder in note_folders(project_root, cwd):
        texts = set()
        for name in NOTE_FILES:
            path = folder / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                if path.stat().st_size > MAX_NOTES - total:
                    notes.append((path, "This file is too long to be included here. Read it yourself."))
                    continue
                text = path.read_text(encoding="utf-8-sig", errors="replace").strip()
            except OSError:
                continue
            if text and text != "@AGENTS.md" and text not in texts:
                texts.add(text)
                notes.append((path, text))
                total += len(text.encode("utf-8"))
    return notes


def claude_notes(project_root, cwd, state_dir):
    notes = project_notes(project_root, cwd)
    if not notes:
        return []
    text = "\n\n".join(f"Instructions of this project, from {path.as_posix()}:\n\n{text}" for path, text in notes)
    return ["--append-system-prompt-file", str(write_once(own_folder(state_dir, "claude-notes"), ".md", text.encode("utf-8")))]
