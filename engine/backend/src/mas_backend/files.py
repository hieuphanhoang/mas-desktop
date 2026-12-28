"""Owner-only Workspace files: open a folder, list, find, read, watch and save."""
import asyncio
from collections import deque
import ctypes
from datetime import datetime, timedelta, timezone
from functools import cached_property
import heapq
import os
from pathlib import Path, PurePosixPath
import re
import stat
import time
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import StringConstraints, ValidationError

from .common import Problem, digest, stamp
from .config import local_directory, path_identity, resolve
from .generated import FileDocument, FileList, FileState, FoundFiles, LocalRoot, OpenedFolder, SaveConflict, SavedDocument, TextEncoding
from .inspect import project_defaults
from .safe_save import PREFIX, Saver, changed, missing, patiently, refusal
from .textcodec import CODECS, decode, encode, line_endings
from .vcs import Folder, invalid_path, read_file

MAX_FILE = 5 * 1024 * 1024
MAX_IMAGE = 20 * 1024 * 1024
MAX_LISTED = 5000
MAX_SEARCHED = 50000
INDEX_SECONDS = 15
MAX_DIGESTS = 1000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
RESERVED_IDS = {"new", "quick"}  # pages of the web UI
Name = Annotated[str, StringConstraints(min_length=1, max_length=4096)]

HIDDEN_FOLDERS = {
    ".hg", ".svn", ".vs", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".gradle", "dist", "build", "out", "bin", "obj", "target", "Debug", "Release", "x64"}
BUILD_FILES = {
    ".o", ".obj", ".lo", ".a", ".lib", ".la", ".so", ".dll", ".dylib", ".exe", ".elf", ".axf", ".pdb", ".ilk",
    ".idb", ".exp", ".pch", ".gch", ".tlog", ".pyc", ".pyo", ".pyd", ".class"}
REFUSED = {
    "protected": "Git, MAS or this project protects the file.",
    "read_only_file": "The file is marked read-only.",
    "hard_linked": "The file has a second name that would keep the old text.",
    "lfs_pointer": "This is a Git LFS pointer, not the file itself.",
    "binary": "This is not a text file.",
    "encoding_uncertain": "Choose the encoding of this file first.",
    "encoding_lossy": "Saving would change bytes that were not edited.",
}
IMAGES = {
    ".png": ("image/png", rb"\x89PNG\r\n\x1a\n"),
    ".jpg": ("image/jpeg", rb"\xff\xd8\xff"),
    ".jpeg": ("image/jpeg", rb"\xff\xd8\xff"),
    ".gif": ("image/gif", rb"GIF8[79]a"),
    ".webp": ("image/webp", rb"(?s)RIFF.{4}WEBP"),
    ".bmp": ("image/bmp", rb"BM"),
    ".ico": ("image/x-icon", rb"\x00\x00\x01\x00"),
    ".avif": ("image/avif", rb"(?s).{4}ftyp.{0,64}?avi[fs]"),
    ".svg": ("image/svg+xml", rb"(?s)[^\x00]{0,4096}?<svg[\s>]"),
}
IMAGE_HEADERS = {"Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
                 "Cross-Origin-Resource-Policy": "same-origin"}


def checked(name):
    """Refuse a name that no file of the folder can have."""
    rel = PurePosixPath(name)
    if (not rel.parts or rel.is_absolute() or rel.as_posix() != name or any(c in name for c in "\\:\0")
            or any(part == ".." or part.lower() == ".git" for part in rel.parts)):
        raise invalid_path()


def read(path, limit=MAX_FILE):
    """The file, or None if it is gone. Programs that save may take it away for a moment."""
    for pause in (0.05, 0):
        try:
            return patiently(lambda: read_file(path, limit))
        except FileNotFoundError:
            time.sleep(pause)
        except OSError as error:
            raise refusal(error) from error
    return None


def locate(folder, name):
    """The path of a file. One that is replaced just then can look like a link."""
    for pause in (0.01, 0.02, 0.05):
        try:
            return folder.path(name)
        except Problem:
            time.sleep(pause)
    return folder.path(name)


def modified(info):
    try:
        return stamp(EPOCH + timedelta(microseconds=info.st_mtime_ns // 1000))
    except OverflowError:  # a date that only the disk believes
        return stamp(EPOCH)


def reply(model, value, **headers):
    """Checked and encoded in the thread: a document can be 5 MiB."""
    return Response(model.model_validate(value).model_dump_json(exclude_unset=True),
                    media_type="application/json", headers=headers)


class Workspace:
    """A registered folder and what all projects say about its files.

    Made on the event loop, because it reads the store. Used in a thread."""

    def __init__(self, runtime, project_id, folder_id):
        self.config = runtime.store.project(project_id)["config"]
        self.folder_id = folder_id
        self.protected, self.agents = [], []
        for record in runtime.store.projects():
            config = record["config"]
            roots = {f["id"]: Path(f["path"]) for f in config["folders"]}
            self.protected += [roots[log["folder_id"]] / log["relative_path"] for log in config["logs"]]
            self.protected += [roots[ref["folder_id"]] / ref["path"] for ref in [
                *config["guard_policy"]["protected_paths"],
                *(agent["prompt_file"] for agent in config["agents"] if "prompt_file" in agent)]]
            for agent in config["agents"]:
                state = activity(runtime, config["project"]["id"], agent["id"])
                if state:
                    self.agents.append((
                        dict(project_id=config["project"]["id"], agent_id=agent["id"], agent_name=agent["name"], state=state),
                        [roots[agent["cwd_folder_id"]], *(roots[ref["folder_id"]] / ref["path"] for ref in agent["owns"])]))

    @cached_property
    def folder(self):
        return Folder(self.config, self.folder_id)

    def writers(self, path):
        return [agent for agent, bases in self.agents if any(path.is_relative_to(base) for base in bases)]

    def reason(self, path, info):
        """Why this file is never saved, whatever its text is."""
        parts = [part.lower() for part in path.parts]
        if (".git" in parts or ".handoff" in parts or (".agents", "mas") in zip(parts, parts[1:])
                or any(path.is_relative_to(base) for base in self.protected)):
            return "protected"
        if not info.st_mode & stat.S_IWRITE:
            return "read_only_file"
        return "hard_linked" if info.st_nlink > 1 else None

    def document(self, name, path, item, encoding=None):
        text = None if item.truncated else decode(item.data, encoding)
        reason = ("too_large" if item.truncated else "binary" if text is None
                  else "unsupported_platform" if os.name != "nt" else self.reason(path, item.info) or text_reason(item, text))
        value = dict(
            path=name, size=item.info.st_size if item.truncated else len(item.data), modified_at=modified(item.info),
            digest=None if item.truncated else digest(item.data),
            kind="too_large" if item.truncated else "binary" if text is None else "text",
            content=None, encoding=None, encoding_source=None, bom=False, line_endings=None, read_only_reason=reason,
            owner_agent_ids=self.folder.owners(name), writers=self.writers(path))
        if text:
            value.update(content=text.content, encoding=text.encoding, encoding_source=text.source, bom=text.bom,
                         line_endings=line_endings(text.content))
        return value


def activity(runtime, project_id, agent_id):
    status = runtime.store.get("agent_status", f"{project_id}:{agent_id}") or {}
    if status.get("state") == "unknown":
        return "unknown"
    if status.get("active_run_id"):
        return "running"
    return "terminal" if runtime.windows.reason(project_id, agent_id) else None


def text_reason(item, text):
    if item.lfs:
        return "lfs_pointer"
    if text.source == "guessed":
        return "encoding_uncertain"
    return None if text.lossless else "encoding_lossy"


def hidden(name, kind):
    return (name.lower() == ".git" or name.startswith(PREFIX)
            or kind != "file" and (name in HIDDEN_FOLDERS or name.startswith("cmake-build-"))
            or kind != "directory" and os.path.splitext(name)[1].lower() in BUILD_FILES)


def kind_of(entry):
    if entry.is_symlink() or entry.is_junction():
        return "link"
    return ("directory" if entry.is_dir(follow_symlinks=False)
            else "file" if entry.is_file(follow_symlinks=False) else "other")


def shown(name):
    """Windows also allows names that are not valid Unicode. No request can ask for those."""
    return name.encode("utf-8", "replace").decode()


def natural(name):
    """File 2 comes before file 10."""
    return [int(part) if part.isdecimal() else part for part in re.split(r"(\d+)", name.casefold())], name


def list_folder(folder, name):
    path, prefix = folder.root, ""
    if name is not None:
        checked(name)
        prefix = name + "/"
        try:
            path = resolve(folder.config, dict(folder_id=folder.id, path=name))
        except (OSError, RuntimeError, ValueError) as error:
            raise invalid_path() from error
    try:
        with os.scandir(path) as entries:
            found = sorted(((kind_of(entry), entry) for entry in entries),
                           key=lambda item: (item[0] != "directory", natural(item[1].name)))
        if path.resolve(strict=True) != path:
            raise invalid_path()
    except NotADirectoryError as error:
        raise invalid_path() from error
    except OSError as error:
        raise refusal(error) from error
    items = []
    for kind, entry in found[:MAX_LISTED]:
        label = shown(entry.name)
        if label != entry.name or label.lower() == ".git":  # no request can open these
            kind = "other"
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            info = None
        items.append(dict(name=label, path=prefix + label, kind=kind, size=info.st_size if info and kind == "file" else None,
                          modified_at=modified(info) if info else None, hidden=hidden(entry.name, kind)))
    return dict(folder_id=folder.id, path=name or "", items=items, truncated=len(found) > MAX_LISTED)


def scan(root):
    """Paths of the files below root, upper folders first, and whether there are more."""
    files, folders = [], deque([("", root)])
    while folders:
        prefix, folder = folders.popleft()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    kind = kind_of(entry)
                    if kind == "directory" and not hidden(entry.name, kind):
                        folders.append((prefix + entry.name + "/", entry.path))
                    elif kind == "file" and not entry.name.startswith(PREFIX) and shown(entry.name) == entry.name:
                        if len(files) == MAX_SEARCHED:
                            return files, True
                        files.append(prefix + entry.name)
        except OSError:
            continue  # no access, or gone meanwhile
    return files, False


def search(files, query, limit):
    letters = query.replace("\\", "/").casefold()

    def matches():
        for path in files:
            text = path.casefold()
            at = 0
            for letter in letters:
                at = text.find(letter, at) + 1
                if not at:
                    break
            else:
                name = text.rpartition("/")[2]
                rank = 0 if name.startswith(letters) else 1 if letters in name else 2 if letters in text else 3
                yield rank, len(path), path
    return [path for *_, path in heapq.nsmallest(limit, matches())]


def file_state(workspace, digests, name):
    """Whether the file is there, and its digest: None if it is too large or held by a program."""
    try:
        path = workspace.folder.path(name)
        info = path.lstat()
        version = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
        known = digests.get(path)
        if known and known[0] == version:
            return True, known[1]
        item = read_file(path, MAX_FILE)
    except (FileNotFoundError, Problem):  # also a folder or link that took the name
        return False, None
    except OSError:
        return True, None
    value = None if item.truncated else digest(item.data)
    # A second write within the same tick of the disk's clock would look unchanged.
    if abs(time.time() - item.info.st_mtime) > 3:
        if len(digests) >= MAX_DIGESTS:
            digests.clear()
        info = item.info
        digests[path] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns), value
    return True, value


def file_states(workspace, digests, names):
    for name in names:
        checked(name)
    found = {name: file_state(workspace, digests, name) for name in names}
    unsure = [name for name, (_, value) in found.items() if value is None]
    if unsure:  # perhaps a program is replacing the file right now
        time.sleep(0.05)
        found.update((name, file_state(workspace, digests, name)) for name in unsure)
    return [dict(path=name, exists=found[name][0], digest=found[name][1],
                 writers=workspace.writers(workspace.folder.root / name)) for name in names]


def image(workspace, name):
    kind, pattern = IMAGES.get(os.path.splitext(name)[1].lower(), (None, None))
    path = locate(workspace.folder, name)
    item = read(path, MAX_IMAGE) if kind else None
    if kind and item is None:
        raise missing()
    if not kind or not re.match(pattern, item.data):
        raise Problem(422, "invalid_image", "Expected a PNG, JPEG, GIF, WebP, BMP, ICO, AVIF or SVG image.")
    if item.truncated:
        raise Problem(413, "too_large", "Images are shown up to 20 MiB.")
    return Response(item.data, media_type=kind, headers=IMAGE_HEADERS)


def save_request(data):
    if (not isinstance(data, dict) or data.keys() != {"content", "encoding", "encoding_chosen"}
            or not isinstance(data["content"], str) or not isinstance(data["encoding"], str)
            or data["encoding"] not in CODECS or not isinstance(data["encoding_chosen"], bool)):
        raise Problem(422, "validation_error", "Expected content, encoding and encoding_chosen only.")
    return data["content"], data["encoding"], data["encoding_chosen"]


def prepare(workspace, path, match, content, encoding, chosen):
    """The file as it is and the bytes to write, or None if they are already there."""
    item = read(path)
    if item is None:
        raise missing()
    refuse(workspace.reason(path, item.info))
    try:
        after, unencodable = encode(content, encoding, item.data), None
    except Problem as error:
        after, unencodable = None, error
    if after == item.data and not item.truncated:
        return item, None
    if item.truncated or match != f'"{digest(item.data)}"':
        raise changed()
    text = decode(item.data, encoding if chosen else None)
    refuse("binary" if text is None else text_reason(item, text))
    if text.encoding != encoding:
        raise Problem(422, "encoding_mismatch", f"This file is {text.encoding}, not {encoding}.")
    if unencodable:
        raise unencodable
    if len(after) > MAX_FILE:
        raise Problem(413, "too_large", "Files are saved up to 5 MiB.")
    return item, after


def refuse(reason):
    if reason:
        raise Problem(422, reason, REFUSED[reason])


def time_zone():
    """The IANA name of this computer's zone, or UTC."""
    try:
        if os.name == "nt":
            name, status = ctypes.create_unicode_buffer(128), ctypes.c_int(0)
            ctypes.WinDLL("icu").ucal_getDefaultTimeZone(name, len(name), ctypes.byref(status))
            zone = name.value
        else:
            zone = os.path.realpath("/etc/localtime").rpartition("zoneinfo/")[2]
        return ZoneInfo(zone).key
    except (OSError, AttributeError, ValueError, ZoneInfoNotFoundError):
        return "UTC"


def new_project(root, taken):
    """A project without a team. Its log, levels and agents come when the Owner wants them."""
    project, folders = project_defaults(root)
    base, number = project["id"], 1
    while project["id"] in taken | RESERVED_IDS:
        number += 1
        project["id"] = f"{base[:60]}-{number}"
    project["timezone"] = time_zone()
    return dict(
        schema_version=1, project=project, folders=folders, logs=[], levels=[], agents=[],
        call_policy=dict(mode="independent", allowed_edges=[], subagents="disabled", max_parallel=2, max_chain_depth=8,
                         max_calls_per_chain=32, run_timeout_seconds=3600, paid_model_fallback=False),
        guard_policy=dict(mode="guarded", protected_paths=[], merge_by="owner", pushes="owner",
                          review_before_merge=True, leases_enabled=False),
        rituals=[], retention=dict(output_days=7, event_days=7, capture_output=True, copy_provider_transcripts=False),
        adapter_options=dict(claude={}, codex={}, opencode={}, gemini={}))


def install_file_routes(app, runtime, validator, body, mutation_response):
    base = "/api/v1/projects/{project_id}/folders/{folder_id}/files"
    store = runtime.store
    saver = Saver(store) if os.name == "nt" else None
    opening = asyncio.Lock()
    digests, indexes = {}, {}

    async def open_folder(data):
        if not isinstance(data, dict) or data.keys() != {"root"}:
            raise Problem(422, "validation_error", "Expected a local root only.")
        root = await asyncio.to_thread(local_directory, data["root"])
        try:
            LocalRoot.model_validate(data["root"])
        except ValidationError as error:
            raise Problem(422, "invalid_path", "Expected an absolute local root with forward slashes.") from error
        async with opening:
            configs = [record["config"] for record in store.projects()]
            # A project of this folder comes before one that only uses it.
            for main in (True, False):
                for config in configs:
                    for folder in config["folders"]:
                        if (path_identity(Path(folder["path"])) == path_identity(root)
                                and (not main or path_identity(Path(config["project"]["root"])) == path_identity(root))):
                            return dict(project_id=config["project"]["id"], folder_id=folder["id"], created=False)
            taken = {config["project"]["id"].casefold() for config in configs}
            config = await asyncio.to_thread(lambda: validator.validate(new_project(root, taken)))
            store.register(config)
            return dict(project_id=config["project"]["id"], folder_id="root", created=True)

    @app.post("/api/v1/projects/open-folder")
    async def open_folder_route(request: Request):
        data = await body(request)
        with store.receipt(request.state.principal, request.method, request.url.path,
                           request.headers["idempotency-key"], data) as receipt:
            if receipt["state"] == "pending":
                result = OpenedFolder.model_validate(await open_folder(data))
                receipt["response"] = dict(status=200, body=result.model_dump(mode="json"))
        return mutation_response(request, receipt["response"])

    @app.get(base + "/list")
    async def list_files(project_id: str, folder_id: str, path: Name | None = None):
        workspace = Workspace(runtime, project_id, folder_id)
        return await asyncio.to_thread(lambda: reply(FileList, list_folder(workspace.folder, path)))

    @app.get(base + "/find")
    async def find(project_id: str, folder_id: str, q: str = Query(min_length=1, max_length=200),
                   limit: int = Query(50, ge=1, le=100)):
        workspace = Workspace(runtime, project_id, folder_id)
        root = await asyncio.to_thread(lambda: workspace.folder.root)
        # Every letter typed asks again, so one scan serves them all for a moment.
        task = indexes.get(root)
        if task is None:
            task = indexes[root] = asyncio.create_task(asyncio.to_thread(scan, root))
            task.add_done_callback(lambda _: asyncio.get_running_loop().call_later(INDEX_SECONDS, indexes.pop, root))
        files, truncated = await asyncio.shield(task)
        items = await asyncio.to_thread(search, files, q, limit)
        return reply(FoundFiles, dict(items=items, truncated=truncated))

    @app.get(base + "/state", response_model=dict[Literal["items"], list[FileState]])
    async def state(project_id: str, folder_id: str, path: list[Name] = Query(min_length=1, max_length=50)):
        workspace = Workspace(runtime, project_id, folder_id)
        return dict(items=await asyncio.to_thread(file_states, workspace, digests, path))

    @app.get(base + "/image")
    async def image_route(project_id: str, folder_id: str, path: Name):
        return await asyncio.to_thread(image, Workspace(runtime, project_id, folder_id), path)

    @app.get(base + "/document")
    async def document(project_id: str, folder_id: str, path: Name, encoding: TextEncoding | None = None):
        workspace = Workspace(runtime, project_id, folder_id)

        def answer():
            file = locate(workspace.folder, path)
            item = read(file)
            if item is None:
                raise missing()
            value = workspace.document(path, file, item, encoding)
            return reply(FileDocument, value, **({"ETag": f'"{value["digest"]}"'} if value["digest"] else {}))
        return await asyncio.to_thread(answer)

    @app.put(base + "/document")
    async def save(project_id: str, folder_id: str, path: Name, request: Request):
        match = request.headers.get("if-match")
        if match is None:
            raise Problem(428, "precondition_required", "If-Match is required.")
        content, encoding, chosen = save_request(await body(request))
        workspace = Workspace(runtime, project_id, folder_id)
        file = await asyncio.to_thread(lambda: locate(workspace.folder, path))
        if saver is None:
            raise Problem(422, "unsupported_capability", "The Workspace saves files on Windows only.")

        def conflict(problem):
            item = read(file)
            if item is None:
                raise missing()
            try:
                current = workspace.document(path, file, item, encoding if chosen else None)
            except Problem:  # the new version does not fit the chosen encoding
                current = workspace.document(path, file, item)
            value = SaveConflict.model_validate(dict(problem.body(request.state.request_id), current=current))
            return JSONResponse(value.model_dump(mode="json"), status_code=409)

        async with saver.lock(file):
            try:
                item, after = await asyncio.to_thread(prepare, workspace, file, match, content, encoding, chosen)
                info = item.info if after is None else await saver.save(
                    file, item.data, after, lambda info: refuse(workspace.reason(file, info)))
            except Problem as error:
                if error.code != "file_changed":
                    raise
                return await asyncio.to_thread(conflict, error)
        value = digest(item.data if after is None else after)
        return reply(SavedDocument, dict(path=path, size=info.st_size, modified_at=modified(info), digest=value,
                                         line_endings=line_endings(content)), ETag=f'"{value}"')
