"""List and search files for an agy agent: a small MCP server that agy starts.

agy itself offers its models no such tool except a shell, and MAS does not give an agent a
free shell. This server only reads, and only below the folders in its arguments. It leaves out
what the Workspace leaves out: links, .git, build output and tool folders.
Protocol: https://modelcontextprotocol.io/specification, JSON lines over standard input and output.
"""
from fnmatch import fnmatchcase
import json
from pathlib import Path
import sys
import time

MAX_PATHS, MAX_HITS, MAX_LINE = 400, 200, 300
SEARCHED_SIZE, SEARCH_SECONDS = 2 * 1024 * 1024, 20
FOLDER = dict(type="string", description="Only below this folder, as an absolute path. Leave it out for all your folders.")


def tool(name, description, needed=(), **properties):
    return dict(name=name, description=description, annotations=dict(readOnlyHint=True),
                inputSchema=dict(type="object", properties=properties, required=list(needed), additionalProperties=False))


TOOLS = [
    tool("list_files", "List the files below your folders, with their absolute paths.",
         pattern=dict(type="string", description="Only paths that contain this text, such as uart, or that fit a pattern with * and ?, "
                                                 "such as src/*.h. Upper and lower case are the same."), folder=FOLDER),
    tool("search_text", "Find the lines of all text files below your folders that contain a text.", ["text"],
         text=dict(type="string", description="The exact text, not a pattern. Upper and lower case are the same."), folder=FOLDER),
]


class Refused(Exception):
    """The model gets this text."""


def outer(folders):
    """The folders without those that are inside another one."""
    folders = dict.fromkeys(Path(folder).resolve() for folder in folders)
    return [folder for folder in folders if not any(other != folder and folder.is_relative_to(other) for other in folders)]


class Files:
    def __init__(self, folders):
        self.folders = outer(folders)

    def paths(self, folder):
        """Each file as its root and its path below, and whether there are more."""
        from .files import scan  # takes a second to load, so only when it is needed
        roots = self.folders
        if folder:
            chosen = Path(folder)
            if not chosen.is_absolute():
                raise Refused("Give the folder as an absolute path.")
            chosen = chosen.resolve()
            if not any(chosen.is_relative_to(root) for root in roots):
                raise Refused("This folder is not one of yours: " + ", ".join(root.as_posix() for root in roots))
            if not chosen.is_dir():
                raise Refused("There is no such folder.")
            roots = [chosen]
        found, more = [], False
        for root in roots:
            if root.is_file():
                found.append((root.parent, root.name))
                continue
            names, cut = scan(root)
            found += [(root, name) for name in names]
            more = more or cut
        return found, more

    def list_files(self, pattern="", folder=""):
        found, more = self.paths(folder)
        wanted = pattern.replace("\\", "/").casefold()
        lines = []
        for root, name in found:
            path = (root / name).as_posix()
            text = path.casefold()
            if (fnmatchcase(text, "*/" + wanted) or fnmatchcase(text, wanted)) if "*" in wanted or "?" in wanted else wanted in text:
                lines.append(path)
        if len(lines) > MAX_PATHS:
            lines[MAX_PATHS:] = [f"... and {len(lines) - MAX_PATHS} more. Give a pattern or a folder."]
        if more:
            lines.append("There are more files than MAS looks at. Give a folder.")
        return "\n".join(lines) or "No such file."

    def search_text(self, text, folder=""):
        from .textcodec import decode
        wanted, end = text.casefold(), time.monotonic() + SEARCH_SECONDS
        if not wanted.strip():
            raise Refused("Give a text to search for.")
        found, more = self.paths(folder)
        hits = []
        for root, name in found:
            if time.monotonic() > end or len(hits) > MAX_HITS:
                more = True
                break
            path = root / name
            try:
                if path.stat().st_size > SEARCHED_SIZE:
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            content = decode(data)
            if content is None or wanted not in content.content.casefold():
                continue
            hits += [f"{path.as_posix()}:{number}: {line.strip()[:MAX_LINE]}"
                     for number, line in enumerate(content.content.split("\n"), 1) if wanted in line.casefold()]
        if len(hits) > MAX_HITS or more:
            hits[MAX_HITS:] = ["... There may be more. Search for a longer text or in one folder."]
        return "\n".join(hits) or "No line contains this text."

    def call(self, name, given):
        known = next((entry["inputSchema"] for entry in TOOLS if entry["name"] == name), None)
        if known is None:
            raise Refused(f"There is no tool {name}.")
        if not isinstance(given, dict) or not all(key in known["properties"] and isinstance(value, str) for key, value in given.items()):
            raise Refused("Wrong arguments. Use only: " + ", ".join(known["properties"]))
        if missing := [key for key in known["required"] if key not in given]:
            raise Refused("Missing: " + ", ".join(missing))
        return getattr(self, name)(**given)

    def answer(self, request):
        """The result for one request, or None if the method is unknown."""
        method, params = request.get("method"), request.get("params") or {}
        if method == "initialize":
            return dict(protocolVersion=params.get("protocolVersion", "2025-06-18"), capabilities=dict(tools={}),
                        serverInfo=dict(name="mas-files", version="1"))
        if method == "ping":
            return {}
        if method == "tools/list":
            return dict(tools=TOOLS)
        if method == "tools/call":
            try:
                text, failed = self.call(params.get("name"), params.get("arguments") or {}), False
            except (Refused, OSError, ValueError) as error:
                text, failed = str(error), True
            return dict(content=[dict(type="text", text=text)], isError=failed)
        return None


def main():
    files = Files(sys.argv[1:])
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict) or request.get("id") is None:
            continue  # a notification
        result = files.answer(request)
        reply = dict(result=result) if result is not None else dict(error=dict(code=-32601, message="Unknown method."))
        sys.stdout.buffer.write(json.dumps(dict(jsonrpc="2.0", id=request["id"], **reply)).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
