"""What leaves a file, and what stays behind when it does.

The tests are grouped by the two ways this can fail, because they are not
equally bad.  Missing an identifier is a privacy loss; redacting something that
was never personal is a loss of the meaning the classifier needs.  So there is
a class for each, and the second one is longer.
"""

from __future__ import annotations

import re
import time
import unicodedata
from typing import Literal

import pytest

from ordo.privacy.redaction import (
    _IBAN_COUNTRIES,
    DEFAULT_DETECTORS,
    Detector,
    PlaceholderKind,
    Redactor,
    Span,
    _without_borders,
    find_spans,
    placeholder_for,
    resolve_spans,
)

#: Valid, and the canonical test values used across the suite.
CPF = "529.982.247-25"
CNPJ = "11.222.333/0001-81"
#: The example the Receita Federal publishes for the form with letters.
CNPJ_WITH_LETTERS = "12.ABC.345/01DE-35"
CARD = "4111 1111 1111 1111"
IBAN = "GB82 WEST 1234 5698 7654 32"

#: Both a real CPF and a well-formed São Paulo mobile: eleven digits, area code
#: 11, ninth digit present.  The only genuinely coextensive overlap that occurs
#: in ordinary text.
CPF_THAT_IS_ALSO_A_MOBILE = "11987654374"


@pytest.fixture
def redactor() -> Redactor:
    return Redactor()


class TestWhatIsRemoved:
    """The identifiers that must never reach a provider."""

    @pytest.mark.parametrize(
        ("text", "kind"),
        [
            (f"CPF {CPF}", "CPF"),
            (f"CNPJ {CNPJ}", "CNPJ"),
            (f"CNPJ {CNPJ_WITH_LETTERS}", "CNPJ"),
            (f"Cartão {CARD}", "CARD"),
            (f"Conta {IBAN}", "IBAN"),
            ("Contato ana.paula@example.com.br", "EMAIL"),
            ("Fone (11) 98765-4321", "PHONE"),
            ("Fone (11) 3765-4321", "PHONE"),
            ("CEP 01310-100", "CEP"),
            ("Chave PIX: 123e4567-e89b-12d3-a456-426614174000", "PIX"),
            ("AKIAIOSFODNN7EXAMPLE", "TOKEN"),
        ],
    )
    def test_it_becomes_its_placeholder(
        self, redactor: Redactor, text: str, kind: PlaceholderKind
    ) -> None:
        result = redactor.redact(text)
        assert placeholder_for(kind) in result.text
        assert result.counts == ((kind, 1),)

    def test_a_landline_and_a_mobile_are_both_phones(self, redactor: Redactor) -> None:
        """The ninth digit is what tells them apart, not a different format."""
        result = redactor.redact("(11) 98765-4321 e (11) 3765-4321")
        assert result.counts == (("PHONE", 2),)

    def test_a_jwt_goes_whole(self, redactor: Redactor) -> None:
        token = (
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhbmFAZXhhbXBsZS5jb20ifQ"
            ".dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        )
        assert redactor.redact(f"Authorization: Bearer {token}").text.endswith("[TOKEN]")

    def test_a_high_entropy_secret_has_no_prefix_to_recognise(self, redactor: Redactor) -> None:
        secret = "aG9sYUVzdGVFc1VuU2VjcmV0b011eUxhcmdvUXVlTm9UaWVuZQ=="
        assert redactor.redact(f"senha {secret}").text == "senha [TOKEN]"

    def test_hex_counts_as_a_secret_only_when_something_says_so(self, redactor: Redactor) -> None:
        digest = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        assert redactor.redact(f"sha256 {digest}").text.endswith(digest)
        assert redactor.redact(f"api key {digest}").text == "api key [TOKEN]"

    def test_a_non_breaking_space_does_not_smuggle_a_cpf_through(self, redactor: Redactor) -> None:
        assert redactor.redact("CPF 529\u00a0982\u00a0247\u00a025").text == "CPF [CPF]"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Emitente 12.ABC.345/01DE-35, Curitiba", "Emitente [CNPJ], Curitiba"),
            ("Emitente 12ABC34501DE35, Curitiba", "Emitente [CNPJ], Curitiba"),
            ("Emitente 12 ABC 345 01DE 35", "Emitente [CNPJ]"),
            ("Emitente 12\u00a0ABC\u00a0345\u00a001DE\u00a035", "Emitente [CNPJ]"),
            ("Emitente 12ABC345/01DE-35", "Emitente [CNPJ]"),
            ("Emitente 12.abc.345/01de-35", "Emitente [CNPJ]"),
            ("Emitente 12abc34501de35", "Emitente [CNPJ]"),
            ("CNPJ12.ABC.345/01DE-35Razão", "CNPJ[CNPJ]Razão"),
            ("nota_12ABC34501DE35_v2.pdf", "nota_[CNPJ]_v2.pdf"),
            ("12.abc.345-01de-35.pdf", "[CNPJ].pdf"),
            ("12.ABC.345/01DE-35;12.ABC.345/01DE-35", "[CNPJ];[CNPJ]"),
        ],
    )
    def test_a_cnpj_with_letters_goes_however_it_is_written(
        self, redactor: Redactor, text: str, expected: str
    ) -> None:
        assert redactor.redact(text).text == expected

    def test_words_of_the_same_shape_do_not_hide_the_cnpj_after_them(
        self, redactor: Redactor
    ) -> None:
        """`NO DIA SEM NOTA 12` has the shape too, and takes the first digits."""
        result = redactor.redact("NO DIA SEM NOTA 12 ABC 345 01DE 35")
        assert result.text == "NO DIA SEM NOTA [CNPJ]"

    @pytest.mark.parametrize("form", ["NFC", "NFD"])
    @pytest.mark.parametrize(
        "address",
        [
            "joão@exemplo.com.br",
            "andré.silva@exemplo.com.br",
            "josé@exemplo.com.br",
            "maria@açúcar.com.br",
            "Ângela_Conceição+nota@São-João.exemplo.com.br",
            "nguyễn@exemplo.com",
            "иван@пример.рф",
            "νίκος@παράδειγμα.ελ",
            "o'neil@exemplo.com",
            "o\u2019neil@exemplo.com",
            "d'andré@exemplo.com",
        ],
    )
    def test_an_email_goes_whole_whatever_its_accents(
        self, redactor: Redactor, address: str, form: Literal["NFC", "NFD"]
    ) -> None:
        """Composed or not: a file name reaches the redactor as it is on disk."""
        written = unicodedata.normalize(form, address)
        assert redactor.redact(written).text == "[EMAIL]"
        assert redactor.redact(f"Contato: <{written}>, hoje").text == "Contato: <[EMAIL]>, hoje"
        assert redactor.redact_pairs((("author", written),))[0] == (("author", "[EMAIL]"),)

    @pytest.mark.parametrize("quote", ["'", '"', "\u2018", "\u2019", "`"])
    def test_quotes_around_an_email_stay(self, redactor: Redactor, quote: str) -> None:
        text = f"email={quote}joão@exemplo.com{quote}"
        assert redactor.redact(text).text == f"email={quote}[EMAIL]{quote}"

    @pytest.mark.parametrize("filler", [".", "_", "-", "é"])
    def test_a_long_run_before_an_email_does_not_hide_it(
        self, redactor: Redactor, filler: str
    ) -> None:
        """A form's dotted line, longer than the name of an address may be."""
        result = redactor.redact(f"E-mail {filler * 100}ana@exemplo.com")
        assert result.text.endswith(f"{filler}[EMAIL]")

    @pytest.mark.parametrize(
        ("text", "redacted"),
        [
            ("https://chave@servidor/v1", "https://[TOKEN]@servidor/v1"),
            ("https://ana:segredo@servidor", "https://[TOKEN]@servidor"),
            ("https://ana:se@gredo@servidor", "https://[TOKEN]@servidor"),
            ("https://chave@localhost:8000/v1", "https://[TOKEN]@localhost:8000/v1"),
            ("postgres://ana:segredo@banco/notas", "postgres://[TOKEN]@banco/notas"),
            ("https://chave@api.example.com/v1", "https://[TOKEN]/v1"),
        ],
    )
    def test_the_credentials_of_an_address(
        self, redactor: Redactor, text: str, redacted: str
    ) -> None:
        """An e-mail needs a dot after the `@`, and a server name does not."""
        assert redactor.redact(f"ver {text} fim").text == f"ver {redacted} fim"
        assert redactor.redact(redactor.redact(text).text).text == redacted


class TestNeighbours:
    """A number, or a word in capitals, next to an identifier does not hide it."""

    #: Invented, and valid by the arithmetic of each kind.
    WRITTEN = (
        CARD,
        "4111111111111111",
        "5555-5555-5555-4444",
        "2221 0000 0000 0009",
        "3530 1113 3330 0000",
        "3782 822463 10005",
        "378282246310005",
        "3056 930902 5904",
        "6200 0000 0000 0000 000",
        IBAN,
        "GB82WEST12345698765432",
        "BE71 0961 2345 6769",
        "PT50 0002 0123 1234 5678 9015 4",
        CPF,
        "529 982 247 25",
        CNPJ,
        "11 222 333 0001 81",
        CNPJ_WITH_LETTERS,
        "(11) 98765-4321",
        "11 98765 4321",
    )

    BESIDE = ("7", "12", "123", "2024", "12/27", "123456", "123456789012", "A", "BIC", "NF12")

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (f"{CARD} 12/27", "[CARD] 12/27"),
            (f"{CARD} 12/27 123", "[CARD] 12/27 123"),
            ("4111111111111111 123", "[CARD] 123"),
            ("5555 5555 5555 4444\n12/27", "[CARD]\n12/27"),
            ("3782 822463 10005 1234", "[CARD] 1234"),
            ("2024 5555 5555 5555 4444", "2024 [CARD]"),
            (f"{CARD} {CPF}", "[CARD] [CPF]"),
            (f"{CPF} 5555 5555 5555 4444", "[CPF] [CARD]"),
            (f"{CARD} 5555 5555 5555 4444", "[CARD] [CARD]"),
            (f"{CARD} 2027 5555 5555 5555 4444 2028", "[CARD] 2027 [CARD] 2028"),
            ("4111-1111-1111-1111-2027-5555-5555-5555-4444-2028", "[CARD]-2027-[CARD]-2028"),
            ("3408 623303 46554 0727 5566 8157 4193 0164 0528", "[CARD] 0727 [CARD] 0528"),
            ("3782 822463 10005 0727 5555 5555 5555 4444 0528", "[CARD] 0727 [CARD] 0528"),
            ("3056 930902 5904 0727 5555 5555 5555 4444 0528", "[CARD] 0727 [CARD] 0528"),
            (f"{IBAN} BIC CGDIPTPL", "[IBAN] BIC CGDIPTPL"),
            (f"NF12 {IBAN} BIC CGDIPTPL", "NF12 [IBAN] BIC CGDIPTPL"),
            (f"te{IBAN}", "te[IBAN]"),
            ("contaGB82WEST12345698765432fim", "conta[IBAN]fim"),
            (f"NF12{IBAN} BIC", "NF12[IBAN] BIC"),
            (f"200000000012 {CNPJ}", "200000000012 [CNPJ]"),
        ],
    )
    def test_only_the_identifier_goes(
        self, redactor: Redactor, *, text: str, expected: str
    ) -> None:
        assert redactor.redact(text).text == expected

    @pytest.mark.parametrize("value", WRITTEN)
    @pytest.mark.parametrize("separator", [" ", "\n", "\u00a0", "\t", "; "])
    def test_no_part_of_it_is_left(self, redactor: Redactor, value: str, separator: str) -> None:
        """What it is called may change: a neighbour can make a card of a CPF."""
        for beside in self.BESIDE:
            for text in (f"{beside}{separator}{value}", f"{value}{separator}{beside}"):
                shown = redactor.redact(f"ref {text} fim").text
                assert value[:4] not in shown, text
                assert value[-4:] not in shown, text

    def test_each_country_has_one_length(self) -> None:
        countries = " ".join(_IBAN_COUNTRIES.values()).split()
        assert len(countries) == len(set(countries))
        assert all(re.fullmatch(r"[A-Z]{2}", country) for country in countries)
        assert set(_IBAN_COUNTRIES) <= set(range(15, 35))

    @pytest.mark.parametrize(
        "text",
        [
            # Agrees with Luhn, but no issuer starts a card with these digits.
            "lote 1234 5678 9012 3452 77",
            # Inside a long row of groups, where one in ten agrees by chance.
            f"chave {'0000 ' * 6}{CARD} {'0000 ' * 6}fim",
            # Agrees with mod 97, but is not as long as an IBAN of its country.
            "PT82 WEST 1234 5698 7654 32 BIC",
        ],
    )
    def test_the_arithmetic_alone_is_not_enough_beside_other_numbers(
        self, redactor: Redactor, text: str
    ) -> None:
        assert redactor.redact(text).total == 0

    def test_few_rows_of_a_table_lose_a_number(self, redactor: Redactor) -> None:
        """Most rows of numbers of four digits have nothing that looks like a card."""
        numbers = [1000 + index * 2654435761 % 9000 for index in range(12_000)]
        rows = [" ".join(map(str, numbers[at : at + 12])) for at in range(0, 12_000, 12)]
        taken = sum(redactor.redact(row).total > 0 for row in rows)
        assert taken < 375

    @pytest.mark.parametrize("group", ["4111 ", "4111111111111112 ", "GB82 ", "WEST ", "A ", "1 "])
    def test_a_long_run_of_groups_is_not_slow(self, redactor: Redactor, group: str) -> None:
        """Processor time, so that a busy machine does not decide the result."""
        text = group * (64_000 // len(group))
        started = time.process_time()
        redactor.redact(text)
        assert time.process_time() - started < 3


class TestWhatSurvives:
    """The false positives.  Each of these destroys meaning if redacted."""

    @pytest.mark.parametrize(
        ("description", "text"),
        [
            ("an eleven-digit invoice number that is not a CPF", "nota fiscal 12345678901"),
            ("a fourteen-digit order number that is not a CNPJ", "pedido 12345678901234"),
            ("a sixteen-digit number that fails Luhn", "referência 1234567812345678"),
            ("a bare eight-digit number that might be a CEP", "código 01310100"),
            ("an area code Anatel never assigned", "telefone (20) 98765-4321"),
            ("a version string", "versão 1.2.3.4"),
            ("an ISO date", "emitido em 2024-03-11"),
            ("a monetary value", "total R$ 1.234.567,89"),
            (
                "a bare UUID, which is a document id far more often than a key",
                "id 123e4567-e89b-12d3-a456-426614174000",
            ),
        ],
    )
    def test_it_is_left_alone(self, redactor: Redactor, description: str, text: str) -> None:
        assert redactor.redact(text).text == text, description
        assert redactor.redact(text).counts == ()

    def test_a_repdigit_cpf_survives_because_it_was_never_anybodys(
        self, redactor: Redactor
    ) -> None:
        """It satisfies mod 11, so only the blacklist keeps it out."""
        assert redactor.redact("CPF 111.111.111-11").text == "CPF 111.111.111-11"

    @pytest.mark.parametrize(
        "code",
        [
            "FECHAMENTO2024",
            "fechamento2024",
            "relatorio-2024",
            "20241225T10300",
            "NFE20240000123",
            "PEDIDO00012345",
            "SN4C2E0A17B930",
            "a3f9c27be10d42",
            "7891000ABCDE12",
            "BR2024SP001199",
            "12.ABC.345/01DE-36",
            "12.ABC.345/01DE-3X",
            "X12ABC34501DE35",
            "12ABC34501DE350",
            "12ABC34501DE35X",
            "AS QUE NEM VALE 20",
            "to add FOO25Q128",
            "redshift-2012-12",
        ],
    )
    def test_an_ordinary_code_is_not_a_cnpj_with_letters(
        self, redactor: Redactor, code: str
    ) -> None:
        """Product, serial and order codes, dates, and words of that length."""
        assert redactor.redact(f"ref {code} fim").text == f"ref {code} fim"

    def test_few_serial_numbers_pass_as_a_cnpj_with_letters(self, redactor: Redactor) -> None:
        """Two check digits let about one in a hundred through, and no more."""
        middles = (index * 2654435761 % 16**10 for index in range(5000))
        serials = [f"SN{middle:010X}{index % 100:02d}" for index, middle in enumerate(middles)]
        taken = sum("[CNPJ]" in redactor.redact(serial).text for serial in serials)
        assert 0 < taken < 100

    def test_prose_is_untouched(self, redactor: Redactor) -> None:
        text = "Contrato de prestação de serviços, assinado em três vias."
        assert redactor.redact(text).text == text

    @pytest.mark.parametrize("form", ["NFC", "NFD"])
    @pytest.mark.parametrize(
        "text",
        [
            "Reunião com @joão.silva e @conceição.oficial às 15h",
            "João @maria.com.br respondeu",
            "Olá,@josé.silva",
            "12 maçãs @ R$ 3,50 e 2 cafés @ 4.90",
            "limão@3,50 o quilo",
            "café @5.90",
            "Preço: R$ 1.234,56 à vista. Ligação grátis.",
            "@sessão.início\ndef função(ação): ...",
            "git@ação:projeto",
            "joão@localhost",
            "https://exemplo.com/@josé.silva/publicação",
            "https://exemplo.com/busca?autor=@ana e https://intranet/ @ana",
            "l'été, c'est d'où? 'não' é 'não'",
        ],
    )
    def test_an_accent_or_an_at_sign_is_not_an_email(
        self, redactor: Redactor, text: str, form: Literal["NFC", "NFD"]
    ) -> None:
        written = unicodedata.normalize(form, text)
        assert redactor.redact(written).text == written


class TestOverlaps:
    """Two detectors claiming the same characters."""

    def test_the_stronger_evidence_names_the_span(self, redactor: Redactor) -> None:
        """Eleven digits that are both a real CPF and a well-formed mobile."""
        result = redactor.redact(f"contato {CPF_THAT_IS_ALSO_A_MOBILE}")
        assert result.counts == (("CPF", 1),)

    def test_a_merged_span_covers_everything_either_span_covered(self) -> None:
        """The property that makes partial exposure impossible."""
        spans = (
            Span(start=0, end=10, kind="EMAIL"),
            Span(start=4, end=40, kind="TOKEN"),
        )
        assert resolve_spans(spans) == (Span(start=0, end=40, kind="TOKEN"),)

    def test_adjacent_spans_stay_separate(self) -> None:
        """Two identifiers side by side are two facts, not one."""
        spans = (Span(start=0, end=10, kind="CPF"), Span(start=10, end=20, kind="CPF"))
        assert len(resolve_spans(spans)) == 2

    def test_a_tie_in_priority_goes_to_the_longer_span(self) -> None:
        spans = (Span(start=0, end=5, kind="CPF"), Span(start=2, end=30, kind="CPF"))
        assert resolve_spans(spans) == (Span(start=0, end=30, kind="CPF"),)

    def test_the_result_does_not_depend_on_detector_order(self) -> None:
        text = f"CPF {CPF} e CNPJ {CNPJ}"
        forwards = Redactor(detectors=DEFAULT_DETECTORS).redact(text)
        backwards = Redactor(detectors=tuple(reversed(DEFAULT_DETECTORS))).redact(text)
        assert forwards.text == backwards.text
        assert forwards.counts == backwards.counts


class TestSeams:
    """What a deleted character leaves behind: two neighbours that were not."""

    #: One of each kind whose detector asks what stands next to it.
    GLUED = (
        ("CPF", CPF),
        ("CNPJ", CNPJ),
        ("CNPJ", CNPJ_WITH_LETTERS),
        ("CNPJ", "12ABC34501DE35"),
        ("CARD", CARD),
        ("IBAN", IBAN),
        ("PHONE", "(11) 98765-4321"),
        ("CEP", "01310-100"),
        ("PIX", "123e4567-e89b-42d3-a456-426614174000"),
        ("TOKEN", "ghp_abcdefghij1234567890ABCDEFGH"),
        ("TOKEN", "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.abcdefghijk"),
        ("TOKEN", "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zA"),
    )

    @pytest.mark.parametrize(("kind", "value"), GLUED)
    @pytest.mark.parametrize("inside", ["", "\u200b"])
    @pytest.mark.parametrize(
        ("before", "after"),
        [("x\u200b", ""), ("", "\u200bg"), ("7\u200b", "\u200b7"), ("g\u3164", "\ufe0fz")],
    )
    def test_what_was_glued_to_an_identifier_does_not_hide_it(
        self, redactor: Redactor, *, kind: str, value: str, inside: str, before: str, after: str
    ) -> None:
        written = f"{value[:6]}{inside}{value[6:]}"
        result = redactor.redact_line(f"pix chave {before}{written}{after} fim")

        assert f"[{kind}]" in result.text
        assert result.text.startswith("pix chave ")
        assert result.text.endswith(" fim")
        assert value[:6] not in result.text
        assert value[-6:] not in result.text

    def test_the_neighbours_stay_and_the_count_is_one(self, redactor: Redactor) -> None:
        result = redactor.redact_line(f"nota7\u200b{CPF}\u200b2024")
        assert result.text == "nota7[CPF]2024"
        assert result.counts == (("CPF", 1),)

    def test_two_identifiers_with_only_a_deletion_between_them(self, redactor: Redactor) -> None:
        assert redactor.redact_line(f"{CPF}\u200b01310-100").text == "[CPF][CEP]"

    def test_without_the_character_it_is_a_longer_number_and_stays(
        self, redactor: Redactor
    ) -> None:
        """The seam is what says so.  A digit really written there still counts."""
        assert redactor.redact("752998224725").total == 0
        assert redactor.redact_line("752998224725").total == 0

    @pytest.mark.parametrize(
        "text",
        [
            "A respon\u00adsabi\u00adlidade do contri\u00adbuinte em 12/03/2024, item 12\u00ad34",
            "Pedido 2024\u200b0001\u200b7788, nota fiscal 000\u200b123\u200b456",
            "The quar\u00adterly state\u00adment, page 12\u200bof\u200b34, form W\u20118BEN",
            "sha256 \u200be3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        ],
    )
    def test_ordinary_text_with_seams_in_it_survives(self, redactor: Redactor, text: str) -> None:
        assert redactor.redact_line(text).total == 0

    @pytest.mark.parametrize(("kind", "value"), GLUED)
    @pytest.mark.parametrize("around", ["7", "x", "7x "])
    def test_a_deletion_after_every_character_hides_nothing(
        self, redactor: Redactor, *, kind: str, value: str, around: str
    ) -> None:
        text = f"{around * 40}pix chave {value}{around * 40}"
        result = redactor.redact_line("\u200b".join(text))

        assert f"[{kind}]" in result.text or "[TOKEN]" in result.text
        assert value[:6] not in result.text
        assert value[-6:] not in result.text

    #: The shortest and the longest way to write what may be written in several.
    LIMITS = (
        ("CPF", CPF.replace(".", "").replace("-", "")),
        ("CPF", CPF),
        ("CNPJ", "11222333000181"),
        ("CNPJ", "11.222.333/0001-81"),
        ("CNPJ", "12ABC34501DE35"),
        ("CNPJ", "12.ABC.345/01DE-35"),
        ("CARD", "4222222222222"),
        ("CARD", " ".join("4000000000000000006")),
        ("CARD", "3056 930902 5904"),
        ("IBAN", "NO9386011117947"),
        ("IBAN", " ".join(["GB16", *"A" * 30])),
        ("PHONE", "1132654321"),
        ("PHONE", "+ 55 (11) 98765-4321"),
        ("CEP", "01310-100"),
        ("TOKEN", "xoxb-1234567890"),
        ("TOKEN", "github_pat_" + "a1" * 48),
        ("TOKEN", "xoxb-" + "a1" * 60),
        ("TOKEN", "eyJabcdefgh.abcdefgh.abcde"),
        ("TOKEN", ("aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zA" * 8)[:32]),
        ("TOKEN", "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zA" * 8),
    )

    @pytest.mark.parametrize(("kind", "value"), LIMITS)
    def test_the_shortest_and_the_longest_are_found_between_two_seams(
        self, kind: str, value: str
    ) -> None:
        """`reach` and `least` say how far to look, and must not fall short."""
        beside = "7" if value[0].isdigit() or value[0] == "+" else "x"
        text = f"{beside}{value}{beside}"
        spans = find_spans(text, seams=[1, len(text) - 1])
        assert any(
            span.kind == kind and span.start <= 1 and span.end >= len(text) - 1 for span in spans
        )

    def test_a_number_on_the_line_above_does_not_hide_what_ends_at_a_seam(
        self, redactor: Redactor
    ) -> None:
        text = f"7\n{CARD}7"
        assert redactor.redact(text, seams=[len(text) - 1]).text == "7\n[CARD]7"

    @pytest.mark.parametrize("detector", DEFAULT_DETECTORS, ids=lambda detector: detector.name)
    def test_no_pattern_keeps_a_border_when_it_is_looked_for_without_one(
        self, detector: Detector
    ) -> None:
        loose = _without_borders(detector.pattern, before=True).pattern
        assert not re.search(r"\(\?!(?!\\\[)|\(\?<!", loose)

    def test_a_seam_after_every_character_is_not_slow(self, redactor: Redactor) -> None:
        text = "\u00ad".join("A responsabilidade do contribuinte " * 30)
        started = time.monotonic()
        redactor.redact_line(text)
        assert time.monotonic() - started < 5

    @pytest.mark.parametrize("character", ["1", "A"])
    def test_one_long_run_of_seams_is_not_slow(self, redactor: Redactor, character: str) -> None:
        """Every seam in it may start or end something, and nothing does.

        Processor time, so that a busy machine does not decide the result.
        """
        started = time.process_time()
        assert redactor.redact(character * 32_000, seams=range(1, 32_000)).total == 0
        assert time.process_time() - started < 6


class TestReporting:
    """Counting what went, without ever showing it."""

    def test_the_summary_names_kinds_and_never_values(self, redactor: Redactor) -> None:
        result = redactor.redact(f"{CPF} {CPF} contato ana@example.com")
        assert result.summary() == "2 CPF, 1 EMAIL"
        assert "529" not in result.summary()

    def test_nothing_found_is_an_empty_summary(self, redactor: Redactor) -> None:
        result = redactor.redact("nada aqui")
        assert result.summary() == ""
        assert result.total == 0

    def test_counts_follow_the_declared_vocabulary_not_the_text(self, redactor: Redactor) -> None:
        """Stable output, so a report does not reshuffle between runs."""
        result = redactor.redact(f"ana@example.com depois {CPF}")
        assert [kind for kind, _ in result.counts] == ["CPF", "EMAIL"]


class TestMetadata:
    """A PDF's author and a photograph's camera go through the same test."""

    def test_values_are_redacted_and_keys_are_kept(self, redactor: Redactor) -> None:
        pairs = (("author", f"Ana ({CPF})"), ("producer", "LibreOffice"))
        redacted, counts = redactor.redact_pairs(pairs)
        assert redacted == (("author", "Ana ([CPF])"), ("producer", "LibreOffice"))
        assert counts == (("CPF", 1),)

    def test_no_metadata_is_no_counts(self, redactor: Redactor) -> None:
        assert redactor.redact_pairs(()) == ((), ())


class TestFindSpans:
    def test_it_proposes_overlaps_and_leaves_them_unresolved(self) -> None:
        """Resolution is `resolve_spans`' job, and is tested on its own."""
        spans = find_spans(f"contato {CPF_THAT_IS_ALSO_A_MOBILE}")
        assert {span.kind for span in spans} == {"CPF", "PHONE"}

    def test_a_verifier_that_refuses_produces_no_span(self) -> None:
        assert find_spans("nota fiscal 12345678901") == ()
