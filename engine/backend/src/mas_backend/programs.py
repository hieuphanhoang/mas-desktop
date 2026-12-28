"""Where the agents' command line programs, git and the mas command itself are.

An app from the Start menu can have an older PATH than a new terminal. So the search goes
through this process's PATH, then PATH in the registry (user, then machine), then the folders
of the vendors' installers. Only absolute folders count: an empty or relative entry means the
current folder, and a project must not be able to bring its own claude.exe.

Vendors' folders, read on 2026-12-27: claude.ai/install.ps1, opencode.ai/install,
antigravity.google/cli/install.ps1, scripts/install/install.ps1 in github.com/openai/codex.
"""
import os
from pathlib import Path
import re
import shutil
import sys
import sysconfig

WINDOWS = os.name == "nt"
USER = ("USERPROFILE", "HOME")
INSTALLERS = dict(
    claude=[(USER, ".local/bin")],
    codex=[(("CODEX_INSTALL_DIR",), ""), (("LOCALAPPDATA",), "Programs/OpenAI/Codex/bin")],
    agy=[(("LOCALAPPDATA",), "agy/bin")],
    opencode=[(USER, ".opencode/bin")],
    git=[(("PROGRAMFILES",), "Git/cmd"), (("PROGRAMFILES(X86)",), "Git/cmd"), (("LOCALAPPDATA",), "Programs/Git/cmd")],
)
EVERY_INSTALLER = [(("LOCALAPPDATA",), "Microsoft/WinGet/Links"), (("PROGRAMFILES",), "WinGet/Links"), (("APPDATA",), "npm")]
# npm puts only shell wrappers on PATH. These are the programs behind them, below node_modules.
PACKAGES = dict(
    claude=["@anthropic-ai/claude-code/bin/claude.exe"],
    codex=["@openai/codex/node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe",
           "@openai/codex/node_modules/@openai/codex-win32-*/vendor/*/codex/codex.exe"],
    opencode=["opencode-ai/bin/opencode.exe"],
)


def value(env, *names):
    return next((text for name in names for key, text in env.items() if key.upper() == name and text), "")


def path_folders(text, env):
    """The absolute folders of one PATH value, with its %NAMES% filled in."""
    folders = []
    for entry in text.split(os.pathsep):
        entry = re.sub("%([^%]+)%", lambda name: value(env, name[1].upper()) or name[0], entry.strip().strip('"'))
        if entry and Path(entry).is_absolute():
            folders.append(Path(entry))
    return folders


def registry_paths():
    """PATH as a new terminal gets it: the user's, then the machine's. MAS_PATH_ONLY is for tests."""
    found = []
    if WINDOWS and not os.environ.get("MAS_PATH_ONLY"):
        import winreg
        for root, name in ((winreg.HKEY_CURRENT_USER, "Environment"),
                           (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(root, name) as key:
                    found.append(str(winreg.QueryValueEx(key, "Path")[0]))
            except OSError:
                continue  # no PATH of its own
    return found


def search_folders(env=None, registry=None):
    """Every folder of this process's PATH, then of the registry's, each once."""
    env = os.environ if env is None else env
    texts = [value(env, "PATH"), *(registry_paths() if registry is None else registry)]
    folders = {}
    for folder in (folder for text in texts for folder in path_folders(text, env)):
        folders.setdefault(os.path.normcase(folder), folder)
    return list(folders.values())


def installer_folders(name, env=None):
    env = os.environ if env is None else env
    if env.get("MAS_PATH_ONLY"):
        return []
    places = ((value(env, *names), below) for names, below in [*INSTALLERS.get(name, ()), *(EVERY_INSTALLER if WINDOWS else ())])
    return [Path(base) / below for base, below in places if base and Path(base).is_absolute()]


def in_folder(name, folder):
    if not WINDOWS:
        return shutil.which(name, path=str(folder))
    program = folder / (name + ".exe")
    if os.path.isfile(program):
        return program
    # A wrapper is never started and its text is never read, because both would need a shell.
    behind = {path for pattern in PACKAGES.get(name, ()) for path in (folder / "node_modules").glob(pattern) if path.is_file()}
    return behind.pop() if len(behind) == 1 else None


def inside(path, folders):
    """Also when a link leads there."""
    places = {Path(os.path.normcase(form)) for form in (os.path.abspath(path), os.path.realpath(path))}
    closed = {Path(os.path.normcase(form)) for folder in folders for form in (os.path.abspath(folder), os.path.realpath(folder))}
    return any(place.is_relative_to(folder) for place in places for folder in closed)


def find(name, *, env=None, registry=None, exclude=()):
    """The program's full path, or None. Pass the project folders as exclude: agents can write there."""
    for folder in (*search_folders(env, registry), *installer_folders(name, env)):
        program = in_folder(name, folder)
        if program and not inside(program, exclude):
            return str(program)
    return None


def bundle_folder():
    """The engine folder of an installed MAS Desktop, or None in a checkout or a normal install."""
    folder = Path(sys.prefix).parent
    return folder if sys.prefix == sys.base_prefix and (folder / "bundle.json").is_file() else None


def mas_folder():
    """Where the mas command of this MAS is. In MAS Desktop nothing else is in there."""
    bundle = bundle_folder()
    return bundle / "bin" if bundle else Path(sysconfig.get_path("scripts"))


def agent_path(inherited):
    """PATH for what MAS starts. In MAS Desktop the Owner's own tools come next, as in a new terminal,
    and nothing of the engine's Python hides them."""
    if bundle_folder() is None:
        return str(mas_folder()) + (os.pathsep + inherited if inherited else "")
    return os.pathsep.join(map(str, (mas_folder(), *search_folders({**os.environ, "PATH": inherited}))))
