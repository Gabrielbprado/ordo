"""Unit tests for the content layer and its place in the cascade.

Two properties carry this file.  The cheap layer must win — a rule that matches
means no file is read and no model is asked, because a rule costs a regular
expression and content classification costs a second of inference.  And the
cache must be consulted before the model, since a remembered answer cannot
differ from a fresh one at temperature zero.

The engine here is real, with only the provider faked.  That way "the model was
asked once" is asserted where the asking actually happens, and the extraction,
the prompt and the schema are all exercised rather than stubbed past.
"""

from __future__ import annotations

import json
import textwrap
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from ordo.classify.engine import Engine
from ordo.classify.keywords import declared_slugs, read_words
from ordo.classify.layer import ContentClassifier, KeywordLayer, build_content_layer
from ordo.classify.providers import ProviderReply
from ordo.classify.schema import build_taxonomy
from ordo.config.loader import parse_config
from ordo.config.models import TRIAGE_SLUG, Config
from ordo.extract.base import ExtractLimits
from ordo.extract.registry import build_registry
from ordo.extract.runner import ExtractionOutcome, extract_text
from ordo.journal.cache import ClassificationCache
from ordo.journal.store import Journal
from ordo.pipeline.decision import FileCandidate
from ordo.pipeline.router import RouteOutcome, route
from ordo.safety.fsops import hash_file

ANSWER = json.dumps(
    {
        "destination": "nf",
        "title_slug": "conta-de-luz-marco",
        "doc_date": "2024-03-11",
        "confidence": 0.9,
        "reasoning": "cabecalho de concessionaria",
    }
)


@dataclass(slots=True)
class FakeProvider:
    """A provider that always answers, and remembers being asked."""

    model: str = "modelo-de-teste"
    is_local: bool = True
    calls: list[Any] = field(default_factory=list)

    @property
    def name(self) -> str:
        return "fake"

    def available(self) -> bool:
        return True

    def complete(
        self,
        messages: Any,
        *,
        schema: dict[str, Any],
        timeout_seconds: float,
    ) -> ProviderReply:
        self.calls.append(messages)
        return ProviderReply(raw=ANSWER, model=self.model, duration_ms=5)


def build_config(home: Path, *, extra: str = "") -> Config:
    body = textwrap.dedent(f"""
        version = 1

        [triage]
        destination = "{home}/Documentos/_triagem"

        [[categories]]
        slug = "nf"
        label = "Notas fiscais"
        destination = "{home}/Documentos/nf"

        [[categories]]
        slug = "imagens"
        label = "Imagens"
        destination = "{home}/Documentos/imagens"
    """).lstrip()
    return parse_config(body + extra)


def build_engine(config: Config, provider: FakeProvider) -> Engine:
    return Engine(
        provider=provider,
        taxonomy=build_taxonomy(config),
        config=config,
        registry=build_registry(),
        limits=ExtractLimits(max_chars=1000, timeout_seconds=5.0),
        confidence_threshold=0.6,
        timeout_seconds=5.0,
    )


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    store = Journal(tmp_path / "journal.sqlite3")
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    path = tmp_path / "documento_final_v2.txt"
    path.write_text("NOTA FISCAL ELETRONICA\nData: 11/03/2024\nTotal: R$ 42,50\n", encoding="utf-8")
    return path


def candidate_for(path: Path) -> FileCandidate:
    return FileCandidate.from_path(path)


class TestTheCascadeOrder:
    def test_a_matching_rule_means_nothing_is_read(self, tmp_path: Path, sample: Path) -> None:
        """A rule costs a regular expression; classification costs a second."""
        rules = textwrap.dedent("""
            [[rules]]
            name = "texto"
            category = "imagens"
            extensions = ["txt"]
        """)
        config = build_config(tmp_path, extra=rules)
        provider = FakeProvider()
        layer = ContentClassifier(engine=build_engine(config, provider))

        outcome = route(candidate_for(sample), config, content=layer)

        assert outcome.decision.decided_by == "rule"
        assert provider.calls == [], "the model must not be asked when a rule matched"
        assert outcome.content_hash is None

    def test_with_no_rule_the_content_layer_decides(self, tmp_path: Path, sample: Path) -> None:
        config = build_config(tmp_path)
        provider = FakeProvider()
        layer = ContentClassifier(engine=build_engine(config, provider))

        outcome = route(candidate_for(sample), config, content=layer)

        assert outcome.decision.category == "nf"
        assert outcome.decision.decided_by == "llm_local"
        assert outcome.decision.title_slug == "conta-de-luz-marco"
        assert len(provider.calls) == 1

    def test_with_no_content_layer_it_falls_to_triage(self, tmp_path: Path, sample: Path) -> None:
        outcome = route(candidate_for(sample), build_config(tmp_path))

        assert outcome.decision.category == TRIAGE_SLUG
        assert outcome.decision.decided_by == "fallback"
        assert "nothing looks inside files" in outcome.decision.detail

    def test_a_layer_that_declines_falls_to_triage(self, tmp_path: Path, sample: Path) -> None:
        """Declining is not the same as answering triage."""

        class Abstains:
            def decide(self, candidate: FileCandidate) -> RouteOutcome | None:
                return None

        outcome = route(candidate_for(sample), build_config(tmp_path), content=Abstains())

        assert outcome.decision.decided_by == "fallback"
        assert "from the content" in outcome.decision.detail


class TestTheHashTravels:
    def test_the_digest_comes_back_so_the_planner_need_not_re_read(
        self, tmp_path: Path, sample: Path
    ) -> None:
        config = build_config(tmp_path)
        layer = ContentClassifier(engine=build_engine(config, FakeProvider()))

        outcome = route(candidate_for(sample), config, content=layer)

        assert outcome.content_hash == hash_file(sample)[0]


class TestTheCacheComesFirst:
    def test_a_second_look_at_the_same_content_asks_nothing(
        self, tmp_path: Path, sample: Path, journal: Journal
    ) -> None:
        config = build_config(tmp_path)
        provider = FakeProvider()
        layer = ContentClassifier(
            engine=build_engine(config, provider), cache=ClassificationCache(journal)
        )

        first = layer.decide(candidate_for(sample))
        second = layer.decide(candidate_for(sample))

        assert len(provider.calls) == 1, "the model must be asked exactly once"
        assert first is not None
        assert second is not None
        assert second.decision.category == first.decision.category
        assert second.decision.decided_by == "cache"

    def test_the_remembered_answer_keeps_its_fields(
        self, tmp_path: Path, sample: Path, journal: Journal
    ) -> None:
        config = build_config(tmp_path)
        layer = ContentClassifier(
            engine=build_engine(config, FakeProvider()), cache=ClassificationCache(journal)
        )

        layer.decide(candidate_for(sample))
        second = layer.decide(candidate_for(sample))

        assert second is not None
        assert second.decision.title_slug == "conta-de-luz-marco"
        assert second.decision.doc_date == date(2024, 3, 11)
        assert second.decision.confidence == pytest.approx(0.9)
        assert "modelo-de-teste" in second.decision.detail

    def test_a_copy_under_another_name_is_the_same_question(
        self, tmp_path: Path, sample: Path, journal: Journal
    ) -> None:
        """Keyed on content, so renaming a file does not make it a new one."""
        config = build_config(tmp_path)
        provider = FakeProvider()
        layer = ContentClassifier(
            engine=build_engine(config, provider), cache=ClassificationCache(journal)
        )

        copy = tmp_path / "outro-nome.txt"
        copy.write_bytes(sample.read_bytes())

        layer.decide(candidate_for(sample))
        second = layer.decide(candidate_for(copy))

        assert len(provider.calls) == 1
        assert second is not None
        assert second.decision.decided_by == "cache"

    def test_changing_the_taxonomy_asks_again(
        self, tmp_path: Path, sample: Path, journal: Journal
    ) -> None:
        """The old answer came from a model never shown the new option."""
        cache = ClassificationCache(journal)
        first_config = build_config(tmp_path)
        ContentClassifier(engine=build_engine(first_config, FakeProvider()), cache=cache).decide(
            candidate_for(sample)
        )

        wider = parse_config(
            textwrap.dedent(f"""
                version = 1

                [triage]
                destination = "{tmp_path}/Documentos/_triagem"

                [[categories]]
                slug = "nf"
                label = "Notas fiscais"
                destination = "{tmp_path}/Documentos/nf"

                [[categories]]
                slug = "imagens"
                label = "Imagens"
                destination = "{tmp_path}/Documentos/imagens"

                [[categories]]
                slug = "boletos"
                label = "Boletos"
                destination = "{tmp_path}/Documentos/boletos"
            """).lstrip()
        )
        provider = FakeProvider()
        ContentClassifier(engine=build_engine(wider, provider), cache=cache).decide(
            candidate_for(sample)
        )

        assert len(provider.calls) == 1, "a wider taxonomy is a different question"

    def test_without_a_cache_it_asks_every_time(self, tmp_path: Path, sample: Path) -> None:
        config = build_config(tmp_path)
        provider = FakeProvider()
        layer = ContentClassifier(engine=build_engine(config, provider), cache=None)

        layer.decide(candidate_for(sample))
        layer.decide(candidate_for(sample))

        assert len(provider.calls) == 2

    def test_a_triage_fallback_is_not_remembered(self, tmp_path: Path, journal: Journal) -> None:
        """A file nothing could read is not a permanent verdict about it."""
        config = build_config(tmp_path)
        provider = FakeProvider()
        layer = ContentClassifier(
            engine=build_engine(config, provider), cache=ClassificationCache(journal)
        )
        opaque = tmp_path / "opaco.bin"
        opaque.write_bytes(bytes(range(256)) * 8)

        layer.decide(candidate_for(opaque))
        assert ClassificationCache(journal).totals() == (0, 0)


RECEIPT = (
    "RECIBO DE PAGAMENTO\nRecebemos de Fulano de Tal a importancia de R$ 200,00\n"
    "referente a aula de musica, pelo que damos plena quitacao.\n"
)
BILL = (
    "BOLETO DE COBRANCA\nBeneficiario: Escola Modelo    Pagador: Fulano de Tal\n"
    "Data de vencimento 10/12/2026\nNosso numero 000123456\nTotal a pagar R$ 200,00\n"
)
LEASE = (
    "RESIDENTIAL LEASE AGREEMENT\nThis agreement is made between the Landlord and\n"
    "the Tenant. IN WITNESS WHEREOF the parties have signed.\n"
)
ARTICLE = (
    "Bees and city gardens: a field study\n\nAbstract\n"
    "This paper studies how bees use small gardens in three cities. We counted visits over "
    "two summers and compared them with the kind of flowers found there.\n\n"
    "1. Introduction\nEarlier studies suggest that gardens matter, but the evidence is weak.\n"
    "2. Methods\nWe visited each garden on ten days and recorded what we saw.\n"
    "3. Results\nThe results show more visits where flowers were mixed.\n"
    "References\nIbid., chapter 2.\n"
)
LETTER = "Oi, tudo bem? A gente se fala na semana que vem.\nAbraco\n"


def config_with_bills(home: Path, *, extra: str = "") -> Config:
    bills = (
        '\n[[categories]]\nslug = "boletos"\nlabel = "Boletos"\n'
        f'destination = "{home}/Documentos/boletos"\n'
    )
    return build_config(home, extra=bills + extra)


def words_layer(config: Config, model: ContentClassifier | None = None) -> KeywordLayer:
    return KeywordLayer(
        slugs=declared_slugs(config),
        read=lambda path: extract_text(path, registry=build_registry(), limits=ExtractLimits()),
        model=model,
    )


def a_file(folder: Path, name: str, text: str) -> FileCandidate:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return candidate_for(path)


class TestTheWordsInTheDocument:
    def test_they_file_it_and_say_which_they_were(self, tmp_path: Path) -> None:
        config = config_with_bills(tmp_path)
        outcome = route(a_file(tmp_path, "a.txt", BILL), config, content=words_layer(config))

        assert (outcome.decision.category, outcome.decision.decided_by) == ("boletos", "keywords")
        assert "Boleto de cobrança" in outcome.decision.detail
        # Only ordo's own phrases: this is stored, and shown on a terminal.
        assert "Fulano" not in outcome.decision.detail
        assert outcome.decision.confidence is None

    def test_a_rule_comes_first(self, tmp_path: Path) -> None:
        rule = '\n[[rules]]\nname = "txt"\ncategory = "imagens"\nextensions = ["txt"]\n'
        config = config_with_bills(tmp_path, extra=rule)
        reads: list[Path] = []

        def read(path: Path) -> ExtractionOutcome:
            reads.append(path)
            return extract_text(path, registry=build_registry(), limits=ExtractLimits())

        layer = KeywordLayer(slugs=declared_slugs(config), read=read)
        outcome = route(a_file(tmp_path, "a.txt", BILL), config, content=layer)

        assert (outcome.decision.category, reads) == ("imagens", [])

    def test_the_digest_is_of_the_version_that_was_read(self, tmp_path: Path) -> None:
        """A file replaced while it is read must not be filed by what it used to say."""
        config = config_with_bills(tmp_path)
        candidate = a_file(tmp_path, "a.txt", BILL)
        digest = hash_file(candidate.path)[0]

        def read(path: Path) -> ExtractionOutcome:
            extraction = extract_text(path, registry=build_registry(), limits=ExtractLimits())
            path.write_text(LETTER, encoding="utf-8")
            return extraction

        layer = KeywordLayer(slugs=declared_slugs(config), read=read)
        outcome = route(candidate, config, content=layer)

        assert outcome.decision.category == "boletos"
        assert outcome.content_hash == digest
        assert hash_file(candidate.path)[0] != digest

    def test_a_model_gets_the_digest_instead_of_taking_it_again(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config = build_config(tmp_path)
        candidate = a_file(tmp_path, "a.txt", LETTER)
        digest = hash_file(candidate.path)[0]
        model = ContentClassifier(engine=build_engine(config, FakeProvider()))
        hashed: list[Path] = []

        def count(path: Path) -> tuple[str, int]:
            hashed.append(path)
            return hash_file(path)

        monkeypatch.setattr("ordo.classify.layer.hash_file", count)
        outcome = route(candidate, config, content=words_layer(config, model))

        assert outcome.content_hash == digest
        assert hashed == [candidate.path]

    def test_without_a_model_the_rest_goes_to_triage(self, tmp_path: Path) -> None:
        config = build_config(tmp_path)
        outcome = route(a_file(tmp_path, "a.txt", LETTER), config, content=words_layer(config))

        assert outcome.decision.category == TRIAGE_SLUG
        assert outcome.decision.decided_by == "fallback"

    def test_a_model_is_asked_only_what_they_do_not_settle(self, tmp_path: Path) -> None:
        config = config_with_bills(tmp_path)
        provider = FakeProvider()
        model = ContentClassifier(engine=build_engine(config, provider))
        layer = words_layer(config, model)

        settled = route(a_file(tmp_path, "a.txt", BILL), config, content=layer)
        assert (settled.decision.decided_by, len(provider.calls)) == ("keywords", 0)

        left = route(a_file(tmp_path, "b.txt", LETTER), config, content=layer)
        assert (left.decision.decided_by, len(provider.calls)) == ("llm_local", 1)

    def test_a_receipt_is_left_to_a_rule_a_model_or_the_person(self, tmp_path: Path) -> None:
        """An unpaid bill filed as a receipt is a bill somebody forgets."""
        config = build_config(tmp_path)
        receipt = a_file(tmp_path, "recibo.txt", RECEIPT)

        left = route(receipt, config, content=words_layer(config))
        assert (left.decision.category, left.decision.decided_by) == (TRIAGE_SLUG, "fallback")

        model = ContentClassifier(engine=build_engine(config, FakeProvider()))
        asked = route(receipt, config, content=words_layer(config, model))
        assert (asked.decision.category, asked.decision.decided_by) == ("nf", "llm_local")

        rule = '\n[[rules]]\nname = "recibos"\ncategory = "nf"\nname_pattern = "^recibo"\n'
        config = build_config(tmp_path, extra=rule)
        ruled = route(receipt, config, content=words_layer(config))
        assert (ruled.decision.category, ruled.decision.decided_by) == ("nf", "rule")

    def test_the_file_is_read_once_for_both(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A scanned page would otherwise go through OCR twice."""
        config = build_config(tmp_path)
        provider = FakeProvider()
        layer = words_layer(config, ContentClassifier(engine=build_engine(config, provider)))

        def unexpected(*_args: Any, **_kwargs: Any) -> None:
            pytest.fail("the file was read a second time")

        monkeypatch.setattr("ordo.classify.engine.extract_text", unexpected)
        layer.decide(a_file(tmp_path, "b.txt", LETTER))

        assert len(provider.calls) == 1
        assert "semana que vem" in str(provider.calls[0])

    def test_a_category_that_is_not_there_is_not_replaced_by_another(self, tmp_path: Path) -> None:
        config = build_config(tmp_path)
        lease = (
            "CONTRATO DE LOCACAO RESIDENCIAL\nLOCADOR: A\nLOCATARIO: B\n"
            "CLAUSULA PRIMEIRA - DO OBJETO\nFica eleito o foro da comarca.\n"
        )
        verdict = read_words(lease)
        assert verdict is not None
        assert verdict.category == "contracts"

        outcome = route(a_file(tmp_path, "a.txt", lease), config, content=words_layer(config))
        assert outcome.decision.category == TRIAGE_SLUG

    def test_a_page_no_phrase_settles_is_weighed_as_a_whole(self, tmp_path: Path) -> None:
        reading = (
            '\n[[categories]]\nslug = "leitura"\nlabel = "Leitura"\n'
            f'destination = "{tmp_path}/Documentos/leitura"\n'
        )
        config = build_config(tmp_path, extra=reading)
        article = a_file(tmp_path, "a.txt", ARTICLE)
        decision = route(article, config, content=words_layer(config)).decision
        assert (decision.category, decision.decided_by) == ("leitura", "keywords")
        assert decision.detail.startswith("weighed the whole page")

        config = build_config(tmp_path)
        outcome = route(article, config, content=words_layer(config))
        assert outcome.decision.category == TRIAGE_SLUG, "there is no folder for it"

    def test_english_slugs_work_as_well(self, tmp_path: Path) -> None:
        extra = (
            '\n[[categories]]\nslug = "contracts"\nlabel = "Contracts"\n'
            f'destination = "{tmp_path}/Documents/contracts"\n'
        )
        config = build_config(tmp_path, extra=extra)
        outcome = route(a_file(tmp_path, "a.txt", LEASE), config, content=words_layer(config))
        assert outcome.decision.category == "contracts"

    def test_names_inside_an_archive_are_not_words_of_a_document(self, tmp_path: Path) -> None:
        config = build_config(tmp_path)
        path = tmp_path / "a.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name in LEASE.splitlines():
                archive.writestr(name.replace("/", "-"), "")
        layer = words_layer(config)
        text = layer.read(path).text
        assert text is not None
        assert read_words(text.text) is not None

        assert layer.decide(candidate_for(path)) is None


class TestBuildingTheLayer:
    def test_the_words_are_there_with_nothing_turned_on(
        self, tmp_path: Path, journal: Journal
    ) -> None:
        config = config_with_bills(tmp_path)
        layer = build_content_layer(config, journal)

        assert isinstance(layer, KeywordLayer)
        assert layer.model is None
        outcome = route(a_file(tmp_path, "a.txt", BILL), config, content=layer)
        assert outcome.decision.category == "boletos"

    def test_it_is_nothing_when_no_file_may_be_read(self, tmp_path: Path, journal: Journal) -> None:
        """One answer to "is there a content layer", not two."""
        config = build_config(tmp_path, extra="\n[extract]\nenabled = false\n")
        assert build_content_layer(config, journal) is None

    def test_it_is_assembled_when_classification_is_on(
        self, tmp_path: Path, journal: Journal
    ) -> None:
        config = build_config(tmp_path, extra="\n[classify]\nenabled = true\n")
        layer = build_content_layer(config, journal)

        assert isinstance(layer, KeywordLayer)
        assert layer.model is not None
        assert layer.model.cache is not None
        assert layer.model.engine.provider.model == "qwen2.5:7b"
        assert layer.model.engine.confidence_threshold == 0.6

    @pytest.mark.parametrize(
        "provider", ["", "neighbours = true\n", 'provider = "remote"\nhost = "https://a.example"\n']
    )
    def test_it_is_nothing_when_extraction_is_off(
        self, tmp_path: Path, journal: Journal, provider: str
    ) -> None:
        extra = f"\n[extract]\nenabled = false\n\n[classify]\nenabled = true\n{provider}"

        assert build_content_layer(build_config(tmp_path, extra=extra), journal) is None

    def test_the_cache_can_be_turned_off(self, tmp_path: Path, journal: Journal) -> None:
        config = build_config(tmp_path, extra="\n[classify]\nenabled = true\ncache = false\n")
        layer = build_content_layer(config, journal)

        assert isinstance(layer, KeywordLayer)
        assert layer.model is not None
        assert layer.model.cache is None

    def test_what_it_builds_plugs_into_the_cascade(self, tmp_path: Path, journal: Journal) -> None:
        """The provider is unreachable here, so the answer is triage with a reason."""
        config = build_config(
            tmp_path,
            extra='\n[classify]\nenabled = true\nhost = "http://127.0.0.1:1"\n',
        )
        layer = build_content_layer(config, journal)
        assert layer is not None

        outcome = route(a_file(tmp_path, "a.txt", LETTER), config, content=layer)

        assert outcome.decision.category == TRIAGE_SLUG
        assert "could not be reached" in outcome.decision.detail
