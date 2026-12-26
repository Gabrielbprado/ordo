"""The optional `blake3` was installed, or removed, after ordo recorded a hash.

A recorded hash is compared with one made by the same algorithm.  `sha256` is
always there.  Without `blake3`, a hash made with it proves nothing, so ordo
changes nothing and says why, and never that the file is another one.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Iterator
from importlib import import_module
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal, OperationRecord, OperationState, PlannedOperation
from ordo.safety.fsops import hash_file

CONTENT = b"what ordo recorded"
#: As long as `CONTENT`, so that only a hash can tell them apart.
OTHER = b"WHAT ORDO RECORDED"
LATER = 7200

CONFIG = """
version = 1
mode = "{mode}"

[naming]
rename = false

[triage]
destination = "{home}/Triage"

[[watch]]
path = "{home}/Downloads"

[[categories]]
slug = "software"
label = "Software"
destination = "{home}/software"

[[rules]]
name = "software"
category = "software"
extensions = ["deb"]
"""

Install = Callable[[bool], None]


@pytest.fixture
def blake3(monkeypatch: pytest.MonkeyPatch) -> Install:
    """Install or remove `blake3`, or what stands in for it here.

    Most runs of these tests do not have the real one.
    """

    def install(there: bool) -> None:
        stand_in = (lambda: hashlib.blake2b(digest_size=32)) if there else None
        monkeypatch.setattr("ordo.safety.fsops._blake3", stand_in)
        for module in ("safety.fsops", "pipeline.planner", "journal.reconcile", "pipeline.undo"):
            # `journal.reconcile` is also the name of a function.
            monkeypatch.setattr(
                import_module(f"ordo.{module}"),
                "HASH_ALGORITHM",
                "blake3" if there else "sha256",
                raising=False,
            )

    return install


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


@pytest.fixture
def source(home: Path) -> Path:
    path = home / "Downloads" / "setup.deb"
    path.parent.mkdir()
    path.write_bytes(CONTENT)
    return path


@pytest.fixture
def filed(home: Path) -> Path:
    path = home / "software" / "setup.deb"
    path.parent.mkdir()
    return path


@pytest.fixture
def trashed(home: Path) -> Path:
    return home / "xdg-data-home" / "Trash" / "files" / "setup.deb"


@pytest.fixture
def journal(home: Path) -> Iterator[Journal]:
    with Journal(home / "state" / "journal.sqlite3") as opened:
        yield opened


def ordo(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, f"`ordo {' '.join(args)}`:\n{result.output}"
    return result.output


def configure(home: Path, mode: str) -> None:
    path = home / ".config" / "ordo" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(CONFIG.format(home=home, mode=mode), encoding="utf-8")


def says_it_could_not_compare(said: str) -> None:
    assert "ordo cannot tell whether" in said
    assert "recorded with blake3, which is not installed" in said
    # The name alone is not on PyPI, where anybody could take it.
    requirement = "ordo-files[fast-hash] @ git+https://github.com/Gabrielbprado/ordo"
    assert f"installing `{requirement}` makes it possible" in said
    for claim in ("has changed", "is not the file", "moved by something other than ordo"):
        assert claim not in said


def contents(home: Path) -> dict[Path, bytes]:
    """Every file, except the ones ordo keeps for itself."""
    own = (home / "state", home / ".config")
    return {
        path: path.read_bytes()
        for path in home.rglob("*")
        if path.is_file() and not any(path.is_relative_to(folder) for folder in own)
    }


class TestUndo:
    @pytest.fixture(params=["moved", "duplicate", "already back"])
    def undoable(
        self, request: pytest.FixtureRequest, home: Path, source: Path, filed: Path
    ) -> Callable[[], None]:
        """Let ordo handle the file in one of the ways that undo can meet."""

        def handle() -> None:
            configure(home, "auto")
            if request.param == "duplicate":
                filed.write_bytes(CONTENT)
            ordo("run", str(source))
            assert not source.exists()
            if request.param == "already back":
                filed.rename(source)

        return handle

    def test_works_after_installing_it(
        self, source: Path, undoable: Callable[[], None], blake3: Install
    ) -> None:
        blake3(False)
        undoable()
        blake3(True)

        ordo("undo", "--last")

        assert source.read_bytes() == CONTENT

    def test_waits_after_removing_it(
        self, home: Path, source: Path, undoable: Callable[[], None], blake3: Install
    ) -> None:
        blake3(True)
        undoable()
        blake3(False)
        before = contents(home)

        said = ordo("undo", "--last", code=1)

        says_it_could_not_compare(said)
        assert "Nothing was changed" in said
        assert contents(home) == before

        blake3(True)
        ordo("undo", "--last")
        assert source.read_bytes() == CONTENT

    @pytest.mark.parametrize("before", [False, True], ids=["installed later", "removed later"])
    def test_a_file_that_did_change_stays(
        self, home: Path, source: Path, filed: Path, blake3: Install, before: bool
    ) -> None:
        blake3(before)
        configure(home, "auto")
        ordo("run", str(source))
        filed.write_bytes(OTHER)
        blake3(not before)

        said = ordo("undo", "--last", code=1)

        if before:
            says_it_could_not_compare(said)
        else:
            assert "has changed since ordo moved it" in said
        assert contents(home) == {filed: OTHER}

    @pytest.mark.parametrize("before", [False, True], ids=["installed later", "removed later"])
    def test_another_file_in_the_trash_stays(
        self,
        *,
        home: Path,
        source: Path,
        filed: Path,
        trashed: Path,
        blake3: Install,
        before: bool,
    ) -> None:
        blake3(before)
        configure(home, "auto")
        filed.write_bytes(CONTENT)
        ordo("run", str(source))
        trashed.write_bytes(OTHER)
        blake3(not before)

        said = ordo("undo", "--last", code=1)

        if before:
            says_it_could_not_compare(said)
        else:
            assert "is not the file that ordo sent to the trash" in said
        assert trashed.read_bytes() == OTHER
        assert not source.exists()


def record(
    journal: Journal, source: Path, filed: Path, state: OperationState = "pending"
) -> OperationRecord:
    """The row that the executor writes before it moves anything."""
    # Read now, because `blake3` comes and goes.
    algorithm = import_module("ordo.safety.fsops").HASH_ALGORITHM
    digest, size = hash_file(source)
    return journal.record(
        PlannedOperation(
            source_path=source,
            planned_path=filed,
            content_hash=digest,
            hash_algorithm=algorithm,
            size_bytes=size,
            mtime_ns=source.stat().st_mtime_ns,
            category="software",
            decided_by="rule",
            mode="auto",
        ),
        state=state,
    )


def state_of(journal: Journal, operation: OperationRecord) -> str:
    found = journal.get(operation.id)
    assert found is not None
    return found.state


@pytest.mark.parametrize("source_is", ["still there", "gone"])
class TestRecovery:
    @staticmethod
    def interrupt(journal: Journal, source: Path, filed: Path, source_is: str) -> OperationRecord:
        """Leave a finished copy, with nothing in the journal that says so."""
        operation = record(journal, source, filed)
        filed.write_bytes(CONTENT)
        journal.mark_claimed(
            operation.id,
            destination=filed,
            deduplicated=False,
            placed_inode=filed.stat().st_ino,
        )
        journal.release(operation.id)
        if source_is == "gone":
            source.unlink()
        return operation

    def test_works_after_installing_it(
        self,
        *,
        home: Path,
        journal: Journal,
        source: Path,
        filed: Path,
        blake3: Install,
        source_is: str,
    ) -> None:
        blake3(False)
        operation = self.interrupt(journal, source, filed, source_is)
        blake3(True)

        report = reconcile(journal)

        assert len(report.completed) == 1
        assert state_of(journal, operation) == "applied"
        assert contents(home) == {filed: CONTENT}

    def test_waits_after_removing_it(
        self,
        *,
        home: Path,
        journal: Journal,
        source: Path,
        filed: Path,
        blake3: Install,
        source_is: str,
    ) -> None:
        blake3(True)
        operation = self.interrupt(journal, source, filed, source_is)
        blake3(False)
        before = contents(home)
        configure(home, "auto")

        said = ordo("doctor", code=1)

        says_it_could_not_compare(said)
        assert "Nothing was changed" in said
        assert state_of(journal, operation) == "pending"
        assert contents(home) == before

        blake3(True)
        assert len(reconcile(journal).completed) == 1
        assert state_of(journal, operation) == "applied"
        assert contents(home) == {filed: CONTENT}

    def test_a_copy_that_did_change_is_not_taken_for_the_file(
        self,
        *,
        home: Path,
        journal: Journal,
        source: Path,
        filed: Path,
        blake3: Install,
        source_is: str,
    ) -> None:
        blake3(False)
        operation = self.interrupt(journal, source, filed, source_is)
        filed.write_bytes(OTHER)
        before = contents(home)
        blake3(True)

        report = reconcile(journal)

        assert report.completed == []
        assert state_of(journal, operation) == "failed"
        assert contents(home) == before


class TestCopiesWithoutAName:
    """What an interrupted move left under a temporary name."""

    @pytest.fixture
    def leftover(self, filed: Path) -> Path:
        return filed.with_name(".ordo-tmp-deadbeef")

    @pytest.fixture
    def interrupted(
        self, home: Path, journal: Journal, source: Path, filed: Path
    ) -> Callable[[], None]:
        """Record the file, and a cut off move without which nothing is swept."""

        def interrupt() -> None:
            other = home / "Downloads" / "other.deb"
            other.write_bytes(b"another size")
            for path in (source, other):
                journal.release(record(journal, path, filed.with_name(path.name)).id)

        return interrupt

    @pytest.mark.parametrize(
        ("content", "kept"),
        [(CONTENT, False), (CONTENT[:5], False), (OTHER, True), (CONTENT[:5].upper(), True)],
        ids=["the same", "cut short", "another file", "part of another file"],
    )
    def test_after_installing_it_only_a_real_copy_is_swept(
        self,
        *,
        journal: Journal,
        leftover: Path,
        interrupted: Callable[[], None],
        blake3: Install,
        content: bytes,
        kept: bool,
    ) -> None:
        blake3(False)
        interrupted()
        leftover.write_bytes(content)
        blake3(True)

        report = reconcile(journal, now=time.time() + LATER)

        assert report.unknown_files == ([leftover] if kept else [])
        assert report.removed_temp_files == ([] if kept else [leftover])
        assert leftover.exists() is kept

    @pytest.mark.parametrize("content", [CONTENT, CONTENT[:5], OTHER])
    def test_after_removing_it_every_one_is_kept(
        self,
        *,
        journal: Journal,
        leftover: Path,
        interrupted: Callable[[], None],
        blake3: Install,
        content: bytes,
    ) -> None:
        blake3(True)
        interrupted()
        leftover.write_bytes(content)
        blake3(False)

        report = reconcile(journal, now=time.time() + LATER)

        assert report.only_copies + report.unknown_files == [leftover]
        assert leftover.read_bytes() == content


class TestQueue:
    @pytest.fixture
    def queued(self, home: Path, source: Path) -> Callable[[], None]:
        def queue() -> None:
            configure(home, "assisted")
            ordo("run", str(source))

        return queue

    def test_a_file_can_be_approved_after_installing_it(
        self, source: Path, filed: Path, queued: Callable[[], None], blake3: Install
    ) -> None:
        blake3(False)
        queued()
        blake3(True)

        ordo("review", "--approve", "1")

        assert filed.read_bytes() == CONTENT
        assert not source.exists()

    def test_approving_waits_after_removing_it(
        self, home: Path, source: Path, queued: Callable[[], None], blake3: Install
    ) -> None:
        blake3(True)
        queued()
        blake3(False)

        says_it_could_not_compare(ordo("review", "--approve", "1", code=1))

        assert contents(home) == {source: CONTENT}

    @pytest.mark.parametrize("before", [False, True], ids=["installed later", "removed later"])
    def test_a_duplicate_is_not_deleted_without_a_warning(
        self,
        *,
        home: Path,
        source: Path,
        filed: Path,
        queued: Callable[[], None],
        blake3: Install,
        before: bool,
    ) -> None:
        blake3(before)
        queued()
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(f'{text}\n[safety]\nduplicate_disposal = "unlink"\n', encoding="utf-8")
        filed.write_bytes(CONTENT)
        blake3(not before)

        said = CliRunner().invoke(app, ["review"], input="a\n").output

        assert ("so approving deletes this one for good" in said) is not before
        assert source.exists() is before, "without the algorithm nothing can be approved"

    def test_a_file_that_did_change_is_not_approved(
        self, home: Path, source: Path, queued: Callable[[], None], blake3: Install
    ) -> None:
        blake3(False)
        queued()
        source.write_bytes(OTHER)
        blake3(True)

        assert "has changed since ordo planned this" in ordo("review", "--approve", "1", code=1)

        assert contents(home) == {source: OTHER}

    @pytest.mark.parametrize("before", [False, True], ids=["installed later", "removed later"])
    @pytest.mark.parametrize("content", [CONTENT, OTHER], ids=["the same", "changed"])
    @pytest.mark.parametrize("rejected", [False, True], ids=["waiting", "rejected"])
    def test_a_question_is_asked_again_only_if_it_may_be_a_new_one(
        self,
        *,
        journal: Journal,
        source: Path,
        queued: Callable[[], None],
        blake3: Install,
        before: bool,
        content: bytes,
        rejected: bool,
    ) -> None:
        blake3(before)
        queued()
        if rejected:
            ordo("review", "--reject", "1")
        source.write_bytes(content)
        blake3(not before)

        ordo("run", str(source))

        known = not before and content == CONTENT
        assert len(journal.recent(limit=10)) == (1 if known else 2)
