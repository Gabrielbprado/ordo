"""Another program changing the source while ordo is moving it.

Browsers, editors and sync clients save by writing a new file and renaming it
over the old name, and they do not ask first.  Each scenario is repeated with
the change landing before and after every filesystem call a move makes, and the
file the other program wrote has to be there afterwards, whatever ordo decided
about the one it was moving.

One instant is left out on purpose: between the last look at the source and the
call that removes it, where Linux offers nothing to close the gap with.  See
`ordo.safety.fsops.confirm_removable`.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.errors import FileSystemError, OrdoError
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal, PlannedOperation
from ordo.safety import naming
from ordo.safety.fsops import HASH_ALGORITHM, MoveOutcome, hash_file, safe_move

OLD = b"first version"
NEW = b"a newer version"

Disposal = Literal["trash", "unlink"]
Change = Callable[[Path], None]

CALLS = ("open", "link", "unlink", "rename", "write", "fsync", "utime", "fchmod")

#: Far more than any move makes; only stops a runaway loop.
MAX_CALLS = 80


def replace(source: Path) -> None:
    fresh = source.with_name("being-saved.part")
    fresh.write_bytes(NEW)
    fresh.replace(source)


def replace_with_a_link(source: Path) -> None:
    elsewhere = source.with_name("elsewhere")
    elsewhere.write_bytes(NEW)
    source.unlink(missing_ok=True)
    source.symlink_to(elsewhere)


def write_in_place(source: Path) -> None:
    source.write_bytes(NEW)


def write_in_place_keeping_the_times(source: Path) -> None:
    """Same size and same mtime, as a sync client can leave it."""
    info = source.stat() if source.exists() else None
    source.write_bytes(NEW[: len(OLD)])
    if info is not None:
        os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns))


CHANGES: tuple[Change, ...] = (
    replace,
    replace_with_a_link,
    write_in_place,
    write_in_place_keeping_the_times,
)


class Calls:
    """Runs `change` just before or just after the nth filesystem call."""

    def __init__(self, source: Path, change: Change, position: int, moment: str) -> None:
        self.source = source
        self.change = change
        self.target = (position, moment)
        self.count = 0
        self.changed = False
        self.in_the_gap = False

    def install(self, patch: pytest.MonkeyPatch) -> None:
        for name in CALLS:
            patch.setattr(os, name, self.wrap(name, getattr(os, name)))
        # Not one of the calls that leave a gap: a file that it moved by mistake
        # is put back.
        patch.setattr(naming, "_renameat2", self.wrap("renameat2", naming._renameat2))
        patch.setattr(naming, "_syncfs", self.wrap("syncfs", naming._syncfs))

    def wrap(self, name: str, real: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            if self.changed:
                return real(*args, **kwargs)
            self.count += 1
            position = self.count
            if (position, "before") == self.target:
                removes = name in ("unlink", "rename") and Path(args[0]) == self.source
                self.in_the_gap = removes
                self.apply()
            try:
                return real(*args, **kwargs)
            finally:  # also after a call that was refused
                if (position, "after") == self.target:
                    self.apply()

        return call

    def apply(self) -> None:
        self.changed = True
        self.change(self.source)


@pytest.fixture(
    params=[
        "one filesystem",
        "two filesystems",
        "one filesystem, no hard links",
        "two filesystems, no hard links",
    ]
)
def downloads_root(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    if request.param.endswith("no hard links"):
        request.getfixturevalue("no_hard_links")
    if request.param.startswith("one filesystem"):
        return tmp_path
    root: Path = request.getfixturevalue("other_fs")
    return root


@pytest.fixture(params=["trash nearby", "trash on another disk"], autouse=True)
def trash(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    if request.param == "trash on another disk":
        # Where a mount without a usable trash of its own sends its files.
        far: Path = request.getfixturevalue("other_fs")
        home = tmp_path / "share" / "Trash"

        def elsewhere(path: Path, **_: object) -> Path:
            return far / "Trash" if path.is_relative_to(tmp_path) else home

        monkeypatch.setattr("ordo.trash.trash_root_for", elsewhere)


def every_moment(
    root: Path,
    downloads_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: Change,
    disposal: Disposal,
    *,
    existing: bytes | None,
) -> Iterator[tuple[str, Path, Path, MoveOutcome | None]]:
    for position in range(1, MAX_CALLS):
        # Before the first call the file has not been opened yet, so a change
        # there is simply what gets moved.
        for moment in ("after",) if position == 1 else ("before", "after"):
            downloads = downloads_root / f"{position}-{moment}" / "Downloads"
            documents = root / f"{position}-{moment}" / "Documents"
            downloads.mkdir(parents=True)
            documents.mkdir(parents=True)
            # A name of its own, so that every run finds the trash equally empty.
            source = downloads / f"scan-{position}-{moment}.pdf"
            source.write_bytes(OLD)
            if existing is not None:
                (documents / "scan.pdf").write_bytes(existing)

            calls = Calls(source, change, position, moment)
            outcome: MoveOutcome | None = None
            with monkeypatch.context() as patch:
                calls.install(patch)
                try:
                    outcome = safe_move(
                        source,
                        documents / "scan.pdf",
                        allowed_roots=[documents],
                        on_duplicate_disposal=disposal,
                        cross_fs_source_disposal=disposal,
                    )
                except OrdoError:
                    outcome = None
            if not calls.changed:
                assert position > 1, "the move was never interfered with"
                return
            if not calls.in_the_gap:
                yield f"{moment} call {position}", source, documents, outcome
    pytest.fail(f"the move still had not finished after {MAX_CALLS} calls")


@pytest.mark.parametrize(
    "scenario",
    [(change, disposal) for change in CHANGES for disposal in ("trash", "unlink")],
    ids=lambda scenario: f"{scenario[0].__name__}-{scenario[1]}",
)
@pytest.mark.parametrize("existing", [None, OLD, b"unrelated"], ids=["free", "duplicate", "taken"])
def test_what_the_other_program_wrote_is_still_there(
    tmp_path: Path,
    downloads_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    scenario: tuple[Change, Disposal],
    existing: bytes | None,
) -> None:
    change, disposal = scenario
    moments = every_moment(
        tmp_path, downloads_root, monkeypatch, change, disposal, existing=existing
    )
    for label, source, documents, outcome in moments:
        held = [path.read_bytes() for path in documents.iterdir()]
        new = NEW[: len(OLD)] if change is write_in_place_keeping_the_times else NEW
        # A write in place can also have gone through the hard link that the
        # move had just made, in which case it is at the destination.
        written_through = change in CHANGES[2:] and new in held
        assert written_through or source.read_bytes() == new, f"{label}: the new version is gone"

        if existing is not None:
            assert existing in held, f"{label}: a file that was already there is gone"
        assert not list(documents.glob(".ordo-tmp-*")), f"{label}: a temporary file was left"
        if outcome is not None and outcome.source_left:
            assert outcome.trash_path is None, label
            assert outcome.destination.read_bytes() in (OLD, new), label


# -- saying so --------------------------------------------------------------


def changing_when_flushed(
    patch: pytest.MonkeyPatch, *sources: Path, change: Change = replace
) -> None:
    """Change each source once the file has reached its destination directory."""
    real = os.fsync
    waiting = list(sources)

    def fsync(fd: int) -> None:
        real(fd)
        landed = Path(f"/proc/self/fd/{fd}").readlink()
        for source in [path for path in waiting if landed.is_dir() and landed != path.parent]:
            if any(entry.name.endswith(source.suffix) for entry in landed.iterdir()):
                waiting.remove(source)
                change(source)

    patch.setattr(os, "fsync", fsync)


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "Downloads" / "scan.pdf"
    documents = tmp_path / "Documents"
    source.parent.mkdir()
    documents.mkdir()
    source.write_bytes(OLD)
    return source, documents


def test_the_outcome_says_the_source_was_left(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, documents = folders
    changing_when_flushed(monkeypatch, source)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert source.read_bytes() == NEW
    assert outcome.destination.read_bytes() == OLD
    assert outcome.source_left


def test_a_source_somebody_else_removed_is_not_reported_as_left(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, documents = folders
    changing_when_flushed(monkeypatch, source, change=Path.unlink)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert outcome.destination.read_bytes() == OLD
    assert not outcome.source_left


def test_a_replaced_destination_keeps_the_source(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, documents = folders
    changing_when_flushed(
        monkeypatch, source, change=lambda _source: replace(documents / "scan.pdf")
    )

    with pytest.raises(FileSystemError, match="was left in place"):
        safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert source.read_bytes() == OLD
    assert (documents / "scan.pdf").read_bytes() == NEW


def test_a_copy_that_was_replaced_before_it_was_verified_is_not_removed(
    other_fs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = other_fs / "scan.pdf"
    source.write_bytes(OLD)
    changing_when_flushed(
        monkeypatch, source, change=lambda _source: replace(tmp_path / "scan.pdf")
    )

    with pytest.raises(FileSystemError, match="did not verify"):
        safe_move(source, tmp_path / "scan.pdf", allowed_roots=[tmp_path])

    assert source.read_bytes() == OLD
    assert (tmp_path / "scan.pdf").read_bytes() == NEW


def test_a_copy_within_one_device_is_checked_like_any_other(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two mounts of one filesystem share a device number but cannot be linked."""
    source, documents = folders

    def refuse(*_: object) -> None:
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr("ordo.safety.fsops._link_from_fd", refuse)
    changing_when_flushed(monkeypatch, source, change=write_in_place)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert source.read_bytes() == NEW
    assert outcome.destination.read_bytes() == OLD
    assert outcome.source_left


@pytest.mark.parametrize("root", ["one filesystem", "two filesystems"])
def test_a_filesystem_that_numbers_files_by_name_still_works(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root: str
) -> None:
    """On some network mounts, two links to one file show two inode numbers."""
    source = (
        tmp_path if root == "one filesystem" else request.getfixturevalue("other_fs")
    ) / "scan.pdf"
    source.write_bytes(OLD)
    documents = tmp_path / "Documents"
    documents.mkdir()
    real = os.stat

    def stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        info = real(path, *args, **kwargs)
        if path != "scan.pdf":
            return info
        fields = list(info)
        fields[1] += 1_000_000
        return os.stat_result(
            fields, {"st_mtime_ns": info.st_mtime_ns, "st_ctime_ns": info.st_ctime_ns}
        )

    monkeypatch.setattr(os, "stat", stat)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert outcome.destination.read_bytes() == OLD
    assert not outcome.source_left
    assert not source.exists()


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("change", [replace, write_in_place], ids=lambda change: change.__name__)
def test_finishing_an_interrupted_move_leaves_a_source_that_changes_meanwhile(
    other_fs: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    disposal: Disposal,
    change: Change,
) -> None:
    source, destination = other_fs / "scan.pdf", tmp_path / "scan.pdf"
    source.write_bytes(OLD)
    destination.write_bytes(OLD)
    real = os.lseek
    rewinds: list[int] = []

    def lseek(fd: int, position: int, how: int) -> int:
        # Hashing rewinds before it starts and again once it has read it all.
        if Path(f"/proc/self/fd/{fd}").readlink() == source:
            rewinds.append(fd)
            if len(rewinds) == 2:
                change(source)
        return real(fd, position, how)

    with Journal(tmp_path / "journal.sqlite3") as journal:
        digest, size = hash_file(source)
        row = journal.record(
            PlannedOperation(
                source_path=source,
                planned_path=destination,
                content_hash=digest,
                hash_algorithm=HASH_ALGORITHM,
                size_bytes=size,
                mtime_ns=source.stat().st_mtime_ns,
                category="nf",
                decided_by="rule",
                mode="auto",
            ),
            state="pending",
        )
        journal.mark_claimed(
            row.id,
            destination=destination,
            deduplicated=False,
            placed_inode=destination.stat().st_ino,
        )
        with monkeypatch.context() as patch:
            patch.setattr(os, "lseek", lseek)
            report = reconcile(journal, duplicate_disposal=disposal)

        assert source.read_bytes() == NEW
        assert destination.read_bytes() == OLD
        assert [result.left_at for result in report.completed] == [source]
        settled = journal.get(row.id)
        assert settled is not None
        assert (settled.state, settled.trash_path) == ("applied", None)


class TestCommands:
    @pytest.fixture
    def home(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        root = tmp_path / "home"
        (root / "Downloads").mkdir(parents=True)
        for name, value in {
            "HOME": root,
            "XDG_CONFIG_HOME": root / ".config",
            "XDG_DATA_HOME": root / "share",
            "ORDO_STATE_DIR": root / "share" / "ordo",
            # Wide enough for any path, as in `test_cli.py`.
            "COLUMNS": 10000,
        }.items():
            monkeypatch.setenv(name, str(value))
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
        self.ordo("init", "--yes")
        return root

    def ordo(self, *args: str) -> str:
        result = CliRunner().invoke(app, list(args))
        assert result.exit_code == 0, result.output
        return result.output

    def set_mode(self, home: Path, mode: str) -> None:
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        assert 'mode = "shadow"' in text
        config.write_text(text.replace('mode = "shadow"', f'mode = "{mode}"'), encoding="utf-8")

    @pytest.mark.parametrize("command", ["run", "scan", "review"])
    def test_every_command_that_moves_says_so(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, command: str
    ) -> None:
        source = home / "Downloads" / "foto.png"
        source.write_bytes(OLD)
        self.set_mode(home, "assisted" if command == "review" else "auto")
        if command == "review":
            self.ordo("scan", str(source.parent), "--apply")
        arguments = {
            "run": ("run", str(source)),
            "scan": ("scan", str(source.parent), "--apply"),
            "review": ("review", "--approve", "1"),
        }[command]

        with monkeypatch.context() as patch:
            changing_when_flushed(patch, source)
            output = self.ordo(*arguments)

        assert source.read_bytes() == NEW
        assert "~/Downloads/foto.png was changed by another program" in output

    def test_undo_says_so_too(self, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        source = home / "Downloads" / "foto.png"
        source.write_bytes(OLD)
        self.set_mode(home, "auto")
        self.ordo("run", str(source))
        [filed] = home.rglob("*.png")

        with monkeypatch.context() as patch:
            changing_when_flushed(patch, filed)
            output = self.ordo("undo", "--last")

        assert source.read_bytes() == OLD
        assert filed.read_bytes() == NEW
        assert "restored to ~/Downloads/foto.png" in output
        assert (
            f"there is still a file at ~/{filed.relative_to(home)}: "
            "it was changed by another program"
        ) in output
