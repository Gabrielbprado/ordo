"""Moving a file out of a folder that does not let it go.

Nothing may appear at the destination then, and the history may not say that a
move happened.  The folders and their permissions are real.  Every test opens
its folder again, or the temporary folders could not be removed.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from ordo.errors import FileSystemError
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal
from ordo.pipeline.approval import approve_plan
from ordo.pipeline.executor import ExecutionResult, execute
from ordo.pipeline.undo import undo_operation
from ordo.safety.forbidden import FORBIDDEN_PREFIXES
from ordo.safety.fsops import confirm_can_leave, safe_move
from tests.integration.test_interrupted_moves import (
    CONTENT,
    MAX_CALLS,
    OTHER,
    Disposal,
    Scene,
    contents,
    downloads_root,
    every_interruption,
    latest,
)
from tests.integration.test_review_cli import assisted, home, invoke, invoke_failing
from tests.integration.test_source_changed_during_move import NEW, Calls, Change, replace
from tests.integration.test_undo_without_permission import permissions

__all__ = ["downloads_root", "home"]

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="no folder is closed to root")

READ_ONLY = 0o500
OPEN = 0o700
EXISTING = pytest.mark.parametrize(
    "existing",
    [{}, {"nota.pdf": CONTENT}, {"nota.pdf": OTHER}],
    ids=["free name", "duplicate", "name taken"],
)
DISPOSAL = pytest.mark.parametrize("disposal", ["trash", "unlink"])


@pytest.fixture(autouse=True)
def data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    share = tmp_path / "share"
    monkeypatch.setenv("XDG_DATA_HOME", str(share))
    return share


def files_under(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()] if folder.exists() else []


def close(source: Path) -> None:
    source.parent.chmod(READ_ONLY)


def replace_and_close(source: Path) -> None:
    replace(source)
    close(source)


def move(scene: Scene) -> ExecutionResult:
    with Journal(scene.journal_path) as journal:
        return execute(scene.plan(), journal=journal, config=scene.config())


def undo(scene: Scene) -> None:
    with Journal(scene.journal_path) as journal:
        result = undo_operation(latest(journal), journal=journal)
        assert result.reversed_, result.refusal


@pytest.fixture
def scene(downloads_root: Path, tmp_path: Path) -> Iterator[Scene]:
    source = downloads_root / "Downloads" / "scan.pdf"
    source.parent.mkdir()
    source.write_bytes(CONTENT)
    documents = tmp_path / "Documentos"
    documents.mkdir()
    yield Scene(source, documents, tmp_path / "journal.sqlite3", "trash")
    source.parent.chmod(OPEN)


# -- closed from the start --------------------------------------------------


@EXISTING
@DISPOSAL
def test_nothing_appears_and_the_same_move_works_once_it_is_open(
    scene: Scene, data_home: Path, disposal: Disposal, existing: dict[str, bytes]
) -> None:
    scene = Scene(scene.source, scene.documents, scene.journal_path, disposal)
    for name, content in existing.items():
        (scene.documents / name).write_bytes(content)

    with permissions(scene.source.parent, READ_ONLY):
        refused = move(scene)

    assert not refused.moved
    assert refused.record.state == "failed"
    assert refused.error == (
        f"ordo cannot take this file out of the folder {scene.source.parent}, "
        "because its permissions do not allow it"
    )
    assert contents(scene.documents) == existing
    assert scene.source.read_bytes() == CONTENT
    assert files_under(data_home) == []

    assert move(scene).moved
    assert not scene.source.exists()
    if disposal == "trash" or CONTENT not in existing.values():
        undo(scene)
        assert scene.source.read_bytes() == CONTENT
        assert contents(scene.documents) == existing


def test_the_folder_it_would_go_to_is_not_created_either(scene: Scene) -> None:
    scene.documents.rmdir()

    with permissions(scene.source.parent, READ_ONLY):
        assert not move(scene).moved

    assert not scene.documents.exists()


def test_a_file_that_is_where_it_belongs_does_not_have_to_leave(scene: Scene) -> None:
    there = Scene(scene.existing, scene.documents, scene.journal_path, "trash")
    there.source.write_bytes(CONTENT)

    with permissions(scene.documents, READ_ONLY):
        assert move(there).already_in_place
        with Journal(scene.journal_path) as journal:
            answered = approve_plan(there.plan(), journal=journal, config=there.config())

    assert answered.outcome == "in_place"
    assert contents(scene.documents) == {"nota.pdf": CONTENT}


# -- a folder where only the owner of a file may remove it ---------------------


@pytest.mark.parametrize(
    ("mine", "leaves"),
    [("nothing", False), ("the file", True), ("the folder", True), ("I am root", True)],
)
def test_a_sticky_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mine: str, leaves: bool
) -> None:
    source = tmp_path / "shared" / "scan.pdf"
    source.parent.mkdir()
    source.write_bytes(CONTENT)
    source.parent.chmod(0o1777)
    me = os.geteuid()
    real_stat, real_lstat = Path.stat, Path.lstat

    def owned_by(info: os.stat_result, owner: int) -> os.stat_result:
        fields = list(info)
        fields[4] = owner
        return os.stat_result(fields)

    def stat(path: Path, **kwargs: Any) -> os.stat_result:
        info = real_stat(path, **kwargs)
        return owned_by(info, me if mine == "the folder" else me + 1)

    def lstat(path: Path) -> os.stat_result:
        return owned_by(real_lstat(path), me if mine == "the file" else me + 2)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", stat)
        patch.setattr(Path, "lstat", lstat)
        if mine == "I am root":
            patch.setattr(os, "geteuid", lambda: 0)
        if leaves:
            confirm_can_leave(source)
            return
        with pytest.raises(FileSystemError) as refused:
            confirm_can_leave(source)

    assert str(refused.value) == (
        f"ordo cannot take this file out of the folder {source.parent}, because the file "
        "belongs to another user, and only its owner may take it from there"
    )


# -- closed while the file is being moved ------------------------------------


def every_moment(
    root: Path,
    downloads_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: Change,
    *,
    disposal: Disposal,
    existing: dict[str, bytes],
) -> Iterator[tuple[str, Scene, ExecutionResult]]:
    """A move for each filesystem call it makes, with `change` before or after that call."""
    for position in range(1, MAX_CALLS):
        for moment in ("before", "after"):
            label = f"{moment} call {position}"
            source = downloads_root / f"{position}-{moment}-Downloads" / f"{position}-{moment}.pdf"
            documents = root / f"{position}-{moment}" / "Documentos"
            source.parent.mkdir()
            documents.mkdir(parents=True)
            source.write_bytes(CONTENT)
            for name, content in existing.items():
                (documents / name).write_bytes(content)
            scene = Scene(source, documents, documents.parent / "journal.sqlite3", disposal)
            calls = Calls(source, change, position, moment)
            with Journal(scene.journal_path) as journal:
                plan, config = scene.plan(), scene.config()
                journal.hold(1)  # opens the lock file, which is not part of the move
                with monkeypatch.context() as patch:
                    calls.install(patch)
                    result = execute(plan, journal=journal, config=config)
            source.parent.chmod(OPEN)
            if not calls.changed:
                assert position > 1, "the move was never interfered with"
                return
            yield label, scene, result
    pytest.fail(f"the move still had not finished after {MAX_CALLS} calls")


@EXISTING
@DISPOSAL
def test_a_folder_that_closes_meanwhile(
    tmp_path: Path,
    downloads_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    disposal: Disposal,
    existing: dict[str, bytes],
) -> None:
    refused = 0
    for label, scene, result in every_moment(
        tmp_path, downloads_root, monkeypatch, close, disposal=disposal, existing=existing
    ):
        if not result.moved:
            refused += 1
            assert result.record.state == "failed", label
            if not scene.source.exists():
                # It closed when the source had just reached the trash, so ordo
                # could not make sure of the other copy, nor put this one back.
                [trashed] = [
                    path
                    for path in files_under(downloads_root)
                    if path.suffix == ".pdf" and path.name == scene.source.name
                ]
                assert trashed.read_bytes() == CONTENT, label
                assert f"is in the trash, at {trashed}" in (result.error or ""), label
                assert contents(scene.documents) == existing, label
                continue
            assert str(scene.source.parent) in (result.error or ""), label
            assert contents(scene.documents) == existing, label
            assert scene.source.read_bytes() == CONTENT, label
            assert move(scene).moved, label

        assert not scene.source.exists(), label
        if disposal == "trash" or CONTENT not in existing.values():
            undo(scene)
            assert scene.source.read_bytes() == CONTENT, label
            assert contents(scene.documents) == existing, label
    assert refused > 1


@EXISTING
@DISPOSAL
def test_a_file_that_is_replaced_just_before_the_folder_closes(
    tmp_path: Path,
    downloads_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    disposal: Disposal,
    existing: dict[str, bytes],
) -> None:
    for label, scene, result in every_moment(
        tmp_path,
        downloads_root,
        monkeypatch,
        replace_and_close,
        disposal=disposal,
        existing=existing,
    ):
        assert scene.source.read_bytes() == NEW, label
        held = contents(scene.documents)
        assert existing.items() <= held.items(), label
        if result.moved:
            # The program took the old version away, so this one is the last.
            assert result.final_path is not None, label
            assert result.final_path.read_bytes() in (CONTENT, NEW), label
        else:
            assert held == existing, label


@DISPOSAL
def test_killed_when_the_folder_has_just_closed(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    downloads_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    disposal: Disposal,
) -> None:
    """The folder closes when the old name is to go, and the move is killed at every call."""
    here = os.getpid()

    def closing(real: Callable[..., Any]) -> Callable[..., Any]:
        def call(path: Any, *args: Any, **kwargs: Any) -> Any:
            folder = Path(path).parent
            if os.getpid() != here and folder.name.endswith("-Downloads"):
                folder.chmod(READ_ONLY)
            return real(path, *args, **kwargs)

        return call

    monkeypatch.setattr(os, "unlink", closing(os.unlink))
    monkeypatch.setattr(os, "rename", closing(os.rename))
    closed = in_two_places = 0
    for label, scene in every_interruption(tmp_path, downloads_root, disposal, existing={}):
        with Journal(scene.journal_path) as journal:
            if scene.source.parent.stat().st_mode & 0o777 == READ_ONLY:
                closed += 1
                report = reconcile(journal, duplicate_disposal=disposal)
                assert scene.source.read_bytes() == CONTENT, label
                if contents(scene.documents):
                    in_two_places += 1
                    assert latest(journal).state == "pending", label
                    [left] = report.unresolved
                    assert str(scene.source) in left.detail, label
                    assert str(scene.existing) in left.detail, label
                else:
                    assert latest(journal).state == "failed", label
                scene.source.parent.chmod(OPEN)

            reconcile(journal, duplicate_disposal=disposal)
            live = [*contents(scene.documents).values()].count(CONTENT) + scene.source.exists()
            assert live == 1, f"{label}: {live} live copies after reconciling"
            record = latest(journal)
            assert (record.state == "applied") == (not scene.source.exists()), label

        if record.state == "failed":
            assert move(scene).moved, label
        undo(scene)
        assert scene.source.read_bytes() == CONTENT, label
        assert contents(scene.documents) == {}, label
    # Without hard links, a move within a disk is a single rename.
    renamed = request.node.callspec.params["downloads_root"] == "one filesystem, no hard links"
    assert (closed > 1 and in_two_places > 0) or renamed


# -- a refusal that only comes when the old name is to go -----------------------


def refuse_to_remove(monkeypatch: pytest.MonkeyPatch, stuck: Path, code: int) -> None:
    real = Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path == stuck:
            raise OSError(code, os.strerror(code), str(path))
        real(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)


@pytest.mark.parametrize("disk", ["same disk", "other disk"])
def test_a_refusal_of_the_server_is_not_a_move(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, disk: str
) -> None:
    """Some network folders say that they can be changed, and then refuse it."""
    root = tmp_path if disk == "same disk" else request.getfixturevalue("other_fs")
    source, documents = root / "scan.pdf", tmp_path / "Documentos"
    source.write_bytes(CONTENT)
    documents.mkdir()
    refuse_to_remove(monkeypatch, source, errno.EACCES)

    with pytest.raises(FileSystemError) as refused:
        safe_move(
            source,
            documents / "nota.pdf",
            allowed_roots=[documents],
            cross_fs_source_disposal="unlink",
        )

    assert str(refused.value) == (
        f"{source} could not be removed, so it was left in place: Permission denied"
    )
    assert contents(documents) == {}
    assert source.read_bytes() == CONTENT


@pytest.mark.parametrize("reason", ["the disk fails", "the new name may not go"])
def test_if_in_doubt_both_stay_and_both_are_named(
    other_fs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    source, documents = other_fs / "scan.pdf", tmp_path / "Documentos"
    source.write_bytes(CONTENT)
    documents.mkdir()
    code = errno.EIO if reason == "the disk fails" else errno.EACCES
    refuse_to_remove(monkeypatch, source, code)
    if reason == "the new name may not go":
        real = Path.unlink

        def unlink(path: Path, missing_ok: bool = False) -> None:
            if path == source:
                documents.chmod(READ_ONLY)
            real(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)

    with pytest.raises(FileSystemError) as refused:
        safe_move(
            source,
            documents / "nota.pdf",
            allowed_roots=[documents],
            cross_fs_source_disposal="unlink",
        )
    documents.chmod(OPEN)

    assert str(refused.value) == (
        f"the file is at {documents / 'nota.pdf'}, but it is still at {source} too, "
        f"which could not be removed: {os.strerror(code)}"
    )
    assert contents(documents) == {"nota.pdf": CONTENT}
    assert source.read_bytes() == CONTENT


# -- the terminal --------------------------------------------------------------


@pytest.mark.parametrize("disk", ["same disk", "other disk"])
class TestTheTerminal:
    @pytest.fixture
    def downloads(self, request: pytest.FixtureRequest, home: Path, disk: str) -> Path:
        assisted(home)
        if disk == "same disk":
            return home / "Downloads"
        root: Path = request.getfixturevalue("downloads_on_the_other_disk")
        return root

    @pytest.fixture
    def downloads_on_the_other_disk(self, other_fs: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        # It is under /dev, where undo would otherwise refuse to put anything back.
        allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
        monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
        folder = other_fs / "Downloads"
        folder.mkdir()
        return folder

    def test_in_auto_mode(self, home: Path, downloads: Path) -> None:
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text.replace('"assisted"', '"auto"'), encoding="utf-8")
        source = downloads / "foto.png"
        source.write_bytes(b"imagem")

        with permissions(downloads, READ_ONLY):
            output = invoke_failing("scan", str(downloads), "--apply")

        assert f"cannot take this file out of the folder {downloads}, because" in output
        assert "1 failed" in output
        assert files_under(home / "Documents") == []
        assert "failed" in invoke("history")
        assert "nothing to undo" in invoke("undo", "--last")

        assert "1 moved" in invoke("scan", str(downloads), "--apply")
        assert not source.exists()
        assert "restored" in invoke("undo", "--last")
        assert source.read_bytes() == b"imagem"
        assert files_under(home / "Documents") == []

    def test_the_others_of_the_queue_go_on(self, home: Path, downloads: Path) -> None:
        for name in ("a", "b", "c"):
            (downloads / name).mkdir()
            (downloads / name / f"{name}.png").write_bytes(name.encode())
            invoke("scan", str(downloads / name), "--apply")

        with permissions(downloads / "b", READ_ONLY):
            output = invoke("review", keys="a\ns\na\n")

        assert output.count("cannot take this file out of the folder") == 1
        assert f"out of the folder {downloads / 'b'}, because its permissions" in output
        filed = sorted(path.read_bytes() for path in files_under(home / "Documents"))
        assert filed == [b"a", b"c"]
        assert (downloads / "b" / "b.png").read_bytes() == b"b"
        assert "awaiting_approval" in invoke("history")

        invoke("review", "--approve", "2")

        assert files_under(downloads) == []
        assert "3 operation(s) undone" in invoke("undo", "--since", "1h")
        assert len(files_under(downloads)) == 3

    def test_the_queue_says_so_before_anybody_approves(self, home: Path, downloads: Path) -> None:
        (downloads / "foto.png").write_bytes(b"imagem")
        invoke("scan", str(downloads), "--apply")

        with permissions(downloads, READ_ONLY):
            assert "cannot take this file out of the folder" in invoke("review", "--list")
            assert "not settled" in invoke_failing("review", "--approve", "1")

        assert files_under(home / "Documents") == []
        assert "moved" in invoke("review", "--approve", "1")
