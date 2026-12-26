"""Unit tests for atomic, non-destructive file movement."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from ordo.errors import FileSystemError, PathEscapeError, SafetyError, SymlinkError
from ordo.safety.fsops import (
    HASH_ALGORITHM,
    SourceDisposal,
    ensure_directory,
    fd_path,
    hash_file,
    open_regular_file,
    safe_move,
)
from ordo.trash import trash_root_for


@pytest.fixture
def workspace(tmp_path: Path) -> tuple[Path, Path]:
    """Return `(downloads, documents)`, with `documents` as the only allowed root."""
    downloads = tmp_path / "Downloads"
    documents = tmp_path / "Documentos"
    downloads.mkdir()
    documents.mkdir()
    return downloads, documents


def make_file(directory: Path, name: str, content: str = "conteudo") -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


class TestDescriptorHelpers:
    """The primitive every layer that reads a user's file starts from.

    Extraction relies on exactly the guarantees moving does, which is why it
    calls this rather than carrying a second copy of the checks.
    """

    def test_opens_a_regular_file_and_the_caller_owns_the_descriptor(self, tmp_path: Path) -> None:
        path = make_file(tmp_path, "a.txt", "abc")
        fd = open_regular_file(path)
        try:
            assert os.read(fd, 16) == b"abc"
        finally:
            os.close(fd)

    def test_refuses_a_symlink(self, tmp_path: Path) -> None:
        target = make_file(tmp_path, "alvo.txt")
        link = tmp_path / "atalho.txt"
        link.symlink_to(target)
        with pytest.raises(SymlinkError):
            open_regular_file(link)

    def test_refuses_something_that_is_not_a_regular_file(self, tmp_path: Path) -> None:
        fifo = tmp_path / "cano"
        os.mkfifo(fifo)
        with pytest.raises(SafetyError):
            open_regular_file(fifo)

    def test_refuses_a_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(FileSystemError):
            open_regular_file(tmp_path / "ausente.txt")

    def test_fd_path_resolves_back_to_the_file_it_was_opened_from(self, tmp_path: Path) -> None:
        path = make_file(tmp_path, "a.txt")
        fd = open_regular_file(path)
        try:
            assert Path(fd_path(fd)).readlink() == path
        finally:
            os.close(fd)


class TestHashing:
    def test_hash_is_stable_and_reports_size(self, tmp_path: Path) -> None:
        path = make_file(tmp_path, "a.txt", "abc")
        digest, size = hash_file(path)
        assert size == 3
        assert digest == hash_file(path)[0]
        assert len(digest) >= 32

    def test_different_content_gives_different_hashes(self, tmp_path: Path) -> None:
        a = make_file(tmp_path, "a.txt", "um")
        b = make_file(tmp_path, "b.txt", "dois")
        assert hash_file(a)[0] != hash_file(b)[0]

    def test_hash_refuses_to_follow_a_symlink(self, tmp_path: Path) -> None:
        target = make_file(tmp_path, "alvo.txt")
        link = tmp_path / "link.txt"
        link.symlink_to(target)
        with pytest.raises(SymlinkError):
            hash_file(link)

    def test_hash_of_a_large_file_spans_chunks(self, tmp_path: Path) -> None:
        path = tmp_path / "grande.bin"
        path.write_bytes(b"x" * (3 * 1024 * 1024 + 7))
        digest, size = hash_file(path)
        assert size == 3 * 1024 * 1024 + 7
        assert digest


class TestSafeMoveSameFilesystem:
    def test_moves_the_file(self, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        source = make_file(downloads, "nota.pdf")

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.destination == documents / "nota.pdf"
        assert outcome.destination.read_text(encoding="utf-8") == "conteudo"
        assert not source.exists()
        assert outcome.cross_filesystem is False
        assert outcome.deduplicated is False
        assert outcome.hash_algorithm == HASH_ALGORITHM
        assert outcome.size_bytes == len("conteudo")

    def test_preserves_mtime(self, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        source = make_file(downloads, "nota.pdf")
        os.utime(source, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.destination.stat().st_mtime_ns == 1_700_000_000_000_000_000

    def test_collision_with_different_content_gets_a_suffix(
        self, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        make_file(documents, "nota.pdf", "ja existe")
        source = make_file(downloads, "nota.pdf", "novo")

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.destination == documents / "nota-2.pdf"
        assert outcome.renamed_to_avoid_collision is True
        assert (documents / "nota.pdf").read_text(encoding="utf-8") == "ja existe"
        assert (documents / "nota-2.pdf").read_text(encoding="utf-8") == "novo"

    def test_repeated_collisions_keep_counting(self, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        make_file(documents, "nota.pdf", "a")
        make_file(documents, "nota-2.pdf", "b")

        source = make_file(downloads, "nota.pdf", "c")
        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.destination == documents / "nota-3.pdf"

    def test_identical_content_is_deduplicated_not_duplicated(
        self, workspace: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
        downloads, documents = workspace
        make_file(documents, "nota.pdf", "mesmo conteudo")
        source = make_file(downloads, "nota.pdf", "mesmo conteudo")

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.deduplicated is True
        assert outcome.destination == documents / "nota.pdf"
        assert not source.exists(), "the duplicate source must be disposed of"
        assert not (documents / "nota-2.pdf").exists(), "must not create a second copy"
        trashed = tmp_path / "xdg" / "Trash" / "files" / "nota.pdf"
        assert trashed.read_text(encoding="utf-8") == "mesmo conteudo"

    def test_same_size_different_content_is_not_a_duplicate(
        self, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        make_file(documents, "nota.pdf", "aaaa")
        source = make_file(downloads, "nota.pdf", "bbbb")

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.deduplicated is False
        assert outcome.destination == documents / "nota-2.pdf"

    def test_never_overwrites_an_existing_file(self, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        victim = make_file(documents, "nota.pdf", "nao me sobrescreva")
        source = make_file(downloads, "nota.pdf", "outro")

        safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert victim.read_text(encoding="utf-8") == "nao me sobrescreva"

    def test_symlinked_source_is_refused(self, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        target = make_file(downloads, "alvo.pdf")
        link = downloads / "link.pdf"
        link.symlink_to(target)

        with pytest.raises(SymlinkError):
            safe_move(link, documents / "nota.pdf", allowed_roots=[documents])

        assert link.is_symlink(), "the refused source must be left alone"
        assert target.exists()

    def test_directory_source_is_refused(self, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        directory = downloads / "pasta"
        directory.mkdir()

        with pytest.raises(SafetyError):
            safe_move(directory, documents / "pasta", allowed_roots=[documents])

        assert directory.is_dir()

    def test_destination_outside_the_allow_list_is_refused(
        self, workspace: tuple[Path, Path], tmp_path: Path
    ) -> None:
        downloads, documents = workspace
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        source = make_file(downloads, "nota.pdf")

        with pytest.raises(PathEscapeError):
            safe_move(source, elsewhere / "nota.pdf", allowed_roots=[documents])

        assert source.exists(), "a refused move must leave the source in place"

    def test_destination_directory_swapped_for_an_escaping_symlink_is_caught(
        self, workspace: tuple[Path, Path], tmp_path: Path
    ) -> None:
        # The TOCTOU shape: the caller validated `documents/sub`, but by the
        # time we open it, it points outside the allow-list.
        downloads, documents = workspace
        outside = tmp_path / "outside"
        outside.mkdir()
        (documents / "sub").symlink_to(outside, target_is_directory=True)
        source = make_file(downloads, "nota.pdf")

        with pytest.raises(PathEscapeError):
            safe_move(source, documents / "sub" / "nota.pdf", allowed_roots=[documents])

        assert source.exists()
        assert not (outside / "nota.pdf").exists()

    def test_missing_destination_directory_is_an_error_not_a_silent_mkdir(
        self, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = make_file(downloads, "nota.pdf")

        with pytest.raises(FileSystemError):
            safe_move(source, documents / "inexistente" / "nota.pdf", allowed_roots=[documents])

        assert source.exists()

    def test_giving_up_after_max_collisions_leaves_the_source(
        self, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        make_file(documents, "nota.pdf", "a")
        make_file(documents, "nota-2.pdf", "b")
        source = make_file(downloads, "nota.pdf", "c")

        with pytest.raises(FileSystemError, match="no free name"):
            safe_move(source, documents / "nota.pdf", allowed_roots=[documents], max_collisions=2)

        assert source.read_text(encoding="utf-8") == "c"


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
class TestFileAlreadyAtItsDestination:
    """Organizing a folder that is itself a destination leaves its files alone."""

    @pytest.fixture(autouse=True)
    def trash(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
        return tmp_path / "xdg" / "Trash"

    def test_the_same_path_is_left_alone(
        self, workspace: tuple[Path, Path], trash: Path, disposal: SourceDisposal
    ) -> None:
        _, documents = workspace
        source = make_file(documents, "nota.pdf")

        outcome = safe_move(
            source, source, allowed_roots=[documents], on_duplicate_disposal=disposal
        )

        assert source.exists()
        assert source.read_text(encoding="utf-8") == "conteudo"
        assert [p.name for p in documents.iterdir()] == ["nota.pdf"]
        assert not trash.exists()
        assert outcome.already_in_place is True
        assert outcome.deduplicated is False
        assert outcome.destination == source

    @pytest.mark.parametrize("spelling", ["symlinked directory", "parent segments", "relative"])
    def test_another_route_to_the_same_path_is_left_alone(
        self,
        workspace: tuple[Path, Path],
        monkeypatch: pytest.MonkeyPatch,
        disposal: SourceDisposal,
        spelling: str,
    ) -> None:
        downloads, documents = workspace
        kept = make_file(documents, "nota.pdf")
        root = documents.parent
        (root / "atalho").symlink_to(documents, target_is_directory=True)
        monkeypatch.chdir(root)
        source = {
            "symlinked directory": root / "atalho" / "nota.pdf",
            "parent segments": downloads / ".." / documents.name / "nota.pdf",
            "relative": Path(documents.name) / "nota.pdf",
        }[spelling]

        outcome = safe_move(source, kept, allowed_roots=[documents], on_duplicate_disposal=disposal)

        assert kept.exists()
        assert kept.read_text(encoding="utf-8") == "conteudo"
        assert not (root / "xdg").exists()
        assert outcome.already_in_place is True

    def test_both_names_of_a_hard_link_are_kept(
        self, workspace: tuple[Path, Path], trash: Path, disposal: SourceDisposal
    ) -> None:
        downloads, documents = workspace
        source = make_file(downloads, "nota.pdf")
        (documents / "nota.pdf").hardlink_to(source)

        outcome = safe_move(
            source,
            documents / "nota.pdf",
            allowed_roots=[documents],
            on_duplicate_disposal=disposal,
        )

        assert source.exists(), "both names were there before, so both stay"
        assert (documents / "nota.pdf").samefile(source)
        assert not trash.exists()
        assert outcome.already_in_place is True

    def test_a_file_already_under_a_numbered_name_is_left_alone(
        self, workspace: tuple[Path, Path], trash: Path, disposal: SourceDisposal
    ) -> None:
        _, documents = workspace
        make_file(documents, "nota.pdf", "outro conteudo")
        source = make_file(documents, "nota-2.pdf")

        outcome = safe_move(
            source,
            documents / "nota.pdf",
            allowed_roots=[documents],
            on_duplicate_disposal=disposal,
        )

        assert sorted(p.name for p in documents.iterdir()) == ["nota-2.pdf", "nota.pdf"]
        assert not trash.exists()
        assert outcome.already_in_place is True
        assert outcome.destination == source

    def test_a_second_file_with_the_same_content_is_still_a_duplicate(
        self, workspace: tuple[Path, Path], disposal: SourceDisposal
    ) -> None:
        _, documents = workspace
        kept = make_file(documents, "nota.pdf")
        source = make_file(documents, "copia.pdf")

        outcome = safe_move(source, kept, allowed_roots=[documents], on_duplicate_disposal=disposal)

        assert outcome.deduplicated is True
        assert not source.exists()
        assert kept.read_text(encoding="utf-8") == "conteudo"


class TestSafeMoveCrossFilesystem:
    def test_copies_verifies_and_removes_the_source(self, other_fs: Path, tmp_path: Path) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        source = make_file(other_fs, "nota.pdf", "conteudo cruzado")

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.cross_filesystem is True
        assert outcome.destination.read_text(encoding="utf-8") == "conteudo cruzado"
        assert not source.exists()
        assert hash_file(outcome.destination)[0] == outcome.content_hash

    def test_leaves_no_temporary_files_behind(self, other_fs: Path, tmp_path: Path) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        source = make_file(other_fs, "nota.pdf")

        safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert [p.name for p in documents.iterdir()] == ["nota.pdf"]

    def test_preserves_mode_and_mtime(self, other_fs: Path, tmp_path: Path) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        source = make_file(other_fs, "nota.pdf")
        source.chmod(0o640)
        os.utime(source, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        info = outcome.destination.stat()
        assert info.st_mode & 0o777 == 0o640
        assert info.st_mtime_ns == 1_700_000_000_000_000_000

    def test_collision_across_filesystems_still_numbers(
        self, other_fs: Path, tmp_path: Path
    ) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        make_file(documents, "nota.pdf", "ja existe")
        source = make_file(other_fs, "nota.pdf", "novo")

        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert outcome.destination == documents / "nota-2.pdf"
        assert (documents / "nota.pdf").read_text(encoding="utf-8") == "ja existe"

    def test_source_can_be_sent_to_the_trash_instead_of_unlinked(
        self, other_fs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
        documents = tmp_path / "Documentos"
        documents.mkdir()
        source = make_file(other_fs, "nota.pdf")

        safe_move(
            source,
            documents / "nota.pdf",
            allowed_roots=[documents],
            cross_fs_source_disposal="trash",
        )

        assert not source.exists()
        assert (documents / "nota.pdf").exists()

        # The source lives on the other filesystem, so the trash that receives
        # it is the one on *that* mount, not the home trash.
        media_trash = trash_root_for(source, data_home=tmp_path / "xdg")
        assert media_trash != tmp_path / "xdg" / "Trash"
        assert (media_trash / "files" / "nota.pdf").read_text(encoding="utf-8") == "conteudo"

    def test_large_file_survives_the_copy_intact(self, other_fs: Path, tmp_path: Path) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        payload = os.urandom(2 * 1024 * 1024 + 13)
        source = other_fs / "grande.bin"
        source.write_bytes(payload)

        outcome = safe_move(source, documents / "grande.bin", allowed_roots=[documents])

        assert outcome.destination.read_bytes() == payload


class TestOrdinaryIOFailures:
    """An I/O error is a failure ordo reports, not a crash it dies of.

    `errors.py` names `ENOSPC` and `EIO` as exactly what `FileSystemError`
    carries, but the cross-device copy used to re-raise the bare `OSError`.
    That is neither a `SafetyError` nor an `OrdoError`, so it sailed past
    `apply_operation`'s handler and `main()`'s alike and reached the user as a
    traceback — with the journal row left stuck in `pending`.

    The errno is injected rather than provoked: filling a real filesystem needs
    a mount, and the behaviour under test is the translation, not the kernel's
    ability to run out of blocks.  Each fake delegates to the real syscall for
    every write that is not the one being targeted, so nothing else running
    during the test is disturbed.
    """

    def test_a_full_destination_is_reported_not_raised_raw(
        self, other_fs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        payload = "conteudo cruzado"
        source = make_file(other_fs, "nota.pdf", payload)

        real_write = os.write

        def out_of_space(fd: int, data: bytes) -> int:
            if data == payload.encode("utf-8"):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            return real_write(fd, data)

        monkeypatch.setattr(os, "write", out_of_space)

        with pytest.raises(FileSystemError, match="No space left on device"):
            safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        # The whole point of failing loudly: the source is untouched and the
        # destination holds nothing, not even the partial copy.
        assert source.read_text(encoding="utf-8") == payload
        assert list(documents.iterdir()) == []

    def test_an_unreadable_source_is_reported_not_raised_raw(
        self, other_fs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        documents = tmp_path / "Documentos"
        documents.mkdir()
        source = make_file(other_fs, "nota.pdf", "conteudo cruzado")

        real_read = os.read

        def failing_read(fd: int, length: int) -> bytes:
            data = real_read(fd, length)
            if data.startswith(b"conteudo cruzado"):
                raise OSError(errno.EIO, os.strerror(errno.EIO))
            return data

        monkeypatch.setattr(os, "read", failing_read)

        with pytest.raises(FileSystemError, match="Input/output error"):
            safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert list(documents.iterdir()) == []

    @pytest.mark.skipif(os.getuid() == 0, reason="root writes everywhere")
    def test_a_folder_that_cannot_be_written_to_is_named(
        self, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = make_file(downloads, "nota.pdf")
        documents.chmod(0o500)
        try:
            with pytest.raises(FileSystemError) as refused:
                safe_move(source, documents / "nota.pdf", allowed_roots=[documents])
        finally:
            documents.chmod(0o700)

        assert str(refused.value) == f"cannot write to the folder {documents}: Permission denied"
        assert source.exists()

    def test_a_source_with_no_read_permission_is_refused_cleanly(
        self, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = make_file(downloads, "nota.pdf")
        source.chmod(0o000)

        # `should_consider` lets this through — `stat` succeeds on a mode-000
        # file in a readable directory — so the refusal has to happen here.
        with pytest.raises(FileSystemError, match="Permission denied"):
            safe_move(source, documents / "nota.pdf", allowed_roots=[documents])

        assert source.exists()
        assert list(documents.iterdir()) == []


class TestEnsureDirectory:
    def test_creates_nested_directories(self, tmp_path: Path) -> None:
        root = tmp_path / "Documentos"
        root.mkdir()
        created = ensure_directory(root / "financeiro" / "notas", allowed_roots=[root])
        assert created.is_dir()

    def test_refuses_outside_the_allow_list(self, tmp_path: Path) -> None:
        root = tmp_path / "Documentos"
        root.mkdir()
        with pytest.raises(PathEscapeError):
            ensure_directory(tmp_path / "outro", allowed_roots=[root])
        assert not (tmp_path / "outro").exists()

    def test_is_idempotent(self, tmp_path: Path) -> None:
        root = tmp_path / "Documentos"
        root.mkdir()
        first = ensure_directory(root / "notas", allowed_roots=[root])
        second = ensure_directory(root / "notas", allowed_roots=[root])
        assert first == second
