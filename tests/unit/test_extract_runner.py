"""Unit tests for the runner that owns every limit.

The extractors here are fakes on purpose.  The point of these tests is not
whether a PDF parses but whether the runner holds the ceiling regardless of
what an extractor does — including an extractor that ignores the ceiling, one
that returns control characters, one that crashes, and one that takes too long.
A real extractor could not be made to misbehave on demand.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from ordo.config.loader import parse_config
from ordo.errors import ExtractionError, SafetyError, SymlinkError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.registry import Registry
from ordo.extract.runner import extract_text, limits_from_config
from ordo.extract.text import normalize_text

LIMITS = ExtractLimits(max_chars=100, timeout_seconds=5.0)


@dataclass(frozen=True, slots=True)
class Fake:
    """An extractor that does exactly what a test tells it to."""

    name: str = "fake"
    version: str = "1"
    extensions: frozenset[str] = frozenset({"txt"})
    media_types: frozenset[str] = frozenset({"text/plain"})
    produces: str = "texto"
    raises: Exception | None = None
    sleeps: float = 0.0
    seen: list[tuple[Path, ExtractLimits]] = field(default_factory=list)
    #: What the handle actually contained, read while it is still open.  The
    #: runner closes the descriptor before returning, so a test cannot read it
    #: afterwards — which is the behaviour we want, not a limitation.
    read_back: list[bytes] = field(default_factory=list)

    def can_handle(self, probe: FileProbe) -> bool:
        return True

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        self.seen.append((path, limits))
        self.read_back.append(path.read_bytes())
        if self.sleeps:
            time.sleep(self.sleeps)
        if self.raises is not None:
            raise self.raises
        return ExtractedText(
            text=self.produces,
            extractor=self.name,
            extractor_version=self.version,
            media_type="text/plain",
        )


def registry_of(*extractors: Fake) -> Registry:
    return Registry(extractors=tuple(extractors))


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    path = tmp_path / "nota.txt"
    path.write_text("conteudo\n", encoding="utf-8")
    return path


class TestTheRunnerOwnsTheCeiling:
    def test_an_extractor_returning_ten_times_the_ceiling_is_cut(self, sample: Path) -> None:
        """The ceiling cannot be each extractor's responsibility to honour."""
        fake = Fake(produces="palavra " * 200)
        outcome = extract_text(sample, registry=registry_of(fake), limits=LIMITS)

        assert outcome.succeeded
        assert outcome.text is not None
        assert len(outcome.text.text) <= 100
        assert outcome.text.truncated

    def test_control_characters_from_an_extractor_are_removed(self, sample: Path) -> None:
        fake = Fake(produces="antes\x1b[31m\u202edepois\x00")
        outcome = extract_text(sample, registry=registry_of(fake), limits=LIMITS)

        assert outcome.text is not None
        assert outcome.text.text == normalize_text(outcome.text.text)
        assert "\x1b" not in outcome.text.text
        assert "\u202e" not in outcome.text.text
        assert "\x00" not in outcome.text.text

    def test_an_excerpt_that_fits_is_not_marked_truncated(self, sample: Path) -> None:
        outcome = extract_text(sample, registry=registry_of(Fake()), limits=LIMITS)
        assert outcome.text is not None
        assert not outcome.text.truncated

    @pytest.mark.parametrize("value", ["4111 1111 1111 1111", "GB82 WEST 1234 5698 7654 32"])
    @pytest.mark.parametrize("after", [" fim", "\u200bx fim"])
    def test_the_cut_does_not_go_through_an_identifier(
        self, sample: Path, value: str, after: str
    ) -> None:
        """Its first groups alone are something no detector recognises."""
        for shown in range(1, len(value)):
            before = ("palavra " * 20)[: LIMITS.max_chars - shown - 1].rstrip()
            fake = Fake(produces=f"{before} {value}{after}")
            outcome = extract_text(sample, registry=registry_of(fake), limits=LIMITS)

            assert outcome.text is not None
            assert outcome.text.text == before
            assert outcome.text.truncated

    def test_an_identifier_that_ends_before_the_cut_is_kept_whole(self, sample: Path) -> None:
        text = f"{'a' * 70} 4111 1111 1111 1111"
        fake = Fake(produces=f"{text} {'b' * 50}")
        outcome = extract_text(sample, registry=registry_of(fake), limits=LIMITS)

        assert outcome.text is not None
        assert outcome.text.text == text

    def test_the_excerpt_is_hashed(self, sample: Path) -> None:
        outcome = extract_text(sample, registry=registry_of(Fake()), limits=LIMITS)
        assert outcome.excerpt_hash is not None
        assert len(outcome.excerpt_hash) >= 32

    def test_a_failure_has_no_excerpt_hash(self, sample: Path) -> None:
        fake = Fake(raises=ExtractionError("nada"))
        outcome = extract_text(sample, registry=registry_of(fake), limits=LIMITS)
        assert outcome.excerpt_hash is None


class TestTheHandleGivenToExtractors:
    def test_an_extractor_receives_a_descriptor_handle_not_a_name(self, sample: Path) -> None:
        """This is what makes a swap between probing and reading impossible."""
        fake = Fake()
        extract_text(sample, registry=registry_of(fake), limits=LIMITS)

        given, _ = fake.seen[0]
        assert str(given).startswith("/proc/self/fd/")
        assert given.name != "nota.txt"

    def test_the_handle_resolves_to_the_file(self, sample: Path) -> None:
        fake = Fake()
        extract_text(sample, registry=registry_of(fake), limits=LIMITS)
        assert fake.read_back == [b"conteudo\n"]

    def test_the_descriptor_is_closed_once_the_runner_returns(self, sample: Path) -> None:
        """Leaking one per file would exhaust the process on a large folder."""
        fake = Fake()
        extract_text(sample, registry=registry_of(fake), limits=LIMITS)
        given, _ = fake.seen[0]
        with pytest.raises(OSError):
            given.read_bytes()


class TestFallingThrough:
    def test_a_failure_falls_through_to_the_next_extractor(self, sample: Path) -> None:
        broken = Fake(name="quebrado", raises=ExtractionError("nao consegui"))
        working = Fake(name="bom", produces="funcionou")
        outcome = extract_text(sample, registry=registry_of(broken, working), limits=LIMITS)

        assert outcome.text is not None
        assert outcome.text.text == "funcionou"
        assert outcome.attempted == ("quebrado: nao consegui",)

    def test_a_crash_is_a_degradation_like_any_other(self, sample: Path) -> None:
        crashing = Fake(name="explode", raises=ValueError("inesperado"))
        working = Fake(name="bom", produces="funcionou")
        outcome = extract_text(sample, registry=registry_of(crashing, working), limits=LIMITS)

        assert outcome.succeeded
        assert "explode crashed" in outcome.attempted[0]
        assert "inesperado" in outcome.attempted[0]

    def test_an_extractor_producing_only_whitespace_is_passed_over(self, sample: Path) -> None:
        empty = Fake(name="vazio", produces="   \n\n  ")
        working = Fake(name="bom", produces="funcionou")
        outcome = extract_text(sample, registry=registry_of(empty, working), limits=LIMITS)

        assert outcome.succeeded
        assert outcome.attempted == ("vazio: produced no text",)

    def test_every_attempt_is_reported_when_all_fail(self, sample: Path) -> None:
        first = Fake(name="um", raises=ExtractionError("motivo um"))
        second = Fake(name="dois", raises=ExtractionError("motivo dois"))
        outcome = extract_text(sample, registry=registry_of(first, second), limits=LIMITS)

        assert not outcome.succeeded
        assert outcome.attempted == ("um: motivo um", "dois: motivo dois")
        assert outcome.failure == "dois: motivo dois"

    def test_no_candidate_at_all_says_so_with_the_media_type(self, sample: Path) -> None:
        outcome = extract_text(sample, registry=Registry(extractors=()), limits=LIMITS)
        assert outcome.failure == "no extractor handles text/plain"


def test_each_extractor_is_named_before_it_starts(sample: Path) -> None:
    named: list[str] = []
    first = Fake(name="first", raises=ExtractionError("no"))
    second = Fake(name="second")

    extract_text(sample, registry=registry_of(first, second), limits=LIMITS, on_try=named.append)

    assert named == ["first", "second"]


class TestSafetyIsNeverSwallowed:
    def test_a_symlink_propagates_rather_than_becoming_a_failure(self, tmp_path: Path) -> None:
        """A safety violation is never retried, downgraded or fallen back from."""
        target = tmp_path / "alvo.txt"
        target.write_text("oi", encoding="utf-8")
        link = tmp_path / "atalho.txt"
        link.symlink_to(target)

        with pytest.raises(SymlinkError):
            extract_text(link, registry=registry_of(Fake()), limits=LIMITS)

    def test_a_directory_propagates(self, tmp_path: Path) -> None:
        with pytest.raises(SafetyError):
            extract_text(tmp_path, registry=registry_of(Fake()), limits=LIMITS)

    def test_a_safety_error_from_inside_an_extractor_propagates(self, sample: Path) -> None:
        hostile = Fake(name="perigoso", raises=SafetyError("algo grave"))
        rescuer = Fake(name="bom", produces="nunca chega aqui")
        with pytest.raises(SafetyError, match="algo grave"):
            extract_text(sample, registry=registry_of(hostile, rescuer), limits=LIMITS)


class TestRefusalsBeforeAnyExtractor:
    def test_an_empty_file_fails_without_dispatching(self, tmp_path: Path) -> None:
        path = tmp_path / "vazio.txt"
        path.write_bytes(b"")
        fake = Fake()
        outcome = extract_text(path, registry=registry_of(fake), limits=LIMITS)

        assert outcome.failure == "the file is empty"
        assert fake.seen == []

    def test_an_oversized_file_fails_without_dispatching(self, tmp_path: Path) -> None:
        path = tmp_path / "grande.txt"
        path.write_bytes(b"a" * 5000)
        fake = Fake()
        limits = ExtractLimits(max_input_bytes=1000)
        outcome = extract_text(path, registry=registry_of(fake), limits=limits)

        assert outcome.failure is not None
        assert "over the 1000 byte limit" in outcome.failure
        assert fake.seen == []


class TestTheDeadlineIsShared:
    pytestmark = pytest.mark.slow

    def test_a_chain_of_fallbacks_cannot_multiply_the_budget(self, sample: Path) -> None:
        """Each extractor gets what is left, not a fresh allowance."""
        slow_one = Fake(name="lento-um", sleeps=0.3, raises=ExtractionError("demorei"))
        slow_two = Fake(name="lento-dois", sleeps=0.3, raises=ExtractionError("demorei"))
        slow_three = Fake(name="lento-tres", sleeps=0.3, produces="tarde demais")

        limits = ExtractLimits(timeout_seconds=0.5, max_chars=100)
        started = time.monotonic()
        outcome = extract_text(
            sample,
            registry=registry_of(slow_one, slow_two, slow_three),
            limits=limits,
        )
        elapsed = time.monotonic() - started

        assert elapsed < 1.2, "the budget was handed out again instead of shared"
        assert slow_three.seen == [], "the third ran despite the budget being gone"
        assert outcome.attempted[-1].endswith("no time left")

    def test_each_extractor_sees_only_the_remaining_time(self, sample: Path) -> None:
        first = Fake(name="um", sleeps=0.2, raises=ExtractionError("nao"))
        second = Fake(name="dois", produces="ok")
        limits = ExtractLimits(timeout_seconds=2.0, max_chars=100)
        extract_text(sample, registry=registry_of(first, second), limits=limits)

        _, first_limits = first.seen[0]
        _, second_limits = second.seen[0]
        assert second_limits.timeout_seconds < first_limits.timeout_seconds


def test_limits_come_from_the_configuration(tmp_path: Path) -> None:
    body = f"""
version = 1
[triage]
destination = "{tmp_path}/Documentos/_triagem"
[extract]
max_chars = 1234
pdf_max_pages = 7
image_include_gps = true
"""
    limits = limits_from_config(parse_config(body))
    assert limits.max_chars == 1234
    assert limits.pdf_max_pages == 7
    assert limits.include_gps is True
    assert limits.max_input_bytes == 64 * 1024 * 1024
