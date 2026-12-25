"""`ordo doctor` while another ordo is in the middle of a move.

A child process runs the real command and stops between the journal entry and
the placement until it is told to go on, so nothing here depends on timing.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from ordo.journal.store import Journal, OperationRecord
from ordo.safety.fsops import hash_file

#: Runs `ordo` with its arguments, and waits for a line before placing a file.
HELD = """
import sys
from ordo.cli.main import main
from ordo.pipeline import executor

place = executor.safe_move

def wait_then_place(*args, **kwargs):
    print("holding", flush=True)
    sys.stdin.readline()
    return place(*args, **kwargs)

executor.safe_move = wait_then_place
main()
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / "state"))
    # Wide enough for any path, as in `test_cli.py`.
    monkeypatch.setenv("COLUMNS", "10000")
    ordo("init", "--yes")
    # These run in a process of their own, where the files really are this new.
    config = root / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    assert "stable_seconds = 5" in text
    config.write_text(text.replace("stable_seconds = 5", "stable_seconds = 0"), encoding="utf-8")
    return root


def ordo(*args: str, code: int = 0) -> str:
    """Run a command in a process of its own."""
    done = subprocess.run(
        [sys.executable, "-m", "ordo.cli.main", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == code, done.stdout + done.stderr
    return done.stdout


def set_mode(home: Path, mode: str) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    assert 'mode = "shadow"' in text
    config.write_text(text.replace('mode = "shadow"', f'mode = "{mode}"'), encoding="utf-8")


def operations(home: Path) -> list[OperationRecord]:
    with Journal(home / "state" / "journal.sqlite3") as journal:
        return journal.recent()


@contextmanager
def held(*args: str) -> Iterator[subprocess.Popen[str]]:
    """The command, stopped with its row `pending` and nothing placed yet."""
    with subprocess.Popen(
        [sys.executable, "-c", HELD, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        try:
            assert process.stdout is not None
            seen = []
            for line in process.stdout:
                seen.append(line)
                if line == "holding\n":
                    break
            else:
                pytest.fail("the move never started:\n" + "".join(seen))
            yield process
        finally:
            process.kill()


@pytest.fixture(params=["scan", "run", "review"])
def command(request: pytest.FixtureRequest, home: Path) -> list[str]:
    """A command about to move `foto.png`, by each way there is to start one."""
    source = home / "Downloads" / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    if request.param == "review":
        set_mode(home, "assisted")
        ordo("scan", str(source.parent), "--apply")
        return ["review", "--approve", str(operations(home)[0].id)]
    set_mode(home, "auto")
    if request.param == "run":
        return ["run", str(source)]
    return ["scan", str(source.parent), "--apply"]


def test_doctor_leaves_it_alone_and_it_finishes(home: Path, command: list[str]) -> None:
    source = home / "Downloads" / "foto.png"
    with held(*command) as move:
        output = ordo("doctor")
        assert "1 operation(s) another ordo is carrying out now, left alone" in output
        assert "interrupted" not in output
        assert [record.state for record in operations(home)] == ["pending"]

        rest, _ = move.communicate("\n", timeout=60)
        assert move.returncode == 0, rest

    [record] = operations(home)
    assert record.state == "applied"
    assert not source.exists()
    assert record.final_path.read_text(encoding="utf-8") == "imagem"

    ordo("undo", "--last")
    assert source.read_text(encoding="utf-8") == "imagem"


def test_doctor_settles_it_once_its_process_is_gone(home: Path, command: list[str]) -> None:
    with held(*command) as move:
        move.kill()
        move.wait(timeout=60)

        output = ordo("doctor")

    assert "1 interrupted operation(s): 0 completed, 1 rolled back" in output
    assert "left alone" not in output
    assert [record.state for record in operations(home)] == ["failed"]
    assert (home / "Downloads" / "foto.png").exists()


def test_an_interrupted_move_is_settled_while_another_one_runs(home: Path) -> None:
    set_mode(home, "auto")
    downloads = home / "Downloads"
    for name in ("a.png", "b.png"):
        (downloads / name).write_text(name, encoding="utf-8")
    with held("run", str(downloads / "a.png")) as interrupted:
        interrupted.kill()
        interrupted.wait(timeout=60)

    with held("run", str(downloads / "b.png")) as move:
        output = ordo("doctor")
        assert "1 operation(s) another ordo is carrying out now" in output
        assert "1 interrupted operation(s): 0 completed, 1 rolled back" in output
        move.communicate("\n", timeout=60)

    states = {record.source_path.name: record.state for record in operations(home)}
    assert states == {"a.png": "failed", "b.png": "applied"}


def test_doctor_reports_an_only_copy_until_it_is_dealt_with(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "1000")
    set_mode(home, "auto")
    downloads = home / "Downloads"
    for name in ("foto.png", "outra.png"):
        (downloads / name).write_text(name, encoding="utf-8")
    with held("run", str(downloads / "foto.png")) as move:
        move.kill()
        move.wait(timeout=60)
    folder = operations(home)[0].planned_path.parent
    # What a move to another disk leaves if the new name never got written.
    copy = (downloads / "foto.png").rename(folder / ".ordo-tmp-deadbeef")

    for _ in range(3):
        output = ordo("doctor", code=1)
        assert f"the only copy ordo can find in ~/{copy.relative_to(home)}" in output
        assert "All good" not in output

    with held("run", str(downloads / "outra.png")) as move:
        assert copy.name not in ordo("doctor"), "something is being moved in there"
        move.communicate("\n", timeout=60)
    assert copy.name in ordo("doctor", code=1)

    # Once the history is erased, ordo does not know what the copy is.
    ordo("purge", "--all", "--yes")
    ordo("doctor")
    assert copy.read_text(encoding="utf-8") == "foto.png"


def test_a_row_from_an_earlier_version_is_settled(home: Path) -> None:
    """Those versions held nothing, so there is a `pending` row and no lock file."""
    source = home / "Downloads" / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    ordo("scan", str(source.parent))
    assert hash_file(source)[0] == operations(home)[0].content_hash
    with Journal(home / "state" / "journal.sqlite3") as journal, journal.transaction() as cursor:
        cursor.execute("UPDATE operations SET state = 'pending'")
    assert not (home / "state" / "journal.sqlite3.lock").exists()

    assert "1 interrupted operation(s)" in ordo("doctor")
    assert [record.state for record in operations(home)] == ["failed"]


def test_two_reviews_cannot_approve_the_same_move(home: Path) -> None:
    source = home / "Downloads" / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    set_mode(home, "assisted")
    ordo("scan", str(source.parent), "--apply")
    approve = ["review", "--approve", str(operations(home)[0].id)]

    with held(*approve) as move:
        assert "only a queued operation can be approved" in ordo(*approve, code=1)
        move.communicate("\n", timeout=60)

    assert [record.state for record in operations(home)] == ["applied"]


def test_the_lock_file_is_private_and_stays_empty(home: Path) -> None:
    source = home / "Downloads" / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    set_mode(home, "auto")
    ordo("run", str(source))

    info = (home / "state" / "journal.sqlite3.lock").stat()
    assert info.st_mode & 0o777 == 0o600
    assert info.st_size == 0
