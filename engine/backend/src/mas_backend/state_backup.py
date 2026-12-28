"""A copy of the registry before another version of MAS works with it.

The version that used a registry last is written into the registry itself, so a copy that is put
back still says which version it belongs to.
"""
from importlib.metadata import version
import json
import os
import re
import sqlite3

from .common import utcnow
from .programs import bundle_folder
from .state_migration import COPIES, REGISTRY

KEEP = 3
KIND, KEY = "engine", "version"
NAME = re.compile(r"registry-([0-9.]+|old)-(\d{8}T\d{6}Z)\.sqlite3")


def this_version():
    """An installed MAS Desktop also knows the commit it was built from."""
    bundle = bundle_folder()
    build = json.loads((bundle / "bundle.json").read_text(encoding="utf-8")).get("engine_commit") if bundle else None
    return dict(version=version("mas-backend"), build=build)


def same(last, now):
    """A checkout has no build: going back and forth between it and an installed MAS needs no copies."""
    return last["version"] == now["version"] and (last["build"] == now["build"] or None in (last["build"], now["build"]))


def numbers(text):
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def last_version(db):
    """None for data from before versions were noted."""
    row = db.execute("SELECT data FROM documents WHERE kind=? AND id=?", (KIND, KEY)).fetchone()
    return json.loads(row[0]) if row else None


def remember_version(db):
    now = this_version()
    if last_version(db) != now:
        db.execute("INSERT OR REPLACE INTO documents VALUES (?,?,?)", (KIND, KEY, json.dumps(now)))
        db.commit()


def copies(folder):
    """MAS's own copies, newest first."""
    found = [(NAME.fullmatch(path.name), path) for path in folder.iterdir()] if folder.is_dir() else []
    return [path for name, path in sorted(((n[2], p) for n, p in found if n), reverse=True)]


def before_start(state_dir):
    """Refuse the data of a newer version. Copy the data of an older one, or stop: without a copy
    there is no way back. Returns the copy, or None if this version used the data last."""
    if not (state_dir / REGISTRY).is_file():
        return None
    now = this_version()
    db = sqlite3.connect(state_dir / REGISTRY)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='documents'").fetchone():
            return None  # a first start that ended before it wrote anything
        last = last_version(db)
        if last and numbers(last["version"]) > numbers(now["version"]):
            raise ValueError(newer_data(state_dir, last["version"], now["version"]))
        if last and same(last, now):
            return None
        try:
            copy = back_up(db, state_dir / COPIES, last["version"] if last else "old")
        except (OSError, ValueError, sqlite3.Error) as error:
            raise ValueError(f"MAS {now['version']} did not start, because it could not copy the database of the "
                             f"version before it to {state_dir / COPIES}: {error}. Your data is unchanged.") from error
        # Before anything else touches the data: from here on it belongs to this version.
        remember_version(db)
        return copy
    finally:
        db.close()


def newer_data(state_dir, last, now):
    text = (f"The data in {state_dir} was last used by MAS {last}, and this is MAS {now}. An older version could "
            f"damage it, so nothing was changed. Install MAS {last} or newer.")
    usable = (path for path in copies(state_dir / COPIES) if numbers(NAME.fullmatch(path.name)[1]) <= numbers(now))
    if copy := next(usable, None):
        text += (f" To go back to the data from before the upgrade instead: quit, rename {REGISTRY} in that folder, "
                 f"and copy {COPIES}{os.sep}{copy.name} there as {REGISTRY}. What you did since then is only in the renamed file.")
    return text


def back_up(db, folder, label):
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / f"registry-{label}-{utcnow():%Y%m%dT%H%M%SZ}.sqlite3"
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    try:
        copy = sqlite3.connect(part)
        try:
            db.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")  # one complete file, without a second one beside it
            if (result := copy.execute("PRAGMA quick_check").fetchone()[0]) != "ok":
                raise ValueError(f"the copy is damaged ({result})")
        finally:
            copy.close()
        with part.open("rb+") as stream:
            os.fsync(stream.fileno())
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    for old in copies(folder)[KEEP:]:
        old.unlink(missing_ok=True)
    return target
