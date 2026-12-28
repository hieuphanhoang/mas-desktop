"""Saving against real files, real handles and real second programs. Windows only."""
import asyncio
from collections import defaultdict
import ctypes
import mmap
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading

import pytest

if os.name != "nt":
    pytest.skip("Saving uses Windows file calls.", allow_module_level=True)
import _winapi
import msvcrt

from mas_backend import safe_save
from mas_backend.common import Problem
from mas_backend.platform import files_windows as windows
from mas_backend.safe_save import Saver
from mas_backend.store import Store

OLD, NEW, FOREIGN = b"old version\n", b"new version of the Owner\r\n", b"written by another program"
STEPS = ("started", "written", "linked", "merged", "ready", "opened", "compared", "locked", "moved", "swapped")


class Folder:
    """A project with one file, and the part of the service that saves it."""

    def __init__(self, base):
        self.state, self.root = base / "state", base / "project"
        self.target = self.root / "main.c"
        self.store = None

    def create(self):
        self.root.mkdir()
        self.target.write_bytes(OLD)
        return self

    def start(self):
        if self.store:
            self.store.db.close()
        self.store = Store(self.state)
        self.saver = Saver(self.store)
        return self

    def save(self, before=OLD, after=NEW, check=lambda info: None):
        return asyncio.run(self.saver.save(self.target, before, after, check))

    def refused(self, status, code, **how):
        with pytest.raises(Problem) as error:
            self.save(**how)
        assert (error.value.status, error.value.code) == (status, code)
        return error.value

    def only(self, content=None):
        """No private file and no note is left; the target has one name and this content."""
        assert [p.name for p in self.root.iterdir()] == ([] if content is None else ["main.c"])
        assert self.store.documents("file_save") == []
        if content is not None:
            assert self.target.read_bytes() == content and self.target.lstat().st_nlink == 1


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(safe_save, "PATIENCE", 0.15)
    value = Folder(tmp_path).create().start()
    yield value
    value.store.db.close()


def at(monkeypatch, name, action):
    """Let another program act at this step, once."""
    result = []

    def step(reached):
        if reached == name and not result:
            result.append(None)
            try:
                action()
                result[0] = True
            except OSError as error:
                result[0] = error
    monkeypatch.setattr(safe_save, "step", step)
    return result


def write(path):
    with open(path, "r+b") as stream:
        stream.write(FOREIGN)
        stream.truncate()


def replace(target, content=FOREIGN, posix=False):
    """The atomic save of another program. Some use the rename that ignores open readers."""
    other = target.with_name("other.tmp")
    other.write_bytes(content)
    try:
        if not posix:
            return os.replace(other, target)
        with windows.opened(other, windows.DELETE) as handle:
            name = str(target).encode("utf-16-le")
            info = (3).to_bytes(16, "little") + len(name).to_bytes(4, "little") + name + b"\0\0"
            windows.done(ctypes.windll.kernel32.SetFileInformationByHandle(
                ctypes.c_void_p(msvcrt.get_osfhandle(handle)), 22, info, len(info)))
    finally:
        other.unlink(missing_ok=True)


def test_exact_bytes_and_nothing_left(folder):
    info = folder.save()
    folder.only(NEW)
    now = folder.target.lstat()
    assert (info.st_size, info.st_mtime_ns, info.st_ino) == (now.st_size, now.st_mtime_ns, now.st_ino)
    folder.save(NEW, b"")
    folder.only(b"")
    folder.save(b"", OLD)
    folder.only(OLD)


def permissions(path):
    text = subprocess.run(["icacls", str(path)], capture_output=True, check=True).stdout
    return text.replace(os.fsencode(str(path)), b"").split(b"\r\n\r\n")[0].split()


@pytest.mark.parametrize("links", [True, False], ids=["NTFS", "volume without hard links"])
@pytest.mark.parametrize("rights", [(), ("/inheritance:r", "/grant", "*S-1-1-0:(F)"), ("/grant", "*S-1-5-32-546:(R)")],
                         ids=["inherited", "protected", "extra"])
def test_permissions_attributes_and_streams_stay(folder, monkeypatch, links, rights):
    target = folder.target
    if rights:
        subprocess.run(["icacls", str(target), *rights], capture_output=True, check=True)
    subprocess.run(["attrib", "+h", "-a", str(target)], check=True)
    stream = Path(str(target) + ":Zone.Identifier")
    stream.write_bytes(b"[ZoneTransfer]\r\nZoneId=3\r\n")
    subprocess.run(["attrib", "-a", str(target)], check=True)
    before, allowed = target.lstat(), permissions(target)
    if not links:
        def link(*_):
            raise OSError(None, "Incorrect function", None, 1)
        monkeypatch.setattr(os, "link", link)
    folder.save()
    folder.only(NEW)
    after = target.lstat()
    assert permissions(target) == allowed
    assert after.st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN
    assert stream.read_bytes() == b"[ZoneTransfer]\r\nZoneId=3\r\n"
    if links:
        assert after.st_birthtime_ns == before.st_birthtime_ns


def test_long_and_unusual_names(folder):
    # The private names may be longer than the path that Windows allows.
    room = 255 - len(str(folder.root)) - 1
    for name in ("x" * room, "đường dẫn 😀 [a].c", "%TEMP%;&'.c"):
        folder.target.unlink()
        folder.target = folder.root / name
        folder.target.write_bytes(OLD)
        folder.save()
        assert [p.name for p in folder.root.iterdir()] == [name] and folder.target.read_bytes() == NEW


@pytest.mark.parametrize("name", STEPS)
@pytest.mark.parametrize("how", ["replace", "posix replace", "write", "delete"])
def test_a_version_of_another_program_is_never_lost(folder, monkeypatch, name, how):
    target = folder.target
    result = at(monkeypatch, name, {
        "replace": lambda: replace(target), "posix replace": lambda: replace(target, posix=True),
        "write": lambda: write(target), "delete": target.unlink}[how])
    try:
        folder.save()
        saved = True
    except Problem as error:
        saved = False
        assert (error.status, error.code) == ((404, "not_found") if how == "delete" else (409, "file_changed"))
    # Whoever was told "done" last is on the disk. A refused program can try again.
    if result == [True]:
        assert not saved
        folder.only(None if how == "delete" else FOREIGN)
    else:
        assert saved and isinstance(result[0], OSError)
        folder.only(NEW)
    if name in ("started", "written", "ready") or (name, how) == ("compared", "posix replace"):
        assert result == [True]     # these are the moments that the comparison is for
    if name in ("locked", "swapped"):
        assert result != [True]


def test_a_file_created_between_the_renames_stays(folder, monkeypatch):
    result = at(monkeypatch, "moved", lambda: open(folder.target, "xb").close())
    folder.refused(409, "file_changed")
    assert result == [True]
    folder.only(b"")


def test_the_same_text_written_again_is_no_conflict(folder, monkeypatch):
    for name in ("ready", "compared"):
        result = at(monkeypatch, name, lambda: replace(folder.target, OLD, posix=True))
        folder.save()
        assert result == [True]
        folder.only(NEW)
        folder.target.write_bytes(OLD)


READ, WRITE = windows.READ, 0x40000000
NO_DELETE, SHARE_ALL = 3, 7


@pytest.mark.parametrize("access, share", [(WRITE, NO_DELETE), (WRITE, SHARE_ALL), (READ | WRITE, SHARE_ALL),
                                           (READ, NO_DELETE), (READ, 0)],
                         ids=["writer", "writer sharing delete", "read-writer sharing delete", "plain reader", "exclusive"])
def test_a_held_file_is_busy_and_untouched(folder, access, share):
    with windows.opened(folder.target, access, share):
        assert folder.refused(409, "file_busy").retryable
        assert [p.name for p in folder.root.iterdir()] == ["main.c"] and folder.target.lstat().st_nlink == 1
    folder.only(OLD)
    folder.save()
    folder.only(NEW)


def test_a_writer_that_opens_during_the_save(folder, monkeypatch):
    """Whether it shares deletion or not: it either shuts us out or is shut out."""
    for name in STEPS[:-1]:
        for share in (NO_DELETE, SHARE_ALL):
            handles = []
            result = at(monkeypatch, name, lambda: handles.append(windows.open_file(folder.target, WRITE, share)))
            try:
                folder.save()
                assert isinstance(result[0], OSError)
                expected = NEW
            except Problem as error:
                assert error.code == "file_busy" and result == [True]
                expected = OLD
            finally:
                for handle in handles:
                    os.close(handle)
            folder.only(expected)
            folder.target.write_bytes(OLD)


def test_a_short_scan_only_delays_the_save(folder, monkeypatch):
    monkeypatch.setattr(safe_save, "PATIENCE", 5)
    for name in ("started", "ready"):
        handles = []

        def scan():
            handles.append(windows.open_file(folder.target, READ, NO_DELETE))
            threading.Timer(0.1, lambda: os.close(handles[0])).start()
        at(monkeypatch, name, scan)
        folder.save()
        folder.only(NEW)
        folder.target.write_bytes(OLD)


def test_a_reader_that_shares_deletion_keeps_its_version(folder):
    with windows.opened(folder.target, READ, SHARE_ALL) as handle:
        folder.save()
        folder.only(NEW)
        assert os.read(handle, 100) == OLD


def test_a_writable_mapping_is_a_writer(folder):
    with open(folder.target, "r+b") as stream:
        mapping = mmap.mmap(stream.fileno(), 0)
    try:
        folder.refused(409, "file_busy")
    finally:
        mapping.close()
    folder.only(OLD)


def test_the_check_runs_while_the_file_is_locked(folder):
    def check(info):
        assert os.path.samestat(info, folder.target.lstat())
        with pytest.raises(PermissionError):
            open(folder.target, "r+b")
        raise Problem(422, "protected", "No.")
    folder.refused(422, "protected", check=check)
    folder.only(OLD)


def test_a_folder_that_became_a_link_is_refused(folder, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    folder.root.rename(elsewhere)
    _winapi.CreateJunction(str(elsewhere), str(folder.root))
    folder.refused(422, "invalid_path")
    assert [p.name for p in elsewhere.iterdir()] == ["main.c"] and (elsewhere / "main.c").read_bytes() == OLD
    os.rmdir(folder.root)
    elsewhere.rename(folder.root)
    folder.only(OLD)


@pytest.mark.parametrize("name", STEPS)
def test_the_folder_cannot_be_swapped_during_the_save(folder, tmp_path, monkeypatch, name):
    result = at(monkeypatch, name, lambda: folder.root.rename(tmp_path / "moved"))
    folder.save()
    assert isinstance(result[0], PermissionError)
    folder.only(NEW)


def test_a_target_that_became_a_link_or_folder_is_refused(folder, tmp_path, monkeypatch):
    def link():
        folder.target.unlink()
        _winapi.CreateJunction(str(tmp_path / "state"), str(folder.target))

    def directory():
        folder.target.unlink()
        folder.target.mkdir()
    for action in (link, directory):
        assert at(monkeypatch, "ready", action) == []
        folder.refused(422, "invalid_path")
        assert [p.name for p in folder.root.iterdir()] == ["main.c"] and folder.store.documents("file_save") == []
        os.rmdir(folder.target)
        folder.target.write_bytes(OLD)


@pytest.mark.parametrize("link", [os.link, os.symlink], ids=["hard link", "symbolic link"])
def test_a_file_moved_away_behind_a_link_stays(folder, tmp_path, monkeypatch, link):
    moved = tmp_path / "moved.c"
    try:
        link(folder.target, tmp_path / "probe")
        (tmp_path / "probe").unlink()
    except OSError:
        pytest.skip("This account cannot create symbolic links.")

    def move():
        folder.target.rename(moved)
        link(moved, folder.target)
    for name in STEPS:
        result = at(monkeypatch, name, move)
        try:
            folder.save()
            assert folder.target.read_bytes() == NEW and not folder.target.is_symlink()
        except Problem as error:
            assert error.code == "invalid_path" and folder.target.is_symlink()
        assert [p.name for p in folder.root.iterdir()] == ["main.c"] and folder.store.documents("file_save") == []
        assert moved.exists() == (result == [True])
        if result == [True]:
            assert moved.read_bytes() == OLD and moved.lstat().st_nlink == 1
            moved.unlink()
        folder.target.unlink()
        folder.target.write_bytes(OLD)


def test_windows_errors_leave_the_file_alone(folder, monkeypatch):
    def full(_):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", full)
        assert "No space left" in folder.refused(503, "disk_error").message
    folder.only(OLD)
    subprocess.run(["icacls", str(folder.root), "/deny", "*S-1-1-0:(WD)"], capture_output=True, check=True)
    try:
        folder.refused(403, "access_denied")
    finally:
        subprocess.run(["icacls", str(folder.root), "/remove:d", "*S-1-1-0"], capture_output=True, check=True)
    folder.only(OLD)
    folder.save()
    folder.only(NEW)


def test_renames_never_replace(folder):
    other = folder.root / "other"
    other.write_bytes(FOREIGN)
    with windows.opened(folder.target, windows.DELETE) as handle:
        with pytest.raises(FileExistsError):
            windows.rename(handle, other)
    assert other.read_bytes() == FOREIGN and folder.target.read_bytes() == OLD


CRASH = """
import asyncio, os, sys
from pathlib import Path
from mas_backend import safe_save
from mas_backend.store import Store
state, target, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
safe_save.step = lambda reached: reached == name and os._exit(9)
before, after = target.read_bytes(), bytes.fromhex(sys.argv[4])
asyncio.run(safe_save.Saver(Store(state)).save(target, before, after, lambda info: None))
"""


@pytest.fixture(scope="module")
def killed(tmp_path_factory):
    """Projects whose service was killed during a save. All at once: starting Python is slow."""
    running, waiting = [], defaultdict(list)
    for name in (*STEPS, *["moved"] * 3, "swapped"):
        value = Folder(tmp_path_factory.mktemp(name)).create()
        running.append((name, value, subprocess.Popen(
            [sys.executable, "-c", CRASH, str(value.state), str(value.target), name, NEW.hex()],
            env=dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path)), stderr=subprocess.PIPE)))
    for name, value, process in running:
        _, errors = process.communicate(timeout=60)
        assert process.returncode == 9, errors
        assert any(p.name.startswith(safe_save.PREFIX) for p in value.root.iterdir()) == (name != "started")
        waiting[name].append(value)
    return waiting


@pytest.fixture
def crash(killed, monkeypatch):
    monkeypatch.setattr(safe_save, "PATIENCE", 0.15)
    used = []

    def take(name):
        used.append(killed[name].pop())
        return used[-1]
    yield take
    for value in used:
        value.store.db.close()


@pytest.mark.parametrize("name", STEPS)
def test_a_crash_is_cleaned_up_at_the_next_start(crash, name):
    folder = crash(name)
    assert folder.target.exists() == (name != "moved")
    folder.start()
    # Once the old version was moved away the save is finished, before that it never happened.
    folder.only(NEW if name in ("moved", "swapped") else OLD)
    assert not (folder.state / "recovered").exists()
    folder.save(folder.target.read_bytes(), FOREIGN)
    folder.only(FOREIGN)


def test_a_file_written_after_the_crash_wins_and_both_texts_are_kept(crash, caplog):
    folder = crash("moved")
    folder.target.write_bytes(FOREIGN)
    folder.start()
    folder.only(FOREIGN)
    kept = {p.name.split(".", 1)[1]: p.read_bytes() for p in (folder.state / "recovered").iterdir()}
    assert kept == {"new-main.c": NEW, "old-main.c": OLD}
    assert "Another program wrote" in caplog.text and str(folder.state / "recovered") in caplog.text


def test_a_damaged_new_file_never_replaces_the_old_version(crash):
    folder = crash("moved")
    new, = folder.root.glob("*.new")
    new.write_bytes(NEW[:5])
    folder.start()
    folder.only(OLD)


def test_a_crash_on_a_drive_that_is_missing_now_waits(crash, tmp_path):
    folder = crash("moved")
    folder.root.rename(tmp_path / "unplugged")
    folder.start()
    assert len(folder.store.documents("file_save")) == 1
    (tmp_path / "unplugged").rename(folder.root)
    folder.start()
    folder.only(NEW)


def test_a_file_in_use_at_the_start_waits_for_the_next_one(crash):
    folder = crash("swapped")
    old, = folder.root.glob("*.old")
    with windows.opened(old, READ, NO_DELETE):
        folder.start()
        assert len(folder.store.documents("file_save")) == 1 and folder.target.read_bytes() == NEW
    folder.start()
    folder.only(NEW)


def test_a_cancelled_request_still_ends_cleanly(folder, monkeypatch):
    reached, go_on, finished = threading.Event(), threading.Event(), threading.Event()

    def step(name):
        if name == "written":
            reached.set()
            go_on.wait(5)
    monkeypatch.setattr(safe_save, "step", step)
    clean = safe_save.Swap.clean
    monkeypatch.setattr(safe_save.Swap, "clean", lambda self: (clean(self), finished.set()))

    async def cancel():
        task = asyncio.create_task(folder.saver.save(folder.target, OLD, NEW, lambda info: None))
        await asyncio.to_thread(reached.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(folder.store.documents("file_save")) == 1
        go_on.set()
    asyncio.run(cancel())
    assert finished.wait(5) and folder.target.read_bytes() == NEW
    folder.start()
    folder.only(NEW)


OTHER = """
import os, sys, time
target, other = sys.argv[1], sys.argv[1] + ".other"
for line in sys.stdin:
    with open(other, "wb") as stream:
        stream.write(line.strip().encode())
    print("ready", flush=True)
    end = float(sys.stdin.readline()) + time.perf_counter()
    while time.perf_counter() < end:
        pass
    end, done = time.perf_counter() + 2, 0
    while not done and time.perf_counter() < end:
        try:
            os.replace(other, target)
            done = 1
        except OSError:
            pass
    print(done, flush=True)
"""


def test_a_program_that_saves_at_the_same_moment_never_loses_its_version(folder, monkeypatch):
    process = subprocess.Popen([sys.executable, "-c", OTHER, str(folder.target)], text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    outcomes = set()

    def say(text):
        process.stdin.write(text + "\n")
        process.stdin.flush()
    # From "just before the comparison" to "after the save", in steps of 0.1 ms.
    monkeypatch.setattr(safe_save, "step", lambda name: name == "ready" and say(str(turn % 40 / 10000)))
    try:
        for turn in range(160):
            foreign = f"foreign {turn}"
            folder.target.write_bytes(OLD)
            say(foreign)
            assert process.stdout.readline() == "ready\n"
            try:
                folder.save()
                saved = True
            except Problem as error:
                assert error.code in ("file_changed", "file_busy")
                saved = False
            assert process.stdout.readline() == "1\n"
            assert folder.target.read_bytes() == foreign.encode()   # it retried until it was told "done"
            outcomes.add(saved)
    finally:
        process.stdin.close()
        process.wait(10)
        process.stdout.close()
    assert outcomes == {True, False}
    folder.only(b"foreign 159")
