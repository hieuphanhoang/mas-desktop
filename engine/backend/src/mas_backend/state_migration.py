"""Offline move of one state directory, leaving exactly one usable registry."""
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from .common import stamp, token
from .config import path_identity
from .instance import in_use, state_lock
from .scaffold import atomic_write

REGISTRY = "registry.sqlite3"
COPIES = "registry-backups"
# These move along: files as they were before Apply, texts rescued after a crash, and the registry
# as it was before each upgrade (state_backup.py).
FOLDERS = ("backups", "recovered", COPIES)
MARKER = "migrated.json"
PENDING = ".import-pending"
# `uncertain` is a run interrupted by a crash: its process may still be alive.
# `awaiting_manual` never has a process and moves safely.
ACTIVE = {"queued", "dispatching", "running", "cancelling", "uncertain"}


def check_state_directory(directory):
    pending = directory / PENDING
    if pending.exists():
        raise ValueError(f"Incomplete state-import at {pending}. Stop MAS and back up both directories. "
                         f"Verify the target {REGISTRY} and backups before removing {PENDING}. "
                         f"If the registry is missing, set the target aside, restore the source "
                         f"by removing its {MARKER} if present, then retry state-import.")
    marker = directory / MARKER
    if not marker.exists():
        return
    try:
        target = json.loads(marker.read_text(encoding="utf-8"))["migrated_to"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError(f"{directory} was already migrated, but {marker} is unreadable.") from None
    raise ValueError(f"{directory} was already migrated to {target}. Use --state-dir \"{target}\" instead.")


def check_directories(source, target):
    if source == target or (source.exists() and target.exists() and os.path.samefile(source, target)):
        raise ValueError("Source and target state directories are the same.")
    if source in target.parents or target in source.parents:
        raise ValueError("Source and target state directories must not contain each other.")
    if not (source / REGISTRY).is_file():
        raise ValueError(f"No {REGISTRY} in source state directory: {source}")
    check_state_directory(source)
    check_state_directory(target)
    # A leftover -wal would be replayed into the imported registry.
    for name in (REGISTRY, REGISTRY + "-wal", REGISTRY + "-shm", *FOLDERS):
        if (target / name).exists():
            raise ValueError(f"Target state directory already contains {name}: {target}")


def states(db, kind):
    rows = db.execute("SELECT data FROM documents WHERE kind=?", (kind,))
    return Counter(json.loads(row[0])["state"] for row in rows)


def state_info(directory):
    """What a state directory holds, for the first start of MAS Desktop. Counts come from a
    private copy, because even reading a WAL database writes into its directory."""
    info = dict(path=str(directory), registry=(directory / REGISTRY).is_file(), in_use=in_use(directory),
                projects=None, queued=None, unfinished=None, terminals=None, problem=None)
    try:
        check_state_directory(directory)
        if info["registry"] and not info["in_use"]:
            with tempfile.TemporaryDirectory(prefix="mas-state-") as temp:
                copy = Path(temp) / REGISTRY
                for suffix in ("", "-wal"):
                    if (part := directory / (REGISTRY + suffix)).is_file():
                        shutil.copyfile(part, str(copy) + suffix)
                db = sqlite3.connect(copy)
                try:
                    work = {state: n for state, n in states(db, "delivery").items() if state in ACTIVE}
                    info.update(projects=db.execute("SELECT COUNT(*) FROM projects").fetchone()[0],
                                queued=work.pop("queued", 0), unfinished=sum(work.values()),
                                terminals=sum(n for state, n in states(db, "resume_window").items() if state != "closed"))
                finally:
                    db.close()
    except (OSError, ValueError, sqlite3.Error) as error:
        info["problem"] = str(error)
    return info


def quiesce(registry):
    """Refuse live work, then fold the WAL into the main database file."""
    db = sqlite3.connect(registry)
    try:
        active = {state: n for state, n in states(db, "delivery").items() if state in ACTIVE}
        if active:
            summary = ", ".join(f"{n} {state}" for state, n in sorted(active.items()))
            raise ValueError(f"Source has active deliveries ({summary}). Start MAS there, finish, cancel or "
                             "reconcile them, stop it, then retry.")
        windows = sum(n for state, n in states(db, "resume_window").items() if state != "closed")
        if windows:
            raise ValueError(f"Source has {windows} open or unreconciled Owner terminal(s). Start MAS there, "
                             "close or reconcile them, stop it, then retry.")
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise ValueError("Source registry is in use by another process; WAL checkpoint did not complete.")
    except sqlite3.Error as error:
        raise ValueError(f"Cannot read source registry {registry}: {error}") from error
    finally:
        db.close()


def copy_registry(source, staged):
    shutil.copyfile(source, staged)
    with staged.open("rb+") as stream:
        os.fsync(stream.fileno())
    try:
        db = sqlite3.connect(staged.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            result = db.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            db.close()
    except sqlite3.Error as error:
        result = str(error)
    if result != "ok":
        raise ValueError(f"Copied registry failed its integrity check: {result}")


def import_state(source, target):
    source, target = source.resolve(), target.resolve()
    check_directories(source, target)
    first, second = sorted((source, target), key=path_identity)
    with state_lock(first), state_lock(second):
        check_directories(source, target)
        quiesce(source / REGISTRY)
        stage = target / (".import-" + token())
        stage.mkdir()
        try:
            copy_registry(source / REGISTRY, stage / REGISTRY)
            for name in FOLDERS:
                if (source / name).is_dir():
                    shutil.copytree(source / name, stage / name, symlinks=True)
            record = dict(migrated_to=str(target), migrated_at=stamp())
            publish(stage, source / MARKER, target, record)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    return dict(record, migrated_from=str(source))


def publish(stage, marker, target, record):
    """Retire the source before the target goes live: a crash in between leaves
    no usable registry rather than two. Any error restores the source."""
    pending = target / PENDING
    atomic_write(pending, (json.dumps({"source": str(marker.parent)}) + "\n").encode())
    try:
        atomic_write(marker, (json.dumps(record, indent=2) + "\n").encode())
        for name in (*FOLDERS, REGISTRY):
            if (stage / name).exists():
                os.rename(stage / name, target / name)
        pending.unlink()
    except BaseException:
        # If interrupted just after unlink, publication already committed.
        # Otherwise undo the moves before making the source usable again.
        if pending.exists():
            for name in (REGISTRY, *FOLDERS):
                if (target / name).exists():
                    os.rename(target / name, stage / name)
            marker.unlink(missing_ok=True)
            pending.unlink()
        raise
