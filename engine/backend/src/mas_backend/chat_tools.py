"""What the model of a key chat may do with the opened folder: list, find, search and read. Nothing else.

Every path goes through the rules of the Workspace: nothing outside the folder, no links, no `.git`.
Files that usually hold keys or passwords stay closed too; the Owner can still paste from them.
"""
import asyncio
from fnmatch import fnmatchcase
import re
import time

from jsonschema import Draft202012Validator

from .common import Problem
from .files import MAX_FILE, checked, list_folder, locate, read, scan
from .textcodec import decode
from .vcs import read_file

MAX_CALLS = 60  # of one answer
MAX_LINES, MAX_TEXT, MAX_LINE = 1000, 60_000, 1000
MAX_ENTRIES, MAX_FOUND, MAX_HITS = 500, 200, 100
SEARCHED_SIZE, SEARCH_SECONDS = 2 * 1024 * 1024, 10
SECRET = re.compile(r"""(?ix)
    (^|/) \.(ssh|gnupg|aws|azure|kube) (/|$)
    | (^|/) ( \.env[^/]* | [._]netrc | \.npmrc | \.pypirc | \.git-credentials | \.htpasswd | credentials(\.json)?
            | id_(rsa|dsa|ecdsa|ed25519)[^/]* | [^/]*secrets?\.[^/.]+
            | [^/]*\.(pem|key|pfx|p12|ppk|jks|keystore|kdbx|gpg) ) $""")


def tool(name, description, **properties):
    """All fields are required and no other is allowed: OpenAI's strict mode wants it so."""
    return dict(name=name, description=description, schema=dict(
        type="object", properties={key: dict(type=kind, description=text) for key, (kind, text) in properties.items()},
        required=list(properties), additionalProperties=False))


TOOLS = [
    tool("list_folder", "List the files and folders directly inside one folder.",
         path=("string", "Folder, relative to the opened folder, such as src/drivers. Empty for the opened folder itself.")),
    tool("find_files", "Find files in the opened folder and all folders below it by their name or path.",
         pattern=("string", "Part of the path, such as uart, or a pattern with * and ?, such as src/*.h. Upper and lower case are the same.")),
    tool("search_text", "Find the lines of all text files that hold a text, with their file and line number.",
         text=("string", "The exact text, not a pattern. Upper and lower case are the same."),
         path=("string", "Only files whose path starts with this, such as src/. Empty for all files.")),
    tool("read_file", f"Read a text file with line numbers, at most {MAX_LINES} lines at once.",
         path=("string", "File, relative to the opened folder, such as src/main.c."),
         first_line=("integer", "First line to read, counted from 1."),
         last_line=("integer", "Last line to read. 0 for as many as fit.")),
]
DEFAULTS = dict(path="", first_line=1, last_line=0)
CHECKS = {entry["name"]: Draft202012Validator(entry["schema"]) for entry in TOOLS}


class Refused(Exception):
    """What a chat may not do, or cannot. The model gets the text."""


def checked_input(name, given):
    """The values of a call, with defaults for what the model left out."""
    if name not in CHECKS:
        raise Refused(f"There is no tool {name}. Use {', '.join(CHECKS)}.")
    if not isinstance(given, dict):
        raise Refused("The input of a tool has to be a JSON object.")
    values = {key: value for key, value in DEFAULTS.items() if key in CHECKS[name].schema["properties"]}
    values.update((key, value) for key, value in given.items() if value is not None)
    errors = [error.message[:300] for error in CHECKS[name].iter_errors(values)]
    if errors:
        raise Refused("; ".join(errors))
    return values


class FolderTools:
    """Made and used in a thread, except for `use`."""

    def __init__(self, folder):
        self.folder, self.calls = folder, 0

    async def use(self, name, given, answer):
        """Carry out one call of the model. Returns its result as text, and whether that is an error."""
        self.calls += 1
        if self.calls > MAX_CALLS:
            return "MAS allows no more file access for this answer. Answer now with what you have.", True
        try:
            given = checked_input(name, given)
        except Refused as error:
            answer.step("other", f"{name}: a request that MAS cannot carry out", "refused")
            return str(error), True
        kind, work = dict(list_folder=("list", self.list), find_files=("find", self.find),
                          search_text=("search", self.search), read_file=("read", self.read))[name]
        step = answer.step(kind, self.label(name, given))
        try:
            text, label = await asyncio.to_thread(work, **given)
        except (Refused, Problem) as error:
            answer.end(step, "refused")
            return error.message if isinstance(error, Problem) else str(error), True
        answer.end(step, "done", label)
        return text, False

    def label(self, name, given):
        path = given.get("path") or ""
        if name == "find_files":
            return given["pattern"]
        if name == "search_text":
            return f"\"{given['text']}\"" + (f" in {path}" if path else "")
        return path or self.folder.root.name or self.folder.root.as_posix()

    def clean(self, path):
        """Models also write ./src, src\\main.c or the whole path."""
        path, root = path.strip().replace("\\", "/"), self.folder.root.as_posix().rstrip("/")
        if path.casefold() == root.casefold() or path.casefold().startswith(root.casefold() + "/"):
            path = path[len(root) + 1:]
        path = "/".join(part for part in path.split("/") if part != ".") if not path.startswith("/") else path
        return path.rstrip("/")

    def list(self, path):
        path = self.clean(path)
        found = list_folder(self.folder, path or None)
        shown = [item for item in found["items"] if not item["hidden"]]
        lines = [item["name"] + ("/" if item["kind"] == "directory" else f"  {item['size']} bytes" if item["kind"] == "file"
                                 else "  (a link, MAS does not follow it)") for item in shown[:MAX_ENTRIES]]
        if len(shown) > MAX_ENTRIES or found["truncated"]:
            lines.append(f"... and more. Only the first {MAX_ENTRIES} are listed; use find_files.")
        left_out = [item["name"] for item in found["items"] if item["hidden"]]
        if left_out:
            lines.append(f"Left out as build output or tool folders: {', '.join(left_out[:20])}{' ...' if len(left_out) > 20 else ''}")
        return "\n".join(lines) or "This folder is empty.", None

    def find(self, pattern):
        files, more = scan(self.folder.root)
        wanted = self.clean(pattern).casefold()
        if not wanted:
            raise Refused("Give a part of the path or a pattern.")
        if "*" in wanted or "?" in wanted:
            def fits(path):
                return fnmatchcase(path, wanted) or fnmatchcase(path, "*/" + wanted)
        else:
            def fits(path):
                return wanted in path
        found = [path for path in files if fits(path.casefold())]
        lines = found[:MAX_FOUND]
        if len(found) > MAX_FOUND:
            lines.append(f"... and {len(found) - MAX_FOUND} more. Give a longer pattern.")
        if more:
            lines.append("The folder holds more files than MAS searches; use list_folder for the rest.")
        return "\n".join(lines) or "No file has such a name.", None

    def search(self, text, path):
        wanted, below = text.casefold(), self.clean(path).casefold()
        if not wanted.strip():
            raise Refused("Give a text to search for.")
        files, more = scan(self.folder.root)
        hits, end = [], time.monotonic() + SEARCH_SECONDS
        for name in files:
            if not name.casefold().startswith(below) or SECRET.search(name):
                continue
            if time.monotonic() > end or len(hits) > MAX_HITS:
                more = True
                break
            hits += self.hits(name, wanted, MAX_HITS + 1 - len(hits))
        lines = hits[:MAX_HITS]
        if more or len(hits) > MAX_HITS:
            lines.append("... There may be more. Search for a longer text or in one folder.")
        return "\n".join(lines) or "No line holds exactly this text. Patterns such as .* do not work here.", None

    def hits(self, name, wanted, limit):
        try:
            item = read_file(self.folder.root / name, SEARCHED_SIZE)
        except (OSError, Problem):
            return []
        text = "" if item.truncated else plain(item.data)
        if wanted not in text.casefold():
            return []
        found = [f"{name}:{number}: {line.strip()[:200]}" for number, line in enumerate(split_lines(text), 1) if wanted in line.casefold()]
        return found[:limit]

    def read(self, path, first_line, last_line):
        path = self.clean(path)
        checked(path)
        if SECRET.search(path):
            raise Refused("A chat does not read files that usually hold keys or passwords. Ask the Owner to paste what you need.")
        item = read(locate(self.folder, path), MAX_FILE)
        if item is None:
            raise Refused(f"There is no file {path}. Use find_files or list_folder.")
        text = None if item.truncated else decode(item.data)
        if text is None:
            raise Refused(f"{path} is larger than {MAX_FILE >> 20} MiB." if item.truncated else f"{path} is not a text file.")
        lines = split_lines(text.content)
        first, last = max(1, int(first_line)), int(last_line)
        last = min(len(lines), last if last >= first else len(lines), first + MAX_LINES - 1)
        if first > len(lines):
            raise Refused(f"{path} has only {len(lines)} lines.")
        shown, size = [], 0
        for number in range(first, last + 1):
            line = lines[number - 1]
            line = f"{number:6}\t{line[:MAX_LINE]}" + (" ... (the rest of this line is left out)" if len(line) > MAX_LINE else "")
            size += len(line)
            if size > MAX_TEXT and shown:
                last = number - 1
                break
            shown.append(line)
        rest = f"\n(More lines follow. Read on from line {last + 1}.)" if last < len(lines) else ""
        return f"{path}, lines {first}-{last} of {len(lines)}\n" + "\n".join(shown) + rest, f"{path}, lines {first}-{last}"


def split_lines(text):
    """Count lines as an editor does. str.splitlines also splits at form feeds, which old C files hold."""
    lines = re.split(r"\r\n|\n|\r", text)
    return lines[:-1] if len(lines) > 1 and not lines[-1] else lines


def plain(data):
    """Quick reading for the search: names in code are the same in nearly every encoding."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return "" if b"\0" in data[:8192] else data.decode("utf-8", "replace")
