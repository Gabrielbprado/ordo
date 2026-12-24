"""Who can read what ordo remembers.

Every test sets the umask itself.  The one the suite happens to run under would
otherwise decide whether these mean anything.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from ordo.config.defaults import default_state_dir
from ordo.errors import JournalError
from ordo.journal import Journal
from ordo.privacy.consent import ConsentTerms, consent_path, store_consent
from ordo.state import prepare_state_dir

TERMS = ConsentTerms(
    provider="remote", host="https://api.example.com/v1", model="m", max_excerpt_chars=4000
)

UMASKS = [0o000, 0o022, 0o027, 0o077, 0o777]

DATABASE_FILES = ("journal.sqlite3", "journal.sqlite3-wal", "journal.sqlite3-shm")


@pytest.fixture(autouse=True)
def usual_umask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The umask of most distributions, and a data folder of the test's own."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    before = os.umask(0o022)
    yield
    os.umask(before)


def mode_of(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def modes_in(folder: Path) -> dict[str, int]:
    return {path.name: mode_of(path) for path in folder.iterdir()}


def older_installation(folder: Path) -> sqlite3.Connection:
    """A journal as an earlier version left it, open so that all three files exist."""
    folder.mkdir(parents=True)
    folder.chmod(0o755)
    Journal(folder / "journal.sqlite3").close()
    connection = sqlite3.connect(folder / "journal.sqlite3", isolation_level=None)
    connection.execute("CREATE TABLE somebody_wrote (this)")
    for name in DATABASE_FILES:
        (folder / name).chmod(0o644)
    return connection


class TestNewInstallation:
    @pytest.mark.parametrize("umask", UMASKS)
    def test_only_the_owner_can_read_it_whatever_the_umask(
        self, tmp_path: Path, umask: int
    ) -> None:
        folder = tmp_path / "state"
        os.umask(umask)
        with Journal(folder / "journal.sqlite3") as journal:
            with journal.transaction() as cursor:
                cursor.execute("CREATE TABLE something (written)")
            assert mode_of(folder) == 0o700
            assert modes_in(folder) == dict.fromkeys(DATABASE_FILES, 0o600)

    def test_the_folders_above_it_are_left_to_the_umask(self, tmp_path: Path) -> None:
        with Journal(tmp_path / "data" / "ordo" / "journal.sqlite3"):
            assert mode_of(tmp_path / "data") == 0o755
            assert mode_of(tmp_path / "data" / "ordo") == 0o700

    @pytest.mark.parametrize("umask", UMASKS)
    def test_agreeing_before_the_first_run_creates_the_same_folder(
        self, tmp_path: Path, umask: int
    ) -> None:
        folder = tmp_path / "state"
        os.umask(umask)
        store_consent(folder, TERMS)
        assert mode_of(folder) == 0o700
        assert mode_of(consent_path(folder)) == 0o600


class TestExistingInstallation:
    def test_opening_it_makes_it_private(self, tmp_path: Path) -> None:
        folder = default_state_dir()
        assert folder.is_relative_to(tmp_path)
        other = older_installation(folder)
        with Journal(folder / "journal.sqlite3") as journal:
            assert mode_of(folder) == 0o700
            assert modes_in(folder) == dict.fromkeys(DATABASE_FILES, 0o600)
            assert list(journal.recent()) == []
        other.close()

    def test_a_database_that_is_already_open_keeps_its_lock(self, tmp_path: Path) -> None:
        """Opening and closing a file to change it would let another process write."""
        folder = tmp_path / "state"
        first = older_installation(folder)
        first.execute("BEGIN IMMEDIATE")
        Journal(folder / "journal.sqlite3").close()
        another_process = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sqlite3, sys\n"
                "sqlite3.connect(sys.argv[1], timeout=0).execute('BEGIN IMMEDIATE')",
                str(folder / "journal.sqlite3"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert "database is locked" in another_process.stderr
        first.execute("COMMIT")
        first.close()

    def test_a_linked_database_is_made_private_where_it_really_is(self, tmp_path: Path) -> None:
        elsewhere = tmp_path / "elsewhere"
        other = older_installation(elsewhere)
        folder = tmp_path / "state"
        folder.mkdir()
        (folder / "journal.sqlite3").symlink_to(elsewhere / "journal.sqlite3")
        with Journal(folder / "journal.sqlite3"):
            assert modes_in(elsewhere) == dict.fromkeys(DATABASE_FILES, 0o600)
        assert mode_of(elsewhere) == 0o755
        other.close()

    def test_the_owner_keeps_what_the_owner_had(self, tmp_path: Path) -> None:
        folder = default_state_dir()
        folder.mkdir(parents=True)
        folder.chmod(0o555)
        prepare_state_dir(folder)
        assert mode_of(folder) == 0o500
        folder.chmod(0o700)
        assert folder.is_relative_to(tmp_path)


class TestFolderThePersonChose:
    @pytest.mark.parametrize("mode", [0o755, 0o775, 0o1777])
    def test_its_permissions_stay_and_the_files_are_private(
        self, tmp_path: Path, mode: int
    ) -> None:
        folder = tmp_path / "shared"
        folder.mkdir()
        folder.chmod(mode)
        (folder / "notes.txt").write_text("not ordo's")
        with Journal(folder / "journal.sqlite3"):
            store_consent(folder, TERMS)
            assert mode_of(folder) == mode
            assert modes_in(folder) == {
                "notes.txt": 0o644,
                "consent.json": 0o600,
                **dict.fromkeys(DATABASE_FILES, 0o600),
            }

    def test_a_link_at_the_default_place_leads_to_one_too(self, tmp_path: Path) -> None:
        folder = tmp_path / "synced"
        folder.mkdir()
        default_state_dir().parent.mkdir(parents=True)
        default_state_dir().symlink_to(folder)
        with Journal(default_state_dir() / "journal.sqlite3"):
            assert mode_of(folder) == 0o755
            assert modes_in(folder) == dict.fromkeys(DATABASE_FILES, 0o600)


class TestWhatCannotBeChanged:
    def test_a_filesystem_without_permissions_still_opens(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(*_: object, **__: object) -> None:
            raise PermissionError(1, "Operation not permitted")

        older_installation(default_state_dir()).close()
        monkeypatch.setattr(Path, "chmod", refuse)
        monkeypatch.setattr(os, "fchmod", refuse)
        with Journal(default_state_dir() / "journal.sqlite3") as journal:
            assert list(journal.recent()) == []
        with Journal(tmp_path / "new" / "journal.sqlite3") as journal:
            assert list(journal.recent()) == []

    def test_a_file_where_the_folder_should_be_is_still_an_error(self, tmp_path: Path) -> None:
        (tmp_path / "state").write_text("in the way")
        with pytest.raises(JournalError, match="cannot open the journal"):
            Journal(tmp_path / "state" / "journal.sqlite3")

    def test_a_database_that_cannot_be_opened_is_reported_as_before(self, tmp_path: Path) -> None:
        folder = tmp_path / "state" / "journal.sqlite3"
        folder.mkdir(parents=True)
        with pytest.raises(JournalError, match="cannot open the journal"):
            Journal(folder)
        assert mode_of(folder) == 0o755
