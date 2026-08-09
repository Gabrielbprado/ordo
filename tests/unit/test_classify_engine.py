"""Unit tests for the classification engine.

The provider is a fake here, and it has to be: the properties under test are
what happens when a model answers with prose, names a category that does not
exist, or claims to be unsure — none of which a real model can be made to do on
demand.  The real model is exercised end to end elsewhere, behind a marker.

Every test in this file is ultimately the same assertion: whatever goes wrong,
the file goes to triage and the reason is recorded.
"""

from __future__ import annotations

import json
import textwrap
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from ordo.classify.engine import Engine
from ordo.classify.providers import Provider, ProviderError, ProviderReply
from ordo.classify.schema import build_taxonomy
from ordo.config.loader import parse_config
from ordo.config.models import TRIAGE_SLUG, Config
from ordo.errors import SymlinkError
from ordo.extract.base import ExtractLimits
from ordo.extract.registry import build_registry

VALID = {
    "destination": "nf",
    "title_slug": "conta-de-luz-marco",
    "doc_date": "2024-03-11",
    "confidence": 0.92,
    "reasoning": "cabecalho de concessionaria",
}


@dataclass(slots=True)
class FakeProvider:
    """A provider that answers exactly what a test tells it to."""

    replies: list[str | Exception] = field(default_factory=list)
    is_local: bool = True
    model: str = "modelo-de-teste"
    calls: list[list[dict[str, str]]] = field(default_factory=list)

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
        self.calls.append(list(messages))
        reply = self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]
        if isinstance(reply, Exception):
            raise reply
        return ProviderReply(
            raw=reply,
            model=self.model,
            duration_ms=5,
            prompt_tokens=100,
            completion_tokens=20,
        )


def build_config(home: Path) -> Config:
    return parse_config(
        textwrap.dedent(f"""
            version = 1

            [triage]
            destination = "{home}/Documentos/_triagem"

            [[categories]]
            slug = "nf"
            label = "Notas fiscais"
            destination = "{home}/Documentos/nf"

            [[categories]]
            slug = "contratos"
            label = "Contratos"
            destination = "{home}/Documentos/contratos"
        """).lstrip()
    )


def build_engine(
    home: Path,
    provider: FakeProvider,
    *,
    threshold: float = 0.6,
) -> Engine:
    config = build_config(home)
    return Engine(
        provider=provider,
        taxonomy=build_taxonomy(config),
        config=config,
        registry=build_registry(),
        limits=ExtractLimits(max_chars=1000, timeout_seconds=5.0),
        confidence_threshold=threshold,
        timeout_seconds=5.0,
    )


@pytest.fixture
def invoice(tmp_path: Path) -> Path:
    path = tmp_path / "documento_final_v2.txt"
    path.write_text(
        "NOTA FISCAL ELETRONICA\nEmitente: Padaria Central\n"
        "Data de emissao: 11/03/2024\nTotal: R$ 42,50\n",
        encoding="utf-8",
    )
    return path


class TestAGoodAnswer:
    def test_it_becomes_a_decision(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.category == "nf"
        assert outcome.decision.decided_by == "llm_local"
        assert outcome.decision.title_slug == "conta-de-luz-marco"
        assert outcome.decision.doc_date == date(2024, 3, 11)
        assert outcome.decision.confidence == pytest.approx(0.92)
        assert outcome.decision.reasoning == "cabecalho de concessionaria"

    def test_the_cost_is_recorded(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.model == "modelo-de-teste"
        assert outcome.attempts == 1
        assert outcome.prompt_tokens == 100
        assert outcome.completion_tokens == 20
        assert outcome.excerpt_hash

    def test_the_excerpt_reaches_the_prompt(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider).classify(invoice)

        user_turn = provider.calls[0][1]["content"]
        assert "NOTA FISCAL ELETRONICA" in user_turn
        assert "documento_final_v2.txt" in user_turn

    def test_a_remote_provider_is_labelled_as_such(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=[json.dumps(VALID)], is_local=False)
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.decided_by == "llm_remote"


class TestEverythingElseIsTriage:
    def test_a_provider_that_is_down(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=[ProviderError("ollama nao responde")])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.category == TRIAGE_SLUG
        assert outcome.decision.decided_by == "fallback"
        assert "ollama nao responde" in outcome.decision.detail

    def test_a_provider_that_is_down_is_not_asked_twice(
        self, tmp_path: Path, invoice: Path
    ) -> None:
        """Rewording the question does not fix a broken provider."""
        provider = FakeProvider(replies=[ProviderError("caiu")])
        build_engine(tmp_path, provider).classify(invoice)

        assert len(provider.calls) == 1

    def test_an_answer_that_is_not_json(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=["Claro! Este documento parece ser uma nota fiscal."])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.category == TRIAGE_SLUG
        assert "refused twice" in outcome.decision.detail

    def test_an_invented_destination(self, tmp_path: Path, invoice: Path) -> None:
        """The model cannot name a folder that does not exist, and saying so
        twice is the end of it."""
        answer = json.dumps({**VALID, "destination": "/etc/passwd"})
        provider = FakeProvider(replies=[answer])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.category == TRIAGE_SLUG
        assert "destination" in outcome.decision.detail

    def test_a_confidence_below_the_threshold(self, tmp_path: Path, invoice: Path) -> None:
        """A low confidence is the model saying it does not know."""
        answer = json.dumps({**VALID, "confidence": 0.3})
        provider = FakeProvider(replies=[answer])
        outcome = build_engine(tmp_path, provider, threshold=0.6).classify(invoice)

        assert outcome.decision.category == TRIAGE_SLUG
        assert "30% sure" in outcome.decision.detail
        assert "60% threshold" in outcome.decision.detail

    def test_a_confidence_exactly_at_the_threshold_is_accepted(
        self, tmp_path: Path, invoice: Path
    ) -> None:
        answer = json.dumps({**VALID, "confidence": 0.6})
        provider = FakeProvider(replies=[answer])
        outcome = build_engine(tmp_path, provider, threshold=0.6).classify(invoice)

        assert outcome.decision.category == "nf"

    def test_a_file_nothing_can_be_read_from(self, tmp_path: Path) -> None:
        path = tmp_path / "opaco.bin"
        path.write_bytes(bytes(range(256)) * 8)
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(path)

        assert outcome.decision.category == TRIAGE_SLUG
        assert provider.calls == [], "nothing should be asked about an unreadable file"

    def test_an_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "vazio.txt"
        path.write_bytes(b"")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(path)

        assert outcome.decision.category == TRIAGE_SLUG
        assert "empty" in outcome.decision.detail

    def test_triage_is_a_legitimate_answer_from_the_model(
        self, tmp_path: Path, invoice: Path
    ) -> None:
        """Chosen, not fallen back to — so it is recorded as the model's call."""
        answer = json.dumps({**VALID, "destination": TRIAGE_SLUG})
        provider = FakeProvider(replies=[answer])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.category == TRIAGE_SLUG
        assert outcome.decision.decided_by == "llm_local"


class TestTheDateIsCorroborated:
    """A model will invent a date, and a filename is not the place to find out.

    Observed on the first end-to-end run against a real model: an excerpt with
    no date in it came back with a confident `doc_date`, which the naming
    template would have written into a filename as though it were a fact.
    """

    def test_a_date_the_excerpt_does_not_mention_is_dropped(self, tmp_path: Path) -> None:
        undated = tmp_path / "sem-data.txt"
        undated.write_text("NOTA FISCAL ELETRONICA\nTotal: R$ 42,50\n", encoding="utf-8")
        answer = json.dumps({**VALID, "doc_date": "2023-04-05"})
        provider = FakeProvider(replies=[answer])
        outcome = build_engine(tmp_path, provider).classify(undated)

        assert outcome.decision.category == "nf", "the classification itself still stands"
        assert outcome.decision.doc_date is None

    def test_a_date_the_excerpt_supports_is_kept(self, tmp_path: Path) -> None:
        path = tmp_path / "nota.txt"
        path.write_text("NOTA FISCAL\nData de emissao: 11/03/2024\n", encoding="utf-8")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(path)

        assert outcome.decision.doc_date == date(2024, 3, 11)

    def test_the_year_is_enough_because_documents_write_dates_in_prose(
        self, tmp_path: Path
    ) -> None:
        """ "11 de marco de 2024" is a real date the model may read correctly."""
        path = tmp_path / "nota.txt"
        path.write_text("Recibo emitido em 11 de marco de 2024.\n", encoding="utf-8")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(path)

        assert outcome.decision.doc_date == date(2024, 3, 11)

    def test_no_date_at_all_stays_no_date(self, tmp_path: Path, invoice: Path) -> None:
        answer = json.dumps({k: v for k, v in VALID.items() if k != "doc_date"})
        provider = FakeProvider(replies=[answer])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.doc_date is None


class TestTheRetry:
    def test_a_refused_answer_is_asked_again_with_the_reason(
        self, tmp_path: Path, invoice: Path
    ) -> None:
        bad = json.dumps({**VALID, "destination": "inventado"})
        provider = FakeProvider(replies=[bad, json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.decision.category == "nf"
        assert outcome.attempts == 2
        assert len(provider.calls) == 2

        retry_turn = provider.calls[1][-1]["content"]
        assert "rejected" in retry_turn
        assert "destination" in retry_turn

    def test_the_retry_repeats_the_whole_question(self, tmp_path: Path, invoice: Path) -> None:
        """A model that failed once is not reliably holding the earlier turn."""
        provider = FakeProvider(replies=["nao e json", json.dumps(VALID)])
        build_engine(tmp_path, provider).classify(invoice)

        assert "NOTA FISCAL ELETRONICA" in provider.calls[1][1]["content"]

    def test_there_is_no_third_attempt(self, tmp_path: Path, invoice: Path) -> None:
        """By then the evidence is that the model cannot answer this."""
        provider = FakeProvider(replies=["nao e json"])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert len(provider.calls) == 2
        assert outcome.decision.category == TRIAGE_SLUG

    def test_tokens_from_both_attempts_are_counted(self, tmp_path: Path, invoice: Path) -> None:
        provider = FakeProvider(replies=["nao e json", json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider).classify(invoice)

        assert outcome.prompt_tokens == 200
        assert outcome.completion_tokens == 40


class TestSafetyStillPropagates:
    def test_a_symlink_is_not_a_classification_outcome(self, tmp_path: Path) -> None:
        target = tmp_path / "alvo.txt"
        target.write_text("oi", encoding="utf-8")
        link = tmp_path / "atalho.txt"
        link.symlink_to(target)

        provider = FakeProvider(replies=[json.dumps(VALID)])
        with pytest.raises(SymlinkError):
            build_engine(tmp_path, provider).classify(link)


def test_the_fake_satisfies_the_provider_protocol() -> None:
    assert isinstance(FakeProvider(), Provider)
