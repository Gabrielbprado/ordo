"""`ordo undo` of a file that is in the trash.

The path of a file in the trash is free again once the trash is emptied, so the
file found there may be another one.  And a file that ordo moved to another disk
can come back from the trash while the copy it filed still exists somewhere.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.journal.store import Journal
from ordo.safety.forbidden import FORBIDDEN_PREFIXES

RIGHT = b"the file that ordo sent to the trash"
OTHER = b"another file with the same name"

CONFIG = """
version = 1
mode = "auto"

[safety]
cross_fs_source_disposal = "trash"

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


@pytest.fixture
def source(home: Path) -> Path:
    path = home / "Downloads" / "setup.deb"
    path.parent.mkdir()
    path.write_bytes(RIGHT)
    return path


@pytest.fixture
def trashed(home: Path) -> Path:
    """Where ordo puts it in the trash."""
    return home / "xdg-data-home" / "Trash" / "files" / "setup.deb"


@pytest.fixture
def duplicate(home: Path, source: Path, trashed: Path) -> Path:
    """The file that was already there, after ordo sent its duplicate to the trash."""
    kept = home / "software" / source.name
    kept.parent.mkdir()
    kept.write_bytes(RIGHT)
    run(home, source, kept.parent)
    assert trashed.read_bytes() == RIGHT
    return kept


@pytest.fixture
def filed(
    home: Path, source: Path, trashed: Path, other_fs: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """The copy on another disk, after ordo sent the source to the trash."""
    # That disk is under /dev, where ordo refuses to put anything.
    allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
    monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
    run(home, source, other_fs / "software")
    assert trashed.read_bytes() == RIGHT
    return other_fs / "software" / source.name


def run(home: Path, source: Path, software: Path) -> None:
    path = home / ".config" / "ordo" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(CONFIG.format(home=home, software=software), encoding="utf-8")
    ordo("run", str(source))
    assert not source.exists()


def ordo(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, f"`ordo {' '.join(args)}`:\n{result.output}"
    return result.output


def info_of(trashed: Path) -> Path:
    return trashed.parent.parent / "info" / f"{trashed.name}.trashinfo"


def replace_in_trash(trashed: Path) -> None:
    """Empty the trash, and send another file with the same name to it."""
    trashed.unlink()
    trashed.write_bytes(OTHER)
    info_of(trashed).write_text("[Trash Info]\nPath=/another/setup.deb\n", encoding="utf-8")


@pytest.mark.parametrize("last", [("--last",), ("--since", "1h")])
class TestAnotherFileInTheTrash:
    def test_does_not_come_back_as_the_duplicate(
        self, source: Path, duplicate: Path, trashed: Path, last: tuple[str, ...]
    ) -> None:
        self.refuses(source, trashed, last)
        assert duplicate.read_bytes() == RIGHT

    def test_does_not_come_back_as_the_source_of_a_move_between_disks(
        self, source: Path, filed: Path, trashed: Path, last: tuple[str, ...]
    ) -> None:
        filed.unlink()
        self.refuses(source, trashed, last)

    @staticmethod
    def refuses(source: Path, trashed: Path, last: tuple[str, ...]) -> None:
        replace_in_trash(trashed)
        info = info_of(trashed).read_bytes()

        said = ordo("undo", *last, code=1)

        assert "is not the file that ordo sent to the trash" in said
        assert str(trashed) in said
        assert list(source.parent.iterdir()) == []
        assert trashed.read_bytes() == OTHER
        assert info_of(trashed).read_bytes() == info


@pytest.mark.parametrize("what", ["link", "folder", "unreadable"])
def test_what_cannot_be_the_file_stays_in_the_trash(
    source: Path, duplicate: Path, trashed: Path, what: str
) -> None:
    if what == "unreadable":
        if os.getuid() == 0:
            pytest.skip("root can read everything")
        trashed.chmod(0)
    else:
        trashed.unlink()
        # A link to the very same content is still not the file.
        trashed.symlink_to(duplicate) if what == "link" else trashed.mkdir()
    before = trashed.lstat()

    said = ordo("undo", "--last", code=1)

    assert str(trashed) in said
    assert "Nothing was changed" in said
    reason = "Permission denied" if what == "unreadable" else "is not the file that ordo sent"
    assert reason in said
    assert list(source.parent.iterdir()) == []
    assert os.path.samestat(trashed.lstat(), before)
    assert info_of(trashed).exists()


def test_a_hash_of_another_kind_is_not_called_another_file(
    source: Path, duplicate: Path, trashed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As after installing or removing the optional `blake3`."""
    monkeypatch.setattr("ordo.pipeline.undo.HASH_ALGORITHM", "another")

    said = ordo("undo", "--last", code=1)

    assert f"cannot tell whether {trashed} is the file" in said
    assert trashed.read_bytes() == RIGHT
    assert not source.exists()


@pytest.mark.parametrize("last", [("--last",), ("--since", "1h")])
def test_undo_says_that_there_may_be_another_copy(
    source: Path, filed: Path, trashed: Path, last: tuple[str, ...]
) -> None:
    moved = filed.with_name("moved by hand.deb")
    filed.rename(moved)

    said = ordo("undo", *last)

    assert "restored to ~/Downloads/setup.deb" in said
    assert f"came from the trash, because it was no longer at {filed}." in said
    assert "There may be another copy" in said
    assert source.read_bytes() == RIGHT
    assert moved.read_bytes() == RIGHT
    assert not trashed.exists()


def test_undoing_a_duplicate_says_only_that_it_is_back(
    home: Path, source: Path, duplicate: Path
) -> None:
    said = ordo("undo", "--last")

    assert "restored to ~/Downloads/setup.deb" in said
    assert "came from the trash" not in said
    assert source.read_bytes() == RIGHT
    assert duplicate.read_bytes() == RIGHT
    with Journal(home / "state" / "journal.sqlite3") as journal:
        assert journal.recent(limit=1)[0].state == "undone"
