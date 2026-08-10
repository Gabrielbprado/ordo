"""Unit tests for extractor selection and plugin discovery.

The load-bearing test in this file is the one asserting that a plugin's `load`
is never called when plugins are off.  Everything else here is convenience;
that one is the security boundary, and it is asserted with a counter rather
than by inspecting a result, because "the result did not contain it" would also
pass if the code loaded it and then discarded it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.registry import (
    ENTRY_POINT_GROUP,
    Registry,
    build_registry,
    builtin_extractors,
    discover_plugins,
)


@dataclass(frozen=True, slots=True)
class FakeExtractor:
    """A minimal well-formed extractor."""

    name: str = "fake"
    version: str = "1"
    extensions: frozenset[str] = frozenset({"fake"})
    media_types: frozenset[str] = frozenset({"application/x-fake"})

    def can_handle(self, probe: FileProbe) -> bool:
        return probe.media_type in self.media_types

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        return ExtractedText(
            text="falso",
            extractor=self.name,
            extractor_version=self.version,
            media_type="application/x-fake",
        )


class FakeEntryPoint:
    """Stands in for `importlib.metadata.EntryPoint`, counting its loads."""

    def __init__(self, name: str, produce: object, *, distribution: str = "pacote") -> None:
        self.name = name
        self._produce = produce
        self.dist = type("Dist", (), {"name": distribution})()
        self.loads = 0

    def load(self) -> object:
        self.loads += 1
        if isinstance(self._produce, Exception):
            raise self._produce
        return self._produce


def install(monkeypatch: pytest.MonkeyPatch, *points: FakeEntryPoint) -> None:
    monkeypatch.setattr(
        "ordo.extract.registry.metadata.entry_points",
        lambda group: list(points) if group == ENTRY_POINT_GROUP else [],
    )


def probe(media_type: str, extension: str = "") -> FileProbe:
    return FileProbe(
        path=Path("/proc/self/fd/3"),
        size_bytes=10,
        extension=extension,
        media_type=media_type,
        declared_media_type="",
        header=b"",
        is_binary=False,
    )


class TestBuiltins:
    def test_the_builtins_are_present_in_the_documented_order(self) -> None:
        assert [e.name for e in builtin_extractors()] == [
            "pdf",
            "ocr",
            "office",
            "image",
            "archive",
            "plain",
        ]

    def test_a_registry_with_no_plugins_holds_exactly_them(self) -> None:
        registry = build_registry()
        assert registry.names() == ("pdf", "ocr", "office", "image", "archive", "plain")
        assert registry.failures == ()

    def test_by_name_finds_and_misses(self) -> None:
        registry = build_registry()
        assert registry.by_name("pdf") is not None
        assert registry.by_name("nao-existe") is None

    def test_a_disabled_extractor_is_left_out(self) -> None:
        assert "pdf" not in build_registry(disabled=["pdf"]).names()


class TestSelection:
    def test_a_media_type_match_wins(self) -> None:
        chosen = build_registry().for_probe(probe("application/pdf"))
        assert chosen[0].name == "pdf"

    def test_a_media_type_match_outranks_an_extension_match(self) -> None:
        """Content is a statement; a name is only a claim."""
        chosen = build_registry().for_probe(probe("application/pdf", extension="txt"))
        assert chosen[0].name == "pdf"
        assert "plain" in [e.name for e in chosen]

    def test_an_extension_alone_is_enough_to_be_tried(self) -> None:
        chosen = build_registry().for_probe(probe("application/octet-stream", extension="csv"))
        assert [e.name for e in chosen] == ["plain"]

    def test_nothing_matches_an_unknown_binary(self) -> None:
        assert build_registry().for_probe(probe("application/x-executable")) == ()

    def test_an_extension_cannot_override_a_contradicting_sniff(self) -> None:
        """An ELF named `.pdf` is not a PDF, whatever the name claims.

        Trying poppler on it spends a sandboxed subprocess on a file we already
        know it will reject, and does exactly what renaming a binary was meant
        to achieve.
        """
        chosen = build_registry().for_probe(probe("application/x-executable", extension="pdf"))
        assert [e.name for e in chosen] == []

    def test_a_damaged_file_is_still_offered_to_its_extension(self) -> None:
        """Unidentified is not the same as identified as something else.

        A PDF with a damaged header sniffs as an unknown blob, and poppler is
        much better at reading those than we are at recognising them.
        """
        chosen = build_registry().for_probe(probe("application/octet-stream", extension="pdf"))
        assert [e.name for e in chosen] == ["pdf", "ocr"]

    def test_a_plugin_outranks_a_builtin_at_equal_strength(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Preferring the plugin is the reason to install one."""
        rival = FakeExtractor(name="melhor-pdf", media_types=frozenset({"application/pdf"}))
        install(monkeypatch, FakeEntryPoint("melhor-pdf", rival))
        chosen = build_registry(allow_plugins=True).for_probe(probe("application/pdf"))
        assert chosen[0].name == "melhor-pdf"
        assert chosen[1].name == "pdf"


class TestPluginsAreOptIn:
    def test_an_installed_plugin_is_seen_but_not_loaded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The security boundary: enumeration imports nothing.

        Asserted on the counter rather than the result, because a result
        without the plugin would also be produced by loading it and throwing it
        away — and by then the third-party code has already run.
        """
        point = FakeEntryPoint("extra", FakeExtractor())
        install(monkeypatch, point)

        registry = build_registry(allow_plugins=False)

        assert point.loads == 0, "third-party code must not be imported when plugins are off"
        assert registry.available == ("extra",)
        assert "fake" not in registry.names()

    def test_enabling_them_loads_them(self, monkeypatch: pytest.MonkeyPatch) -> None:
        point = FakeEntryPoint("extra", FakeExtractor())
        install(monkeypatch, point)
        registry = build_registry(allow_plugins=True)
        assert point.loads == 1
        assert "fake" in registry.names()

    def test_a_class_is_accepted_as_well_as_an_instance(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        install(monkeypatch, FakeEntryPoint("extra", FakeExtractor))
        assert "fake" in build_registry(allow_plugins=True).names()


class TestBrokenPluginsAreIsolated:
    def test_a_plugin_that_raises_on_import_does_not_take_the_builtins_down(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        install(monkeypatch, FakeEntryPoint("quebrado", RuntimeError("modulo em falta")))
        registry = build_registry(allow_plugins=True)

        assert registry.names() == ("pdf", "ocr", "office", "image", "archive", "plain")
        assert len(registry.failures) == 1
        assert "modulo em falta" in registry.failures[0].reason
        assert registry.failures[0].entry_point == "quebrado"
        assert registry.failures[0].distribution == "pacote"

    def test_something_that_is_not_an_extractor_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        install(monkeypatch, FakeEntryPoint("errado", "apenas uma string"))
        failures = build_registry(allow_plugins=True).failures
        assert "not an extractor" in failures[0].reason

    def test_a_missing_method_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class Incompleto:
            name = "incompleto"
            version = "1"
            extensions = frozenset({"x"})
            media_types = frozenset({"application/x-x"})

            def can_handle(self, probe: FileProbe) -> bool:
                return False

        install(monkeypatch, FakeEntryPoint("incompleto", Incompleto()))
        failures = build_registry(allow_plugins=True).failures
        assert "not an extractor" in failures[0].reason

    def test_a_name_colliding_with_a_builtin_is_rejected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        install(monkeypatch, FakeEntryPoint("impostor", FakeExtractor(name="pdf")))
        registry = build_registry(allow_plugins=True)
        assert "already taken" in registry.failures[0].reason
        assert registry.names().count("pdf") == 1

    @pytest.mark.parametrize("name", ["", "A", "x", "com espaco", "muito" * 20, "1inicio"])
    def test_a_malformed_name_is_rejected(self, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
        install(monkeypatch, FakeEntryPoint("qualquer", FakeExtractor(name=name)))
        assert "is not 2 to 32" in build_registry(allow_plugins=True).failures[0].reason

    def test_a_bad_field_type_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        install(
            monkeypatch,
            FakeEntryPoint("tipos", FakeExtractor(extensions=frozenset({1}))),  # type: ignore[arg-type]
        )
        assert "not a set of strings" in build_registry(allow_plugins=True).failures[0].reason

    def test_a_factory_that_raises_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def explode() -> object:
            msg = "sem sorte"
            raise ValueError(msg)

        install(monkeypatch, FakeEntryPoint("fabrica", explode))
        assert "sem sorte" in build_registry(allow_plugins=True).failures[0].reason

    def test_one_broken_plugin_does_not_stop_a_working_one(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        install(
            monkeypatch,
            FakeEntryPoint("quebrado", RuntimeError("nao")),
            FakeEntryPoint("bom", FakeExtractor()),
        )
        registry = build_registry(allow_plugins=True)
        assert "fake" in registry.names()
        assert len(registry.failures) == 1


def test_discovery_is_not_cached_between_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """A module-level cache would leak one run's plugins into the next."""
    point = FakeEntryPoint("extra", FakeExtractor())
    install(monkeypatch, point)
    discover_plugins(load=True)
    discover_plugins(load=True)
    assert point.loads == 2


def test_an_empty_registry_answers_everything_with_nothing() -> None:
    empty = Registry(extractors=())
    assert empty.names() == ()
    assert empty.for_probe(probe("application/pdf")) == ()
    assert empty.by_name("pdf") is None
