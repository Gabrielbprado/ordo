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
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

import pytest

from ordo.classify.engine import Engine
from ordo.classify.providers import Provider, ProviderError, ProviderReply
from ordo.classify.schema import build_taxonomy
from ordo.config.loader import parse_config
from ordo.config.models import TRIAGE_SLUG, Config
from ordo.errors import ConsentError, SymlinkError
from ordo.extract.base import ExtractLimits
from ordo.extract.registry import build_registry
from ordo.privacy.redaction import Redactor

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
    redactor: Redactor | None = None,
) -> Engine:
    config = build_config(home)
    # A provider that is not local has no legal engine without a redactor, so
    # the default follows the same rule the wiring does rather than being an
    # option a test could forget.
    if not provider.is_local and redactor is None:
        redactor = Redactor()
    return Engine(
        provider=provider,
        taxonomy=build_taxonomy(config),
        config=config,
        registry=build_registry(),
        limits=ExtractLimits(max_chars=1000, timeout_seconds=5.0),
        confidence_threshold=threshold,
        timeout_seconds=5.0,
        redactor=redactor,
    )


def write_docx(path: Path, *, title: str, author: str) -> None:
    """The least a Word document can be and still carry a title and an author."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<w:p>Recibo de aluguel</w:p>")
        archive.writestr(
            "docProps/core.xml",
            f"<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>",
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


class TestRedactionOnTheWayOut:
    """What the provider is actually shown, on all three channels."""

    @pytest.fixture
    def sensitive(self, tmp_path: Path) -> Path:
        path = tmp_path / "cpf-52998224725-marco.txt"
        path.write_text(
            "NOTA FISCAL ELETRONICA\n"
            "Cliente: Ana, CPF 529.982.247-25\n"
            "Contato: ana@example.com\n"
            "Nota numero 12345678901\n",
            encoding="utf-8",
        )
        return path

    def _sent(self, provider: FakeProvider) -> str:
        """Everything the provider was shown, as one string."""
        return "\n".join(message["content"] for message in provider.calls[0])

    def test_the_excerpt_is_redacted(self, tmp_path: Path, sensitive: Path) -> None:
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider, redactor=Redactor()).classify(sensitive)

        sent = self._sent(provider)
        assert "529.982.247-25" not in sent
        assert "[CPF]" in sent

    def test_the_filename_is_redacted_too(self, tmp_path: Path, sensitive: Path) -> None:
        """`cpf-52998224725-marco.txt` is a leak the excerpt never contained."""
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider, redactor=Redactor()).classify(sensitive)

        assert "52998224725" not in self._sent(provider)

    @pytest.mark.parametrize("form", ["NFC", "NFD"])
    def test_an_email_with_accents_does_not_leave_by_any_channel(
        self, tmp_path: Path, form: Literal["NFC", "NFD"]
    ) -> None:
        """The excerpt was normalized on the way in; the file name was not."""
        address = unicodedata.normalize(form, "joão@açúcar.com.br")
        path = tmp_path / f"recibo de {address}.txt"
        path.write_text(f"Recibo\nContato: {address}\n", encoding="utf-8")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider, redactor=Redactor()).classify(path)

        sent = self._sent(provider)
        assert "File name: recibo de [EMAIL]\n" in sent
        assert "Contato: [EMAIL]\n" in sent
        assert "@" not in sent

    def test_the_metadata_values_are_redacted_and_the_keys_are_not(self, tmp_path: Path) -> None:
        """A PDF's author and a photo's EXIF travel outside the excerpt."""
        redactor = Redactor()
        engine = build_engine(
            tmp_path, FakeProvider(replies=[json.dumps(VALID)]), redactor=redactor
        )
        redacted, counts = redactor.redact_pairs((("author", "Ana <ana@example.com>"),))

        assert redacted == (("author", "Ana <[EMAIL]>"),)
        assert counts == (("EMAIL", 1),)
        assert engine.redactor is redactor

    @pytest.mark.parametrize(
        "invisible", [*"\u200b\u00ad\u2060\ufeff\u202e\u034f\ufe0f\u3164\u115f"]
    )
    def test_an_invisible_character_does_not_hide_an_identifier(
        self, tmp_path: Path, invisible: str
    ) -> None:
        """Only the excerpt was cleaned on the way in; these two were not."""
        cpf = f"529.982{invisible}.247-25"
        email = f"joão{invisible}@exemplo.com.br"
        path = tmp_path / f"{cpf} de {email} .docx"
        write_docx(path, title=f"Recibo {cpf}", author=email)
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider, redactor=Redactor()).classify(path)

        sent = self._sent(provider)
        assert "File name: [CPF] de [EMAIL] .docx\n" in sent
        assert "title: Recibo [CPF]\n" in sent
        assert "author: [EMAIL]\n" in sent
        assert "4 redacted: 2 CPF, 2 EMAIL" in outcome.decision.detail
        assert path.exists()

    @pytest.mark.parametrize("invisible", [*"\u200b\u00ad\u2060\ufeff\u034f\ufe0f"])
    def test_an_invisible_character_between_a_letter_and_its_accent(
        self, tmp_path: Path, invisible: str
    ) -> None:
        """The accent has to meet its letter before the address is looked for."""
        email = f"joa{invisible}\u0303o@exemplo.com.br"
        path = tmp_path / f"de {email} .docx"
        write_docx(path, title=f"Recibo de {email}", author=email)
        note = tmp_path / "nota.txt"
        note.write_text(f"Contato: {email}\n", encoding="utf-8")

        shown = []
        for file in (path, note):
            provider = FakeProvider(replies=[json.dumps(VALID)])
            build_engine(tmp_path, provider, redactor=Redactor()).classify(file)
            shown.append(self._sent(provider))

        assert "File name: de [EMAIL] .docx\n" in shown[0]
        assert "title: Recibo de [EMAIL]\n" in shown[0]
        assert "author: [EMAIL]\n" in shown[0]
        assert "Contato: [EMAIL]\n" in shown[1]

    def test_what_an_invisible_character_kept_apart_is_still_found(self, tmp_path: Path) -> None:
        """Deleting it glues the neighbour on, in every channel."""
        iban = "x\u200bGB82WEST12345698765432\u3164y"
        card = "7\ufe0f4111 1111 1111 1111"
        listing, document = tmp_path / f"{iban}.zip", tmp_path / f"{card}.docx"
        with zipfile.ZipFile(listing, "w") as archive:
            archive.writestr(f"docs/{iban}.pdf", "x")
        write_docx(document, title=f"Recibo {card}", author=iban)

        shown = []
        for path in (listing, document):
            provider = FakeProvider(replies=[json.dumps(VALID)])
            build_engine(tmp_path, provider, redactor=Redactor()).classify(path)
            shown.append(self._sent(provider))

        assert "File name: x[IBAN]y.zip\n" in shown[0]
        assert "docs/x[IBAN]y.pdf" in shown[0]
        assert "File name: 7[CARD].docx\n" in shown[1]
        assert "title: Recibo 7[CARD]\n" in shown[1]
        assert "author: x[IBAN]y\n" in shown[1]

    def test_a_line_break_in_a_name_does_not_start_a_new_line_of_the_prompt(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "nota\u2028Size: 0.txt"
        path.write_text("Nota fiscal\n", encoding="utf-8")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider, redactor=Redactor()).classify(path)

        assert "File name: nota Size: 0.txt\n" in self._sent(provider)

    def test_without_a_redactor_the_name_and_the_metadata_go_as_they_are(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "nota\u200b  final.docx"
        write_docx(path, title="Recibo\u200b  de março", author="Ana\u00ad Lima")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider).classify(path)

        sent = self._sent(provider)
        assert "File name: nota\u200b  final.docx\n" in sent
        assert "title: Recibo\u200b  de março\n" in sent
        assert "author: Ana\u00ad Lima\n" in sent

    def test_a_number_that_is_not_an_identifier_survives(
        self, tmp_path: Path, sensitive: Path
    ) -> None:
        """Redaction that ate the invoice number would defeat the classifier."""
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider, redactor=Redactor()).classify(sensitive)

        assert "12345678901" in self._sent(provider)

    def test_the_model_is_told_the_brackets_are_redactions(
        self, tmp_path: Path, sensitive: Path
    ) -> None:
        """Otherwise it may copy a placeholder into `title_slug` and burn the retry."""
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider, redactor=Redactor()).classify(sensitive)

        assert "placeholders in square brackets" in self._sent(provider)

    def test_nothing_is_redacted_without_a_redactor(self, tmp_path: Path, sensitive: Path) -> None:
        """The local provider's default: the excerpt goes as it was read."""
        provider = FakeProvider(replies=[json.dumps(VALID)])
        build_engine(tmp_path, provider).classify(sensitive)

        sent = self._sent(provider)
        assert "529.982.247-25" in sent
        assert "placeholders in square brackets" not in sent

    def test_the_count_is_recorded_where_explain_will_show_it(
        self, tmp_path: Path, sensitive: Path
    ) -> None:
        provider = FakeProvider(replies=[json.dumps(VALID)])
        outcome = build_engine(tmp_path, provider, redactor=Redactor()).classify(sensitive)

        assert "redacted" in outcome.decision.detail
        assert "CPF" in outcome.decision.detail

    def test_a_remote_provider_without_a_redactor_cannot_be_built(self, tmp_path: Path) -> None:
        """Structural: the object cannot exist, so no file can reach it."""
        config = build_config(tmp_path)
        with pytest.raises(ConsentError, match="off this machine"):
            Engine(
                provider=FakeProvider(replies=[], is_local=False),
                taxonomy=build_taxonomy(config),
                config=config,
                registry=build_registry(),
                limits=ExtractLimits(max_chars=1000, timeout_seconds=5.0),
                confidence_threshold=0.6,
                timeout_seconds=5.0,
                redactor=None,
            )

    def test_the_date_is_corroborated_against_what_was_read_not_what_was_sent(
        self, tmp_path: Path
    ) -> None:
        """A placeholder can swallow digits beside a year; the document cannot.

        Here the only mention of the year sits immediately after a CPF, so
        checking the redacted text would drop a date the document really states.
        """
        path = tmp_path / "fatura.txt"
        path.write_text("Cliente CPF 529.982.247-25 2024 competencia marco\n", encoding="utf-8")
        answer = {**VALID, "doc_date": "2024-03-11"}
        provider = FakeProvider(replies=[json.dumps(answer)])

        outcome = build_engine(tmp_path, provider, redactor=Redactor()).classify(path)

        assert outcome.decision.doc_date == date(2024, 3, 11)

    def test_placeholders_do_not_push_the_excerpt_over_the_ceiling(self, tmp_path: Path) -> None:
        """`[EMAIL]` is longer than the shortest addresses it stands for."""
        path = tmp_path / "lista.txt"
        path.write_text("a@b.co " * 142, encoding="utf-8")
        provider = FakeProvider(replies=[json.dumps(VALID)])
        engine = build_engine(tmp_path, provider, redactor=Redactor())
        engine.classify(path)

        sent = self._sent(provider)
        assert "@" not in sent
        assert engine.limits.max_chars == 1000
        assert " ".join(["[EMAIL]"] * 120) in sent
        assert " ".join(["[EMAIL]"] * 126) not in sent
