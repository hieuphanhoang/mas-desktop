"""What a chat's model may read of the opened folder, and what stays closed."""
import asyncio
import os
from pathlib import Path
import subprocess

import pytest

from mas_backend import chat_tools
from mas_backend.chat_tools import SECRET, TOOLS, FolderTools
from mas_backend.vcs import Folder


class Steps:
    """Stands in for the running answer."""

    def __init__(self):
        self.steps = []

    def step(self, kind, label, state="running"):
        self.steps.append([kind, label, state])
        return self.steps[-1]

    def end(self, step, state, label=None):
        step[1:] = [label or step[1], state]


@pytest.fixture
def root(config, tmp_path):
    root = tmp_path / "project"
    files = {
        "main.c": b"int main(void)\r\n{\r\n    return tick();\r\n}\r\n", "src/drivers/uart.c": b"void uart_init(void);\n" * 3,
        "src/drivers/UART.h": b"#define BAUD 9600\n", "src/zh.c": "// 初始化串口\nint Baud;\n".encode("gb18030"),
        "src/wide.txt": "Baud wide\n".encode("utf-16"), "build/out.c": b"int baud_of_the_build;\n", "image.bin": b"\0\1\2Baud",
        ".git/config": b"baud = secret", ".env": b"BAUD_PASSWORD=1", "keys/server.pem": b"baud", "src/arduino_secrets.h": b"baud",
        "long.c": b"".join(b"line %d\n" % i for i in range(1, 2501)), "wide.js": b"x" * 5000, "empty.c": b"", "form.c": b"a\n\x0cb\nc",
    }
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    (tmp_path / "outside.c").write_bytes(b"baud outside")
    return root


@pytest.fixture
def use(root, config):
    tools, steps = FolderTools(Folder(config, "root")), Steps()

    def call(name, **given):
        text, wrong = asyncio.run(tools.use(name, given, steps))
        return text, wrong, steps.steps[-1]
    call.tools = tools
    return call


def test_list(use):
    text, wrong, step = use("list_folder", path="")
    assert not wrong and step == ["list", "project", "done"]
    lines = text.splitlines()
    assert lines[:2] == ["keys/", "src/"] and "main.c  42 bytes" in lines and lines[-1].startswith("Left out") and "build" in lines[-1]
    assert use("list_folder", path="src/drivers/")[0] == "uart.c  66 bytes\nUART.h  18 bytes"
    assert use("list_folder", path="build")[0] == "out.c  23 bytes"
    text, wrong, step = use("list_folder", path="nowhere")
    assert wrong and step[2] == "refused"


@pytest.mark.parametrize("pattern,found", [
    ("uart", ["src/drivers/uart.c", "src/drivers/UART.h"]), ("*.h", ["src/arduino_secrets.h", "src/drivers/UART.h"]),
    ("SRC/*.c", ["src/zh.c", "src/drivers/uart.c"]), ("src\\drivers", ["src/drivers/uart.c", "src/drivers/UART.h"]),
    ("out.c", ["No file has such a name."]), ("config", ["No file has such a name."])])
def test_find(use, pattern, found):
    text, wrong, step = use("find_files", pattern=pattern)
    assert sorted(text.splitlines()) == sorted(found) and step == ["find", pattern, "done"]


def test_search_skips_keys_binaries_and_build_output(use):
    text, wrong, step = use("search_text", text="baud", path="")
    assert sorted(text.splitlines()) == ["src/drivers/UART.h:1: #define BAUD 9600", "src/wide.txt:1: Baud wide", "src/zh.c:2: int Baud;"]
    assert step == ["search", '"baud"', "done"]
    text, _, step = use("search_text", text="baud", path="src/drivers")
    assert text.startswith("src/drivers/UART.h:1") and step[1] == '"baud" in src/drivers'
    text, _, _ = use("search_text", text="line", path="long.c")
    assert len(text.splitlines()) == chat_tools.MAX_HITS + 1 and "may be more" in text
    assert use("search_text", text=" ", path="")[1]


def test_read(use, root):
    text, wrong, step = use("read_file", path="main.c", first_line=1, last_line=0)
    assert text == "main.c, lines 1-4 of 4\n     1\tint main(void)\n     2\t{\n     3\t    return tick();\n     4\t}"
    assert step == ["read", "main.c, lines 1-4", "done"]
    assert "2\t{\n(More lines follow. Read on from line 3.)" in use("read_file", path="main.c", first_line=2, last_line=2)[0]
    assert "初始化串口" in use("read_file", path="src/zh.c")[0]
    text = use("read_file", path="long.c", first_line=1200.0, last_line=9999)[0]
    assert text.startswith("long.c, lines 1200-2199 of 2500") and "from line 2200" in text
    assert "left out" in use("read_file", path="wide.js")[0]
    assert "2\t\x0cb\n     3\tc" in use("read_file", path="form.c")[0]
    assert use("read_file", path="empty.c")[1] is False
    for path in ("./main.c", (root / "main.c").as_posix(), str(root / "main.c").upper(), "main.c/"):
        assert not use("read_file", path=path)[1], path
    assert use("read_file", path="main.c", first_line=50)[0] == "main.c has only 4 lines."


def test_a_whole_drive_as_the_folder():
    tools = FolderTools(type("Drive", (), dict(root=Path("D:/"))))
    assert tools.clean("D:/src\\a.c") == "src/a.c" and tools.label("list_folder", dict(path="")) == Path("D:/").as_posix()


def test_limits_of_one_reading(use, root):
    (root / "fat.c").write_bytes((b"y" * 900 + b"\n") * 200)
    text = use("read_file", path="fat.c")[0]
    assert len(text) < chat_tools.MAX_TEXT + 200 and "Read on from line" in text
    (root / "huge.c").write_bytes(b"z" * (5 * 1024 * 1024 + 1))
    assert "larger than 5 MiB" in use("read_file", path="huge.c")[0]


@pytest.mark.parametrize("path", [
    "../outside.c", "src/../../outside.c", "C:/Windows/win.ini", "/etc/passwd", "//server/share/a.c", "main.c:stream", ".git/config", ".GIT/config",
    ".env", ".env.local", "keys/server.pem", "src/arduino_secrets.h", "image.bin", "src", "", "nowhere.c", "main.c\0", "CON", "main.c."])
def test_what_no_chat_reads(use, path):
    text, wrong, step = use("read_file", path=path)
    assert wrong and step[2] == "refused" and "baud" not in text.lower().replace("baud_", "") and "secret" not in text.replace("arduino_secrets", "")


@pytest.mark.skipif(os.name != "nt", reason="Junctions")
def test_links_are_not_followed(use, root, tmp_path):
    away = tmp_path / "away"
    away.mkdir()
    (away / "far.c").write_bytes(b"baud far away")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "link"), str(away)], check=True, capture_output=True)
    assert "link  (a link" in use("list_folder", path="")[0]
    assert use("read_file", path="link/far.c")[1] and use("list_folder", path="link")[1]
    assert "far" not in use("search_text", text="baud", path="")[0] and use("find_files", pattern="far.c")[0] == "No file has such a name."


@pytest.mark.parametrize("name,secret", [
    ("a/id_rsa", True), ("id_ed25519.pub", True), (".ssh/config", True), ("a/.aws/credentials", True), (".npmrc", True), ("my.PFX", True),
    ("secrets.json", True), ("secret.c", True), ("main.c", False), ("keyboard.c", False), ("src/key.c", False), ("environment.c", False),
    ("credentials.c", False), ("schematic.asc", False), ("secretary.c", False), (".docker/Dockerfile", False)])
def test_names_that_hold_secrets(name, secret):
    assert bool(SECRET.search(name)) is secret


def test_wrong_input_and_the_limit_of_calls(use, monkeypatch):
    for name, given in (("no_tool", {}), ("read_file", dict(path=7)), ("read_file", dict(path="main.c", last_line="x")), ("find_files", {}), ("list_folder", dict(more=1))):
        text, wrong, step = use(name, **given)
        assert wrong and step[0] == "other" and step[2] == "refused"
    assert asyncio.run(use.tools.use("read_file", [1], Steps()))[1]
    monkeypatch.setattr(chat_tools, "MAX_CALLS", use.tools.calls)
    assert "no more file access" in use("read_file", path="main.c")[0]


def test_openai_strict_schemas():
    for tool in TOOLS:
        assert tool["schema"]["required"] == list(tool["schema"]["properties"]) and tool["schema"]["additionalProperties"] is False
