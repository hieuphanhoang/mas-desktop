"""Workspace files over HTTP, against real folders."""
import codecs
from concurrent.futures import ThreadPoolExecutor
import copy
import ctypes
import json
import os
from pathlib import Path
import stat
import threading
import time
from urllib.parse import quote

import pytest

from conftest import mutate
from mas_backend import files, safe_save, textcodec, vcs
from mas_backend.common import digest
from test_api import contract_response
from test_textcodec import TEXTS

BASE = "/projects/mas-self/folders/root/files/"
windows_only = pytest.mark.skipif(os.name != "nt", reason="Saving works on Windows only.")
checked = set()


def conforms(response, route, method="get"):
    """Against the contract, once for every kind of answer: loading it is slow."""
    kind = route, method, response.status_code, tuple(sorted(response.json()))
    if kind not in checked:
        checked.add(kind)
        status = str(response.status_code)
        path = "/projects/open-folder" if route == "open-folder" else "/projects/{project_id}/folders/{folder_id}/files/" + route
        contract_response(response, path, method, status if status == "200" or (method, status) == ("put", "409") else "default")
    return response.json()


def get(client, route, status=200, code=None, **params):
    response = client.get("/api/v1" + BASE + route, params=params)
    assert response.status_code == status, response.text
    value = conforms(response, route)
    assert value.get("code") == code
    return value


def put(client, name, content, revision, status=200, code=None, encoding="utf-8", chosen=False, key=None):
    response = mutate(client, "PUT", BASE + "document?path=" + quote(name),
                      dict(content=content, encoding=encoding, encoding_chosen=chosen), revision, key)
    assert response.status_code == status, response.text
    value = conforms(response, "document", "put")
    assert value.get("code") == code
    if status == 200:
        assert response.headers["etag"] == f'"{value["digest"]}"'
    return value


@pytest.fixture
def root(config, registered):
    return Path(config["project"]["root"])


def make(root, *names, data=b"text\n"):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root / names[0]


def junction(target, link):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.lstat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in root.rglob("*")}


# --- open a folder ---------------------------------------------------------

def open_folder(client, root, status=200, code=None, key=None):
    response = mutate(client, "POST", "/projects/open-folder", dict(root=root), key=key)
    assert response.status_code == status, response.text
    value = conforms(response, "open-folder", "post")
    assert value.get("code") == code
    return value


def test_opening_a_folder_makes_a_project_without_a_team(client, tmp_path, monkeypatch):
    monkeypatch.setattr(files, "time_zone", lambda: "Asia/Bangkok")
    folder = tmp_path / "Mã nguồn C++"
    make(folder, "src/main.c", ".git/HEAD", ".handoff/INDEX.md")
    before = snapshot(folder)
    first = open_folder(client, folder.as_posix(), key="open-the-folder")
    assert first == dict(project_id="m-ngu-n-c", folder_id="root", created=True)
    assert open_folder(client, folder.as_posix(), key="open-the-folder") == first     # the same request again
    assert open_folder(client, folder.as_posix()) == dict(first, created=False)
    config = client.get("/api/v1/projects/m-ngu-n-c").json()["config"]
    assert config["project"] == dict(id="m-ngu-n-c", name="Mã nguồn C++", root=folder.as_posix(), timezone="Asia/Bangkok", archived=False)
    assert (config["folders"], config["logs"], config["levels"], config["agents"]) == ([dict(id="root", path=folder.as_posix())], [], [], [])
    listing = client.get("/api/v1/projects/m-ngu-n-c/folders/root/files/list").json()
    assert [entry["name"] for entry in listing["items"]] == [".git", ".handoff", "src"]
    assert snapshot(folder) == before


def test_a_registered_folder_opens_with_its_team(client, config, tmp_path):
    extra, own = tmp_path / "Shared", tmp_path / "own"
    extra.mkdir(), own.mkdir()
    config["folders"].append(dict(id="shared", path=extra.as_posix()))
    assert mutate(client, "POST", "/projects", config).status_code == 201
    root = config["project"]["root"]
    assert open_folder(client, root) == dict(project_id="mas-self", folder_id="root", created=False)
    assert open_folder(client, root + "/") == dict(project_id="mas-self", folder_id="root", created=False)
    assert open_folder(client, extra.as_posix()) == dict(project_id="mas-self", folder_id="shared", created=False)
    if os.name == "nt":
        assert open_folder(client, extra.as_posix().swapcase()) == dict(project_id="mas-self", folder_id="shared", created=False)
    # Another project has this folder as its own root: that one comes first.
    other = copy.deepcopy(config)
    other["project"].update(id="a-user", root=own.as_posix())
    other["folders"] = [dict(id="root", path=own.as_posix()), dict(id="self", path=root)]
    assert mutate(client, "POST", "/projects", other).status_code == 201
    assert open_folder(client, root)["project_id"] == "mas-self"
    assert open_folder(client, own.as_posix()) == dict(project_id="a-user", folder_id="root", created=False)


def test_project_ids_are_unique_and_never_a_page(client, tmp_path):
    ids = []
    for name in ("one/app", "two/app", "three/APP", "new", "quick", "日本", "x" * 80, "y/" + "x" * 80):
        (tmp_path / name).mkdir(parents=True)
        ids.append(open_folder(client, (tmp_path / name).as_posix())["project_id"])
    assert ids == ["app", "app-2", "app-3", "new-2", "quick-2", "project", "x" * 64, "x" * 60 + "-2"]


def test_folders_that_cannot_be_opened(client, tmp_path, monkeypatch):
    make(tmp_path, "file.txt")
    junction(tmp_path, tmp_path / "link")
    for path, words in (("//server/share", "network"), (tmp_path.as_posix() + "/missing", "missing"),
                        (tmp_path.as_posix() + "/file.txt", "missing"), (tmp_path.as_posix() + "/link", "reparse"),
                        (tmp_path.as_posix() + "/link/link", "reparse"), (tmp_path.as_posix() + "/../x", "canonical"),
                        ("relative", "requires"), (5, "canonical"), (None, "canonical")):
        assert words in open_folder(client, path, 422, "invalid_path")["message"], path
    if os.name == "nt":
        assert "forward slashes" in open_folder(client, str(tmp_path), 422, "invalid_path")["message"]
        with monkeypatch.context() as patch:
            patch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda _: 4)     # a mapped network drive
            assert "Network" in open_folder(client, tmp_path.as_posix(), 422, "invalid_path")["message"]
    for body in (None, [], {}, dict(root=tmp_path.as_posix(), name="x")):
        assert mutate(client, "POST", "/projects/open-folder", body).json()["code"] == "validation_error"
    assert client.get("/api/v1/projects").json()["items"] == []


def test_the_time_zone_is_a_known_one(monkeypatch):
    assert files.ZoneInfo(files.time_zone())
    monkeypatch.setattr(files, "ZoneInfo", lambda _: (_ for _ in ()).throw(files.ZoneInfoNotFoundError()))
    assert files.time_zone() == "UTC"


# --- list and find ---------------------------------------------------------

def test_one_level_in_natural_order(client, root):
    make(root, "file10.c", "file2.c", "File1.c", "sub/inner.c", "build/x.o", "Zeta/a", "alpha/b", ".git/HEAD", "main.OBJ",
         "cmake-build-debug/x", "Debug/a", "debug/a", "node_modules/a", ".mas-save-1.old")
    outside = root.parent / "outside"
    make(outside, "secret.txt")
    junction(outside, root / "linked")
    os.utime(root / "file2.c", (0, -86400))
    listing = get(client, "list")
    assert (listing["folder_id"], listing["path"], listing["truncated"]) == ("root", "", False)
    shown = [(e["name"], e["kind"]) for e in listing["items"] if not e["hidden"]]
    names = ["alpha", "debug", "sub", "Zeta"] if os.name != "nt" else ["alpha", "Debug", "sub", "Zeta"]
    if os.name == "nt":     # one folder here: the first name wins, and Debug is build output
        names.remove("Debug")
    assert shown == [*((name, "directory") for name in names), ("File1.c", "file"), ("file2.c", "file"), ("file10.c", "file"), ("linked", "link")]
    assert {e["name"] for e in listing["items"] if e["hidden"]} == {
        ".git", "build", "cmake-build-debug", "Debug", "node_modules", "main.OBJ", ".mas-save-1.old"}
    assert next(e["kind"] for e in listing["items"] if e["name"] == ".git") == "other"  # no request can open it
    entry = next(e for e in listing["items"] if e["name"] == "file2.c")
    assert entry == dict(name="file2.c", path="file2.c", kind="file", size=5, modified_at="1969-12-31T00:00:00Z", hidden=False)
    assert all(e["size"] is None for e in listing["items"] if e["kind"] != "file")
    inner = get(client, "list", path="sub")
    assert inner["path"] == "sub" and [e["path"] for e in inner["items"]] == ["sub/inner.c"]


def test_a_large_folder_is_cut(client, root, monkeypatch):
    monkeypatch.setattr(files, "MAX_LISTED", 3)
    make(root, "b/x", "a1", "a10", "a9")
    listing = get(client, "list")
    assert listing["truncated"] and [e["name"] for e in listing["items"]] == ["b", "a1", "a9"]


BAD_NAMES = ["../outside", "/etc", "a/../../b", "a//b", "a/", "./a", ".", ".git", "sub/.GIT/config", "a\\b", "C:/x", "a:stream", "a\0b"]


def test_names_outside_the_folder_are_refused(client, root):
    make(root, "a", "sub/.GIT/config" if os.name == "nt" else "sub/x")
    for name in BAD_NAMES:
        for route in ("list", "state", "document", "image"):
            get(client, route, 422, "invalid_path", path=name)
        put(client, name, "x", "0" * 64, 422, "invalid_path")
    for route in ("list", "state", "document", "image"):
        get(client, route, 422, "validation_error", path="")
        get(client, route, 422, "validation_error", path="x" * 4097)


def test_links_and_special_files_are_never_followed(client, root):
    outside = make(root.parent / "outside", "secret.txt", "pic.png").parent
    junction(outside, root / "linked")
    make(root, "sub/x")
    get(client, "list", 422, "invalid_path", path="linked")
    for name in ("linked", "linked/secret.txt", "linked/pic.png", "sub"):
        for route in ("document", "image"):
            get(client, route, 422, "invalid_path", path=name)
        put(client, name, "x", "0" * 64, 422, "invalid_path")
        assert get(client, "state", path=name)["items"][0]["exists"] is False
    if os.name == "nt":
        for name in ("CON", "sub/x.", "sub/x ", "NUL.txt", "sub/x::$DATA"):
            get(client, "document", 422, "invalid_path", path=name)
        os.link(outside / "secret.txt", root / "hard.txt")
        assert get(client, "document", path="hard.txt")["read_only_reason"] == "hard_linked"
    else:
        os.mkfifo(root / "pipe")
        get(client, "document", 422, "invalid_path", path="pipe")
        assert next(e for e in get(client, "list")["items"] if e["name"] == "pipe")["kind"] == "other"


def test_folders_that_are_not_there(client, root):
    make(root, "file")
    get(client, "list", 404, "not_found", path="missing")
    get(client, "list", 422, "invalid_path", path="file")
    assert client.get("/api/v1/projects/nobody/folders/root/files/list").status_code == 404
    assert client.get("/api/v1/projects/mas-self/folders/nothing/files/list").json()["code"] == "invalid_reference"


def test_find_puts_the_best_name_first(client, root):
    make(root, "src/main.c", "src/domain.c", "main_window.cpp", "docs/maintain/readme.md", "m/a/i/n.txt", "src/Main.H", "other.c",
         "build/main.o", "node_modules/main.js", ".git/main", "sub/main.o", "sub/.mas-save-1.new")
    junction(root / "docs", root / "linked")
    assert get(client, "find", q="MAIN") == dict(truncated=False, items=[
        "src/Main.H", "src/main.c", "sub/main.o", "main_window.cpp", "src/domain.c", "docs/maintain/readme.md", "m/a/i/n.txt"])
    assert get(client, "find", q="main", limit=2)["items"] == ["src/Main.H", "src/main.c"]
    assert get(client, "find", q="src\\mc")["items"] == ["src/main.c", "src/domain.c"]
    assert get(client, "find", q="zzz")["items"] == [] == get(client, "find", q="(.*)+$")["items"]
    get(client, "find", 422, "validation_error", q="")
    get(client, "find", 422, "validation_error", q="a", limit=101)


def test_one_scan_serves_many_searches(client, root, monkeypatch):
    make(root, *(f"d{i}/file{i}.txt" for i in range(6)))
    scans, scan = [], files.scan
    monkeypatch.setattr(files, "scan", lambda folder: (scans.append(folder), scan(folder))[1])
    monkeypatch.setattr(files, "INDEX_SECONDS", 2)  # time for three searches, also on a busy computer
    monkeypatch.setattr(files, "MAX_SEARCHED", 4)
    for query in ("f", "fi", "file"):
        found = get(client, "find", q=query)
        assert found["truncated"] and len(found["items"]) == 4
    assert scans == [root]
    make(root, "added.txt")
    end = time.monotonic() + 20
    while not get(client, "find", q="added")["items"]:
        assert time.monotonic() < end
        time.sleep(0.1)
    assert len(scans) == 2


def test_a_hostile_query_is_quick(root):
    paths = ["a" * 200 + f"/{i}" for i in range(2000)]
    begin = time.perf_counter()
    assert files.search(paths, "a" * 199 + "b", 50) == []
    assert time.perf_counter() - begin < 2


# --- read --------------------------------------------------------------------

def test_a_text_document(client, root):
    make(root, "backend/main.c", data="int größe;\r\n".encode())
    os.utime(root / "backend/main.c", (1700000000, 1700000000.25))
    response = client.get("/api/v1" + BASE + "document", params=dict(path="backend/main.c"))
    value = conforms(response, "document")
    data = "int größe;\r\n".encode()
    assert response.headers["etag"] == f'"{digest(data)}"' and response.headers["cache-control"] == "no-store"
    assert value == dict(
        path="backend/main.c", size=len(data), modified_at="2023-11-14T22:13:20.250000Z", digest=digest(data), kind="text",
        content="int größe;\r\n", encoding="utf-8", encoding_source="detected", bom=False, line_endings="crlf",
        read_only_reason=None if os.name == "nt" else "unsupported_platform", owner_agent_ids=["codex"], writers=[])
    get(client, "document", 404, "not_found", path="backend/none.c")


def test_documents_that_are_not_plain_text(client, root):
    make(root, "app.bin", data=b"\x7fELF\0\0\1")
    value = get(client, "document", path="app.bin")
    assert (value["kind"], value["content"], value["encoding"], value["read_only_reason"]) == ("binary", None, None, "binary")
    assert value["digest"] == digest(b"\x7fELF\0\0\1")
    make(root, "exact.txt", data=b"x" * files.MAX_FILE)
    make(root, "large.txt", data=b"x" * (files.MAX_FILE + 1))
    assert len(get(client, "document", path="exact.txt")["content"]) == files.MAX_FILE
    value = get(client, "document", path="large.txt")
    assert (value["kind"], value["digest"], value["size"], value["read_only_reason"]) == ("too_large", None, files.MAX_FILE + 1, "too_large")


def test_the_encoding_can_be_chosen(client, root):
    make(root, "alt.c", data="// Größe\n".encode("cp1252"))
    make(root, "mark.c", data=codecs.BOM_UTF16_LE + "// Größe\n".encode("utf-16-le"))
    make(root, "bin", data=b"a\0b")
    assert [get(client, "document", path=name)["encoding_source"] for name in ("alt.c", "mark.c")] == ["guessed", "bom"]
    value = get(client, "document", path="alt.c", encoding="windows-1252")
    assert (value["content"], value["encoding"], value["encoding_source"]) == ("// Größe\n", "windows-1252", "chosen")
    assert get(client, "document", path="mark.c")["bom"] is True
    get(client, "document", 422, "encoding_mismatch", path="alt.c", encoding="utf-8")
    get(client, "document", 422, "encoding_mismatch", path="bin", encoding="utf-8")
    get(client, "document", 422, "validation_error", path="alt.c", encoding="utf-7")


def reason(client, name, **params):
    return get(client, "document", path=name, **params)["read_only_reason"]


@windows_only
def test_why_a_file_is_read_only(client, root, config):
    make(root, "lfs.bin", data=b"version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n")
    make(root, "alt.c", data=b"// \xe9\n")
    make(root, "nec.c", data=b"// \x87\x90\n")
    make(root, "plain.c", "locked.c", "two.c", ".handoff/INDEX.md", "sub/.Handoff/x.md", ".agents/mas/prompts/codex.md", ".agents/notes.md",
         "prompts/fable.md", "keep/deep/x.c", "keeper/x.c")
    os.chmod(root / "locked.c", stat.S_IREAD)
    os.link(root / "two.c", root / "deux.c")
    config["agents"][0]["prompt_file"] = dict(folder_id="root", path="prompts/fable.md")
    config["guard_policy"]["protected_paths"].append(dict(folder_id="root", path="keep"))
    revision = client.get("/api/v1/projects/mas-self").json()["revision"]
    assert mutate(client, "PUT", "/projects/mas-self", config, revision).status_code == 200
    expected = {
        "plain.c": None, ".agents/notes.md": None, "keeper/x.c": None, "lfs.bin": "lfs_pointer", "alt.c": "encoding_uncertain",
        "locked.c": "read_only_file", "two.c": "hard_linked", "deux.c": "hard_linked", ".handoff/INDEX.md": "protected",
        "sub/.Handoff/x.md": "protected", ".agents/mas/prompts/codex.md": "protected", "prompts/fable.md": "protected",
        "keep/deep/x.c": "protected", "KEEP/deep/x.c": "protected"}
    assert {name: reason(client, name) for name in expected} == expected
    assert reason(client, "alt.c", encoding="windows-1252") is None
    assert reason(client, "nec.c", encoding="shift_jis") == "encoding_lossy"
    for name, why in expected.items():
        if why:
            data = (root / name).read_bytes()
            put(client, name, "changed", digest(data), 422, why)
            assert (root / name).read_bytes() == data
    put(client, "nec.c", "x", digest(b"// \x87\x90\n"), 422, "encoding_lossy", "shift_jis", True)
    put(client, "app", "x", digest(make(root, "app", data=b"\0").read_bytes()), 422, "binary")
    os.chmod(root / "locked.c", stat.S_IWRITE)


@windows_only
def test_rules_of_another_project_protect_the_same_file(client, root, config, tmp_path):
    outer = copy.deepcopy(config)
    outer["project"].update(id="outer", root=tmp_path.as_posix())
    outer["folders"][0]["path"] = tmp_path.as_posix()
    outer["logs"][0]["relative_path"] = ".handoff"
    outer["guard_policy"]["protected_paths"] = [dict(folder_id="root", path="project/shared")]
    assert mutate(client, "POST", "/projects", outer).status_code == 201
    make(root, "shared/x.c", "own.c")
    assert (reason(client, "shared/x.c"), reason(client, "own.c")) == ("protected", None)


# --- who could write -----------------------------------------------------------

def test_writers_of_every_project_that_reaches_the_file(client, app, root, config, tmp_path, monkeypatch):
    other = copy.deepcopy(config)
    away = tmp_path / "away"
    away.mkdir()
    other["project"].update(id="other", root=away.as_posix())
    other["folders"] = [dict(id="root", path=away.as_posix()), dict(id="self", path=root.as_posix())]
    for agent, owned in zip(other["agents"], ("frontend", "docs")):
        agent["owns"] = [dict(folder_id="self", path=owned)]
    assert mutate(client, "POST", "/projects", other).status_code == 201
    make(root, "frontend/a.ts", "main.c")
    runtime = app.state.runtime

    def status(key, **values):
        project, agent = key.split(":")
        runtime.store.put("agent_status", key, dict(runtime.status(project, agent), **values))
        runtime.store.db.commit()

    def writers(name):
        value = get(client, "document", path=name)["writers"]
        assert get(client, "state", path=name)["items"][0]["writers"] == value
        return [(w["project_id"], w["agent_id"], w["agent_name"], w["state"]) for w in value]

    assert writers("main.c") == []
    status("mas-self:codex", state="busy", active_run_id="run-1")
    status("mas-self:fable", state="unknown", active_run_id="run-2")
    status("other:fable", state="starting", active_run_id="run-3")
    monkeypatch.setattr(runtime.windows, "reason", lambda *key: "open" if key == ("other", "codex") else None)
    assert writers("main.c") == [("mas-self", "fable", "Fable", "unknown"), ("mas-self", "codex", "Codex", "running")]
    assert writers("frontend/a.ts") == [*writers("main.c"), ("other", "fable", "Fable", "running")]
    make(root, "docs/x.md")
    assert writers("docs/x.md")[2:] == [("other", "codex", "Codex", "terminal")]


# --- state -----------------------------------------------------------------------

def states(client, *names):
    response = client.get("/api/v1" + BASE + "state", params=[("path", name) for name in names])
    assert response.status_code == 200, response.text
    return [(item["path"], item["exists"], item["digest"]) for item in conforms(response, "state")["items"]]


def test_state_of_open_files(client, root):
    make(root, "a.c", data=b"a")
    make(root, "large", data=b"x" * (files.MAX_FILE + 1))
    make(root, "folder/x")
    assert states(client, "large", "a.c", "gone.c", "a.c", "folder") == [
        ("large", True, None), ("a.c", True, digest(b"a")), ("gone.c", False, None), ("a.c", True, digest(b"a")), ("folder", False, None)]
    names = [("path", "a.c")] * 51
    assert client.get("/api/v1" + BASE + "state", params=names).json()["code"] == "validation_error"
    assert client.get("/api/v1" + BASE + "state").json()["code"] == "validation_error"


def test_state_reads_only_what_changed(client, root, monkeypatch):
    make(root, "old.c", "fresh.c", data=b"one")
    os.utime(root / "old.c", (1700000000, 1700000000))
    reads, read_file = [], files.read_file
    monkeypatch.setattr(files, "read_file", lambda path, limit: (reads.append(path.name), read_file(path, limit))[1])
    for _ in range(3):
        assert states(client, "old.c", "fresh.c") == [("old.c", True, digest(b"one")), ("fresh.c", True, digest(b"one"))]
    # A file written a moment ago is read again: a second write may carry the same time.
    assert reads == ["old.c", "fresh.c", "fresh.c", "fresh.c"]
    (root / "old.c").write_bytes(b"two")
    assert states(client, "old.c") == [("old.c", True, digest(b"two"))]
    monkeypatch.setattr(files, "MAX_DIGESTS", 1)
    os.utime(root / "fresh.c", (1700000000, 1700000000))
    assert states(client, "fresh.c", "old.c") == [("fresh.c", True, digest(b"one")), ("old.c", True, digest(b"two"))]


@windows_only
def test_files_that_another_program_holds(client, root, monkeypatch):
    from mas_backend.platform import files_windows as windows
    monkeypatch.setattr(safe_save, "PATIENCE", 0.1)
    path = make(root, "a.c")
    with windows.opened(path, windows.READ, 0):
        assert states(client, "a.c") == [("a.c", True, None)]
        assert get(client, "document", 409, "file_busy", path="a.c")["retryable"]
        put(client, "a.c", "x", digest(b"text\n"), 409, "file_busy")
    assert states(client, "a.c") == [("a.c", True, digest(b"text\n"))]


def test_a_disk_that_fails(client, root, monkeypatch):
    make(root, "a.c")

    def broken(*_):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(files, "read_file", broken)
    assert "Input/output error" in get(client, "document", 503, "disk_error", path="a.c")["message"]
    assert states(client, "a.c") == [("a.c", True, None)]
    monkeypatch.setattr(files, "kind_of", broken)
    get(client, "list", 503, "disk_error")


def test_a_file_that_is_missing_for_a_moment(client, root, monkeypatch):
    path, away = make(root, "a.c"), root / "away"
    pause = time.sleep
    monkeypatch.setattr(time, "sleep", lambda seconds: (away.exists() and away.rename(path), pause(seconds)))
    path.rename(away)
    assert states(client, "a.c") == [("a.c", True, digest(b"text\n"))]
    path.rename(away)
    assert get(client, "document", path="a.c")["content"] == "text\n"


# --- save -----------------------------------------------------------------------------

@windows_only
@pytest.mark.parametrize("encoding", sorted(textcodec.CODECS))
def test_every_encoding_through_open_edit_and_save(client, root, encoding):
    codec = textcodec.CODECS[encoding]
    before = f"/* {TEXTS[encoding]} */\r\nint a;\r\n".encode(codec)
    path = make(root, "file.c", data=before)
    value = get(client, "document", path="file.c", encoding=encoding)
    edited = value["content"].replace("int a;", f"int b; // {TEXTS[encoding]}")
    saved = put(client, "file.c", edited, value["digest"], encoding=encoding, chosen=True)
    after = before.replace("int a;".encode(codec), f"int b; // {TEXTS[encoding]}".encode(codec))
    assert path.read_bytes() == after
    info = path.lstat()
    assert (saved["path"], saved["size"], saved["digest"], saved["line_endings"]) == ("file.c", len(after), digest(after), "crlf")
    assert saved["modified_at"] == files.modified(info)
    assert get(client, "document", path="file.c", encoding=encoding)["content"] == edited
    assert [p.name for p in root.iterdir()] == ["file.c"]


@windows_only
@pytest.mark.parametrize("encoding, bom", textcodec.BOMS.items())
def test_the_byte_order_mark_stays(client, root, encoding, bom):
    path = make(root, "file.txt", data=bom + "eins\n".encode(encoding))
    value = get(client, "document", path="file.txt")
    assert (value["content"], value["encoding"], value["bom"]) == ("eins\n", encoding, True)
    put(client, "file.txt", "zwei ß\n", value["digest"], encoding=encoding)
    assert path.read_bytes() == bom + "zwei ß\n".encode(encoding)


@windows_only
def test_line_endings_are_written_as_sent(client, root):
    path, revision = make(root, "a.txt"), digest(b"text\n")
    for text, kind in (("a\nb\n", "lf"), ("a\r\nb\r\n", "crlf"), ("a\rb\r", "cr"), ("a\r\nb\nc\rd", "mixed"), ("", "none")):
        saved = put(client, "a.txt", text, revision)
        assert path.read_bytes() == text.encode() and saved["line_endings"] == kind
        assert get(client, "document", path="a.txt")["line_endings"] == kind
        revision = saved["digest"]


@windows_only
def test_a_conflict_carries_the_version_on_disk(client, root):
    path = make(root, "backend/a.c", data=b"one\n")
    opened = get(client, "document", path="backend/a.c")
    path.write_bytes(b"two\r\n")
    conflict = put(client, "backend/a.c", "mine\n", opened["digest"], 409, "file_changed")
    assert conflict["current"] == get(client, "document", path="backend/a.c") and not conflict["retryable"]
    assert (conflict["current"]["content"], path.read_bytes()) == ("two\r\n", b"two\r\n")
    put(client, "backend/a.c", "mine\n", conflict["current"]["digest"])
    assert path.read_bytes() == b"mine\n"
    # The new version may be no text, not fit the chosen encoding, or be gone.
    for data, kind, encoding in ((b"\0\1", "binary", None), (b"\x81\n", "text", "guessed"), (b"x" * (files.MAX_FILE + 1), "too_large", None)):
        path.write_bytes(data)
        current = put(client, "backend/a.c", "mine\n", opened["digest"], 409, "file_changed", "windows-1252", True)["current"]
        assert (current["kind"], current["encoding_source"]) == (kind, encoding)
        assert path.read_bytes() == data
    path.unlink()
    put(client, "backend/a.c", "mine\n", opened["digest"], 404, "not_found")
    assert not path.exists()


@windows_only
def test_a_change_during_the_save_is_a_conflict(client, root, monkeypatch):
    path = make(root, "a.c", data=b"one\n")

    def agent(name):
        if name == "ready":
            path.write_bytes(b"written by an agent\n")
    monkeypatch.setattr(safe_save, "step", agent)
    current = put(client, "a.c", "mine\n", digest(b"one\n"), 409, "file_changed")["current"]
    assert (current["content"], path.read_bytes()) == ("written by an agent\n", b"written by an agent\n")
    assert [p.name for p in root.iterdir()] == ["a.c"]


@windows_only
def test_readers_never_notice_a_save(root, config):
    """The pages ask for an open file all the time."""
    path, folder, ended = make(root, "a.c", data=b"old"), vcs.Folder(config, "root"), threading.Event()

    def look():
        seen = set()
        while not ended.is_set():
            seen.add(files.read(files.locate(folder, "a.c")).data)
        return seen
    with ThreadPoolExecutor(3) as pool:
        readers = [pool.submit(look) for _ in range(3)]
        try:
            for turn in range(80):
                before, after = (b"old", b"new") if turn % 2 == 0 else (b"new", b"old")
                safe_save.Swap(dict(id=str(turn), path=str(path))).run(before, after, lambda info: None)
        finally:
            ended.set()
        assert [reader.result() for reader in readers] == [{b"old", b"new"}] * 3


@windows_only
def test_the_rules_are_checked_again_at_the_last_moment(client, root, monkeypatch):
    path = make(root, "a.c", data=b"one\n")
    for change, code in ((lambda: os.chmod(path, stat.S_IREAD), "read_only_file"), (lambda: os.link(path, root / "b.c"), "hard_linked")):
        monkeypatch.setattr(safe_save, "step", lambda name: name == "ready" and change())
        put(client, "a.c", "mine\n", digest(b"one\n"), 422, code)
        assert path.read_bytes() == b"one\n"
        os.chmod(path, stat.S_IWRITE)
        (root / "b.c").unlink(missing_ok=True)
    assert [p.name for p in root.iterdir()] == ["a.c"]


@windows_only
def test_a_parent_folder_that_became_a_link_is_refused(client, root, tmp_path, monkeypatch):
    make(root, "sub/a.c", data=b"one\n")
    outside = make(tmp_path / "outside", "a.c", data=b"one\n")
    prepare = files.prepare

    def swapped(*args):
        result = prepare(*args)
        (root / "sub").rename(root / "moved")
        junction(tmp_path / "outside", root / "sub")
        return result
    monkeypatch.setattr(files, "prepare", swapped)
    put(client, "sub/a.c", "mine\n", digest(b"one\n"), 422, "invalid_path")
    assert outside.read_bytes() == b"one\n" == (root / "moved/a.c").read_bytes()
    assert [p.name for p in outside.parent.iterdir()] == ["a.c"]


@windows_only
def test_the_same_request_again_writes_nothing(client, root, app):
    path = make(root, "a.c", data=b"one\n")
    first = put(client, "a.c", "secret words\n", digest(b"one\n"), key="save-number-1")
    before = path.lstat()
    assert put(client, "a.c", "secret words\n", digest(b"one\n"), key="save-number-1") == first
    after = path.lstat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert "secret words" not in "".join(app.state.store.db.iterdump())


@windows_only
def test_text_that_does_not_fit_is_refused(client, root):
    path = make(root, "a.c", data=b"// \xe9\n")
    revision = digest(b"// \xe9\n")
    error = put(client, "a.c", "// é\n// → ✓\n", revision, 422, "unencodable_text", "windows-1252", True)
    assert [(d["location"], d["message"]) for d in error["details"]] == [
        ("2:4", "→ (U+2192) does not exist in windows-1252."), ("2:6", "✓ (U+2713) does not exist in windows-1252.")]
    put(client, "a.c", "x", revision, 422, "encoding_uncertain", "windows-1252")
    put(client, "a.c", "x", revision, 422, "encoding_mismatch", "utf-8", True)
    make(root, "u.c", data="é\n".encode())
    put(client, "u.c", "x", digest("é\n".encode()), 422, "encoding_mismatch", "windows-1252")
    # A browser can hold half an emoji. It arrives as an escape.
    body = json.dumps(dict(content="a\ud83d", encoding="utf-8", encoding_chosen=False)).encode()
    response = client.put("/api/v1" + BASE + "document?path=u.c", content=body, headers={
        "Idempotency-Key": "half-an-emoji", "If-Match": f'"{digest("é".encode() + b"\n")}"'})
    assert (response.json()["code"], response.json()["details"][0]["location"]) == ("unencodable_text", "1:2")
    assert path.read_bytes() == b"// \xe9\n"


@windows_only
def test_size_limits(client, root):
    path = make(root, "a.c", data=b"one\n")
    # Every character of this text takes two bytes in the request.
    text = '"' * files.MAX_FILE
    put(client, "a.c", text + "x", digest(b"one\n"), 413, "too_large")
    saved = put(client, "a.c", text, digest(b"one\n"))
    assert saved["size"] == files.MAX_FILE == path.stat().st_size
    make(root, "large", data=b"x" * (files.MAX_FILE + 1))
    assert put(client, "large", "x", "0" * 64, 409, "file_changed")["current"]["kind"] == "too_large"
    response = mutate(client, "PUT", BASE + "document?path=a.c", dict(content="x" * (12 * 1024 * 1024)), "0" * 64)
    assert (response.status_code, response.json()["message"]) == (413, "Request body exceeds 12 MiB.")
    for method, route in (("POST", "/projects"), ("PUT", "/projects/mas-self"), ("POST", BASE + "document")):
        response = mutate(client, method, route, dict(content="x" * (4 * 1024 * 1024)))
        assert (response.status_code, response.json()["message"]) == (413, "Request body exceeds 4 MiB.")


@windows_only
def test_requests_that_are_not_a_save(client, root):
    path, revision = make(root, "a.c"), digest(b"text\n")
    good = dict(content="x", encoding="utf-8", encoding_chosen=False)
    assert mutate(client, "PUT", BASE + "document?path=a.c", good).status_code == 428
    for body in (None, [], "x", {}, dict(good, extra=1), dict(good, content=1), dict(good, encoding="latin"), dict(good, encoding=[]),
                 dict(good, encoding_chosen=1), dict(content="x", encoding="utf-8")):
        response = mutate(client, "PUT", BASE + "document?path=a.c", body, revision)
        assert (response.status_code, response.json()["code"]) == (422, "validation_error"), body
    put(client, "a.c", "x", "not-a-digest", 409, "file_changed")
    put(client, "missing.c", "x", revision, 404, "not_found")
    assert not (root / "missing.c").exists() and path.read_bytes() == b"text\n"


@pytest.mark.skipif(os.name == "nt", reason="Windows saves.")
def test_other_systems_only_read(client, root):
    path = make(root, "a.c")
    put(client, "a.c", "x", digest(b"text\n"), 422, "unsupported_capability")
    assert path.read_bytes() == b"text\n"


# --- images -----------------------------------------------------------------------------

IMAGES = {
    "a.png": ("image/png", b"\x89PNG\r\n\x1a\n\0\0"), "b.JPG": ("image/jpeg", b"\xff\xd8\xff\xe0"), "c.jpeg": ("image/jpeg", b"\xff\xd8\xff\xdb"),
    "d.gif": ("image/gif", b"GIF89a.."), "e.webp": ("image/webp", b"RIFF\x0a\n\0\0WEBPVP8 "), "f.bmp": ("image/bmp", b"BM\0"),
    "g.ico": ("image/x-icon", b"\0\0\1\0\1\0"), "h.avif": ("image/avif", b"\0\0\0\x1cftypmif1\0\0\0\0avifmif1"),
    "i.svg": ("image/svg+xml", b'<?xml version="1.0"?>\n<!-- drawn -->\n<svg xmlns="x"><script>alert(1)</script></svg>')}


def test_images_can_never_act_as_a_page(client, root):
    for name, (kind, data) in IMAGES.items():
        make(root, name, data=data)
        response = client.get("/api/v1" + BASE + "image", params=dict(path=name))
        assert (response.status_code, response.headers["content-type"], response.content) == (200, kind, data)
        assert response.headers["content-security-policy"] == "sandbox; default-src 'none'; style-src 'unsafe-inline'"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["cross-origin-resource-policy"] == "same-origin"


def test_other_files_are_no_images(client, root, monkeypatch):
    page = b"<!doctype html><script>alert(1)</script>"
    for name in (*IMAGES, "page.html", "a.txt"):
        make(root, name, data=page)
        get(client, "image", 422, "invalid_image", path=name)
    make(root, "page.html", data=IMAGES["a.png"][1])
    get(client, "image", 422, "invalid_image", path="page.html")
    get(client, "image", 404, "not_found", path="none.png")
    monkeypatch.setattr(files, "MAX_IMAGE", 9)
    make(root, "a.png", data=IMAGES["a.png"][1])
    get(client, "image", 413, "too_large", path="a.png")


# --- only for the Owner --------------------------------------------------------------------

def test_an_agent_credential_reaches_none_of_it(client, app, root, tmp_path, monkeypatch):
    path = make(root, "a.c")
    monkeypatch.setattr(app.state.runtime, "authenticate", lambda _: dict(project_id="mas-self", agent_id="codex"))
    client.headers["Authorization"] = "Bearer test"
    for route in ("list", "find?q=a", "state?path=a.c", "image?path=a.png", "document?path=a.c"):
        response = client.get("/api/v1" + BASE + route)
        assert (response.status_code, response.json()["code"]) == (403, "forbidden"), route
    response = mutate(client, "PUT", BASE + "document?path=a.c", dict(content="x", encoding="utf-8", encoding_chosen=False), digest(b"text\n"))
    assert (response.status_code, response.json()["code"]) == (403, "forbidden")
    response = mutate(client, "POST", "/projects/open-folder", dict(root=tmp_path.as_posix()))
    assert (response.status_code, response.json()["code"]) == (403, "forbidden")
    assert path.read_bytes() == b"text\n" and len(app.state.store.projects()) == 1


def test_a_session_and_its_token_are_required(client, root):
    make(root, "a.c")
    del client.headers["X-MAS-CSRF"]
    body = dict(content="x", encoding="utf-8", encoding_chosen=False)
    assert mutate(client, "PUT", BASE + "document?path=a.c", body, digest(b"text\n")).json()["code"] == "csrf_invalid"
    client.cookies.clear()
    for route in ("list", "find?q=a", "state?path=a.c", "image?path=a.png", "document?path=a.c"):
        assert client.get("/api/v1" + BASE + route).status_code == 401
