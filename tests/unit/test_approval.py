"""Unit tests for approving and rejecting what assisted mode queued.

The theme running through all of them is the gap. In `auto` the record handed
to the executor is microseconds old; here it may be a week old, and every test
below is about something that can have changed in between.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from ordo.config.loader import parse_config
from ordo.config.models import Config
from ordo.journal.store import Journal, OperationRecord
from ordo.pipeline.approval import (
    approve_operation,
    reject_operation,
    requeue_operation,
    stale_reason,
)
from ordo.pipeline.decision import FileCandidate
from ordo.pipeline.executor import execute
from ordo.pipeline.planner import plan_operation
from ordo.pipeline.router import route
from ordo.pipeline.undo import undo_operation

CONFIG = """
version = 1
mode = "assisted"

[triage]
destination = "{home}/Documentos/_triagem"

[[watch]]
path = "{home}/Downloads"

[[categories]]
slug = "imagens"
label = "Imagens"
destination = "{home}/{imagens}"

[[rules]]
name = "imagens"
category = "imagens"
extensions = ["jpg", "png"]
"""

#: The same configuration with the `imagens` category taken out, for the case
#: where a queued row names a category the user has since deleted.
CONFIG_WITHOUT_IMAGENS = """
version = 1
mode = "assisted"

[triage]
destination = "{home}/Documentos/_triagem"

[[watch]]
path = "{home}/Downloads"

[[categories]]
slug = "outra"
label = "Outra"
destination = "{home}/Outra"
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "Downloads").mkdir()
    return tmp_path


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    with Journal(tmp_path / "journal.sqlite3") as opened:
        yield opened


def build_config(home: Path, *, imagens: str = "Imagens") -> Config:
    return parse_config(CONFIG.format(home=home, imagens=imagens))


def queued(home: Path, journal: Journal, config: Config, name: str = "foto.png") -> OperationRecord:
    """Put one file through the pipeline in assisted mode and return its row."""
    path = home / "Downloads" / name
    path.write_text("conteudo", encoding="utf-8")
    file_candidate = FileCandidate.from_path(path)
    outcome = route(file_candidate, config)
    operation = plan_operation(
        file_candidate, outcome.decision, config, content_hash=outcome.content_hash
    )
    result = execute(operation, journal=journal, config=config)
    assert result.record.state == "awaiting_approval"
    return result.record


class TestApproving:
    def test_approving_a_file_that_is_already_there_moves_nothing(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)
        # Filed by hand while it waited, keeping the original name as well.
        record.planned_path.parent.mkdir(parents=True, exist_ok=True)
        record.planned_path.hardlink_to(record.source_path)

        result = approve_operation(record, journal=journal, config=config)

        assert record.source_path.exists()
        assert record.planned_path.exists()
        assert result.outcome == "in_place"
        assert result.settled is True

    def test_approving_a_queued_operation_moves_the_file(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)

        result = approve_operation(record, journal=journal, config=config)

        assert result.outcome == "applied"
        assert result.settled is True
        assert result.final_path is not None
        assert result.final_path.exists()
        assert not (home / "Downloads" / "foto.png").exists()

        settled = journal.get(record.id)
        assert settled is not None
        assert settled.state == "applied"

    def test_approving_something_that_is_not_queued_is_refused_rather_than_raised(
        self, home: Path, journal: Journal
    ) -> None:
        """A queue is walked in bulk; one bad row must not abort the other forty."""
        config = build_config(home)
        record = queued(home, journal, config)
        journal.mark_rejected(record.id)
        stale = journal.get(record.id)
        assert stale is not None

        result = approve_operation(stale, journal=journal, config=config)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "rejected" in result.refusal

    def test_approving_twice_moves_the_file_once(self, home: Path, journal: Journal) -> None:
        config = build_config(home)
        record = queued(home, journal, config)

        first = approve_operation(record, journal=journal, config=config)
        second = approve_operation(record, journal=journal, config=config)

        assert first.outcome == "applied"
        assert second.outcome == "refused"
        assert list((home / "Imagens").iterdir()) == [first.final_path]

    def test_a_source_that_changed_since_it_was_queued_is_refused(
        self, home: Path, journal: Journal
    ) -> None:
        """The point of the whole module: approval may come a week later."""
        config = build_config(home)
        record = queued(home, journal, config)
        (home / "Downloads" / "foto.png").write_text("outra coisa inteiramente", encoding="utf-8")

        result = approve_operation(record, journal=journal, config=config)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "has changed" in result.refusal
        assert (home / "Downloads" / "foto.png").exists(), "a refusal moves nothing"

    def test_a_source_edited_without_changing_its_size_is_still_refused(
        self, home: Path, journal: Journal
    ) -> None:
        """The size check is a fast negative, never the whole check."""
        config = build_config(home)
        record = queued(home, journal, config)
        # An anagram of the original: the same eight bytes, rearranged.
        (home / "Downloads" / "foto.png").write_text("oetnudoc", encoding="utf-8")

        result = approve_operation(record, journal=journal, config=config)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "ordo has not read" in result.refusal

    def test_a_source_that_vanished_since_it_was_queued_is_refused(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)
        (home / "Downloads" / "foto.png").unlink()

        result = approve_operation(record, journal=journal, config=config)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "no longer there" in result.refusal

    def test_a_source_replaced_by_a_symlink_is_refused(self, home: Path, journal: Journal) -> None:
        config = build_config(home)
        record = queued(home, journal, config)
        source = home / "Downloads" / "foto.png"
        elsewhere = home / "outro.png"
        source.rename(elsewhere)
        source.symlink_to(elsewhere)

        result = approve_operation(record, journal=journal, config=config)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "symlink" in result.refusal

    def test_a_refusal_leaves_the_operation_in_the_queue_and_writes_nothing(
        self, home: Path, journal: Journal
    ) -> None:
        """`mark_failed` claims a move was attempted, and none was.

        It also has to stay read-only because `--list` and `doctor` ask the
        same question: an evaluation that changed state would mean that looking
        at the queue drains it.
        """
        config = build_config(home)
        record = queued(home, journal, config)
        (home / "Downloads" / "foto.png").write_text("editado", encoding="utf-8")

        approve_operation(record, journal=journal, config=config)

        after = journal.get(record.id)
        assert after is not None
        assert after.state == "awaiting_approval"
        assert after.error is None
        assert [row.id for row in journal.awaiting_approval()] == [record.id]

    def test_a_category_deleted_from_the_configuration_is_refused_by_name(
        self, home: Path, journal: Journal
    ) -> None:
        """Not as an allow-list message about a path nobody recognises."""
        config = build_config(home)
        record = queued(home, journal, config)
        without = parse_config(CONFIG_WITHOUT_IMAGENS.format(home=home))

        result = approve_operation(record, journal=journal, config=without)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "'imagens' is no longer declared" in result.refusal

    def test_a_category_that_moved_is_refused_rather_than_filed_in_the_old_place(
        self, home: Path, journal: Journal
    ) -> None:
        """Edit a destination, approve a week-old item, and it would land wrong."""
        config = build_config(home)
        record = queued(home, journal, config)
        moved = build_config(home, imagens="Fotos")

        result = approve_operation(record, journal=journal, config=moved)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "now goes to" in result.refusal
        assert not (home / "Fotos").exists()
        assert (home / "Downloads" / "foto.png").exists()

    def test_a_destination_directory_deleted_from_disk_is_simply_recreated(
        self, home: Path, journal: Journal
    ) -> None:
        """Inside the allow-list, so this is not staleness — it just works."""
        config = build_config(home)
        record = queued(home, journal, config)
        assert not (home / "Imagens").exists()

        result = approve_operation(record, journal=journal, config=config)

        assert result.outcome == "applied"
        assert result.final_path is not None
        assert result.final_path.parent == home / "Imagens"
        assert result.final_path.exists()


class TestStaleReason:
    def test_a_current_operation_has_no_reason(self, home: Path, journal: Journal) -> None:
        config = build_config(home)
        record = queued(home, journal, config)

        assert stale_reason(record, config=config) is None

    def test_skipping_the_content_check_still_notices_a_missing_file(
        self, home: Path, journal: Journal
    ) -> None:
        """What `--list` and `doctor` use: cheap, and still honest about the file."""
        config = build_config(home)
        record = queued(home, journal, config)
        (home / "Downloads" / "foto.png").unlink()

        reason = stale_reason(record, config=config, verify_content=False)

        assert reason is not None
        assert "no longer there" in reason

    def test_skipping_the_content_check_misses_an_edit_that_kept_the_size(
        self, home: Path, journal: Journal
    ) -> None:
        """Stated as a test because the commands that use it say so on screen."""
        config = build_config(home)
        record = queued(home, journal, config)
        # An anagram of the original: the same eight bytes, rearranged.
        (home / "Downloads" / "foto.png").write_text("oetnudoc", encoding="utf-8")

        assert stale_reason(record, config=config, verify_content=False) is None
        assert stale_reason(record, config=config) is not None


class TestRejecting:
    def test_rejecting_records_the_rejection_and_never_touches_the_file(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)

        result = reject_operation(record, journal=journal)

        assert result.outcome == "rejected"
        assert result.settled is True
        assert (home / "Downloads" / "foto.png").exists()

        settled = journal.get(record.id)
        assert settled is not None
        assert settled.state == "rejected"
        assert settled.rejected_at is not None

    def test_late_rejection_leaves_the_other_reviewers_move_undoable(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)
        with Journal(journal.path) as other:
            assert approve_operation(record, journal=other, config=config).outcome == "applied"
        applied = journal.get(record.id)
        assert applied is not None and applied.state == "applied"

        result = reject_operation(record, journal=journal)

        assert result.outcome == "refused"
        assert result.refusal is not None and "no longer queued" in result.refusal
        current = journal.get(record.id)
        assert current == applied
        assert undo_operation(current, journal=journal).reversed_
        assert record.source_path.read_text(encoding="utf-8") == "conteudo"
        assert not applied.final_path.exists()

    def test_rejecting_something_already_settled_is_refused(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)
        approve_operation(record, journal=journal, config=config)
        applied = journal.get(record.id)
        assert applied is not None

        result = reject_operation(applied, journal=journal)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "applied" in result.refusal


class TestRequeueing:
    def test_requeueing_puts_a_rejected_operation_back(self, home: Path, journal: Journal) -> None:
        """The undo for the only sticky thing `ordo review` does."""
        config = build_config(home)
        record = queued(home, journal, config)
        reject_operation(record, journal=journal)
        rejected = journal.get(record.id)
        assert rejected is not None

        result = requeue_operation(rejected, journal=journal)

        assert result.outcome == "requeued"
        assert [row.id for row in journal.awaiting_approval()] == [record.id]

        back = journal.get(record.id)
        assert back is not None
        assert back.rejected_at is None, "a row that is queued again is no longer rejected"

    def test_late_requeue_cannot_put_an_applied_move_back_in_the_queue(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)
        assert reject_operation(record, journal=journal).outcome == "rejected"
        rejected = journal.get(record.id)
        assert rejected is not None

        with Journal(journal.path) as other:
            assert requeue_operation(rejected, journal=other).outcome == "requeued"
            assert approve_operation(record, journal=other, config=config).outcome == "applied"
        applied = journal.get(record.id)
        assert applied is not None and applied.state == "applied"

        result = requeue_operation(rejected, journal=journal)

        assert result.outcome == "refused"
        assert result.refusal is not None and "no longer rejected" in result.refusal
        assert journal.get(record.id) == applied

    def test_requeueing_something_that_was_never_rejected_is_refused(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        record = queued(home, journal, config)

        result = requeue_operation(record, journal=journal)

        assert result.outcome == "refused"
        assert result.refusal is not None
        assert "awaiting_approval" in result.refusal
