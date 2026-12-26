"""Two ordos with the same file at the same time.

It has to end up with one name, and undo has to bring it back without leaving
another one.  Nothing here depends on timing: the other run gets its turn at a
chosen moment, either from inside the move or in a process that is stopped.
"""

from __future__ import annotations

import errno
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from ordo.errors import FileSystemError, SourceChangedError
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.undo import undo_operation
from ordo.safety import fsops
from ordo.safety.fsops import MoveOutcome, SourceDisposal, hash_file, safe_move

CONTENT = b"imagem"


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def before_placing(monkeypatch: pytest.MonkeyPatch, rival: Callable[[], object]) -> None:
    """Let `rival` act once, after the name was found free and before it is taken."""
    place = fsops._place
    turns = [rival]

    def wrapped(**kwargs: object) -> object:
        if turns:
            turns.pop()()
        return place(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(fsops, "_place", wrapped)


class TestTheNameIsTakenAtTheLastMoment:
    @pytest.fixture(autouse=True)
    def trash(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        trash = tmp_path / "Trash"
        monkeypatch.setattr("ordo.trash.trash_root_for", lambda *_, **__: trash)
        return trash

    @pytest.fixture
    def documents(self, tmp_path: Path) -> Path:
        folder = tmp_path / "Documents"
        folder.mkdir()
        return folder

    @pytest.fixture
    def near(self, tmp_path: Path) -> Path:
        source = tmp_path / "Downloads" / "same.jpg"
        source.parent.mkdir()
        source.write_bytes(CONTENT)
        return source

    @pytest.fixture
    def far(self, other_fs: Path) -> Path:
        source = other_fs / "same.jpg"
        source.write_bytes(CONTENT)
        return source

    def move(
        self, source: Path, documents: Path, disposal: SourceDisposal = "trash"
    ) -> MoveOutcome:
        return safe_move(
            source,
            documents / source.name,
            allowed_roots=[documents],
            on_duplicate_disposal=disposal,
        )

    @pytest.mark.parametrize("finished", [False, True])
    def test_by_the_same_file(
        self, near: Path, documents: Path, monkeypatch: pytest.MonkeyPatch, finished: bool
    ) -> None:
        def rival() -> None:
            os.link(near, documents / "same.jpg")
            if finished:
                near.unlink()

        before_placing(monkeypatch, rival)

        outcome = self.move(near, documents)

        assert outcome.already_in_place
        assert outcome.destination == documents / "same.jpg"
        assert names(documents) == ["same.jpg"]
        assert (documents / "same.jpg").read_bytes() == CONTENT
        assert near.exists() is not finished, "removing it is up to the other run"

    @pytest.mark.parametrize("disposal", ["trash", "unlink"])
    def test_by_a_copy_of_it_from_another_disk(
        self,
        far: Path,
        documents: Path,
        trash: Path,
        monkeypatch: pytest.MonkeyPatch,
        disposal: SourceDisposal,
    ) -> None:
        before_placing(monkeypatch, lambda: shutil.copy2(far, documents / "same.jpg"))

        outcome = self.move(far, documents, disposal)

        assert outcome.deduplicated
        assert outcome.cross_filesystem
        assert names(documents) == ["same.jpg"]
        assert (documents / "same.jpg").read_bytes() == CONTENT
        assert not far.exists()
        # Whatever was asked for, because it is on another device.
        assert [path.read_bytes() for path in trash.glob("files/*")] == [CONTENT]

    def test_by_a_finished_move_from_another_disk(
        self, far: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        before_placing(monkeypatch, lambda: shutil.move(far, documents / "same.jpg"))

        with pytest.raises(SourceChangedError, match="is no longer there"):
            self.move(far, documents)

        assert names(documents) == ["same.jpg"]
        assert (documents / "same.jpg").read_bytes() == CONTENT

    def test_by_a_finished_move_on_a_disk_without_hard_links(
        self,
        near: Path,
        documents: Path,
        monkeypatch: pytest.MonkeyPatch,
        no_hard_links: None,
    ) -> None:
        before_placing(monkeypatch, lambda: near.rename(documents / "same.jpg"))

        with pytest.raises(SourceChangedError, match="is no longer there"):
            self.move(near, documents)

        assert names(documents) == ["same.jpg"]
        assert (documents / "same.jpg").read_bytes() == CONTENT

    @pytest.mark.parametrize("disk", ["near", "far"])
    @pytest.mark.parametrize("other", [b"outra!", b"outro tamanho"])
    def test_by_a_different_file(
        self,
        documents: Path,
        request: pytest.FixtureRequest,
        monkeypatch: pytest.MonkeyPatch,
        disk: str,
        other: bytes,
    ) -> None:
        source: Path = request.getfixturevalue(disk)
        before_placing(monkeypatch, lambda: (documents / "same.jpg").write_bytes(other))

        outcome = self.move(source, documents)

        assert outcome.renamed_to_avoid_collision
        assert names(documents) == ["same-2.jpg", "same.jpg"]
        assert (documents / "same.jpg").read_bytes() == other
        assert (documents / "same-2.jpg").read_bytes() == CONTENT
        assert not source.exists()

    def test_by_a_different_file_on_a_disk_without_hard_links(
        self,
        near: Path,
        documents: Path,
        monkeypatch: pytest.MonkeyPatch,
        no_hard_links: None,
    ) -> None:
        before_placing(monkeypatch, lambda: (documents / "same.jpg").write_bytes(b"outra"))

        self.move(near, documents)

        assert (documents / "same.jpg").read_bytes() == b"outra"
        assert (documents / "same-2.jpg").read_bytes() == CONTENT
        assert not near.exists()

    def test_by_a_folder(
        self, near: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        before_placing(monkeypatch, (documents / "same.jpg").mkdir)

        self.move(near, documents)

        assert (documents / "same.jpg").is_dir()
        assert (documents / "same-2.jpg").read_bytes() == CONTENT

    def test_and_the_source_changes_as_well(
        self, far: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def rival() -> None:
            shutil.copy2(far, documents / "same.jpg")
            far.write_bytes(b"versao nova")

        before_placing(monkeypatch, rival)

        with pytest.raises(SourceChangedError, match="was changed by another program"):
            self.move(far, documents, "unlink")

        assert far.read_bytes() == b"versao nova"
        assert names(documents) == ["same.jpg"]
        assert (documents / "same.jpg").read_bytes() == CONTENT

    def test_the_source_stays_if_the_other_copy_may_not_be_on_the_disk(
        self, near: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(*_: object, **__: object) -> None:
            raise OSError(errno.EIO, os.strerror(errno.EIO))

        monkeypatch.setattr(fsops, "flush_name", fail)
        before_placing(monkeypatch, lambda: shutil.copy2(near, documents / "same.jpg"))

        with pytest.raises(FileSystemError, match="cannot flush"):
            self.move(near, documents, "unlink")

        assert near.read_bytes() == CONTENT
        assert (documents / "same.jpg").read_bytes() == CONTENT

    @pytest.mark.parametrize("disk", ["near", "far"])
    def test_and_is_free_again_right_after(
        self,
        documents: Path,
        request: pytest.FixtureRequest,
        monkeypatch: pytest.MonkeyPatch,
        disk: str,
    ) -> None:
        """The other run could not finish, and took its file back."""
        source: Path = request.getfixturevalue(disk)
        place = fsops._place
        lost = [True, True]

        def losing_twice(**kwargs: object) -> object:
            return None if lost and lost.pop() else place(**kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(fsops, "_place", losing_twice)

        outcome = self.move(source, documents)

        assert not outcome.renamed_to_avoid_collision
        assert names(documents) == ["same.jpg"]
        assert not source.exists()

    def test_and_free_again_every_time(
        self, near: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """It gives up at some point, and the file is still where it was."""
        tried: list[object] = []

        def always_lost(**kwargs: object) -> None:
            tried.append(kwargs["candidate"])

        monkeypatch.setattr(fsops, "_place", always_lost)

        with pytest.raises(FileSystemError, match="no free name"):
            safe_move(near, documents / "same.jpg", allowed_roots=[documents], max_collisions=4)

        assert len(set(tried)) == 4
        assert len(tried) == 4 * fsops._LOSSES_PER_NAME
        assert near.read_bytes() == CONTENT
        assert names(documents) == []


#: Runs `ordo` with the arguments after the first one, which names a function
#: as `module:name`.  The first call of that waits for a line.
HELD = """
import importlib
import sys
from ordo.cli.main import main

module_name, name = sys.argv.pop(1).split(":")
module = importlib.import_module(module_name)
real = getattr(module, name)

def wait_first(*args, **kwargs):
    setattr(module, name, real)
    print("holding", flush=True)
    sys.stdin.readline()
    return real(*args, **kwargs)

setattr(module, name, wait_first)
main()
"""

#: Its row is in the journal, and nothing has been placed.
MOVING = "ordo.pipeline.executor:safe_move"

ORGANIZE = "ordo.cli.commands.organize"

TAKEN_CARE_OF = "1 already taken care of by another run"


@pytest.fixture(params=["one disk", "two disks"])
def home(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home in `auto` mode, with `foto.png` to organize.

    The destination is always under `tmp_path`, because the other filesystem is
    one ordo does not organize into.
    """
    apart = request.param == "two disks"
    root = request.getfixturevalue("other_fs") if apart else tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / "state"))
    monkeypatch.setenv("COLUMNS", "10000")
    ordo("init", "--yes")
    config = root / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    for old, new in {
        "stable_seconds = 5": "stable_seconds = 0",
        'mode = "shadow"': 'mode = "auto"',
        "~/Documents": str(tmp_path / "Documents"),
    }.items():
        assert old in text
        text = text.replace(old, new)
    config.write_text(text, encoding="utf-8")
    (root / "Downloads" / "foto.png").write_bytes(CONTENT)
    return root


@pytest.fixture
def source(home: Path) -> Path:
    return home / "Downloads" / "foto.png"


def ordo(*args: str, code: int = 0) -> str:
    """Run a command in a process of its own."""
    done = subprocess.run(
        [sys.executable, "-m", "ordo.cli.main", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == code, done.stdout + done.stderr
    return done.stdout


@contextmanager
def held(where: str, *args: str) -> Iterator[subprocess.Popen[str]]:
    """The command, stopped at `where` until it gets a line."""
    with subprocess.Popen(
        [sys.executable, "-c", HELD, where, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        try:
            assert process.stdout is not None
            seen = []
            for line in process.stdout:
                seen.append(line)
                if line == "holding\n":
                    break
            else:
                pytest.fail("it never got there:\n" + "".join(seen))
            yield process
        finally:
            process.kill()


def let_go(process: subprocess.Popen[str]) -> str:
    output, _ = process.communicate("\n", timeout=60)
    assert process.returncode == 0, output
    return output


def scan(source: Path) -> tuple[str, ...]:
    return ("scan", str(source.parent), "--apply")


def filed(tmp_path: Path) -> list[Path]:
    return [path for path in (tmp_path / "Documents").rglob("*") if path.is_file()]


def states(home: Path) -> list[str]:
    with Journal(home / "state" / "journal.sqlite3") as journal:
        return [record.state for record in journal.recent()]


def check_that_undo_leaves_nothing(source: Path, tmp_path: Path) -> None:
    assert "1 of 1 operation(s) undone." in ordo("undo", "--since", "1h")
    assert source.read_bytes() == CONTENT
    assert filed(tmp_path) == []


class TestTwoCommands:
    @pytest.mark.parametrize("second", ["scan", "run"])
    def test_the_second_one_leaves_a_file_that_is_being_moved(
        self, home: Path, source: Path, tmp_path: Path, second: str
    ) -> None:
        with held(MOVING, *scan(source)) as first:
            output = ordo(*(scan(source) if second == "scan" else ("run", str(source))))

            assert source.exists()
            assert filed(tmp_path) == []
            assert "failed" not in output
            if second == "scan":
                assert TAKEN_CARE_OF in output
                assert "no eligible files" not in output
            else:
                assert f"another ordo run is taking care of {source}; nothing was done" in output
            assert "1 moved" in let_go(first)

        [only] = filed(tmp_path)
        assert only.read_bytes() == CONTENT
        assert states(home) == ["applied"]
        check_that_undo_leaves_nothing(source, tmp_path)

    @pytest.mark.parametrize("where", ["should_consider", "route", "plan_operation", "execute"])
    @pytest.mark.parametrize("apply", [True, False], ids=["apply", "plan only"])
    def test_a_file_that_is_gone_by_then_did_not_fail(
        self, home: Path, source: Path, tmp_path: Path, where: str, apply: bool
    ) -> None:
        """However far the second scan had come with it."""
        arguments = scan(source) if apply else scan(source)[:-1]
        with held(f"{ORGANIZE}:{where}", *arguments) as second:
            assert "1 moved" in ordo(*scan(source))
            output = let_go(second)

        assert TAKEN_CARE_OF in output
        assert "failed" not in output
        assert "skipped" not in output
        assert len(filed(tmp_path)) == 1
        assert states(home)[-1] == "applied"
        assert "failed" not in states(home)
        check_that_undo_leaves_nothing(source, tmp_path)

    def test_a_run_that_comes_too_late_says_so(self, source: Path, tmp_path: Path) -> None:
        with held(f"{ORGANIZE}:plan_operation", "run", str(source)) as second:
            ordo(*scan(source))
            assert "another ordo run is taking care of" in let_go(second)

        check_that_undo_leaves_nothing(source, tmp_path)

    def test_a_new_file_with_the_name_of_a_moved_one_is_organized(
        self, home: Path, source: Path, tmp_path: Path
    ) -> None:
        with held(f"{ORGANIZE}:should_consider", *scan(source)) as second:
            ordo(*scan(source))
            source.write_bytes(b"outra imagem")
            output = let_go(second)

        assert "1 moved" in output
        assert "another run" not in output
        assert {path.read_bytes() for path in filed(tmp_path)} == {CONTENT, b"outra imagem"}
        assert states(home) == ["applied", "applied"]

    def test_a_file_that_somebody_deleted_is_not_put_down_to_another_run(
        self, source: Path
    ) -> None:
        # Moving one with the same name earlier does not count.
        ordo(*scan(source))
        source.write_bytes(b"outra imagem")
        with held(f"{ORGANIZE}:should_consider", *scan(source)) as second:
            source.unlink()
            output = let_go(second)

        assert "another run" not in output

    def test_a_file_whose_move_was_interrupted_is_organized(
        self, home: Path, source: Path, tmp_path: Path
    ) -> None:
        with held(MOVING, "run", str(source)) as first:
            first.kill()
            first.wait(timeout=60)

        # A scan does not start before the unfinished one has been looked at.
        ordo("doctor")
        assert "1 moved" in ordo(*scan(source))
        assert len(filed(tmp_path)) == 1
        check_that_undo_leaves_nothing(source, tmp_path)

    def test_a_file_that_looks_changed_because_it_is_being_moved(
        self, home: Path, source: Path, tmp_path: Path
    ) -> None:
        """Linking it does that, and then the default settle time would report it."""
        config = home / ".config" / "ordo" / "config.toml"
        with held(MOVING, *scan(source)) as first:
            text = config.read_text(encoding="utf-8")
            config.write_text(text.replace("stable_seconds = 0", "stable_seconds = 60"))
            output = ordo(*scan(source))
            let_go(first)

        assert TAKEN_CARE_OF in output
        assert "may still be changing" not in output


class TestUndoOfAFileWithTwoNames:
    """What a journal from before holds: two moves of one file."""

    @pytest.fixture
    def journal(self, tmp_path: Path) -> Iterator[Journal]:
        with Journal(tmp_path / "journal.sqlite3") as journal:
            yield journal

    def applied(self, source: Path, filed: Path) -> PlannedOperation:
        digest, size = hash_file(filed)
        return PlannedOperation(
            source_path=source,
            planned_path=filed,
            content_hash=digest,
            hash_algorithm=fsops.HASH_ALGORITHM,
            size_bytes=size,
            mtime_ns=filed.stat().st_mtime_ns,
            category="fotos",
            decided_by="rule",
            mode="auto",
        )

    def record_moves(self, journal: Journal, *moves: tuple[Path, Path]) -> None:
        for source, filed in moves:
            row = journal.record(self.applied(source, filed), state="planned")
            journal.mark_applied(row.id, applied_path=filed)

    @pytest.fixture
    def folders(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
        monkeypatch.setenv("ORDO_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("COLUMNS", "10000")
        downloads, documents = tmp_path / "Downloads", tmp_path / "Documents"
        downloads.mkdir()
        documents.mkdir()
        return downloads, documents

    def test_the_command_says_which_name_is_left(
        self, tmp_path: Path, folders: tuple[Path, Path]
    ) -> None:
        downloads, documents = folders
        source, older = downloads / "same.jpg", downloads / "older.jpg"
        first, extra = documents / "same.jpg", documents / "same-2.jpg"
        (documents / "older.jpg").write_bytes(b"mais antigo")
        first.write_bytes(CONTENT)
        extra.hardlink_to(first)
        with Journal(tmp_path / "state" / "journal.sqlite3") as journal:
            self.record_moves(
                journal, (older, documents / "older.jpg"), (source, first), (source, extra)
            )

        assert "restored to ~/Downloads/same.jpg" in ordo("undo", "--last")
        output = ordo("undo", "--last", code=1)

        assert f"#2 not undone: the file is back at {source}, but {first} is still there" in output
        assert "Both names are the same file; keep one of them" in output
        assert source.read_bytes() == CONTENT
        assert names(documents) == ["older.jpg", "same.jpg"]

        # Doing what it says is the end of it, and the one before can be undone.
        first.unlink()
        assert "#2 restored to ~/Downloads/same.jpg" in ordo("undo", "--last")
        assert "#1 restored to ~/Downloads/older.jpg" in ordo("undo", "--last")
        assert source.read_bytes() == CONTENT
        assert older.read_bytes() == b"mais antigo"
        assert names(documents) == []

    def test_moves_in_both_directions_do_not_advise_deleting_both(
        self, tmp_path: Path, folders: tuple[Path, Path]
    ) -> None:
        one, other = (folder / "same.jpg" for folder in folders)
        one.write_bytes(CONTENT)
        other.hardlink_to(one)
        with Journal(tmp_path / "state" / "journal.sqlite3") as journal:
            self.record_moves(journal, (one, other), (other, one))

        output = ordo("undo", "--since", "1h", code=1)

        assert output.count("Both names are the same file; keep one of them") == 2
        assert "elete" not in output
        assert one.samefile(other)

    @pytest.mark.parametrize("original", [None, b"outra!", "link"])
    def test_a_filed_name_that_is_gone_is_not_enough(
        self, tmp_path: Path, folders: tuple[Path, Path], original: bytes | str | None
    ) -> None:
        """What was moved has to be back as well."""
        source, filed = (folder / "same.jpg" for folder in folders)
        filed.write_bytes(CONTENT)
        with Journal(tmp_path / "state" / "journal.sqlite3") as journal:
            self.record_moves(journal, (source, filed))
        filed.rename(tmp_path / "elsewhere.jpg")
        if isinstance(original, bytes):
            source.write_bytes(original)
        elif original is not None:
            source.symlink_to(tmp_path / "elsewhere.jpg")

        assert f"{filed} is no longer there" in ordo("undo", "--last", code=1)

    def test_two_names_in_one_folder(self, tmp_path: Path, journal: Journal) -> None:
        source, filed = tmp_path / "same.jpg", tmp_path / "2026 same.jpg"
        source.write_bytes(CONTENT)
        filed.hardlink_to(source)
        self.record_moves(journal, (source, filed))

        result = undo_operation(journal.recent()[0], journal=journal)

        assert not result.reversed_
        assert "keep one of them" in (result.refusal or "")

    @pytest.mark.parametrize("backup", [False, True])
    def test_one_name_reached_by_two_paths_is_back(
        self, tmp_path: Path, folders: tuple[Path, Path], journal: Journal, backup: bool
    ) -> None:
        """There is no second name to remove, and advice to do so would lose the file."""
        downloads, documents = folders
        downloads.rmdir()
        downloads.symlink_to(documents)
        filed = documents / "same.jpg"
        filed.write_bytes(CONTENT)
        if backup:  # so that counting links does not tell
            (tmp_path / "backup.jpg").hardlink_to(filed)
        self.record_moves(journal, (downloads / "same.jpg", filed))

        result = undo_operation(journal.recent()[0], journal=journal)

        assert result.reversed_
        assert result.left_at is None
        assert filed.read_bytes() == CONTENT
