"""The database copy before another version starts, and data that is too new. Made-up data only."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from mas_backend import cli, state_backup
from mas_backend.state_migration import import_state
from mas_backend.store import Store


@pytest.fixture
def running(monkeypatch):
    """Pretend to be another version of MAS."""
    now = SimpleNamespace(version="0.1.0", build=None)
    monkeypatch.setattr(state_backup, "this_version", lambda: dict(version=now.version, build=now.build))
    return now


def start(directory, text=None):
    """What a start does with the data: check and copy it, open it, note the version."""
    copy = state_backup.before_start(directory)
    store = Store(directory)
    state_backup.remember_version(store.db)
    if text:
        store.put("note", "one", dict(text=text))
        store.db.commit()
    store.db.close()
    return copy


def note(registry):
    db = sqlite3.connect(registry)
    try:
        return json.loads(db.execute("SELECT data FROM documents WHERE kind='note'").fetchone()[0])["text"]
    finally:
        db.close()


def test_one_copy_per_new_version(running, tmp_path):
    state = tmp_path / "state"
    assert start(state, "first") is None and start(state) is None
    assert not (state / "registry-backups").exists()
    running.version = "0.2.0"
    copy = start(state, "second")
    assert copy.parent == state / "registry-backups" and copy.name.startswith("registry-0.1.0-")
    assert note(copy) == "first" and note(state / "registry.sqlite3") == "second"
    # The copy is one complete file and still belongs to the old version.
    assert [path.name for path in copy.parent.iterdir()] == [copy.name]
    db = sqlite3.connect(copy)
    assert state_backup.last_version(db)["version"] == "0.1.0"
    db.close()
    assert start(state) is None and state_backup.copies(copy.parent) == [copy]


def test_data_from_before_this_feature_and_a_crash(running, tmp_path):
    state = tmp_path / "state"
    live = Store(state)
    live.put("note", "one", dict(text="only in the WAL"))
    live.db.commit()
    try:
        assert (state / "registry.sqlite3-wal").stat().st_size
        copy = state_backup.before_start(state)
    finally:
        live.db.close()
    assert copy.name.startswith("registry-old-") and note(copy) == "only in the WAL"


def test_builds_of_one_version(running, tmp_path):
    state = tmp_path / "state"
    running.build = "aaa"
    start(state)
    running.build = "bbb"
    assert start(state)
    running.build = None  # a checkout on the same data
    assert start(state) is None
    running.build = "bbb"
    assert start(state) is None


def test_newer_data_is_refused_untouched(running, tmp_path):
    state = tmp_path / "state"
    start(state, "old")
    running.version = "0.10.0"
    copy = start(state, "new")
    before = (state / "registry.sqlite3").read_bytes()
    running.version = "0.9.1"
    with pytest.raises(ValueError) as error:
        state_backup.before_start(state)
    text = str(error.value)
    assert "last used by MAS 0.10.0, and this is MAS 0.9.1" in text and copy.name in text
    assert (state / "registry.sqlite3").read_bytes() == before and len(state_backup.copies(copy.parent)) == 1
    # The way back that the message describes.
    (state / "registry.sqlite3").rename(state / "newer.sqlite3")
    copy.rename(state / "registry.sqlite3")
    assert start(state) and note(state / "registry.sqlite3") == "old"
    running.version = "0.0.9"
    with pytest.raises(ValueError, match="Install MAS 0.9.1 or newer.$"):  # no copy is old enough
        state_backup.before_start(state)


def test_without_a_copy_nothing_starts(running, tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    start(state, "old")
    (state / "registry-backups").write_text("in the way")
    running.version = "0.2.0"
    monkeypatch.setattr("mas_backend.app.create_app", lambda *_, **__: pytest.fail("MAS opened the data"))
    with pytest.raises(SystemExit) as error:
        cli.main(["serve", "--port", "0", "--state-dir", str(state)])
    assert error.value.code == 2 and "could not copy the database" in capsys.readouterr().err
    (state / "registry-backups").unlink()

    class Damaged(sqlite3.Connection):
        def backup(self, target, **_):
            raise sqlite3.OperationalError("database or disk is full")

    connect = sqlite3.connect
    monkeypatch.setattr(state_backup.sqlite3, "connect", lambda path: connect(path, factory=Damaged))
    with pytest.raises(ValueError, match="disk is full"):
        state_backup.before_start(state)
    monkeypatch.undo()
    assert list((state / "registry-backups").iterdir()) == []
    db = sqlite3.connect(state / "registry.sqlite3")
    assert state_backup.last_version(db)["version"] == "0.1.0"
    db.close()


def test_only_the_last_copies_stay(running, tmp_path, monkeypatch):
    state = tmp_path / "state"
    clock = SimpleNamespace(now=state_backup.utcnow())
    monkeypatch.setattr(state_backup, "utcnow", lambda: clock.now)
    from datetime import timedelta
    start(state)
    for number in range(1, 6):
        running.version = f"0.{number}.5"
        clock.now += timedelta(days=1)
        start(state)
    folder = state / "registry-backups"
    (folder / "registry-mine.sqlite3").touch()
    running.version, clock.now = "0.6.0", clock.now + timedelta(days=1)
    start(state)
    assert [path.name.split("-")[1] for path in state_backup.copies(folder)] == ["0.5.5", "0.4.5", "0.3.5"]
    assert len(list(folder.iterdir())) == 4 and (folder / "registry-mine.sqlite3").exists()


def test_an_empty_database_file_is_no_data(running, tmp_path):
    (tmp_path / "registry.sqlite3").touch()
    assert state_backup.before_start(tmp_path) is None and not (tmp_path / "registry-backups").exists()


def test_copies_move_with_the_data(running, tmp_path):
    state, target = tmp_path / "state", tmp_path / "target"
    start(state)
    running.version = "0.2.0"
    copy = start(state)
    import_state(state, target)
    assert (target / "registry-backups" / copy.name).read_bytes() == copy.read_bytes()
    assert start(target) is None


def test_versions_compare_as_numbers():
    assert state_backup.numbers("0.10.0") > state_backup.numbers("0.9.9") > state_backup.numbers("0.9") > state_backup.numbers("old")
    assert state_backup.this_version() == dict(version=state_backup.version("mas-backend"), build=None)
