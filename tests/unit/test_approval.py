"""Unit tests for approving and rejecting what assisted mode queued.

The theme running through all of them is the gap. In `auto` the record handed
to the executor is microseconds old; here it may be a week old, and every test
below is about something that can have changed in between.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from ordo.config.loader import parse_config
from ordo.config.models import Config
from ordo.errors import HandledElsewhereError
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.approval import (
    approve_operation,
    approve_plan,
    reject_operation,
    reject_plan,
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


def planned(home: Path, config: Config, name: str = "foto.png") -> PlannedOperation:
    """The plan for one new file, which nothing has recorded."""
    path = home / "Downloads" / name
    path.write_text("conteudo", encoding="utf-8")
    file_candidate = FileCandidate.from_path(path)
    outcome = route(file_candidate, config)
    return plan_operation(
        file_candidate, outcome.decision, config, content_hash=outcome.content_hash
    )


def queued(home: Path, journal: Journal, config: Config, name: str = "foto.png") -> OperationRecord:
    """Put one file through the pipeline in assisted mode and return its row."""
    result = execute(planned(home, config, name), journal=journal, config=config)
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


def in_mode(config: Config, mode: str) -> Config:
    return config.model_copy(update={"mode": mode})


class TestAnsweringAboutAPlan:
    """The window asks about a move that no mode has queued."""

    @pytest.mark.parametrize("mode", ["shadow", "assisted", "auto"])
    def test_approving_moves_the_file_in_every_mode_and_can_be_undone(
        self, home: Path, journal: Journal, mode: str
    ) -> None:
        config = in_mode(build_config(home), mode)
        operation = planned(home, config)

        result = approve_plan(operation, journal=journal, config=config)

        assert result.outcome == "applied"
        assert result.operation_id is not None
        record = journal.get(result.operation_id)
        assert record is not None and record.state == "applied"
        assert record.mode == "assisted", "a person was asked"
        assert record.final_path.read_text(encoding="utf-8") == "conteudo"
        assert undo_operation(record, journal=journal).reversed_
        assert operation.source_path.exists()
        assert config.mode == mode

    @pytest.mark.parametrize(
        ("change", "said"),
        [
            (lambda path: path.unlink(), "no longer there"),
            (lambda path: path.write_text("oetnudoc"), "has changed since ordo planned this"),
            (lambda path: path.write_text("outra coisa"), "has changed since ordo planned this"),
        ],
    )
    def test_a_refusal_records_nothing(
        self, home: Path, journal: Journal, change: Callable[[Path], object], said: str
    ) -> None:
        config = in_mode(build_config(home), "shadow")
        operation = planned(home, config)
        change(operation.source_path)

        result = approve_plan(operation, journal=journal, config=config)

        assert result.outcome == "refused"
        assert result.refusal is not None and said in result.refusal
        assert result.operation_id is None
        assert journal.count_by_state() == {}
        assert not (home / "Imagens").exists()

    def test_a_destination_outside_the_allowed_folders_is_refused(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        operation = planned(home, config)
        moved = build_config(home, imagens="Fotos")

        result = approve_plan(operation, journal=journal, config=moved)

        assert result.outcome == "refused"
        assert operation.source_path.exists()
        assert journal.count_by_state() == {}

    def test_an_answer_settles_the_question_that_was_queued(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        operations = [planned(home, config, name) for name in ("a.png", "b.png")]
        rows = [execute(each, journal=journal, config=config).record for each in operations]

        approved = approve_plan(operations[0], journal=journal, config=config)
        rejected = reject_plan(operations[1], journal=journal, config=config)

        assert [approved.operation_id, rejected.operation_id] == [row.id for row in rows]
        assert journal.count_by_state() == {"applied": 1, "rejected": 1}

    def test_a_rejection_is_remembered_and_can_be_taken_back(
        self, home: Path, journal: Journal
    ) -> None:
        config = in_mode(build_config(home), "shadow")
        operation = planned(home, config)

        first = reject_plan(operation, journal=journal, config=config)
        again = reject_plan(operation, journal=journal, config=config)

        assert first.outcome == again.outcome == "rejected"
        assert first.operation_id == again.operation_id
        assert operation.source_path.exists()
        asked = execute(operation, journal=journal, config=in_mode(config, "assisted"))
        assert asked.record.state == "rejected", "assisted mode does not ask again"

        assert approve_plan(operation, journal=journal, config=config).outcome == "applied"
        assert journal.count_by_state() == {"applied": 1}

    def test_a_file_that_another_process_is_moving_is_left_to_it(
        self, home: Path, journal: Journal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config = build_config(home)
        operation = planned(home, config)

        def taken(_self: Journal, source: Path) -> None:
            raise HandledElsewhereError(str(source))

        monkeypatch.setattr(Journal, "ensure_not_handled_elsewhere", taken)
        with pytest.raises(HandledElsewhereError):
            approve_plan(operation, journal=journal, config=config)
        assert operation.source_path.exists()
        assert journal.count_by_state() == {}

    def test_the_reasoning_of_a_model_is_kept_only_when_asked_to(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home)
        for name, keep in (("a.png", True), ("b.png", False)):
            privacy = config.privacy.model_copy(update={"keep_reasoning": keep})
            result = approve_plan(
                replace(planned(home, config, name), reasoning="a palm tree"),
                journal=journal,
                config=config.model_copy(update={"privacy": privacy}),
            )
            assert result.operation_id is not None
            record = journal.get(result.operation_id)
            assert record is not None
            assert record.reasoning == ("a palm tree" if keep else "")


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
