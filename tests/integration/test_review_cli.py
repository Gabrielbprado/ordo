"""End-to-end tests for assisted mode and `ordo review`.

A real config file, a real journal, real files being moved — and, for the
interactive walk, real keystrokes fed through the runner's stdin. The wiring is
the point: a queue nothing drains, or a rejection nothing remembers, would pass
every unit test in the tree and still be a feature that does not work.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.commands import review
from ordo.cli.main import app
from ordo.journal.store import Journal
from ordo.safety.forbidden import FORBIDDEN_PREFIXES

runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A self-contained home directory, isolated from the real one."""
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    # Wide enough for any path, as in `test_cli.py`.
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    yield root


def invoke(*args: str, keys: str | None = None) -> str:
    result = runner.invoke(app, list(args), input=keys)
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


def invoke_failing(*args: str, keys: str | None = None) -> str:
    result = runner.invoke(app, list(args), input=keys)
    assert result.exit_code != 0, f"`ordo {' '.join(args)}` should have failed:\n{result.output}"
    return result.output


def assisted(home: Path) -> None:
    """Initialize a home and put it in assisted mode."""
    invoke("init", "--yes")
    config = home / ".config" / "ordo" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace('mode = "shadow"', 'mode = "assisted"'),
        encoding="utf-8",
    )


def download(home: Path, name: str = "foto.png", content: str = "imagem") -> Path:
    path = home / "Downloads" / name
    path.write_text(content, encoding="utf-8")
    return path


def queue_one(home: Path, name: str = "foto.png") -> Path:
    """Scan a single download in assisted mode, leaving it queued."""
    target = download(home, name)
    invoke("scan", str(home / "Downloads"), "--apply")
    return target


class TestQueueing:
    def test_an_assisted_scan_queues_instead_of_moving(self, home: Path) -> None:
        assisted(home)
        target = download(home)

        output = invoke("scan", str(home / "Downloads"), "--apply")

        assert "awaiting_approval" in output, "the state column must say what the journal holds"
        assert target.exists(), "assisted mode moves nothing on its own"

    def test_scan_points_at_review_instead_of_saying_nothing(self, home: Path) -> None:
        """`--apply` that moves nothing and explains nothing is a dead end."""
        assisted(home)
        download(home)

        output = invoke("scan", str(home / "Downloads"), "--apply")

        assert "assisted" in output
        assert "ordo review" in output

    def test_run_in_assisted_mode_points_at_review_too(self, home: Path) -> None:
        assisted(home)
        target = download(home)

        output = invoke("run", str(target))

        assert "awaiting approval" in output
        assert "ordo review" in output

    def test_shadow_mode_now_offers_assisted_as_the_middle_rung(self, home: Path) -> None:
        invoke("init", "--yes")
        download(home)

        output = invoke("scan", str(home / "Downloads"), "--apply")

        assert 'mode = "assisted"' in output
        assert "it asks first" in output

    @pytest.mark.parametrize(
        ("disposal", "promise"),
        [
            ("trash", "Everything above is reversible with `ordo undo`."),
            (
                "unlink",
                "Everything above is reversible with `ordo undo`, "
                'except a duplicate that "unlink" deletes for good.',
            ),
        ],
    )
    def test_shadow_mode_promises_undo_only_for_what_it_can_undo(
        self, home: Path, disposal: str, promise: str
    ) -> None:
        invoke("init", "--yes")
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        old = 'duplicate_disposal = "trash"'
        assert old in text
        config.write_text(text.replace(old, f'duplicate_disposal = "{disposal}"'), "utf-8")
        download(home)

        output = invoke("scan", str(home / "Downloads"), "--apply")

        assert output.endswith(f"config.toml. {promise}\n")


class TestListing:
    def test_the_list_shows_the_queue_and_moves_nothing(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)

        output = invoke("review", "--list")

        assert "foto.png" in output
        assert "ready" in output
        assert "1 waiting" in output
        assert target.exists()

    def test_the_list_says_what_it_did_not_check(self, home: Path) -> None:
        """It skips the content hash, and must not imply otherwise."""
        assisted(home)
        queue_one(home)

        assert "only checks that they are still there" in invoke("review", "--list")

    def test_the_list_marks_a_file_that_is_gone(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)
        target.unlink()

        output = invoke("review", "--list")

        assert "no longer there" in output
        assert "1 cannot be approved" in output

    def test_an_empty_queue_in_shadow_mode_explains_why_it_is_empty(self, home: Path) -> None:
        """Otherwise you read about `ordo review`, run it, and learn nothing."""
        invoke("init", "--yes")

        output = invoke("review")

        assert "nothing is waiting" in output
        assert "shadow" in output
        assert 'mode = "assisted"' in output

    def test_an_empty_queue_in_assisted_mode_says_only_that(self, home: Path) -> None:
        assisted(home)

        output = invoke("review")

        assert "nothing is waiting" in output
        assert "shadow" not in output


class TestSettlingOneById:
    def test_approving_by_id_moves_the_file_and_undo_can_reverse_it(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)

        output = invoke("review", "--approve", "1")

        assert "moved" in output
        assert not target.exists()

        invoke("undo", "--last")
        assert target.exists(), "an approved move is an ordinary move, and reversible"

    def test_undo_since_counts_from_the_move_and_not_from_the_scan(self, home: Path) -> None:
        """A file can wait in the queue for longer than the window."""
        assisted(home)
        for name in ("a.png", "b.png", "c.png"):
            download(home, name, content=name)
        invoke("scan", str(home / "Downloads"), "--apply")
        with closing(sqlite3.connect(home / ".local/share/ordo/journal.sqlite3")) as database:
            database.execute("UPDATE operations SET created_at = '2026-01-01T00:00:00+00:00'")
            database.commit()
        for operation in ("2", "1", "3"):
            invoke("review", "--approve", operation)

        output = invoke("undo", "--since", "1h")

        assert re.findall(r"#(\d+) restored", output) == ["3", "1", "2"], "newest move first"
        assert len(list((home / "Downloads").iterdir())) == 3

    def test_undo_last_reverses_the_file_approved_last(self, home: Path) -> None:
        """Whatever its number: the queue can be settled in any order."""
        assisted(home)
        for name in ("a.png", "b.png"):
            download(home, name, content=name)
        invoke("scan", str(home / "Downloads"), "--apply")
        invoke("review", "--approve", "2")
        invoke("review", "--approve", "1")

        assert "#1 restored" in invoke("undo", "--last")
        assert "#2 restored" in invoke("undo", "--last")
        assert "nothing to undo" in invoke("undo", "--last")

    def test_approving_the_same_id_twice_moves_the_file_once(self, home: Path) -> None:
        assisted(home)
        queue_one(home)
        invoke("review", "--approve", "1")

        output = invoke_failing("review", "--approve", "1")

        assert "not settled" in output
        assert len(list((home / "Documents" / "imagens").iterdir())) == 1

    def test_approving_a_file_that_changed_is_refused(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)
        target.write_text("um documento completamente diferente", encoding="utf-8")

        output = invoke_failing("review", "--approve", "1")

        assert "has changed" in output
        assert target.exists(), "a refusal moves nothing"

    def test_rejecting_by_id_leaves_the_file_alone(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)

        output = invoke("review", "--reject", "1")

        assert "will not propose this again in assisted mode" in output
        assert target.exists()

    def test_an_unknown_id_fails_clearly(self, home: Path) -> None:
        assisted(home)
        assert "no operation #99" in invoke_failing("review", "--approve", "99")

    def test_two_instructions_at_once_are_refused(self, home: Path) -> None:
        assisted(home)
        queue_one(home)

        output = invoke_failing("review", "--approve", "1", "--reject", "1")

        assert "one thing at a time" in output


class TestRejectionSticks:
    def test_a_rejected_file_is_not_queued_again_by_the_next_scan(self, home: Path) -> None:
        """Without this, assisted mode re-asks every question you answered."""
        assisted(home)
        queue_one(home)
        invoke("review", "--reject", "1")

        invoke("scan", str(home / "Downloads"), "--apply")

        assert "nothing is waiting" in invoke("review")

    def test_a_rejected_file_shows_as_rejected_rather_than_disappearing(self, home: Path) -> None:
        """A file silently missing from a scan of the folder holding it is worse."""
        assisted(home)
        queue_one(home)
        invoke("review", "--reject", "1")

        output = invoke("scan", str(home / "Downloads"), "--apply")

        assert "foto.png" in output
        assert "rejected" in output
        assert "--requeue" in output

    def test_run_on_a_rejected_file_says_declined_rather_than_awaiting(self, home: Path) -> None:
        """It used to fall through and claim the move was queued, which was a lie."""
        assisted(home)
        target = queue_one(home)
        invoke("review", "--reject", "1")

        output = invoke("run", str(target))

        assert "declined" in output
        assert "awaiting approval" not in output
        assert "--requeue 1" in output

    def test_editing_the_file_makes_ordo_ask_again(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)
        invoke("review", "--reject", "1")
        target.write_text("outro documento inteiramente", encoding="utf-8")

        invoke("scan", str(home / "Downloads"), "--apply")

        assert "1 waiting" in invoke("review", "--list")

    def test_requeue_puts_a_rejected_operation_back(self, home: Path) -> None:
        assisted(home)
        queue_one(home)
        invoke("review", "--reject", "1")

        output = invoke("review", "--requeue", "1")

        assert "back in the queue" in output
        assert "1 waiting" in invoke("review", "--list")

    def test_requeueing_something_that_was_never_rejected_fails(self, home: Path) -> None:
        assisted(home)
        queue_one(home)

        assert "not settled" in invoke_failing("review", "--requeue", "1")


class TestWalkingTheQueue:
    def test_approving_on_a_and_rejecting_on_r(self, home: Path) -> None:
        assisted(home)
        first = download(home, "a-foto.png")
        second = download(home, "b-foto.png", content="outra imagem")
        invoke("scan", str(home / "Downloads"), "--apply")

        output = invoke("review", keys="a\nr\n")

        assert not first.exists(), "the first was approved"
        assert second.exists(), "the second was rejected"
        assert "1 approved, 1 rejected, 0 left in the queue" in output

    def test_another_reviewer_moves_the_file_while_the_prompt_is_open(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assisted(home)
        target = queue_one(home)

        def reject_after_approval(*, stale: str | None) -> str:
            invoke("review", "--approve", "1")
            return "r"

        monkeypatch.setattr(review, "_ask", reject_after_approval)
        output = invoke("review")

        assert "no longer queued" in output
        assert "0 approved, 0 rejected, 0 left in the queue" in output
        invoke("undo", "1")
        assert target.read_text(encoding="utf-8") == "imagem"

    def test_pressing_enter_leaves_an_operation_queued(self, home: Path) -> None:
        """Skip is the default: the safe answer about moving a file is to not."""
        assisted(home)
        target = queue_one(home)

        output = invoke("review", keys="\n")

        assert target.exists()
        assert "0 approved, 0 rejected, 1 left in the queue" in output
        assert "pick up where you left off" in output

    def test_quitting_leaves_the_rest_of_the_queue_alone(self, home: Path) -> None:
        assisted(home)
        download(home, "a-foto.png")
        second = download(home, "b-foto.png", content="outra imagem")
        invoke("scan", str(home / "Downloads"), "--apply")

        output = invoke("review", keys="a\nq\n")

        assert second.exists()
        assert "1 approved, 0 rejected, 1 left in the queue" in output

    def test_a_queued_file_that_changed_can_only_be_rejected(self, home: Path) -> None:
        """Approve is not merely unwise here; it is unavailable."""
        assisted(home)
        target = queue_one(home)
        target.write_text("um documento completamente diferente", encoding="utf-8")

        output = invoke("review", keys="s\n")

        assert "no longer current" in output
        assert "[a]pprove" not in output
        assert "[r]eject" in output

    def test_with_no_terminal_it_says_so_instead_of_hanging(self, home: Path) -> None:
        """cron, a pipe, a CI job — every alternative is non-interactive."""
        assisted(home)
        queue_one(home)

        output = invoke_failing("review")

        assert "nothing was read from the terminal" in output
        assert "--list" in output

    def test_the_walk_says_that_what_it_approved_is_reversible(self, home: Path) -> None:
        assisted(home)
        queue_one(home)

        assert "ordo undo" in invoke("review", keys="a\n")


WARNING = "so approving deletes this one for good"
DELETED = "This file was deleted for good, so `ordo undo` cannot bring it back."
#: The last line when everything can be undone.
REVERSIBLE = "\nEverything approved is reversible with `ordo undo`.\n"


class TestDuplicates:
    """Two files with one content and, once they are renamed, one name."""

    @pytest.fixture
    def queued(self, home: Path) -> Callable[[str], tuple[Path, Path]]:
        def queue(disposal: str) -> tuple[Path, Path]:
            assisted(home)
            config = home / ".config" / "ordo" / "config.toml"
            text = config.read_text(encoding="utf-8")
            old = 'duplicate_disposal = "trash"'
            assert old in text
            config.write_text(text.replace(old, f'duplicate_disposal = "{disposal}"'), "utf-8")
            files = download(home, "a (1).png"), download(home, "a 1.png")
            invoke("scan", str(home / "Downloads"), "--apply")
            return files

        return queue

    def test_it_says_that_a_duplicate_is_deleted_before_it_asks(
        self, queued: Callable[[str], tuple[Path, Path]]
    ) -> None:
        first, second = queued("unlink")

        output = invoke("review", keys="a\na\n")

        about_the_first, about_the_second = output.split("operation #2")
        assert WARNING not in about_the_first, "nothing was there yet"
        warned, asked = about_the_second.index(WARNING), about_the_second.index("[a]pprove")
        assert warned < asked < about_the_second.index(DELETED)
        assert output.count(DELETED) == 1
        assert "\nEverything else approved is reversible with `ordo undo`.\n" in output
        assert not first.exists()
        assert not second.exists()
        assert "ordo kept no copy" in invoke_failing("undo", "2")
        invoke("undo", "1")
        assert first.read_text(encoding="utf-8") == "imagem"

    def test_nothing_is_promised_if_everything_was_deleted(
        self, queued: Callable[[str], tuple[Path, Path]]
    ) -> None:
        queued("unlink")
        assert DELETED not in invoke("review", "--approve", "1")

        output = invoke("review", keys="a\n")

        assert DELETED in output
        assert "is reversible" not in output

    def test_a_duplicate_that_is_not_approved_stays(
        self, queued: Callable[[str], tuple[Path, Path]]
    ) -> None:
        _, second = queued("unlink")
        invoke("review", "--approve", "1")

        output = invoke("review", keys="s\n")

        assert WARNING in output
        assert DELETED not in output
        assert second.exists()

    def test_approving_by_id_says_that_it_was_deleted(
        self, queued: Callable[[str], tuple[Path, Path]]
    ) -> None:
        _, second = queued("unlink")
        invoke("review", "--approve", "1")

        assert DELETED in invoke("review", "--approve", "2")

        assert not second.exists()

    def test_nothing_is_said_about_deleting_if_it_goes_to_the_trash(
        self, queued: Callable[[str], tuple[Path, Path]]
    ) -> None:
        _, second = queued("trash")

        output = invoke("review", keys="a\na\n")

        assert "deleted" not in output
        assert "deletes" not in output
        assert "warning" not in output
        assert output.endswith(REVERSIBLE)
        invoke("undo", "2")
        assert second.read_text(encoding="utf-8") == "imagem"

    @pytest.mark.parametrize("by_id", [False, True])
    def test_a_duplicate_on_another_device_is_not_deleted(
        self,
        *,
        home: Path,
        other_fs: Path,
        monkeypatch: pytest.MonkeyPatch,
        queued: Callable[[str], tuple[Path, Path]],
        by_id: bool,
    ) -> None:
        # That device is under /dev, where ordo refuses to put anything.
        allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
        monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
        (home / "Documents").symlink_to(other_fs)
        _, second = queued("unlink")
        invoke("review", "--approve", "1")

        output = invoke("review", "--approve", "2") if by_id else invoke("review", keys="a\n")

        assert WARNING not in output
        assert DELETED not in output
        assert "This file went to the trash instead of being deleted" in output
        assert by_id or output.endswith(REVERSIBLE)
        invoke("undo", "2")
        assert second.read_text(encoding="utf-8") == "imagem"


class TestDoctorAndPurge:
    def test_doctor_reports_the_approval_backlog_and_points_at_review(self, home: Path) -> None:
        assisted(home)
        queue_one(home)

        output = invoke("doctor")

        assert "approval queue" in output
        assert "1 operation(s) waiting for you" in output
        assert "ordo review" in output
        assert "All good" in output, "a backlog is a to-do, not a fault"

    def test_doctor_says_when_something_queued_can_no_longer_be_approved(self, home: Path) -> None:
        assisted(home)
        target = queue_one(home)
        target.unlink()

        assert "cannot be approved as they stand" in invoke("doctor")

    def test_doctor_is_silent_about_an_empty_queue(self, home: Path) -> None:
        assisted(home)
        assert "approval queue" not in invoke("doctor")

    @pytest.mark.parametrize("command", [("doctor",), ("purge", "--older-than", "180", "--yes")])
    def test_a_move_approved_after_a_long_wait_can_still_be_undone(
        self, home: Path, command: tuple[str, ...]
    ) -> None:
        assisted(home)
        target = queue_one(home)
        long_ago = (datetime.now(UTC) - timedelta(days=200)).isoformat()
        with Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3") as journal:
            journal._connection.execute("UPDATE operations SET created_at = ?", (long_ago,))
        invoke("review", "--approve", "1")
        assert not target.exists()

        output = invoke(*command)

        assert "will be removed on the next run" not in output
        assert "restored to ~/Downloads/foto.png" in invoke("undo", "1")
        assert target.read_text(encoding="utf-8") == "imagem"

    def test_purge_says_that_erasing_forgets_a_rejection(self, home: Path) -> None:
        assisted(home)
        queue_one(home)
        invoke("review", "--reject", "1")

        output = invoke("purge")

        assert "will ask about those files again" in output
