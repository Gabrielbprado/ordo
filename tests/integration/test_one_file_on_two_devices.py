"""One file that the system shows as two.

An overlay or an `sshfs` mount shows the files of another folder under a device
number of its own.  A file there looks like a second copy, and removing "the
repeated one" removes both.  So ordo leaves such a file where it is, or puts it
back, and says why.  With a real second copy on another device it uses the
trash, says so, and `ordo undo` brings the file back.

The mount is real in one test, which needs a system that lets a user make one.
The others give the same answers as such a mount, or have a real second copy on
a real second device.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.config.models import Category, Config, SafetyConfig, Triage
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.executor import execute
from ordo.safety import fsops
from ordo.safety.forbidden import FORBIDDEN_PREFIXES
from ordo.safety.fsops import HASH_ALGORITHM, hash_file
from ordo.safety.mounts import is_same_folder
from ordo.trash import TrashEntry, trash_file

CONTENT = b"an invented package"

#: The module.  Its package has a function of the same name.
RECONCILE = import_module("ordo.journal.reconcile")

INSTEAD = "went to the trash instead of being deleted"


class OnAnotherDevice:
    """The `stat` of a file, with the device number of a mount that shows it."""

    def __init__(self, real: os.stat_result) -> None:
        self._real = real
        self.st_dev = real.st_dev + 1

    def __getattr__(self, name: str) -> object:
        return getattr(self._real, name)


def planned(source: Path, destination: Path) -> PlannedOperation:
    digest, size = hash_file(source)
    return PlannedOperation(
        source_path=source,
        planned_path=destination,
        content_hash=digest,
        hash_algorithm=HASH_ALGORITHM,
        size_bytes=size,
        mtime_ns=source.stat().st_mtime_ns,
        category="software",
        decided_by="rule",
        mode="auto",
    )


def interrupted(journal: Journal, source: Path, destination: Path) -> None:
    """The record of a run that stopped just before it linked `source`."""
    row = journal.record(planned(source, destination), state="pending")
    journal.mark_claimed(
        row.id,
        destination=destination,
        deduplicated=False,
        placed_inode=source.stat().st_ino,
    )


def move(journal: Journal, source: Path, destination: Path, disposal: str) -> None:
    config = Config(
        mode="auto",
        categories=(Category(slug="software", label="S", destination=destination.parent),),
        triage=Triage(destination=destination.parent / "Triage"),
        safety=SafetyConfig.model_validate({"duplicate_disposal": disposal}),
    )
    result = execute(planned(source, destination), journal=journal, config=config)
    assert not result.moved
    assert not result.deduplicated
    assert result.error


def recover(journal: Journal, source: Path, destination: Path, disposal: str) -> None:
    interrupted(journal, source, destination)
    report = reconcile(journal, duplicate_disposal=disposal)
    assert [result.noteworthy for result in report.rolled_back] == [True]


def recover_from_the_trash(
    journal: Journal, source: Path, destination: Path, disposal: str
) -> None:
    """After a run that stopped with the source in the trash and nothing checked."""
    destination.read_bytes()  # so that the system remembers the file
    row = journal.record(planned(source, destination), state="pending")
    trash_file(
        source,
        before_move=lambda trashed: journal.mark_claimed(
            row.id, destination=destination, deduplicated=True, trash_path=trashed
        ),
    )
    report = reconcile(journal, duplicate_disposal=disposal)
    assert [result.noteworthy for result in report.rolled_back] == [True]


def another_file_came(journal: Journal, source: Path, destination: Path, disposal: str) -> None:
    """As above, and then something else was saved under the name that got free."""
    destination.read_bytes()
    row = journal.record(planned(source, destination), state="pending")
    trashed = trash_file(
        source,
        before_move=lambda trashed: journal.mark_claimed(
            row.id, destination=destination, deduplicated=True, trash_path=trashed
        ),
    ).trashed_path
    source.write_bytes(b"somebody else's")
    report = reconcile(journal, duplicate_disposal=disposal)
    assert not report.completed
    only = f"the only copy ordo knows of is in the trash, at {trashed}"
    assert [only in result.detail for result in report.unresolved] == [True]
    assert source.read_bytes() == b"somebody else's"
    trashed.replace(source)  # so that the test ends as the others do


def assert_nothing_happened(journal: Journal, source: Path) -> None:
    assert source.read_bytes() == CONTENT
    record = journal.recent(limit=1)[0]
    assert record.state == "failed"
    assert str(source) in (record.error or "")
    assert record.trash_path is None


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "Downloads" / "setup.deb"
    path.parent.mkdir()
    path.write_bytes(CONTENT)
    return path


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("shows_new_names", [True, False])
@pytest.mark.parametrize("remove", [move, recover, recover_from_the_trash])
def test_the_only_copy_stays(
    *,
    tmp_path: Path,
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
    remove: Callable[[Journal, Path, Path, str], None],
    shows_new_names: bool,
    disposal: str,
) -> None:
    """The destination is the folder of the source, seen through a mount.

    Some mounts remember what is in a folder and do not show a new file.  Those
    are found out only once the source is in the trash.
    """
    view = tmp_path / "software"
    view.symlink_to(source.parent)
    entry, holds = fsops._existing_entry, RECONCILE._holds_content

    def existing_entry(name: str, dir_fd: int | None) -> object:
        found = entry(name, dir_fd)
        return found and OnAnotherDevice(found)

    def holds_content(record: OperationRecord, path: Path) -> object:
        found = holds(record, path)
        return found and OnAnotherDevice(found)

    monkeypatch.setattr(fsops, "_existing_entry", existing_entry)
    monkeypatch.setattr(RECONCILE, "_holds_content", holds_content)
    if not shows_new_names:
        monkeypatch.setattr(fsops, "is_same_folder", lambda folder, other: False)

    with Journal(tmp_path / "journal.sqlite3") as journal:
        remove(journal, source, view / source.name, disposal)
        assert_nothing_happened(journal, source)
        if shows_new_names and remove is not recover_from_the_trash:
            # Known beforehand, so the file did not have to go and come back.
            assert "was left in place" in (journal.recent(limit=1)[0].error or "")


#: Exits with 77 if there can be no mount here, and prints nothing then.
UNDER_AN_OVERLAY = """
import subprocess, sys
from pathlib import Path
sys.path[:0] = sys.argv[5:]
source, view, journal_path = map(Path, sys.argv[1:4])
options = f"lowerdir={source.parent}:{source.parent.parent / 'empty'}"
if subprocess.run(["mount", "-t", "overlay", "overlay", "-o", options, view]).returncode:
    sys.exit(77)
seen, real = (view / source.name).stat(), source.stat()
assert seen.st_dev != real.st_dev, "the mount does not have a device number of its own"
from ordo.journal.store import Journal
from tests.integration import test_one_file_on_two_devices as tests
with Journal(journal_path) as journal:
    getattr(tests, REMOVE)(journal, source, view / source.name, sys.argv[4])
"""


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize(
    "remove", ["move", "recover", "recover_from_the_trash", "another_file_came"]
)
def test_the_only_copy_stays_under_a_real_overlay(
    tmp_path: Path, source: Path, remove: str, disposal: str
) -> None:
    unshare = shutil.which("unshare")
    if unshare is None:
        pytest.skip("no `unshare`")
    enter = [unshare, "--user", "--map-root-user", "--mount"]
    if subprocess.run([*enter, "true"], capture_output=True, check=False).returncode:
        pytest.skip("a user cannot mount anything here")
    view, journal_path = tmp_path / "software", tmp_path / "journal.sqlite3"
    view.mkdir()
    (tmp_path / "empty").mkdir()

    done = subprocess.run(
        [
            *enter,
            sys.executable,
            "-c",
            UNDER_AN_OVERLAY.replace("REMOVE", repr(remove)),
            str(source),
            str(view),
            str(journal_path),
            disposal,
            *sys.path,
            str(Path(__file__).parents[2]),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if done.returncode == 77:
        pytest.skip(f"no overlay here: {done.stderr.strip()}")
    assert done.returncode == 0, done.stderr
    with Journal(journal_path) as journal:
        assert_nothing_happened(journal, source)


class TestIsSameFolder:
    def test_one_device_needs_no_file(self, tmp_path: Path) -> None:
        folder, other = tmp_path / "folder", tmp_path / "other"
        folder.mkdir()
        other.mkdir()
        (tmp_path / "again").symlink_to(folder)
        folder.chmod(0o500)

        assert is_same_folder(folder, tmp_path / "again")
        assert not is_same_folder(folder, other)

    def test_a_folder_that_is_shown_on_another_device(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        folder, view = tmp_path / "folder", tmp_path / "view"
        folder.mkdir()
        view.symlink_to(folder)
        real = Path.stat

        def stat(path: Path, **options: bool) -> object:
            info = real(path, **options)
            return OnAnotherDevice(info) if path == view else info

        with monkeypatch.context() as patch:
            patch.setattr(Path, "stat", stat)
            assert is_same_folder(folder, view)
        assert list(folder.iterdir()) == []

    def test_another_device_is_asked_and_nothing_stays_there(
        self, tmp_path: Path, other_fs: Path
    ) -> None:
        assert not is_same_folder(tmp_path, other_fs)
        assert list(tmp_path.iterdir()) == []
        assert list(other_fs.iterdir()) == []


CONFIG = """
version = 1
mode = "{mode}"

[safety]
duplicate_disposal = "{disposal}"

[naming]
rename = false

[triage]
destination = "{home}/Triage"

[[watch]]
path = "{home}/Downloads"

[[categories]]
slug = "software"
label = "Software"
destination = "{software}"

[[rules]]
name = "software"
category = "software"
extensions = ["deb"]
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


def configure(home: Path, software: Path, *, mode: str = "auto", disposal: str = "unlink") -> None:
    path = home / ".config" / "ordo" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        CONFIG.format(home=home, software=software, mode=mode, disposal=disposal), encoding="utf-8"
    )


def ordo(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, f"`ordo {' '.join(args)}`:\n{result.output}"
    return result.output


def by_run(home: Path, source: Path, code: int = 0) -> str:
    return ordo("run", str(source), code=code)


def by_scan(home: Path, source: Path, code: int = 0) -> str:
    return ordo("scan", str(source.parent), "--apply", code=code)


def by_review(home: Path, source: Path, code: int = 0) -> str:
    ordo("scan", str(source.parent), "--apply")
    return ordo("review", "--approve", "1", code=code)


def by_doctor(home: Path, source: Path, code: int = 0) -> str:
    """After a run that stopped with the copy in place and the source still there."""
    copy = next((home / "copies").resolve().iterdir())
    with Journal(home / "state" / "journal.sqlite3") as journal:
        row = journal.record(planned(source, copy), state="pending")
        journal.mark_claimed(
            row.id, destination=copy, deduplicated=False, placed_inode=copy.stat().st_ino
        )
    return ordo("doctor", code=code)


Remove = Callable[..., str]


class ARealSecondCopy:
    @pytest.fixture
    def far(self, other_fs: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
        """The destination, on another device, with the same file in it."""
        # That device is under /dev, where ordo refuses to put anything.
        allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
        monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
        yield self.with_a_copy(other_fs / "software")

    @pytest.fixture
    def near(self, tmp_path: Path) -> Path:
        return self.with_a_copy(tmp_path / "software")

    @staticmethod
    def with_a_copy(folder: Path) -> Path:
        folder.mkdir()
        (folder / "setup.deb").write_bytes(CONTENT)
        return folder

    @staticmethod
    def prepare(home: Path, folder: Path, remove: Remove, disposal: str) -> None:
        configure(
            home, folder, mode="assisted" if remove is by_review else "auto", disposal=disposal
        )
        (home / "copies").symlink_to(folder)


class TestARealSecondCopy(ARealSecondCopy):
    @pytest.mark.parametrize("remove", [by_run, by_scan, by_review, by_doctor])
    def test_on_another_device_goes_to_the_trash_and_says_so(
        self, home: Path, source: Path, far: Path, remove: Remove
    ) -> None:
        self.prepare(home, far, remove, "unlink")

        said = remove(home, source)

        assert "instead of being deleted" in said
        assert "nother device" in said
        assert not source.exists()
        assert (far / "setup.deb").read_bytes() == CONTENT

        ordo("undo", "--last")
        assert source.read_bytes() == CONTENT

    @pytest.mark.parametrize("remove", [by_run, by_scan, by_review, by_doctor])
    def test_the_trash_that_was_asked_for_needs_no_words(
        self, home: Path, source: Path, far: Path, remove: Remove
    ) -> None:
        self.prepare(home, far, remove, "trash")

        said = remove(home, source)

        assert not source.exists()
        assert "instead of being deleted" not in said

    @pytest.mark.parametrize("remove", [by_run, by_scan, by_review, by_doctor])
    def test_on_the_same_device_it_is_deleted(
        self, home: Path, source: Path, near: Path, remove: Remove
    ) -> None:
        self.prepare(home, near, remove, "unlink")

        said = remove(home, source)

        assert "instead of being deleted" not in said
        assert not source.exists()
        assert not (home / "xdg-data-home" / "Trash").exists()
        assert (near / "setup.deb").read_bytes() == CONTENT

    @pytest.mark.parametrize("remove", [by_run, by_scan, by_review, by_doctor])
    def test_without_a_trash_the_file_stays_and_the_reason_is_told(
        self, home: Path, source: Path, far: Path, remove: Remove
    ) -> None:
        self.prepare(home, far, remove, "unlink")
        (home / "xdg-data-home").write_text("not a folder", encoding="utf-8")

        said = remove(home, source, code=1)

        assert "trash" in said
        assert "Not a directory" in said
        assert source.read_bytes() == CONTENT
        assert (far / "setup.deb").read_bytes() == CONTENT


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("remove", [by_run, by_scan, by_review, by_doctor])
class TestACopyThatGoesWithTheSource(ARealSecondCopy):
    """What looked like a second copy is gone once the source is in the trash."""

    @staticmethod
    def after_trashing(monkeypatch: pytest.MonkeyPatch, then: Callable[[Path], object]) -> None:
        def trash(path: Path, **kwargs: Any) -> TrashEntry:
            entry = trash_file(path, **kwargs)
            then(path)
            return entry

        monkeypatch.setattr(fsops, "trash_file", trash)
        monkeypatch.setattr(RECONCILE, "trash_file", trash)

    def test_the_file_comes_back_and_the_reason_is_told(
        self,
        *,
        home: Path,
        source: Path,
        far: Path,
        monkeypatch: pytest.MonkeyPatch,
        remove: Remove,
        disposal: str,
    ) -> None:
        self.prepare(home, far, remove, disposal)
        self.after_trashing(monkeypatch, lambda path: (far / path.name).unlink())

        said = remove(home, source, code=0 if remove is by_doctor else 1)

        assert "so ordo put the file back" in said
        assert "de-duplicated" not in said
        assert "1 moved" not in said
        assert source.read_bytes() == CONTENT
        assert list((home / "xdg-data-home" / "Trash" / "files").iterdir()) == []
        assert "nothing to undo" in ordo("undo", "--last")

    def test_if_it_cannot_come_back_the_place_in_the_trash_is_told(
        self,
        *,
        home: Path,
        source: Path,
        far: Path,
        monkeypatch: pytest.MonkeyPatch,
        remove: Remove,
        disposal: str,
    ) -> None:
        def another_file_comes(path: Path) -> None:
            (far / path.name).unlink()
            path.write_bytes(b"somebody else's")

        self.prepare(home, far, remove, disposal)
        self.after_trashing(monkeypatch, another_file_comes)

        said = remove(home, source, code=1)

        trashed = home / "xdg-data-home" / "Trash" / "files" / source.name
        assert f"the only copy ordo knows of is in the trash, at {trashed}" in said
        assert trashed.read_bytes() == CONTENT
        assert source.read_bytes() == b"somebody else's"


def test_a_copy_of_what_ordo_has_just_moved_is_deleted(home: Path, source: Path) -> None:
    """On one device nothing changes, also when the first copy is ordo's own."""
    configure(home, home / "software")
    again = home / "Downloads" / "again" / source.name
    again.parent.mkdir()
    again.write_bytes(CONTENT)

    ordo("run", str(source))
    said = ordo("run", str(again))

    assert INSTEAD not in said
    assert not source.exists()
    assert not again.exists()
    assert not (home / "xdg-data-home" / "Trash").exists()
    assert (home / "software" / source.name).read_bytes() == CONTENT
