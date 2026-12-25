"""Unit tests for routing, naming, planning, executing and undoing."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from ordo.config.loader import parse_config
from ordo.config.models import TRIAGE_SLUG, Config, NamingConfig, Rule
from ordo.errors import PathEscapeError
from ordo.journal.store import Journal
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.executor import execute
from ordo.pipeline.naming import build_filename
from ordo.pipeline.planner import plan_operation
from ordo.pipeline.router import route, should_consider
from ordo.pipeline.rules import match_rules
from ordo.pipeline.undo import undo_operation

CONFIG = """
version = 1
mode = "{mode}"

[triage]
destination = "{home}/Documentos/_triagem"

[[watch]]
path = "{home}/Downloads"

[[categories]]
slug = "nf"
label = "Notas fiscais"
destination = "{home}/Documentos/financeiro/notas"

[[categories]]
slug = "imagens"
label = "Imagens"
destination = "{home}/Imagens"

[[rules]]
name = "imagens"
category = "imagens"
extensions = ["jpg", "png"]

[[rules]]
name = "notas"
category = "nf"
name_pattern = "(?i)nota|nfe"
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "Downloads").mkdir()
    return tmp_path


def build_config(home: Path, mode: str = "auto") -> Config:
    return parse_config(CONFIG.format(home=home, mode=mode))


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    with Journal(tmp_path / "journal.sqlite3") as opened:
        yield opened


def candidate(home: Path, name: str, content: str = "conteudo") -> FileCandidate:
    path = home / "Downloads" / name
    path.write_text(content, encoding="utf-8")
    return FileCandidate.from_path(path)


class TestRules:
    def test_extension_rule_matches(self, home: Path) -> None:
        config = build_config(home)
        decision = match_rules(candidate(home, "foto.JPG"), config.rules)

        assert decision is not None
        assert decision.category == "imagens"
        assert decision.decided_by == "rule"
        assert "extension 'jpg'" in decision.detail

    def test_name_pattern_rule_matches(self, home: Path) -> None:
        config = build_config(home)
        decision = match_rules(candidate(home, "NOTA-fiscal-123.pdf"), config.rules)

        assert decision is not None
        assert decision.category == "nf"

    def test_first_matching_rule_wins(self, home: Path) -> None:
        # `nota.jpg` matches both rules; the earlier one is declared first.
        config = build_config(home)
        decision = match_rules(candidate(home, "nota.jpg"), config.rules)

        assert decision is not None
        assert decision.category == "imagens"

    def test_no_match_returns_none(self, home: Path) -> None:
        config = build_config(home)
        assert match_rules(candidate(home, "manual.pdf"), config.rules) is None

    def test_size_bounds_are_respected(self, home: Path) -> None:
        rules = (Rule(name="grandes", category="nf", extensions=("bin",), min_size_bytes=100),)
        small = candidate(home, "pequeno.bin", "x")

        assert match_rules(small, rules) is None

        big = candidate(home, "grande.bin", "x" * 200)
        decision = match_rules(big, rules)
        assert decision is not None
        assert "size >= 100 bytes" in decision.detail

    def test_all_declared_conditions_must_hold(self, home: Path) -> None:
        rules = (Rule(name="ambas", category="nf", extensions=("pdf",), name_pattern="nota"),)

        assert match_rules(candidate(home, "outro.pdf"), rules) is None
        assert match_rules(candidate(home, "nota.txt"), rules) is None
        assert match_rules(candidate(home, "nota.pdf"), rules) is not None


class TestRouter:
    def test_unmatched_files_go_to_triage(self, home: Path) -> None:
        config = build_config(home)
        decision = route(candidate(home, "documento_final_v2(3).pdf"), config).decision

        assert decision.category == TRIAGE_SLUG
        assert decision.decided_by == "fallback"
        assert decision.confidence == 0.0

    def test_rules_take_precedence_over_triage(self, home: Path) -> None:
        config = build_config(home)
        assert route(candidate(home, "foto.png"), config).decision.category == "imagens"


class TestGuards:
    def test_in_flight_downloads_are_skipped(self, home: Path) -> None:
        config = build_config(home)
        folder = config.watch[0]

        for name in (
            "filme.mkv.part",
            "FILME.MKV.PART",
            "doc.pdf.crdownload",
            "iso.torrent.!ut",
            "filme.mkv.!qB",
            ".oculto",
        ):
            path = home / "Downloads" / name
            path.write_text("parcial", encoding="utf-8")
            skip = should_consider(path, folder)
            assert skip is not None, f"{name} should have been skipped"
            assert skip.code == "ignored"

    @pytest.mark.parametrize("name", ["desktop.ini", "Desktop.INI", "Thumbs.db", "ehthumbs.db"])
    def test_files_windows_keeps_about_a_folder_stay_in_it(self, home: Path, name: str) -> None:
        path = home / "Downloads" / name
        path.write_text("x", encoding="utf-8")

        skip = should_consider(path, build_config(home).watch[0])
        assert skip is not None
        assert skip.code == "ignored"

    @pytest.mark.parametrize("name", ["my-desktop.ini", "desktop.ini.txt", "thumbs.db.zip"])
    def test_a_name_that_only_looks_similar_is_a_candidate(self, home: Path, name: str) -> None:
        path = home / "Downloads" / name
        path.write_text("x", encoding="utf-8")

        assert should_consider(path, build_config(home).watch[0]) is None

    def test_a_list_from_the_user_replaces_the_default_one(self, home: Path) -> None:
        config = parse_config(
            CONFIG.format(home=home, mode="auto").replace(
                f'path = "{home}/Downloads"',
                f'path = "{home}/Downloads"\nignore_globs = ["*.part"]',
            )
        )
        path = home / "Downloads" / "desktop.ini"
        path.write_text("x", encoding="utf-8")

        assert should_consider(path, config.watch[0]) is None

    def test_symlinks_are_left_alone(self, home: Path) -> None:
        config = build_config(home)
        target = home / "alvo.pdf"
        target.write_text("x", encoding="utf-8")
        link = home / "Downloads" / "atalho.pdf"
        link.symlink_to(target)

        skip = should_consider(link, config.watch[0])
        assert skip is not None
        assert skip.code == "symlink"

    def test_directories_are_not_candidates(self, home: Path) -> None:
        config = build_config(home)
        directory = home / "Downloads" / "pasta"
        directory.mkdir()

        skip = should_consider(directory, config.watch[0])
        assert skip is not None
        assert skip.code == "not_a_file"

    def test_oversized_files_are_skipped(self, home: Path) -> None:
        config = parse_config(
            CONFIG.format(home=home, mode="auto").replace(
                f'path = "{home}/Downloads"',
                f'path = "{home}/Downloads"\nmax_file_size_mb = 1',
            )
        )
        path = home / "Downloads" / "grande.bin"
        path.write_bytes(b"x" * (2 * 1024 * 1024))

        skip = should_consider(path, config.watch[0])
        assert skip is not None
        assert skip.code == "too_large"

    def test_an_ordinary_file_is_a_candidate(self, home: Path) -> None:
        config = build_config(home)
        path = home / "Downloads" / "nota.pdf"
        path.write_text("x", encoding="utf-8")

        assert should_consider(path, config.watch[0]) is None


class TestNaming:
    def test_uses_the_template(self, home: Path) -> None:
        file_candidate = candidate(home, "documento_final_v2(3).pdf")
        decision = Decision(
            category="nf",
            decided_by="rule",
            detail="",
            title_slug="hospedagem-hostinger",
            doc_date=date(2026, 3, 14),
        )

        name = build_filename(file_candidate, decision, NamingConfig())
        assert name == "2026-03-14__nf__hospedagem-hostinger.pdf"

    def test_falls_back_to_the_original_stem_without_a_slug(self, home: Path) -> None:
        file_candidate = candidate(home, "Relatório Anual.pdf")
        decision = Decision(category="nf", decided_by="rule", detail="", doc_date=date(2026, 1, 2))

        name = build_filename(file_candidate, decision, NamingConfig())
        assert name == "2026-01-02__nf__relatorio-anual.pdf"

    def test_uses_the_file_date_when_the_document_date_is_unknown(self, home: Path) -> None:
        file_candidate = candidate(home, "sem-data.pdf")
        decision = Decision(category="nf", decided_by="rule", detail="", title_slug="teste")

        name = build_filename(file_candidate, decision, NamingConfig())
        assert name.endswith("__nf__teste.pdf")
        assert name[:10].count("-") == 2, "the file's own date should lead the name"

    def test_rename_disabled_keeps_the_sanitized_original(self, home: Path) -> None:
        file_candidate = candidate(home, "Nota Fiscal (1).PDF")
        decision = Decision(category="nf", decided_by="rule", detail="")

        name = build_filename(file_candidate, decision, NamingConfig(rename=False))
        assert name == "nota-fiscal-1.pdf"

    def test_compound_extensions_survive(self, home: Path) -> None:
        file_candidate = candidate(home, "backup.tar.gz")
        decision = Decision(category="nf", decided_by="rule", detail="", title_slug="backup")

        name = build_filename(file_candidate, decision, NamingConfig())
        assert name.endswith(".tar.gz")

    def test_a_hostile_slug_cannot_inject_a_path(self, home: Path) -> None:
        file_candidate = candidate(home, "nota.pdf")
        decision = Decision(
            category="nf",
            decided_by="llm_local",
            detail="",
            title_slug="../../etc/passwd",
        )

        name = build_filename(file_candidate, decision, NamingConfig())
        assert "/" not in name
        assert ".." not in name

    def test_unusable_names_get_a_fallback_rather_than_failing(self, home: Path) -> None:
        file_candidate = candidate(home, "!!!.pdf")
        decision = Decision(category="nf", decided_by="rule", detail="")

        name = build_filename(file_candidate, decision, NamingConfig())
        assert name.endswith("__nf__arquivo.pdf")


class TestPlanner:
    def test_produces_a_resolved_destination(self, home: Path) -> None:
        config = build_config(home)
        file_candidate = candidate(home, "nota-fiscal.pdf")
        decision = route(file_candidate, config).decision

        operation = plan_operation(file_candidate, decision, config)

        assert operation.planned_path.parent == home / "Documentos" / "financeiro" / "notas"
        assert operation.category == "nf"
        assert operation.size_bytes == len("conteudo")
        assert operation.content_hash

    def test_triage_decisions_land_in_the_triage_folder(self, home: Path) -> None:
        config = build_config(home)
        file_candidate = candidate(home, "misterioso.xyz")

        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)

        assert operation.planned_path.parent == home / "Documentos" / "_triagem"

    def test_a_category_outside_the_allow_list_cannot_be_planned(self, home: Path) -> None:
        config = build_config(home)
        file_candidate = candidate(home, "nota.pdf")
        forged = Decision(category="inexistente", decided_by="llm_local", detail="")

        with pytest.raises(ValueError, match="unknown category"):
            plan_operation(file_candidate, forged, config)


class TestExecutor:
    def test_shadow_mode_records_without_moving(self, home: Path, journal: Journal) -> None:
        config = build_config(home, mode="shadow")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)

        result = execute(operation, journal=journal, config=config)

        assert result.moved is False
        assert result.record.state == "planned"
        assert file_candidate.path.exists(), "shadow mode must not touch the file"
        assert not (home / "Imagens").exists(), "shadow mode must not create directories"

    def test_assisted_mode_queues_for_approval(self, home: Path, journal: Journal) -> None:
        config = build_config(home, mode="assisted")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)

        result = execute(operation, journal=journal, config=config)

        assert result.record.state == "awaiting_approval"
        assert file_candidate.path.exists()

    def test_recording_the_same_plan_twice_keeps_one_row(
        self, home: Path, journal: Journal
    ) -> None:
        """Scanning the same folder twice is normal use, not new news.

        Shadow mode exists to be run repeatedly, and the daemon will re-scan on
        every wake-up.  A fresh row per pass turned four files scanned three
        times into twelve rows and four facts, burying the history `ordo
        history` is for.
        """
        config = build_config(home, mode="shadow")
        file_candidate = candidate(home, "foto.png")
        decision = route(file_candidate, config).decision
        operation = plan_operation(file_candidate, decision, config)

        first = execute(operation, journal=journal, config=config)
        second = execute(operation, journal=journal, config=config)

        assert first.record.id == second.record.id
        assert len(journal.recent()) == 1

    def test_a_changed_file_gets_its_own_row(self, home: Path, journal: Journal) -> None:
        """Reuse is only ever for a plan that still says the same thing."""
        config = build_config(home, mode="shadow")
        file_candidate = candidate(home, "foto.png")
        decision = route(file_candidate, config).decision
        first = execute(
            plan_operation(file_candidate, decision, config), journal=journal, config=config
        )

        changed = candidate(home, "foto.png", content="editado depois do scan")
        second = execute(
            plan_operation(changed, route(changed, config).decision, config),
            journal=journal,
            config=config,
        )

        assert first.record.id != second.record.id
        assert len(journal.recent()) == 2

    def test_an_applied_row_is_never_reused(self, home: Path, journal: Journal) -> None:
        """A file back at a path ordo emptied is a new file, not the old one.

        Matching on `applied` would silently swallow the second arrival of a
        name the user downloads every month.
        """
        auto = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        decision = route(file_candidate, auto).decision
        applied = execute(
            plan_operation(file_candidate, decision, auto), journal=journal, config=auto
        )
        assert applied.moved

        # Same name, same bytes, downloaded again next month.
        again = candidate(home, "foto.png")
        second = execute(
            plan_operation(again, route(again, auto).decision, auto),
            journal=journal,
            config=auto,
        )

        assert second.record.id != applied.record.id

    def test_assisted_mode_does_not_requeue_something_already_rejected(
        self, home: Path, journal: Journal
    ) -> None:
        """A rejection is an answer, and re-asking it turns a queue into noise."""
        config = build_config(home, mode="assisted")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        queued = execute(operation, journal=journal, config=config)
        journal.mark_rejected(queued.record.id)

        again = execute(operation, journal=journal, config=config)

        assert again.was_declined is True
        assert again.record.id == queued.record.id
        assert len(journal.recent()) == 1
        assert journal.awaiting_approval() == []

    def test_a_rejection_only_covers_the_move_that_was_rejected(
        self, home: Path, journal: Journal
    ) -> None:
        """Edit the file and it is a different document, so ordo asks again."""
        config = build_config(home, mode="assisted")
        first = candidate(home, "foto.png")
        journal.mark_rejected(
            execute(
                plan_operation(first, route(first, config).decision, config),
                journal=journal,
                config=config,
            ).record.id
        )

        edited = candidate(home, "foto.png", content="outro conteudo")
        second = execute(
            plan_operation(edited, route(edited, config).decision, config),
            journal=journal,
            config=config,
        )

        assert second.was_declined is False
        assert second.record.state == "awaiting_approval"

    def test_shadow_mode_still_records_a_plan_for_something_rejected(
        self, home: Path, journal: Journal
    ) -> None:
        """Shadow means "show me everything you would do", with no queue to silt up."""
        assisted = build_config(home, mode="assisted")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(
            file_candidate, route(file_candidate, assisted).decision, assisted
        )
        journal.mark_rejected(execute(operation, journal=journal, config=assisted).record.id)

        shadow = build_config(home, mode="shadow")
        result = execute(operation, journal=journal, config=shadow)

        assert result.was_declined is False
        assert result.record.state == "planned"

    def test_auto_mode_ignores_a_standing_rejection(self, home: Path, journal: Journal) -> None:
        """Switching to auto is a grant of authority a stale no must not take back."""
        assisted = build_config(home, mode="assisted")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(
            file_candidate, route(file_candidate, assisted).decision, assisted
        )
        journal.mark_rejected(execute(operation, journal=journal, config=assisted).record.id)

        auto = build_config(home, mode="auto")
        result = execute(operation, journal=journal, config=auto)

        assert result.moved is True

    def test_auto_mode_moves_the_file(self, home: Path, journal: Journal) -> None:
        config = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)

        result = execute(operation, journal=journal, config=config)

        assert result.moved is True
        assert result.record.state == "applied"
        assert result.final_path is not None
        assert result.final_path.read_text(encoding="utf-8") == "conteudo"
        assert not file_candidate.path.exists()

    def test_a_failed_move_leaves_the_source_and_records_why(
        self, home: Path, journal: Journal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)

        def explode(*args: object, **kwargs: object) -> None:
            raise PathEscapeError("destination went missing")

        monkeypatch.setattr("ordo.pipeline.executor.safe_move", explode)

        result = execute(operation, journal=journal, config=config)

        assert result.moved is False
        assert result.error == "destination went missing"
        assert result.record.state == "failed"
        assert file_candidate.path.exists()

    def test_the_pending_row_exists_before_the_move(
        self, home: Path, journal: Journal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The write-ahead half of the protocol: if the process died inside
        # safe_move, reconciliation must find a pending row waiting for it.
        config = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)

        seen: list[str] = []

        def inspect(*args: object, **kwargs: object) -> None:
            seen.extend(r.state for r in journal.pending())
            raise PathEscapeError("stop here")

        monkeypatch.setattr("ordo.pipeline.executor.safe_move", inspect)
        execute(operation, journal=journal, config=config)

        assert seen == ["pending"]


class TestUndo:
    def test_reverses_a_move(self, home: Path, journal: Journal) -> None:
        config = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        original = file_candidate.path
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        result = execute(operation, journal=journal, config=config)

        undone = undo_operation(result.record, journal=journal)

        assert undone.reversed_ is True
        assert undone.restored_to == original
        assert original.read_text(encoding="utf-8") == "conteudo"
        assert result.final_path is not None
        assert not result.final_path.exists()

        stored = journal.get(result.record.id)
        assert stored is not None
        assert stored.state == "undone"

    def test_refuses_when_the_file_changed_since_the_move(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        result = execute(operation, journal=journal, config=config)

        assert result.final_path is not None
        result.final_path.write_text("editado depois", encoding="utf-8")

        undone = undo_operation(result.record, journal=journal)

        assert undone.reversed_ is False
        assert undone.refusal is not None
        assert "has changed" in undone.refusal
        assert result.final_path.read_text(encoding="utf-8") == "editado depois"

    def test_refuses_when_the_file_is_gone(self, home: Path, journal: Journal) -> None:
        config = build_config(home, mode="auto")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        result = execute(operation, journal=journal, config=config)

        assert result.final_path is not None
        result.final_path.unlink()

        undone = undo_operation(result.record, journal=journal)
        assert undone.reversed_ is False
        assert undone.refusal is not None
        assert "no longer there" in undone.refusal

    def test_refuses_an_operation_that_was_never_applied(
        self, home: Path, journal: Journal
    ) -> None:
        config = build_config(home, mode="shadow")
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        result = execute(operation, journal=journal, config=config)

        undone = undo_operation(result.record, journal=journal)
        assert undone.reversed_ is False
        assert undone.refusal is not None
        assert "only applied operations" in undone.refusal

    def test_restores_a_deduplicated_source_from_the_trash(
        self, home: Path, journal: Journal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("XDG_DATA_HOME", str(home / "xdg"))
        config = build_config(home, mode="auto")

        # Put an identical file at the destination first.
        destination_dir = home / "Imagens"
        destination_dir.mkdir()
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        operation.planned_path.write_text("conteudo", encoding="utf-8")

        result = execute(operation, journal=journal, config=config)
        assert result.deduplicated is True
        assert not file_candidate.path.exists()

        undone = undo_operation(result.record, journal=journal)

        assert undone.reversed_ is True
        assert file_candidate.path.read_text(encoding="utf-8") == "conteudo"
        assert operation.planned_path.exists(), "the pre-existing file must stay put"

    def test_cannot_restore_a_duplicate_that_was_unlinked(
        self, home: Path, journal: Journal
    ) -> None:
        config = parse_config(
            CONFIG.format(home=home, mode="auto") + '\n[safety]\nduplicate_disposal = "unlink"\n'
        )
        destination_dir = home / "Imagens"
        destination_dir.mkdir()
        file_candidate = candidate(home, "foto.png")
        operation = plan_operation(file_candidate, route(file_candidate, config).decision, config)
        operation.planned_path.write_text("conteudo", encoding="utf-8")

        result = execute(operation, journal=journal, config=config)
        undone = undo_operation(result.record, journal=journal)

        assert undone.reversed_ is False
        assert undone.refusal is not None
        assert "nothing to restore" in undone.refusal
