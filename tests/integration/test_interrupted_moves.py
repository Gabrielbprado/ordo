"""Interrupting a move at every filesystem call, then reconciling and undoing.

A child process runs the real executor and is killed just before or just after
its nth filesystem call, for every n until the move gets to finish.  Whatever
was in the destination beforehand belongs to the user, so it has to be there,
unchanged, after reconciliation and after undo.
"""

from __future__ import annotations

import os
import signal
import sys
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.config.models import Category, Config, SafetyConfig, Triage
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.executor import execute
from ordo.pipeline.undo import undo_operation
from ordo.safety import naming
from ordo.safety.forbidden import FORBIDDEN_PREFIXES
from ordo.safety.fsops import HASH_ALGORITHM, hash_file

CONTENT = b"conteudo da nota fiscal"
OTHER = b"outro documento"

Disposal = Literal["trash", "unlink"]

#: Everything in `os` that a move calls to change the filesystem or to flush it.
#: `renameat2` and `syncfs`, which are not in there, come on top.
CALLS = ("link", "unlink", "rename", "open", "write", "fsync", "utime", "fchmod")

#: Far more than any move makes; only stops a runaway loop.
MAX_CALLS = 80


@dataclass(frozen=True)
class Scene:
    source: Path
    documents: Path
    journal_path: Path
    disposal: Disposal

    @property
    def existing(self) -> Path:
        return self.documents / "nota.pdf"

    def plan(self) -> PlannedOperation:
        digest, size = hash_file(self.source)
        return PlannedOperation(
            source_path=self.source,
            planned_path=self.existing,
            content_hash=digest,
            hash_algorithm=HASH_ALGORITHM,
            size_bytes=size,
            mtime_ns=self.source.stat().st_mtime_ns,
            category="nf",
            decided_by="rule",
            mode="auto",
        )

    def config(self) -> Config:
        return Config(
            mode="auto",
            categories=(Category(slug="nf", label="Notas", destination=self.documents),),
            triage=Triage(destination=self.documents / "triagem"),
            safety=SafetyConfig(duplicate_disposal=self.disposal),
        )


def killed_during(scene: Scene, should_die: Callable[[str, int, str], bool]) -> bool:
    """Run the move in a child; return whether it was killed before finishing.

    `should_die` gets the name of the call, its position and "before" or
    "after".
    """
    pid = os.fork()
    if pid == 0:
        try:
            count = 0

            def wrap(name: str, real: Callable[..., Any]) -> Callable[..., Any]:
                def call(*args: Any, **kwargs: Any) -> Any:
                    nonlocal count
                    count += 1
                    position = count
                    if should_die(name, position, "before"):
                        os.kill(os.getpid(), signal.SIGKILL)
                    try:
                        return real(*args, **kwargs)
                    finally:  # also after a call that was refused
                        if should_die(name, position, "after"):
                            os.kill(os.getpid(), signal.SIGKILL)

                return call

            plan, config = scene.plan(), scene.config()
            journal = Journal(scene.journal_path)
            journal.hold(1)  # opens the lock file, which is not part of the move
            for name in CALLS:
                setattr(os, name, wrap(name, getattr(os, name)))
            naming._renameat2 = wrap("renameat2", naming._renameat2)
            naming._syncfs = wrap("syncfs", naming._syncfs)
            execute(plan, journal=journal, config=config)
            os._exit(0)
        except BaseException:
            traceback.print_exc()
            sys.stderr.flush()
            os._exit(3)

    code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    assert code in (0, -signal.SIGKILL), f"the child failed on its own ({code})"
    return code != 0


@pytest.fixture(
    params=[
        "one filesystem",
        "two filesystems",
        "one filesystem, no hard links",
        "two filesystems, no hard links",
    ]
)
def downloads_root(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    if request.param.endswith("no hard links"):
        request.getfixturevalue("no_hard_links")
    if request.param.startswith("one filesystem"):
        return tmp_path
    # The second filesystem is under /dev, where undo would otherwise refuse to
    # put anything back.
    allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
    monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
    root: Path = request.getfixturevalue("other_fs")
    return root


@pytest.fixture(autouse=True)
def data_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    share = tmp_path / "share"
    monkeypatch.setenv("XDG_DATA_HOME", str(share))
    return share


def every_interruption(
    root: Path, downloads_root: Path, disposal: Disposal, *, existing: dict[str, bytes]
) -> Iterator[tuple[str, Scene]]:
    """Yield a freshly interrupted move for each point it can stop at."""
    for position in range(1, MAX_CALLS):
        for moment in ("before", "after"):
            label = f"{moment} call {position}"
            downloads = downloads_root / f"{position}-{moment}-Downloads"
            documents = root / f"{position}-{moment}" / "Documentos"
            downloads.mkdir()
            documents.mkdir(parents=True)
            # A name of its own, so that every run finds the trash equally empty.
            source = downloads / f"scan-{position}-{moment}.pdf"
            source.write_bytes(CONTENT)
            for name, content in existing.items():
                (documents / name).write_bytes(content)
            scene = Scene(source, documents, documents.parent / "journal.sqlite3", disposal)

            def should_die(
                _name: str, at: int, when: str, *, target: tuple[int, str] = (position, moment)
            ) -> bool:
                return (at, when) == target

            if not killed_during(scene, should_die):
                assert position > 1, "the move was never interrupted"
                return
            yield label, scene
    pytest.fail(f"the move still had not finished after {MAX_CALLS} calls")


def latest(journal: Journal) -> OperationRecord:
    return journal.recent(limit=1)[0]


def contents(directory: Path) -> dict[str, bytes]:
    return {
        path.name: path.read_bytes()
        for path in directory.iterdir()
        if not path.name.startswith(".ordo-tmp-")
    }


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize(
    "existing",
    [
        {"nota.pdf": CONTENT},
        {"nota.pdf": CONTENT, "nota-2.pdf": CONTENT},
        {"nota.pdf": OTHER, "nota-2.pdf": CONTENT},
    ],
    ids=["same name", "two identical", "numbered name"],
)
def test_files_that_were_already_there_stay(
    tmp_path: Path, downloads_root: Path, disposal: Disposal, existing: dict[str, bytes]
) -> None:
    for label, scene in every_interruption(tmp_path, downloads_root, disposal, existing=existing):
        with Journal(scene.journal_path) as journal:
            reconcile(journal, duplicate_disposal=disposal)
            assert contents(scene.documents) == existing, f"{label}: after reconciling"
            settled = latest(journal)
            assert reconcile(journal, duplicate_disposal=disposal).total == 0, label
            assert latest(journal) == settled, f"{label}: reconciling again changed the record"

            for attempt in ("first", "second"):
                record = latest(journal)
                if record.state == "applied":
                    undo_operation(record, journal=journal)
                assert contents(scene.documents) == existing, f"{label}: after the {attempt} undo"

        if disposal == "trash":
            assert scene.source.read_bytes() == CONTENT, f"{label}: the source did not come back"


@pytest.mark.parametrize("existing", [{}, {"nota.pdf": OTHER}], ids=["free name", "name taken"])
def test_a_move_ordo_made_can_still_be_undone(
    tmp_path: Path, downloads_root: Path, existing: dict[str, bytes]
) -> None:
    for label, scene in every_interruption(tmp_path, downloads_root, "trash", existing=existing):
        with Journal(scene.journal_path) as journal:
            reconcile(journal, duplicate_disposal="trash")
            live = [*contents(scene.documents).values()].count(CONTENT) + scene.source.exists()
            assert live == 1, f"{label}: {live} live copies after reconciling"

            record = latest(journal)
            if record.state == "applied":
                assert undo_operation(record, journal=journal).reversed_, label

        assert scene.source.read_bytes() == CONTENT, label
        assert contents(scene.documents) == existing, label


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("saved_by", ["somebody else", "another move"])
def test_an_identical_file_saved_after_the_interruption_stays(
    tmp_path: Path, downloads_root: Path, disposal: Disposal, saved_by: str
) -> None:
    checked = 0
    for label, scene in every_interruption(tmp_path, downloads_root, disposal, existing={}):
        if scene.existing.exists():
            continue  # the move had already got that far
        checked += 1
        with Journal(scene.journal_path) as journal:
            if saved_by == "somebody else":
                scene.existing.write_bytes(CONTENT)
            else:
                second = replace(scene, source=scene.source.with_name("second.pdf"))
                second.source.write_bytes(CONTENT)
                assert execute(second.plan(), journal=journal, config=second.config()).moved

            interrupted = journal.pending()
            reconcile(journal, duplicate_disposal=disposal)
            assert scene.source.read_bytes() == CONTENT, f"{label}: the source is gone"
            assert contents(scene.documents) == {"nota.pdf": CONTENT}, label

            for row in interrupted:
                record = journal.get(row.id)
                assert record is not None
                undo_operation(record, journal=journal)
            assert scene.source.read_bytes() == CONTENT, f"{label}: after undo"
            assert contents(scene.documents) == {"nota.pdf": CONTENT}, f"{label}: after undo"
    assert checked > 3


@pytest.mark.parametrize("copy_is", ["kept", "gone"])
def test_another_file_under_the_old_name_does_not_hide_the_trash(
    tmp_path: Path, downloads_root: Path, copy_is: str
) -> None:
    existing = {"nota.pdf": CONTENT}
    checked = 0
    for label, scene in every_interruption(tmp_path, downloads_root, "trash", existing=existing):
        if scene.source.exists():
            continue  # it had not reached the trash yet
        checked += 1
        scene.source.write_bytes(OTHER)
        if copy_is == "gone":
            scene.existing.unlink()

        with Journal(scene.journal_path) as journal:
            trashed = latest(journal).trash_path
            assert trashed is not None, label
            report = reconcile(journal, duplicate_disposal="trash")
            record = latest(journal)
            assert not report.rolled_back, label
            if copy_is == "kept":
                assert [result.original_at for result in report.completed] == [trashed], label
                assert (record.state, record.deduplicated) == ("applied", True), label
                assert record.trash_path == trashed, label
                refusal = undo_operation(record, journal=journal).refusal
                assert refusal is not None, label
                assert str(trashed) in refusal, label
            else:
                only = f"the only copy ordo knows of is in the trash, at {trashed}"
                assert [only in result.detail for result in report.unresolved] == [True], label
                assert only in (record.error or ""), label
            assert trashed.read_bytes() == CONTENT, label

            assert scene.source.read_bytes() == OTHER, label
            scene.source.unlink()
            if copy_is == "kept":
                assert undo_operation(record, journal=journal).reversed_, label
                assert scene.source.read_bytes() == CONTENT, label
    assert checked > 1


@pytest.fixture
def home(tmp_path: Path, data_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home with the configuration that `ordo init` writes."""
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(data_home / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert CliRunner().invoke(app, ["init", "--yes"]).exit_code == 0
    (data_home / "ordo").mkdir(parents=True, exist_ok=True)
    return home


@pytest.mark.parametrize("copy_is", ["kept", "gone"])
def test_doctor_and_explain_say_where_the_original_is(
    home: Path, data_home: Path, copy_is: str
) -> None:
    source, documents = home / "Downloads" / "scan.pdf", home / "Documents"
    source.write_bytes(CONTENT)
    documents.mkdir(exist_ok=True)
    scene = Scene(source, documents, data_home / "ordo" / "journal.sqlite3", "trash")
    scene.existing.write_bytes(CONTENT)
    assert killed_during(scene, lambda _name, _at, when: when == "after" and not source.exists())
    source.write_bytes(OTHER)
    if copy_is == "gone":
        scene.existing.unlink()

    trashed = data_home / "Trash" / "files" / "scan.pdf"
    expected = {
        "doctor": f"the original is in the trash: {trashed}",
        "explain": f"in the trash  {trashed}",
        "undo": f"the file is still in the trash, at {trashed}",
    }
    if copy_is == "gone":
        only = f"the only copy ordo knows of is in the trash, at {trashed}"
        expected = {"doctor": only, "explain": only, "undo": "nothing to undo"}
    for command, words in expected.items():
        args = {"doctor": [], "explain": ["1"], "undo": ["--last"]}[command]
        said = CliRunner().invoke(app, [command, *args]).output
        assert words in said
        assert "untouched" not in said
    assert source.read_bytes() == OTHER
    assert trashed.read_bytes() == CONTENT


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
def test_doctor_follows_the_configured_disposal(
    home: Path, other_fs: Path, data_home: Path, disposal: Disposal
) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    assert 'duplicate_disposal = "trash"' in text
    config.write_text(
        text.replace('duplicate_disposal = "trash"', f'duplicate_disposal = "{disposal}"'),
        encoding="utf-8",
    )

    source = other_fs / "scan.pdf"
    source.write_bytes(CONTENT)
    documents = home / "Documents"
    scene = Scene(source, documents, data_home / "ordo" / "journal.sqlite3", disposal)
    # Stopped with the copy in place and the source not yet removed.
    assert killed_during(scene, lambda name, _at, when: (name, when) == ("link", "after"))
    assert source.exists()

    result = CliRunner().invoke(app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert not source.exists()
    assert (documents / "nota.pdf").read_bytes() == CONTENT
    trash = other_fs / f".Trash-{os.getuid()}" / "files"
    # With "unlink" too: the journal does not say on which device the copy is, so
    # it could be this very file, shown by another mount.
    assert [path.read_bytes() for path in trash.glob("scan*.pdf")] == [CONTENT]
    assert ("instead of being deleted" in result.output) is (disposal == "unlink")
