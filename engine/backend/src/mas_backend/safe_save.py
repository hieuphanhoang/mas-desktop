"""Replace a file on Windows without losing a version that another program wrote.

ReplaceFileW alone cannot promise that: it overwrites a file that appears
between its two internal renames. Against a program that saved at the same
moment, that lost 132 of 1100 versions. Here nobody can write or replace the
old version while it is compared and moved away, and the new file only ever
takes a free name. ReplaceFileW still brings permissions, attributes and
streams over, but between private files beside the target.
"""
import asyncio
import logging
import os
from pathlib import Path
import shutil
import time
from weakref import WeakValueDictionary

from .common import Problem, digest, stamp, token
from .config import path_identity
from .vcs import Replaced, invalid_path, open_regular

if os.name == "nt":
    from .platform import files_windows as windows

PATIENCE = 1.0
SHARING_VIOLATIONS = (32, 33)
PREFIX = ".mas-save-"
log = logging.getLogger(__name__)


def step(name):
    """Tests stop or interfere here."""


def changed():
    return Problem(409, "file_changed", "This file changed on disk after it was opened. Nothing was overwritten.")


def missing():
    return Problem(404, "not_found", "This file or folder does not exist.")


def refusal(error):
    """What an OSError means to the Owner."""
    if isinstance(error, FileNotFoundError):
        return missing()
    if isinstance(error, Replaced) or getattr(error, "winerror", None) in SHARING_VIOLATIONS:
        return Problem(409, "file_busy", "Another program holds this file open. Try again in a moment.", retryable=True)
    if isinstance(error, PermissionError):
        return Problem(403, "access_denied", "This account has no access to this file or its folder.")
    return Problem(503, "disk_error", f"The system cannot read or write here: {error.strerror}")


def patiently(action, *also):
    """Virus scanners and sync programs hold a file for a moment only."""
    end = time.monotonic() + PATIENCE
    while True:
        try:
            return action()
        except (PermissionError, *also) as error:
            if time.monotonic() >= end:
                raise refusal(error) from error
        time.sleep(0.02)


def shut_out_writers(path):
    return windows.open_file(path, windows.READ, windows.SHARE_READ | windows.SHARE_DELETE)


class Swap:
    def __init__(self, entry):
        self.entry = entry
        self.target = Path(entry["path"])
        folder = Path(windows.long(self.target.parent))
        # text: the new bytes. new: the same with the target's permissions. link: a
        # second name of the target while they merge. old: the version just replaced.
        self.text, self.new, self.link, self.old = (
            folder / f"{PREFIX}{entry['id']}.{part}" for part in ("text", "new", "link", "old"))
        self.settled = False

    def run(self, before, after, check):
        folder = self.target.parent
        try:
            # While its folder is open, neither it nor a parent can be renamed.
            with windows.opened(folder, windows.LIST_FOLDER, windows.SHARE_READ | windows.SHARE_WRITE,
                                windows.OPEN_FOLDER):
                try:
                    if folder.resolve(strict=True) != folder:
                        raise invalid_path()
                    step("started")
                    with open(self.text, "xb") as stream:
                        stream.write(after)
                        stream.flush()
                        os.fsync(stream.fileno())
                    # The virus scan of the new text happens here, not while the target is held.
                    open(self.text, "rb").close()
                    step("written")
                    patiently(self.merge, FileNotFoundError)
                    step("ready")
                    return patiently(lambda: self.swap(before, check), FileNotFoundError)
                finally:
                    self.clean()
        except FileExistsError as error:
            raise changed() from error
        except OSError as error:
            raise refusal(error) from error

    def merge(self):
        # This handle keeps out programs that would hold on to the second name.
        with open_regular(self.target, lambda path: windows.open_file(path, windows.DELETE)):
            if os.path.lexists(self.text):
                for name in (self.new, self.link):  # left by an earlier try
                    name.unlink(missing_ok=True)
                windows.twin(self.target, self.new)
                if self.new.is_symlink():  # a link took the target's name just before
                    raise invalid_path()
                step("linked")
                windows.replace(self.new, self.text, self.link)
                step("merged")
            self.link.unlink(missing_ok=True)

    def swap(self, before, check):
        with (windows.opened(self.new, windows.DELETE, windows.SHARE_READ) as new,
              open_regular(self.target, shut_out_writers) as (stream, info)):
            step("opened")
            check(info)
            if stream.read(len(before) + 1) != before:
                raise changed()
            step("compared")
            with windows.opened(self.target, windows.DELETE, windows.SHARE_READ, windows.OPEN_LINK) as old:
                if not os.path.samestat(os.fstat(old), info):
                    raise Replaced()
                step("locked")
                windows.rename(old, self.old)
                try:
                    step("moved")
                    patiently(lambda: windows.rename(new, self.target))
                except BaseException:
                    # The old version returns, unless another program already wrote a new one.
                    patiently(lambda: windows.rename(old, self.target))
                    raise
            step("swapped")
            return os.fstat(new)

    def clean(self):
        """Remove the private files. What is still needed or held waits for the next start."""
        if (os.path.lexists(self.old) and os.path.lexists(self.new)
                and not os.path.lexists(windows.long(self.target))):
            log.error("The save of %s stopped halfway. The next start of the service finishes it.", self.target)
            return
        for name in (self.old, self.text, self.new, self.link):
            try:
                patiently(lambda: name.unlink(missing_ok=True))
            except (OSError, Problem) as error:
                log.warning("Cannot remove %s yet: %s", name, error)
                return
        self.settled = True

    def recover(self, folder):
        """Finish or undo what a crash left behind. Never overwrite a file."""
        if not os.path.isdir(self.old.parent):
            return  # perhaps a drive that is not connected now
        if os.path.lexists(self.old) and os.path.lexists(self.new):
            whole = digest(self.new.read_bytes()) == self.entry["digest"]
            try:
                os.rename(self.new if whole else self.old, windows.long(self.target))
            except FileExistsError:
                folder.mkdir(exist_ok=True)
                for name in (self.new, self.old):
                    shutil.copyfile(name, folder / f"{self.entry['id']}{name.suffix}-{self.target.name}")
                log.warning("Another program wrote %s after a save that stopped halfway. The text of that save "
                            "and the version before it are kept in %s.", self.target, folder)
        self.clean()


class Saver:
    """Notes every save in the store, so that the next start can clean up after a crash."""

    def __init__(self, store):
        self.store = store
        self.locks = WeakValueDictionary()
        for entry in store.documents("file_save"):
            swap = Swap(entry)
            try:
                swap.recover(store.directory / "recovered")
            except (OSError, Problem) as error:
                log.warning("Cannot clean up the save of %s yet: %s", swap.target, error)
            self.forget(swap)

    def lock(self, path):
        return self.locks.setdefault(path_identity(path), asyncio.Lock())

    async def save(self, path, before, after, check):
        """Replace exactly these bytes. The stat of the new file."""
        swap = Swap(dict(id=token()[:16], path=str(path), digest=digest(after), started_at=stamp()))
        self.store.put("file_save", swap.entry["id"], swap.entry)
        self.store.db.commit()
        try:
            return await asyncio.to_thread(swap.run, before, after, check)
        finally:
            self.forget(swap)

    def forget(self, swap):
        # A cancelled request leaves its thread running, and so its note.
        if swap.settled:
            self.store.db.execute("DELETE FROM documents WHERE kind='file_save' AND id=?", (swap.entry["id"],))
            self.store.db.commit()
