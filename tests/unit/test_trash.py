"""Unit tests for the XDG trash implementation."""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from tests.conftest import TMPFS

from ordo.errors import TrashError
from ordo.safety.paths import numbered_variants, split_extension
from ordo.trash import read_trash_info, restore_from_trash, trash_file, trash_root_for


@pytest.fixture
def data_home(tmp_path: Path) -> Path:
    path = tmp_path / "xdg-data"
    path.mkdir()
    return path


@pytest.fixture
def downloads(tmp_path: Path) -> Path:
    path = tmp_path / "Downloads"
    path.mkdir()
    return path


def make_file(directory: Path, name: str, content: str = "conteudo") -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


class TestTrashFile:
    def test_moves_the_file_and_writes_the_info(self, downloads: Path, data_home: Path) -> None:
        source = make_file(downloads, "nota.pdf")
        entry = trash_file(source, data_home=data_home)

        assert not source.exists()
        assert entry.trashed_path.read_text(encoding="utf-8") == "conteudo"
        assert entry.trashed_path == data_home / "Trash" / "files" / "nota.pdf"
        assert entry.info_path == data_home / "Trash" / "info" / "nota.pdf.trashinfo"

        body = entry.info_path.read_text(encoding="utf-8")
        assert body.startswith("[Trash Info]\n")
        assert f"Path={source}\n" in body
        assert "DeletionDate=" in body

    def test_nothing_is_trashed_when_the_caller_cannot_note_it_first(
        self, downloads: Path, data_home: Path
    ) -> None:
        source = make_file(downloads, "nota.pdf")
        announced: list[Path] = []

        def refuse(path: Path) -> None:
            assert source.exists()
            announced.append(path)
            raise RuntimeError

        with pytest.raises(RuntimeError):
            trash_file(source, data_home=data_home, before_move=refuse)

        assert announced == [data_home / "Trash" / "files" / "nota.pdf"]
        assert source.exists()
        assert list((data_home / "Trash" / "info").iterdir()) == []

    def test_info_records_the_deletion_date_without_a_timezone(
        self, downloads: Path, data_home: Path
    ) -> None:
        source = make_file(downloads, "nota.pdf")
        moment = datetime(2026, 3, 14, 9, 5, 1).astimezone()
        entry = trash_file(source, data_home=data_home, now=moment)

        _, recorded = read_trash_info(entry.info_path)
        assert recorded == "2026-03-14T09:05:01"

    def test_percent_encodes_the_original_path(self, downloads: Path, data_home: Path) -> None:
        source = make_file(downloads, "nota fiscal ação.pdf")
        entry = trash_file(source, data_home=data_home)

        raw = entry.info_path.read_text(encoding="utf-8")
        assert "%20" in raw and "%C3%A7" in raw
        decoded, _ = read_trash_info(entry.info_path)
        assert decoded == str(source)

    def test_second_file_with_the_same_name_gets_a_suffix(
        self, downloads: Path, data_home: Path
    ) -> None:
        first = trash_file(make_file(downloads, "nota.pdf", "um"), data_home=data_home)
        second = trash_file(make_file(downloads, "nota.pdf", "dois"), data_home=data_home)

        assert first.trashed_path.name == "nota.pdf"
        assert second.trashed_path.name == "nota-2.pdf"
        assert first.trashed_path.read_text(encoding="utf-8") == "um"
        assert second.trashed_path.read_text(encoding="utf-8") == "dois"

    def test_orphaned_files_entry_does_not_get_overwritten(
        self, downloads: Path, data_home: Path
    ) -> None:
        # A file left in Trash/files by another tool, with no .trashinfo.
        orphan = data_home / "Trash" / "files" / "nota.pdf"
        orphan.parent.mkdir(parents=True)
        orphan.write_text("orfao", encoding="utf-8")

        entry = trash_file(make_file(downloads, "nota.pdf", "novo"), data_home=data_home)

        assert orphan.read_text(encoding="utf-8") == "orfao"
        assert entry.trashed_path.name == "nota-2.pdf"

    def test_compound_extension_is_kept_intact(self, downloads: Path, data_home: Path) -> None:
        trash_file(make_file(downloads, "backup.tar.gz"), data_home=data_home)
        entry = trash_file(make_file(downloads, "backup.tar.gz"), data_home=data_home)
        assert entry.trashed_path.name == "backup-2.tar.gz"

    def test_symlink_is_trashed_as_the_link_itself(
        self, downloads: Path, data_home: Path, tmp_path: Path
    ) -> None:
        target = make_file(tmp_path, "alvo.pdf")
        link = downloads / "atalho.pdf"
        link.symlink_to(target)

        entry = trash_file(link, data_home=data_home)

        assert entry.trashed_path.is_symlink()
        assert target.exists(), "trashing a symlink must not touch its target"

    def test_missing_file_raises(self, downloads: Path, data_home: Path) -> None:
        with pytest.raises(TrashError, match="does not exist"):
            trash_file(downloads / "inexistente.pdf", data_home=data_home)

    def test_relative_path_raises(self, data_home: Path) -> None:
        with pytest.raises(TrashError, match="absolute"):
            trash_file(Path("relativo.pdf"), data_home=data_home)


class TestRestore:
    def test_restores_to_the_original_location(self, downloads: Path, data_home: Path) -> None:
        source = make_file(downloads, "nota.pdf")
        entry = trash_file(source, data_home=data_home)

        restored = restore_from_trash(entry.trashed_path, destination=entry.original_path)

        assert restored == source
        assert source.read_text(encoding="utf-8") == "conteudo"
        assert not entry.info_path.exists()
        assert not entry.trashed_path.exists()

    def test_refuses_to_overwrite_on_restore(self, downloads: Path, data_home: Path) -> None:
        source = make_file(downloads, "nota.pdf")
        entry = trash_file(source, data_home=data_home)
        make_file(downloads, "nota.pdf", "outro arquivo")

        with pytest.raises(TrashError, match="already there"):
            restore_from_trash(entry.trashed_path, destination=entry.original_path)

        assert entry.trashed_path.exists(), "a refused restore must leave the trash untouched"

    def test_restores_to_an_explicit_destination(self, downloads: Path, data_home: Path) -> None:
        entry = trash_file(make_file(downloads, "nota.pdf"), data_home=data_home)
        elsewhere = downloads / "sub" / "outro-nome.pdf"

        assert restore_from_trash(entry.trashed_path, destination=elsewhere) == elsewhere
        assert elsewhere.read_text(encoding="utf-8") == "conteudo"


class TestTrashRootSelection:
    def test_same_filesystem_uses_the_home_trash(self, downloads: Path, data_home: Path) -> None:
        source = make_file(downloads, "nota.pdf")
        assert trash_root_for(source, data_home=data_home) == data_home / "Trash"

    def test_other_filesystem_uses_a_trash_on_that_mount(
        self, data_home: Path, other_fs: Path
    ) -> None:
        source = make_file(other_fs, "nota.pdf")
        root = trash_root_for(source, data_home=data_home)

        assert root != data_home / "Trash"
        assert root.name in {f".Trash-{os.getuid()}", str(os.getuid())}
        assert root.stat().st_dev == source.stat().st_dev

    def test_administrator_trash_is_used_when_it_is_a_sticky_directory(
        self, data_home: Path, other_fs: Path
    ) -> None:
        # $topdir/.Trash/$uid, the shared trash an administrator sets up.
        admin = TMPFS / ".Trash"
        admin.mkdir(mode=0o1777, exist_ok=True)
        admin.chmod(0o1777)
        try:
            source = make_file(other_fs, "nota.pdf")
            root = trash_root_for(source, data_home=data_home)
            assert root == admin / str(os.getuid())
        finally:
            shutil.rmtree(admin, ignore_errors=True)

    def test_administrator_trash_without_the_sticky_bit_is_refused(
        self, data_home: Path, other_fs: Path
    ) -> None:
        # Without the sticky bit another user could have planted it, and could
        # move or replace files other people trashed there.  The spec says to
        # ignore it; falling through to .Trash-$uid keeps the file safe.
        admin = TMPFS / ".Trash"
        admin.mkdir(mode=0o777, exist_ok=True)
        admin.chmod(0o777)
        try:
            source = make_file(other_fs, "nota.pdf")
            root = trash_root_for(source, data_home=data_home)
            assert root == TMPFS / f".Trash-{os.getuid()}"
        finally:
            shutil.rmtree(admin, ignore_errors=True)

    def test_administrator_trash_that_is_a_symlink_is_refused(
        self, data_home: Path, other_fs: Path
    ) -> None:
        admin = TMPFS / ".Trash"
        admin.symlink_to(other_fs, target_is_directory=True)
        try:
            source = make_file(other_fs, "nota.pdf")
            assert trash_root_for(source, data_home=data_home) == TMPFS / f".Trash-{os.getuid()}"
        finally:
            admin.unlink()

    def test_cross_filesystem_trashing_records_a_relative_path(
        self, data_home: Path, other_fs: Path
    ) -> None:
        source = make_file(other_fs, "nota.pdf")
        entry = trash_file(source, data_home=data_home)

        recorded, _ = read_trash_info(entry.info_path)
        assert not recorded.startswith("/"), "media trash records a topdir-relative path"
        assert recorded.endswith("nota.pdf")
        assert entry.trashed_path.read_text(encoding="utf-8") == "conteudo"


class TestNameHelpers:
    @pytest.mark.parametrize(
        ("filename", "expected"),
        [
            ("nota.pdf", ("nota", ".pdf")),
            ("backup.tar.gz", ("backup", ".tar.gz")),
            ("backup.tar.xz", ("backup", ".tar.xz")),
            ("sem-extensao", ("sem-extensao", "")),
            ("a.b.c", ("a.b", ".c")),
        ],
    )
    def test_split_extension(self, filename: str, expected: tuple[str, str]) -> None:
        assert split_extension(filename) == expected

    def test_numbered_variants_starts_with_the_original(self) -> None:
        variants = numbered_variants("nota.pdf")
        assert next(variants) == "nota.pdf"
        assert next(variants) == "nota-2.pdf"
        assert next(variants) == "nota-3.pdf"

    def test_numbered_variants_is_bounded(self) -> None:
        assert len(list(numbered_variants("nota.pdf", limit=3))) == 3
