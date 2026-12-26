"""Unit tests for the XDG trash implementation."""

from __future__ import annotations

import errno
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from ordo import trash
from ordo.errors import TrashError
from ordo.safety import naming
from ordo.safety.paths import numbered_variants, split_extension
from ordo.trash import (
    info_path_for,
    read_trash_info,
    restore_from_trash,
    trash_file,
    trash_root_for,
)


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

    def test_a_trash_that_cannot_be_made_is_a_reason(
        self, downloads: Path, data_home: Path
    ) -> None:
        source = make_file(downloads, "nota.pdf")
        (data_home / "Trash").write_text("not a folder", encoding="utf-8")

        with pytest.raises(TrashError, match=r"cannot trash .*Not a directory"):
            trash_file(source, data_home=data_home)

        assert source.exists()

    def test_a_full_disk_is_a_reason_and_leaves_nothing_behind(
        self, downloads: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = make_file(downloads, "nota.pdf")

        def full(*_: object, **__: object) -> None:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        monkeypatch.setattr(Path, "write_text", full)
        with pytest.raises(TrashError, match="No space left"):
            trash_file(source, data_home=data_home)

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


class Flushes:
    """Every flush, with the inode and the size it had then, up to a removal."""

    def __init__(self, patch: pytest.MonkeyPatch, original: Path, *, failing: int = 0) -> None:
        self.seen: list[tuple[str, int, int]] = []
        self.before_the_removal: list[tuple[str, int, int]] | None = None
        self._original = original
        self._failing = failing
        unlink = Path.unlink

        def watched(path: Path, missing_ok: bool = False) -> None:
            if path == original:
                self.before_the_removal = list(self.seen)
            unlink(path, missing_ok=missing_ok)

        patch.setattr(Path, "unlink", watched)
        patch.setattr(os, "fsync", lambda fd: self._flush("fsync", fd))
        patch.setattr(naming, "_syncfs", lambda fd: self._flush("syncfs", fd))

    def _flush(self, call: str, fd: int) -> None:
        assert self._original.exists()
        info = os.fstat(fd)
        self.seen.append((call, info.st_ino, info.st_size))
        if len(self.seen) == self._failing:
            raise OSError(errno.EIO, os.strerror(errno.EIO))


def flushed(call: str, path: Path) -> tuple[str, int, int]:
    info = path.stat()
    return call, info.st_ino, info.st_size


class TestTrashOnAnotherDisk:
    """A copy, so the original must not go before the copy would survive a power cut."""

    @pytest.fixture
    def source(
        self, downloads: Path, other_fs: Path, monkeypatch: pytest.MonkeyPatch, data_home: Path
    ) -> Path:
        # What a mount without a usable trash of its own gets.
        monkeypatch.setattr(trash, "trash_root_for", lambda *_, **__: data_home / "Trash")
        source = make_file(other_fs, "nota.pdf")
        source.chmod(0o640)
        os.utime(source, (1_700_000_000, 1_700_000_000))
        return source

    @pytest.fixture(params=["hard links", "no hard links"])
    def links(self, request: pytest.FixtureRequest) -> bool:
        if request.param == "no hard links":
            request.getfixturevalue("no_hard_links")
        return bool(request.param == "hard links")

    def test_everything_is_on_the_disk_before_the_original_goes(
        self, source: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch, links: bool
    ) -> None:
        flushes = Flushes(monkeypatch, source)
        entry = trash_file(source, data_home=data_home)

        files, info = entry.trashed_path.parent, entry.info_path.parent
        assert flushes.before_the_removal is not None
        assert flushes.before_the_removal[:2] == [
            flushed("fsync", entry.trashed_path),
            flushed("fsync", entry.info_path),
        ]
        calls = {(call, inode) for call, inode, _ in flushes.before_the_removal[2:]}
        expected = {("fsync", files.stat().st_ino), ("fsync", info.stat().st_ino)}
        assert calls == expected | (set() if links else {("syncfs", files.stat().st_ino)})

        assert not source.exists()
        assert entry.trashed_path.read_text(encoding="utf-8") == "conteudo"
        assert entry.trashed_path.stat().st_mode & 0o777 == 0o640
        assert entry.trashed_path.stat().st_mtime == 1_700_000_000
        assert list(files.iterdir()) == [entry.trashed_path]

    @pytest.mark.parametrize("failing", range(1, 6))
    def test_a_flush_that_fails_leaves_the_original_and_no_copy(
        self,
        source: Path,
        data_home: Path,
        monkeypatch: pytest.MonkeyPatch,
        no_hard_links: None,
        failing: int,
    ) -> None:
        flushes = Flushes(monkeypatch, source, failing=failing)
        with pytest.raises(TrashError, match=r"cannot trash .*Input/output error"):
            trash_file(source, data_home=data_home)

        assert len(flushes.seen) == failing
        assert source.read_text(encoding="utf-8") == "conteudo"
        assert [path for path in data_home.rglob("*") if not path.is_dir()] == []

    @pytest.mark.parametrize("code", [errno.EACCES, errno.EIO])
    def test_a_file_that_cannot_be_removed_leaves_no_copy_unsaid(
        self, source: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch, code: int
    ) -> None:
        real = Path.unlink

        def unlink(path: Path, missing_ok: bool = False) -> None:
            if path == source:
                raise OSError(code, os.strerror(code), str(path))
            real(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
        with pytest.raises(TrashError, match=f"cannot trash .*{os.strerror(code)}") as refused:
            trash_file(source, data_home=data_home)

        assert source.read_text(encoding="utf-8") == "conteudo"
        copies = [path for path in data_home.rglob("*") if not path.is_dir()]
        if code == errno.EACCES:
            assert copies == []
        else:
            # The disk may be failing, so the copy may be the better one.
            [copy] = copies
            assert copy.read_text(encoding="utf-8") == "conteudo"
            assert f"there is a copy of it at {copy}" in str(refused.value)

    def test_a_symlink_is_copied_as_a_symlink(
        self, source: Path, data_home: Path, links: bool
    ) -> None:
        source.unlink()
        source.symlink_to("alvo.pdf")

        entry = trash_file(source, data_home=data_home)

        assert entry.trashed_path.readlink() == Path("alvo.pdf")
        assert not source.is_symlink()

    def test_a_file_that_took_the_name_in_the_trash_is_kept(
        self, source: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch, links: bool
    ) -> None:
        taken = data_home / "Trash" / "files" / "nota.pdf"
        copy = shutil.copyfileobj

        def trash_another(reader: Any, writer: Any) -> None:
            copy(reader, writer)
            taken.write_text("outro", encoding="utf-8")

        monkeypatch.setattr("shutil.copyfileobj", trash_another)
        with pytest.raises(TrashError, match="File exists"):
            trash_file(source, data_home=data_home)

        assert source.read_text(encoding="utf-8") == "conteudo"
        assert taken.read_text(encoding="utf-8") == "outro"
        assert list(taken.parent.iterdir()) == [taken]

    def test_restoring_waits_for_the_disk_too(
        self,
        source: Path,
        data_home: Path,
        monkeypatch: pytest.MonkeyPatch,
        links: bool,
    ) -> None:
        destination = source.with_name("de volta.pdf")
        trashed = trash_file(source, data_home=data_home).trashed_path
        flushes = Flushes(monkeypatch, trashed)

        restored = restore_from_trash(trashed, destination=destination)

        folder = destination.parent.stat().st_ino
        assert flushes.before_the_removal is not None
        assert flushes.before_the_removal[0] == flushed("fsync", restored)
        assert [(call, inode) for call, inode, _ in flushes.before_the_removal[1:]] == (
            [("fsync", folder)] if links else [("fsync", folder), ("syncfs", folder)]
        )
        assert not trashed.exists()

    def test_on_the_same_disk_it_is_only_renamed(
        self, downloads: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = make_file(downloads, "nota.pdf")
        inode = source.stat().st_ino
        flushes = Flushes(monkeypatch, source)

        entry = trash_file(source, data_home=data_home)

        assert entry.trashed_path.stat().st_ino == inode
        assert flushes.seen == []


class TestRestoreKeepsWhatIsThere:
    """Whichever way the file comes back, it only ever takes a free name."""

    @pytest.fixture(params=["same filesystem", "another filesystem"])
    def trashed(self, request: pytest.FixtureRequest, tmp_path: Path, other_fs: Path) -> Path:
        root = (tmp_path if request.param == "same filesystem" else other_fs) / "Trash"
        (root / "files").mkdir(parents=True)
        (root / "info").mkdir()
        (root / "info" / "nota.pdf.trashinfo").write_text("[Trash Info]\n", encoding="utf-8")
        path = make_file(root / "files", "nota.pdf", "antigo")
        path.chmod(0o640)
        os.utime(path, (1_700_000_000, 1_700_000_000))
        return path

    @pytest.fixture(params=["hard links", "no hard links"])
    def _links(self, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
        if request.param == "no hard links":  # as on a FAT-formatted USB stick

            def refuse(*_args: object, **_kwargs: object) -> None:
                raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

            monkeypatch.setattr(os, "link", refuse)

    @pytest.mark.usefixtures("_links")
    def test_a_file_saved_there_meanwhile_is_kept(
        self, trashed: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        destination = downloads / "nota.pdf"
        mkdir = Path.mkdir

        # The last thing that happens before the file is put back.
        def save_another(path: Path, *args: Any, **kwargs: Any) -> None:
            mkdir(path, *args, **kwargs)
            destination.write_text("novo", encoding="utf-8")

        monkeypatch.setattr(Path, "mkdir", save_another)
        with pytest.raises(TrashError, match="already there") as refusal:
            restore_from_trash(trashed, destination=destination)

        assert destination.read_text(encoding="utf-8") == "novo"
        assert trashed.read_text(encoding="utf-8") == "antigo"
        assert info_path_for(trashed).exists()
        assert str(trashed) in str(refusal.value), "the message says where the old file is"
        assert list(downloads.iterdir()) == [destination]

    @pytest.mark.usefixtures("_links")
    def test_a_file_saved_over_the_restored_one_leaves_the_old_in_the_trash(
        self, trashed: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        destination = downloads / "nota.pdf"
        sync = trash._sync_directory

        # As browsers and editors save: written aside, then renamed over.
        def save_over(directory: Path, *, renamed: bool) -> None:
            make_file(downloads, "nota.pdf.part", "novo").replace(destination)
            sync(directory, renamed=renamed)

        monkeypatch.setattr(trash, "_sync_directory", save_over)
        with pytest.raises(TrashError, match="already there") as refusal:
            restore_from_trash(trashed, destination=destination)

        assert destination.read_text(encoding="utf-8") == "novo"
        assert trashed.read_text(encoding="utf-8") == "antigo"
        assert info_path_for(trashed).exists()
        assert str(trashed) in str(refusal.value)
        assert list(downloads.iterdir()) == [destination]

    @pytest.mark.usefixtures("_links")
    def test_a_file_written_during_the_copy_is_not_mixed_with_the_old_one(
        self, downloads: Path, other_fs: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        trashed = make_file(other_fs, "nota.pdf", "antigo")
        destination = downloads / "nota.pdf"
        copy = shutil.copyfileobj

        def write_meanwhile(reader: Any, writer: Any) -> None:
            destination.write_text("novo, e mais comprido", encoding="utf-8")
            copy(reader, writer)

        monkeypatch.setattr("shutil.copyfileobj", write_meanwhile)
        with pytest.raises(TrashError, match="already there"):
            restore_from_trash(trashed, destination=destination)

        assert destination.read_text(encoding="utf-8") == "novo, e mais comprido"
        assert trashed.read_text(encoding="utf-8") == "antigo"
        assert list(downloads.iterdir()) == [destination]

    @pytest.mark.usefixtures("no_hard_links")
    def test_a_file_saved_at_the_last_moment_is_kept_without_hard_links(
        self, downloads: Path, other_fs: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        trashed = make_file(other_fs, "nota.pdf", "antigo")
        destination = downloads / "nota.pdf"
        rename = naming._renameat2

        def save_then_rename(*args: Any) -> None:
            destination.write_text("novo", encoding="utf-8")
            rename(*args)

        monkeypatch.setattr(naming, "_renameat2", save_then_rename)
        with pytest.raises(TrashError, match="already there"):
            restore_from_trash(trashed, destination=destination)

        assert destination.read_text(encoding="utf-8") == "novo"
        assert trashed.read_text(encoding="utf-8") == "antigo"
        assert list(downloads.iterdir()) == [destination]

    @pytest.mark.usefixtures("no_hard_links")
    def test_a_disk_that_could_overwrite_a_file_is_not_restored_to(
        self, trashed: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(*_args: object) -> None:
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))

        monkeypatch.setattr(naming, "_renameat2", refuse)
        with pytest.raises(TrashError, match="cannot guarantee"):
            restore_from_trash(trashed, destination=downloads / "nota.pdf")

        assert trashed.read_text(encoding="utf-8") == "antigo"
        assert info_path_for(trashed).exists()
        assert list(downloads.iterdir()) == []

    @pytest.mark.usefixtures("_links")
    def test_another_file_under_the_name_in_the_trash_is_not_removed(
        self, trashed: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sync = trash._sync_directory

        def trash_another(directory: Path, *, renamed: bool) -> None:
            make_file(trashed.parent, "outro", "outro").replace(trashed)
            sync(directory, renamed=renamed)

        monkeypatch.setattr(trash, "_sync_directory", trash_another)
        destination = restore_from_trash(trashed, destination=downloads / "nota.pdf")

        assert destination.read_text(encoding="utf-8") == "antigo"
        assert trashed.read_text(encoding="utf-8") == "outro"
        assert info_path_for(trashed).exists()

    @pytest.mark.parametrize("fails", [False, True], ids=["flushed", "cannot be flushed"])
    def test_without_hard_links_the_disk_is_flushed_before_the_trash_is_emptied(
        self,
        trashed: Path,
        downloads: Path,
        no_hard_links: None,
        monkeypatch: pytest.MonkeyPatch,
        fails: bool,
    ) -> None:
        destination = downloads / "nota.pdf"
        seen: list[tuple[str, str]] = []

        def syncfs(_fd: int) -> None:
            seen.append((destination.read_text(encoding="utf-8"), trashed.read_text("utf-8")))
            if fails:
                raise OSError(errno.EIO, os.strerror(errno.EIO))

        monkeypatch.setattr(naming, "_syncfs", syncfs)
        restore_from_trash(trashed, destination=destination)

        assert seen == [("antigo", "antigo")]
        assert destination.read_text(encoding="utf-8") == "antigo"
        assert (trashed.exists(), info_path_for(trashed).exists()) == (fails, fails)

    @pytest.mark.usefixtures("_links")
    def test_the_file_comes_back_whole(self, trashed: Path, downloads: Path) -> None:
        destination = restore_from_trash(trashed, destination=downloads / "nota.pdf")

        assert destination.read_text(encoding="utf-8") == "antigo"
        assert destination.stat().st_mode & 0o777 == 0o640
        assert destination.stat().st_mtime == 1_700_000_000
        assert not trashed.exists()
        assert not info_path_for(trashed).exists()
        assert list(downloads.iterdir()) == [destination]

    @pytest.mark.usefixtures("_links")
    def test_a_symlink_comes_back_as_a_symlink(self, trashed: Path, downloads: Path) -> None:
        trashed.unlink()
        trashed.symlink_to("alvo.pdf")

        destination = restore_from_trash(trashed, destination=downloads / "nota.pdf")

        assert destination.readlink() == Path("alvo.pdf")
        assert not trashed.is_symlink()

    @pytest.mark.usefixtures("_links")
    def test_a_failed_copy_leaves_the_trash_as_it_was(
        self, downloads: Path, other_fs: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        trashed = make_file(other_fs, "nota.pdf", "antigo")

        def disk_full(*_args: object) -> None:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        monkeypatch.setattr("shutil.copyfileobj", disk_full)
        with pytest.raises(TrashError, match="cannot restore"):
            restore_from_trash(trashed, destination=downloads / "nota.pdf")

        assert trashed.read_text(encoding="utf-8") == "antigo"
        assert list(downloads.iterdir()) == []

    def test_a_trash_that_cannot_be_written_to_keeps_its_entry(
        self, trashed: Path, downloads: Path
    ) -> None:
        trashed.parent.chmod(0o500)
        try:
            destination = restore_from_trash(trashed, destination=downloads / "nota.pdf")
        finally:
            trashed.parent.chmod(0o700)

        assert destination.read_text(encoding="utf-8") == "antigo"
        assert trashed.exists()
        assert info_path_for(trashed).exists()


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
        admin = other_fs / ".Trash"
        admin.mkdir()
        admin.chmod(0o1777)
        source = make_file(other_fs, "nota.pdf")
        root = trash_root_for(source, data_home=data_home)
        assert root == admin / str(os.getuid())

    def test_administrator_trash_without_the_sticky_bit_is_refused(
        self, data_home: Path, other_fs: Path
    ) -> None:
        # Without the sticky bit another user could have planted it, and could
        # move or replace files other people trashed there.  The spec says to
        # ignore it; falling through to .Trash-$uid keeps the file safe.
        admin = other_fs / ".Trash"
        admin.mkdir()
        admin.chmod(0o777)
        source = make_file(other_fs, "nota.pdf")
        root = trash_root_for(source, data_home=data_home)
        assert root == other_fs / f".Trash-{os.getuid()}"

    def test_administrator_trash_that_is_a_symlink_is_refused(
        self, data_home: Path, other_fs: Path
    ) -> None:
        admin = other_fs / ".Trash"
        admin.symlink_to(other_fs, target_is_directory=True)
        source = make_file(other_fs, "nota.pdf")
        assert trash_root_for(source, data_home=data_home) == other_fs / f".Trash-{os.getuid()}"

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
