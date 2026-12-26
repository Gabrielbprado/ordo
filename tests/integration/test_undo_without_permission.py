"""Undoing when a folder does not let ordo in, or does not let a file out.

The folders are real and so are their permissions.  Every test gives them back
before it ends, or the temporary folders could not be removed.
"""

from __future__ import annotations

import errno
import os
import re
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app, main
from ordo.errors import JournalError
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.undo import undo_operation
from ordo.safety.fsops import HASH_ALGORITHM, hash_file

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="no folder is closed to root")

NO_ACCESS = 0o000
READ_ONLY = 0o500
WRITE_ONLY = 0o300
CLOSED = pytest.mark.parametrize("mode", [NO_ACCESS, READ_ONLY], ids=["no access", "read-only"])


@contextmanager
def permissions(folder: Path, mode: int) -> Iterator[None]:
    before = folder.stat().st_mode
    folder.chmod(mode)
    try:
        yield
    finally:
        folder.chmod(before)


def files_in(*folders: Path) -> dict[Path, bytes]:
    return {
        path: path.read_bytes()
        for folder in folders
        for path in folder.rglob("*")
        if path.is_file() and path.suffix in {".jpg", ".png"}
    }


@contextmanager
def read_only_history(home: Path) -> Iterator[None]:
    folder = home / ".local" / "share" / "ordo"
    for path in folder.iterdir():
        path.chmod(0o400)
    try:
        yield
    finally:
        for path in folder.iterdir():
            path.chmod(0o600)


class TestTheCommand:
    @pytest.fixture
    def home(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        home = tmp_path / "home"
        (home / "Downloads").mkdir(parents=True)
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
        monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
        monkeypatch.setenv("ORDO_STATE_DIR", str(home / ".local" / "share" / "ordo"))
        monkeypatch.setenv("COLUMNS", "10000")
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
        self.ordo("init", "--yes")
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text.replace('mode = "shadow"', 'mode = "auto"'), encoding="utf-8")
        return home

    def ordo(self, *args: str, exit_code: int = 0) -> str:
        result = CliRunner().invoke(app, list(args))
        # A traceback exits with 1 too, so the code alone would not tell.
        assert result.exception is None or isinstance(result.exception, SystemExit), result.output
        assert result.exit_code == exit_code, result.output
        return result.output

    @CLOSED
    @pytest.mark.parametrize(
        ("duplicate", "closed"),
        [
            pytest.param(False, "Downloads", id="move, where it came from"),
            pytest.param(False, "Documents/imagens", id="move, where it is now"),
            pytest.param(True, "Downloads", id="duplicate, where it came from"),
            pytest.param(True, ".local/share/Trash/files", id="duplicate, the trash"),
        ],
    )
    def test_the_folder_is_named_and_undo_works_once_it_is_open(
        self, home: Path, duplicate: bool, closed: str, mode: int
    ) -> None:
        source = home / "Downloads" / "foto.png"
        for _ in range(2 if duplicate else 1):
            source.write_bytes(b"imagem")
            self.ordo("scan", str(source.parent), "--apply")
        before = files_in(home)
        assert len(before) == (2 if duplicate else 1)
        assert source not in before

        with permissions(home / closed, mode):
            output = self.ordo("undo", "--last", exit_code=1)

        assert "0 of 1 operation(s) undone, 1 left as it is:" in output
        assert f"not undone: ordo cannot use the folder {home / closed};" in output
        assert "Nothing was changed" in output
        assert files_in(home) == before

        output = self.ordo("undo", "--last")

        assert "restored to ~/Downloads/foto.png" in output
        assert "warning" not in output
        after = files_in(home)
        assert after.pop(source) == b"imagem"
        assert len(after) == (1 if duplicate else 0), "no copy is left behind"

    @pytest.mark.parametrize("duplicate", [False, True], ids=["moves", "a duplicate"])
    @pytest.mark.parametrize("which", [["--last"], ["2"], ["--since", "1h"]], ids=" ".join)
    def test_nothing_moves_if_the_history_is_read_only(
        self,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        which: list[str],
        duplicate: bool,
    ) -> None:
        downloads = home / "Downloads"
        for name in ("one.png", "two.png"):
            (downloads / name).write_bytes(b"same" if duplicate else name.encode())
            self.ordo("scan", str(downloads), "--apply")
        before = files_in(home)
        history = self.ordo("history")
        assert history.count("applied") == 2
        assert files_in(downloads) == {}
        # Through `main`, which is what turns an `OrdoError` into a message.
        monkeypatch.setattr("sys.argv", ["ordo", "undo", *which])
        capsys.readouterr()

        with read_only_history(home), pytest.raises(SystemExit) as exit_info:
            main()

        assert exit_info.value.code == 1
        assert capsys.readouterr().out == (
            "error: ordo is not allowed to write to its history, so it cannot undo. Check the "
            f"permissions of the folder {home}/.local/share/ordo and of the files in it\n"
        )
        assert files_in(home) == before
        assert self.ordo("history") == history

        self.ordo("undo", *which)

        assert len(files_in(downloads)) == (2 if "--since" in which else 1)

    def test_the_folder_it_returns_to_has_to_be_readable_too(self, home: Path) -> None:
        """Or a duplicate came back and stayed in the trash as well."""
        source = home / "Downloads" / "foto.png"
        for _ in range(2):
            source.write_bytes(b"imagem")
            self.ordo("scan", str(source.parent), "--apply")
        before = files_in(home)

        with permissions(source.parent, WRITE_ONLY):
            output = self.ordo("undo", "--last", exit_code=1)

        assert f"not undone: ordo cannot use the folder {source.parent};" in output
        assert files_in(home) == before

        self.ordo("undo", "--last")

        assert source.read_bytes() == b"imagem"

    def test_the_closed_folder_is_named_and_not_the_one_inside_it(self, home: Path) -> None:
        source = home / "Downloads" / "foto.png"
        source.write_bytes(b"imagem")
        self.ordo("scan", str(source.parent), "--apply")
        [filed] = files_in(home)
        closed = home / "Documents"
        assert closed in filed.parent.parents

        with permissions(closed, NO_ACCESS):
            output = self.ordo("undo", "--last", exit_code=1)

        assert f"not undone: ordo cannot use the folder {closed};" in output
        assert files_in(home) == {filed: b"imagem"}

        self.ordo("undo", "--last")

        assert files_in(home) == {source: b"imagem"}

    def test_the_others_are_still_undone(self, home: Path) -> None:
        names = ("a.png", "b.png", "c.png", "d.png")
        for name in names:
            folder = home / "Downloads" / name[0]
            folder.mkdir()
            (folder / name).write_bytes(name.encode())
            self.ordo("scan", str(folder), "--apply")
        # One folder that is closed, and one file that cannot be read.
        [unreadable] = [path for path, held in files_in(home).items() if held == b"c.png"]

        with permissions(home / "Downloads" / "b", NO_ACCESS), permissions(unreadable, NO_ACCESS):
            output = self.ordo("undo", "--since", "1h", exit_code=1)

        assert "2 of 4 operation(s) undone, 2 left as they are:" in output
        assert re.search(rf"#2 not undone: .* {home}/Downloads/b;", output)
        assert re.search(rf"#3 not undone: .*{unreadable}", output)
        assert {path.name for path in files_in(home / "Downloads")} == {"a.png", "d.png"}

        self.ordo("undo", "--since", "1h")

        assert {path.name for path in files_in(home / "Downloads")} == set(names)

    def test_both_places_are_named_when_the_file_cannot_leave_after_all(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = home / "Downloads" / "foto.png"
        source.write_bytes(b"imagem")
        self.ordo("scan", str(source.parent), "--apply")
        [filed] = files_in(home)

        with monkeypatch.context() as patch:
            cannot_be_removed(patch, filed, errno.EIO)
            output = self.ordo("undo", "--last", exit_code=1)

        assert f"the file is at {source}, but it is still at {filed} too" in output
        assert files_in(home) == {source: b"imagem", filed: b"imagem"}

        output = self.ordo("undo", "--last", exit_code=1)

        assert "0 of 1 operation(s) undone, 1 left as it is:" in output
        assert f"the file is back at {source}, but {filed} is still there" in output
        assert files_in(home) == {source: b"imagem", filed: b"imagem"}

    def test_nothing_comes_back_if_the_file_may_not_leave_after_all(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = home / "Downloads" / "foto.png"
        source.write_bytes(b"imagem")
        self.ordo("scan", str(source.parent), "--apply")
        [filed] = files_in(home)

        with monkeypatch.context() as patch:
            cannot_be_removed(patch, filed, errno.EACCES)
            output = self.ordo("undo", "--last", exit_code=1)

        assert f"{filed} could not be removed, so it was left in place" in output
        assert files_in(home) == {filed: b"imagem"}

        self.ordo("undo", "--last")

        assert files_in(home) == {source: b"imagem"}


def cannot_be_removed(monkeypatch: pytest.MonkeyPatch, stuck: Path, code: int) -> None:
    """Refuse to remove one file from a folder that says it can be changed.

    Some network folders do: they answer for themselves only when asked to act.
    """
    real = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path == stuck:
            raise OSError(code, os.strerror(code), str(path))
        real(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)


class TestBetweenDisks:
    """Undoing takes a copy, so the file exists twice until the first one goes."""

    @pytest.fixture
    def journal(self, tmp_path: Path) -> Iterator[Journal]:
        with Journal(tmp_path / "journal.sqlite3") as journal:
            yield journal

    @pytest.fixture
    def moved(self, journal: Journal, tmp_path: Path, other_fs: Path) -> OperationRecord:
        filed = other_fs / "Fotos" / "a.jpg"
        filed.parent.mkdir()
        filed.write_bytes(b"foto")
        digest, size = hash_file(filed)
        original = tmp_path / "Downloads" / "a.jpg"
        original.parent.mkdir()
        operation = PlannedOperation(
            source_path=original,
            planned_path=filed,
            content_hash=digest,
            hash_algorithm=HASH_ALGORITHM,
            size_bytes=size,
            mtime_ns=filed.stat().st_mtime_ns,
            category="fotos",
            decided_by="rule",
            mode="auto",
        )
        return journal.record(operation, state="applied")

    @CLOSED
    @pytest.mark.parametrize(
        "closed",
        [lambda record: record.source_path, lambda record: record.final_path],
        ids=["where it came from", "where it is now"],
    )
    def test_no_copy_is_made_when_a_folder_is_closed(
        self,
        journal: Journal,
        moved: OperationRecord,
        closed: Callable[[OperationRecord], Path],
        mode: int,
    ) -> None:
        folder = closed(moved).parent

        with permissions(folder, mode):
            refused = undo_operation(moved, journal=journal)

        assert not refused.reversed_
        assert f"cannot use the folder {folder};" in (refused.refusal or "")
        assert list(moved.source_path.parent.iterdir()) == []
        assert moved.final_path.read_bytes() == b"foto"

        assert undo_operation(moved, journal=journal).reversed_
        assert moved.source_path.read_bytes() == b"foto"
        assert list(moved.final_path.parent.iterdir()) == []

    def test_both_places_are_named_when_the_file_cannot_leave_after_all(
        self, journal: Journal, moved: OperationRecord, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cannot_be_removed(monkeypatch, moved.final_path, errno.EIO)

        refused = undo_operation(moved, journal=journal)

        assert not refused.reversed_
        assert str(moved.source_path) in (refused.refusal or "")
        assert str(moved.final_path) in (refused.refusal or "")
        assert moved.source_path.read_bytes() == b"foto"
        assert moved.final_path.read_bytes() == b"foto"
        stored = journal.get(moved.id)
        assert stored is not None
        assert stored.state == "applied"

    def test_an_error_from_the_disk_is_a_refusal(
        self, journal: Journal, moved: OperationRecord, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """So that `ordo undo --since` goes on to the other operations."""

        def fail(*_: object, **__: object) -> None:
            raise OSError(errno.EIO, os.strerror(errno.EIO), str(moved.final_path))

        monkeypatch.setattr("ordo.pipeline.undo.safe_move", fail)

        refused = undo_operation(moved, journal=journal)

        assert not refused.reversed_
        assert str(moved.final_path) in (refused.refusal or "")
        assert moved.final_path.read_bytes() == b"foto"
        stored = journal.get(moved.id)
        assert stored is not None
        assert stored.state == "applied"

    def test_the_folder_to_create_it_in_is_named(
        self, journal: Journal, moved: OperationRecord
    ) -> None:
        original_folder = moved.source_path.parent
        original_folder.rmdir()

        with permissions(original_folder.parent, READ_ONLY):
            refused = undo_operation(moved, journal=journal)

        assert f"cannot use the folder {original_folder.parent};" in (refused.refusal or "")
        assert not original_folder.exists()

        assert undo_operation(moved, journal=journal).reversed_
        assert moved.source_path.read_bytes() == b"foto"

    def test_a_folder_that_is_gone_is_not_a_permission(
        self, journal: Journal, moved: OperationRecord
    ) -> None:
        moved.final_path.unlink()
        moved.final_path.parent.rmdir()

        with permissions(moved.final_path.parent.parent, READ_ONLY):
            refused = undo_operation(moved, journal=journal)

        assert "is no longer there" in (refused.refusal or "")

    def test_a_history_in_use_is_waited_for(
        self, tmp_path: Path, moved: OperationRecord, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        history = tmp_path / "journal.sqlite3"
        other = sqlite3.connect(history, isolation_level=None, check_same_thread=False)
        other.execute("BEGIN IMMEDIATE")

        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 0.05)
        locked = pytest.raises(sqlite3.OperationalError, match="locked")
        with Journal(history) as journal, locked:
            undo_operation(moved, journal=journal)
        assert moved.final_path.read_bytes() == b"foto"
        assert list(moved.source_path.parent.iterdir()) == []

        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 30)
        with Journal(history) as journal:
            done = threading.Timer(0.3, other.execute, ["ROLLBACK"])
            done.start()
            assert undo_operation(moved, journal=journal).reversed_
            done.join()
        other.close()
        assert moved.source_path.read_bytes() == b"foto"

    def test_a_history_that_cannot_be_written_is_not_a_refusal(
        self, journal: Journal, moved: OperationRecord, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(_: int) -> None:
            raise JournalError("cannot write the history")

        monkeypatch.setattr(journal, "mark_undone", fail)

        with pytest.raises(JournalError):
            undo_operation(moved, journal=journal)

        assert moved.source_path.read_bytes() == b"foto"
