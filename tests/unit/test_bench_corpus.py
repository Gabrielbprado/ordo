"""The benchmark's corpus machinery: the contract, the pools, the noise and the checker.

Nothing here judges whether a document is a good imitation of a bill.  That is for a
person reading `python -m bench.corpus show`.  These tests hold the scaffolding to the
promises the benchmark's honesty rests on: a seed always gives the same document, the
shared pools favour no category and call on no global state, the identifiers they invent
cannot belong to anybody, and the checker refuses each thing it claims to
refuse.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
import random
import re
import types
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest

from bench.corpus import noise, pools, templates
from bench.corpus.__main__ import _CLOCK, _module_problems, changed_ids, main, marker, problems
from bench.corpus.api import CATEGORIES, MEDIA_TYPES, TRIAGE, Doc, Template
from ordo.extract.base import DEFAULT_MAX_CHARS
from ordo.extract.builtins.office import OfficeExtractor
from ordo.extract.builtins.pdf import PdfExtractor
from ordo.extract.builtins.plain import PLAIN_EXTENSIONS
from ordo.extract.probe import media_type_for_extension
from ordo.extract.text import normalize_text, truncate_text
from ordo.privacy.validators import is_assigned_ddd, is_valid_cnpj, is_valid_cpf

BENCH = Path(__file__).resolve().parents[2] / "bench"
REGIONS: tuple[pools.Region, ...] = ("br", "us", "uk")
DAY = dt.date(2025, 3, 14)

#: Long enough to pass the length floor, and different for every seed.
PROSE = "Ata da reunião ordinária do conselho, lavrada na sede, com a pauta e as deliberações. "


def a_template(render: Callable[[random.Random], Doc], **changes: object) -> Template:
    """A template that is fit for the corpus unless `render` or `changes` make it otherwise."""
    fields: dict[str, object] = {
        "id": "pt/triage/meeting-minutes",
        "lang": "pt",
        "category": TRIAGE,
        "imitates": "ata de reunião de condomínio",
        "hard": False,
        "render": render,
    }
    return Template(**{**fields, **changes})  # type: ignore[arg-type]


def fine(rng: random.Random) -> Doc:
    return Doc(PROSE + pools.person(rng, "br") + pools.digits(rng, 12), "ata.pdf")


def everything_in_the_pools(rng: random.Random) -> list[object]:
    """One draw from every pool function, for the properties that hold of all of them."""
    drawn: list[object] = [pools.cpf(rng), pools.cnpj(rng), pools.digits(rng, 9), pools.date(rng)]
    drawn += [pools.linha_digitavel(rng), pools.linha_digitavel(rng, utility=True)]
    drawn += [pools.reference(rng), pools.reference(rng, 2025)]
    for lang in ("pt", "en"):
        drawn += [pools.region(rng, lang), pools.filename(rng, lang, "plano de saúde")]
    for where in REGIONS:
        drawn += [pools.person(rng, where), pools.brand(rng, where), pools.company(rng, where)]
        drawn += [str(pools.address(rng, where)), pools.phone(rng, where)]
        drawn += [pools.bank_account(rng, where)]
    return drawn


class TestContract:
    def test_a_seed_always_gives_the_same_document(self) -> None:
        template = a_template(fine)
        assert template.doc(3) == template.doc(3)
        assert template.doc(3) != template.doc(4)

    def test_two_templates_given_one_seed_do_not_draw_the_same_stream(self) -> None:
        """Otherwise the fifth document of every category would name the same person."""
        one = a_template(fine, id="pt/triage/one")
        other = a_template(fine, id="pt/triage/other")
        assert one.doc(5) != other.doc(5)

    def test_the_media_type_follows_the_extension(self) -> None:
        assert Doc("", "Fatura Março.PDF").media_type == "application/pdf"
        assert Doc("", "contrato.docx").media_type.endswith("wordprocessingml.document")
        assert Doc("", "notas.txt").media_type == "text/plain"

    @pytest.mark.parametrize(
        "name", ["livro.epub", "foto.jpg", "antigo.doc", "semextensao", ".pdf"]
    )
    def test_a_file_ordo_does_not_read_has_no_media_type(self, name: str) -> None:
        assert Doc("", name).media_type == ""

    @pytest.mark.parametrize(("extension", "media_type"), sorted(MEDIA_TYPES.items()))
    def test_each_media_type_is_the_one_ordo_gives_the_extension(
        self, extension: str, media_type: str
    ) -> None:
        assert media_type_for_extension(extension) == media_type

    def test_every_extension_is_one_ordo_reads_by_content(self) -> None:
        readable = PdfExtractor().extensions | OfficeExtractor().extensions | PLAIN_EXTENSIONS
        assert set(MEDIA_TYPES) <= readable

    def test_the_taxonomy_page_and_the_code_name_the_same_categories(self) -> None:
        page = (BENCH / "TAXONOMY.md").read_text(encoding="utf-8")
        assert len(CATEGORIES) == 7
        for english, portuguese in CATEGORIES.items():
            assert f"**{english} / {portuguese}.**" in page
        assert page.count("\n- **") == len(CATEGORIES)


class TestRegistry:
    def test_the_worked_examples_are_found_but_kept_out_of_the_corpus(self) -> None:
        assert "_example" in templates.module_names(private=True)
        assert "_example" not in templates.module_names()
        examples = {template.id for template in templates.templates_in("_example")}
        assert examples == {"pt/receipts/pharmacy-coupon", "en/bills/broadband-bill"}
        assert not examples & {template.id for template in templates.load_templates()}

    @pytest.mark.parametrize("contents", [None, "a string", ["not a template"]])
    def test_a_module_without_a_list_of_templates_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, contents: object
    ) -> None:
        """Returning nothing instead would be a hole in the corpus nobody sees."""
        module = types.ModuleType("bench.corpus.templates.broken")
        if contents is not None:
            module.TEMPLATES = contents  # type: ignore[attr-defined]
        monkeypatch.setattr(importlib, "import_module", lambda _name: module)
        with pytest.raises(TypeError, match="must define TEMPLATES"):
            templates.templates_in("broken")


class TestPools:
    def test_a_cpf_or_cnpj_has_the_shape_and_can_be_nobodys(self) -> None:
        """A random number that passed the checksum would often be a real person's."""
        rng = random.Random(1)
        for _ in range(500):
            assert not is_valid_cpf(pools.cpf(rng))
            assert not is_valid_cpf(pools.cpf(rng, formatted=False))
            assert not is_valid_cnpj(pools.cnpj(rng))
            assert not is_valid_cnpj(pools.cnpj(rng, formatted=False))
        assert re.fullmatch(r"\d{3}\.\d{3}\.\d{3}-\d{2}", pools.cpf(rng))
        assert re.fullmatch(r"\d{11}", pools.cpf(rng, formatted=False))
        assert re.fullmatch(r"\d{2}\.\d{3}\.\d{3}/000\d-\d{2}", pools.cnpj(rng))
        assert re.fullmatch(r"\d{14}", pools.cnpj(rng, formatted=False))

    def test_telephone_numbers_cannot_ring_anybody(self) -> None:
        rng = random.Random(3)
        for _ in range(300):
            brazilian = pools.phone(rng, "br")
            assert re.fullmatch(r"\(\d{2}\) 9?\d{4}-\d{4}", brazilian)
            assert not is_assigned_ddd(brazilian[1:3])
            # The blocks the US and the UK set aside for fiction.
            assert re.fullmatch(r"\(\d{3}\) 555-01\d{2}", pools.phone(rng, "us"))
            assert re.fullmatch(r"0\d{2,3} \d{3,4} 0\d{3}", pools.phone(rng, "uk"))

    @pytest.mark.parametrize(
        ("cents", "region", "symbol", "expected"),
        [
            (123456, "br", True, "R$ 1.234,56"),
            (123456, "us", True, "$1,234.56"),
            (123456, "uk", True, "£1,234.56"),
            (123456, "br", False, "1.234,56"),
            (100000000, "br", True, "R$ 1.000.000,00"),
            (5, "us", True, "$0.05"),
            (0, "uk", True, "£0.00"),
            (-6236, "us", True, "-$62.36"),
            (-6236, "br", True, "-R$ 62,36"),
        ],
    )
    def test_money_is_written_the_way_the_country_writes_it(
        self, cents: int, region: pools.Region, symbol: bool, expected: str
    ) -> None:
        assert pools.money(cents, region, symbol=symbol) == expected

    @pytest.mark.parametrize(
        ("region", "style", "expected"),
        [
            ("br", "numeric", "14/03/2025"),
            ("us", "numeric", "03/14/2025"),
            ("uk", "numeric", "14/03/2025"),
            ("br", "long", "14 de março de 2025"),
            ("us", "long", "March 14, 2025"),
            ("uk", "long", "14 March 2025"),
            ("br", "abbr", "14/mar/2025"),
            ("us", "abbr", "Mar 14, 2025"),
            ("uk", "abbr", "14 Mar 2025"),
            ("br", "month", "março/2025"),
            ("us", "month", "March 2025"),
        ],
    )
    def test_a_date_is_written_the_way_the_country_writes_it(
        self, region: pools.Region, style: pools.DateStyle, expected: str
    ) -> None:
        assert pools.date_text(DAY, region, style) == expected

    def test_dates_stay_inside_a_fixed_window(self) -> None:
        """Relative to nothing: a corpus built next year is the corpus built now."""
        rng = random.Random(4)
        drawn = [pools.date(rng) for _ in range(2000)]
        assert dt.date(2019, 1, 1) <= min(drawn) < max(drawn) <= dt.date(2026, 6, 30)

    def test_an_address_holds_together(self) -> None:
        rng = random.Random(5)
        for _ in range(200):
            brazilian = pools.address(rng, "br")
            assert re.fullmatch(r"\d{5}-\d{3}", brazilian.postcode)
            assert brazilian.lines[-1] == f"CEP {brazilian.postcode}"
            assert f"{brazilian.city}/{brazilian.state}" in str(brazilian)

            american = pools.address(rng, "us")
            assert re.fullmatch(r"\d{5}", american.postcode)
            assert american.lines[-1] == f"{american.city}, {american.state} {american.postcode}"

            british = pools.address(rng, "uk")
            assert re.fullmatch(r"[A-Z]{1,2}\d{1,2} \d[A-Z]{2}", british.postcode)
            assert british.lines == (british.street, british.city, british.postcode)
            assert not british.state

    def test_the_gender_asked_for_is_the_gender_given(self) -> None:
        rng = random.Random(6)
        for _ in range(100):
            assert pools.person(rng, "br", female=True).split()[0] in pools._BR_WOMEN
            assert pools.person(rng, "us", female=False).split()[0] in pools._EN_MEN

    def test_a_payment_line_has_the_shape_of_the_slip_it_comes_from(self) -> None:
        rng = random.Random(7)
        boleto = pools.linha_digitavel(rng)
        assert re.fullmatch(r"\d{5}\.\d{5} \d{5}\.\d{6} \d{5}\.\d{6} \d \d{14}", boleto)
        assert sum(char.isdigit() for char in boleto) == 47
        utility = pools.linha_digitavel(rng, utility=True)
        assert re.fullmatch(r"8\d{10}-\d( \d{11}-\d){3}", utility)
        assert sum(char.isdigit() for char in utility) == 48

    def test_a_reference_carries_the_year_only_when_given_one(self) -> None:
        rng = random.Random(8)
        assert not any("/" in pools.reference(rng) for _ in range(300))
        assert any("2025" in pools.reference(rng, 2025) for _ in range(300))

    def test_a_bank_account_is_written_the_way_the_country_writes_it(self) -> None:
        rng = random.Random(9)
        assert re.fullmatch(r"\d{4} \d{5,8}-[\dX]", " ".join(pools.bank_account(rng, "br")))
        assert re.fullmatch(r"\d{9} \d{9,12}", " ".join(pools.bank_account(rng, "us")))
        assert re.fullmatch(r"\d\d-\d\d-\d\d \d{8}", " ".join(pools.bank_account(rng, "uk")))

    def test_columns_line_up_and_leave_no_trailing_spaces(self) -> None:
        table = pools.columns(
            [["Descrição", "Qtd", "Total"], ["Cabo HDMI 2m", "2", "59,80"], ["Frete"]],
            align="lrr",
            gap=2,
        )
        assert table.splitlines() == [
            "Descrição     Qtd  Total",
            "Cabo HDMI 2m    2  59,80",
            "Frete",
        ]
        assert pools.columns([]) == ""

    def test_two_blocks_side_by_side_share_their_lines(self) -> None:
        """What `pdftotext -layout` does to a page with two columns."""
        page = pools.side_by_side("Emitente\nRua A, 1\nCEP 1", "NOTA\nNº 7", gap=3)
        assert page.splitlines() == ["Emitente   NOTA", "Rua A, 1   Nº 7", "CEP 1"]

    def test_about_half_the_files_name_themselves_and_the_rest_say_nothing(self) -> None:
        rng = random.Random(10)
        names = [pools.filename(rng, "pt", "boleto condomínio") for _ in range(3000)]
        assert all(name.endswith(".pdf") for name in names)

        informative = sum("boleto" in pools.unaccent(name).lower() for name in names)
        assert 0.44 < informative / len(names) < 0.56

        kinds = {
            "a scanner's counter": r"(?i)(scan|digitaliza)\w*?_?\d{4}\.pdf",
            "a messaging app's name": r"DOC-\d{8}-WA\d{4}\.pdf",
            "a digest": r"[0-9a-f]{32}\.pdf",
            "a uuid": r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\.pdf",
            "a numbered copy": r"[\w ]+ ?\(\d\)\.pdf",
            "an export's digits": r"\d{13}\.pdf",
            "nothing at all": r"(documento|arquivo|download|anexo)\.pdf",
        }
        for kind, pattern in kinds.items():
            assert any(re.fullmatch(pattern, name) for name in names), kind

    def test_no_hint_means_no_signal_and_only_a_pdf_comes_off_a_scanner(self) -> None:
        rng = random.Random(11)
        names = [pools.filename(rng, "en", ext="docx") for _ in range(1000)]
        assert all(name.endswith(".docx") for name in names)
        assert not any(re.search(r"(?i)scan|WA\d{4}|IMG_", name) for name in names)

    def test_a_hint_with_a_slash_in_it_cannot_make_a_path(self) -> None:
        rng = random.Random(15)
        names = [pools.filename(rng, "pt", "fatura 03/2025 Lumiar S/A") for _ in range(300)]
        assert not any("/" in name for name in names)

    def test_digits_are_as_many_as_asked_for(self) -> None:
        rng = random.Random(16)
        assert [len(pools.digits(rng, count)) for count in (0, 1, 13)] == [0, 1, 13]
        assert pools.digits(rng, 40).isdecimal()

    def test_the_same_seed_gives_the_same_values(self) -> None:
        first = everything_in_the_pools(random.Random(12))
        assert first == everything_in_the_pools(random.Random(12))
        assert first != everything_in_the_pools(random.Random(13))

    def test_nothing_touches_the_global_generator(self) -> None:
        before = random.getstate()
        everything_in_the_pools(random.Random(14))
        noise.ocr_noise(PROSE * 5, random.Random(14), 0.2)
        assert random.getstate() == before

    def test_no_pool_holds_a_word_that_gives_the_game_away(self) -> None:
        def strings(value: object) -> list[str]:
            if isinstance(value, str):
                return [value]
            if isinstance(value, dict):
                value = list(value.values())
            if isinstance(value, tuple | list):
                return [text for item in value for text in strings(item)]
            return []

        constants = [
            text
            for name, value in vars(pools).items()
            if not name.startswith("__")  # the docstring may say what it likes
            for text in strings(value)
        ]
        assert len(constants) > 500
        assert [text for text in constants if marker(text)] == []


class TestNoise:
    TEXT = (
        "O pagamento da fatura número 10251, no valor de R$ 1.234,56, foi confirmado.\n"
        "Agência 0421, conta corrente 12345-6, vencimento em 14/03/2025. Não há pendências.\n"
    ) * 12

    def test_a_rate_of_zero_changes_nothing(self) -> None:
        assert noise.ocr_noise(self.TEXT, random.Random(1), 0.0) == self.TEXT

    def test_the_damage_depends_on_the_seed_alone(self) -> None:
        once = noise.ocr_noise(self.TEXT, random.Random(2), 0.05)
        assert once == noise.ocr_noise(self.TEXT, random.Random(2), 0.05)
        assert once != noise.ocr_noise(self.TEXT, random.Random(3), 0.05)

    def test_the_damage_grows_with_the_rate_and_stays_in_proportion(self) -> None:
        def words_intact(rate: float) -> float:
            before = Counter(self.TEXT.split())
            after = Counter(noise.ocr_noise(self.TEXT, random.Random(4), rate).split())
            return sum((before & after).values()) / sum(before.values())

        light, heavy = words_intact(0.02), words_intact(0.10)
        assert 0.3 < heavy < light < 1.0
        assert light > 0.8

    def test_no_line_break_is_ever_removed(self) -> None:
        """With no spaces to break at, the lines that go in are the lines that come out."""
        page = "linha\n" * 200
        assert noise.ocr_noise(page, random.Random(5), 1.0).count("\n") == 200

    @pytest.mark.parametrize(
        ("clean", "expected"),
        [
            ("1" * 100, r"[lI7]"),  # a digit read as a letter, or as another digit
            ("0" * 100, r"O"),
            ("rn" * 100, r"m"),  # two letters read as one
            ("m" * 100, r"rn"),  # and one read as two
            ("ção" * 100, r"c"),  # an accent lost
            ("um dois " * 400, r"umdois|doisum"),  # two words read as one
            ("palavra " * 400, r"\b(p alavra|pa lavra|pal avra|pala vra|palav ra)\b"),
            ("um dois " * 400, r"\n"),  # a line broken in the middle
            ("aaa " * 400, r"a[.,':;|_-]"),  # a speck read as punctuation
        ],
    )
    def test_each_kind_of_damage_turns_up(self, clean: str, expected: str) -> None:
        assert not re.search(expected, clean)
        assert re.search(expected, noise.ocr_noise(clean, random.Random(6), 0.2))

    def test_the_cut_is_the_one_ordo_makes(self) -> None:
        page = "Energia elétrica      kWh     212        R$ 187,40\n" * 400
        shown = noise.truncate_like_extraction(page)
        assert shown == truncate_text(normalize_text(page), max_chars=DEFAULT_MAX_CHARS)[0]
        assert "  " not in shown  # the padding of a layout is gone
        assert len(page) > DEFAULT_MAX_CHARS >= len(shown) > DEFAULT_MAX_CHARS // 2
        assert noise.truncate_like_extraction("Total   a pagar \n") == "Total a pagar"


class TestChecker:
    def test_a_fit_template_has_no_problems(self) -> None:
        assert problems(a_template(fine)) == []

    @pytest.mark.parametrize("template", templates.templates_in("_example"), ids=lambda one: one.id)
    def test_the_worked_examples_practise_what_they_preach(self, template: Template) -> None:
        assert problems(template) == []

    @pytest.mark.parametrize(
        ("render", "complaint"),
        [
            (lambda rng: Doc(PROSE, "ata.pdf"), "two seeds rendered identical text"),
            (
                lambda rng: Doc(PROSE + str(random.random()) + pools.digits(rng, 3), "ata.pdf"),
                "the same seed rendered two different documents",
            ),
            (
                lambda rng: Doc("curto" + " " * 300 + pools.digits(rng, 9), "ata.pdf"),
                "text is shorter than 80 characters once normalized",
            ),
            (
                lambda rng: Doc(PROSE * 150 + pools.digits(rng, 9), "ata.pdf"),
                "text is longer than 12000 characters once normalized",
            ),
            (
                lambda rng: Doc(PROSE + "DOCUMENTO FICTÍCIO " + pools.digits(rng, 9), "ata.pdf"),
                "text holds the marker word 'ficticio'",
            ),
            (
                lambda rng: Doc(PROSE + pools.digits(rng, 9), "sample_invoice.pdf"),
                "filename holds the marker word 'sample'",
            ),
            (lambda rng: Doc(PROSE + pools.digits(rng, 9), "ata"), "filename has no extension"),
            (lambda rng: Doc(PROSE + pools.digits(rng, 9), "livro.epub"), "filename has .epub"),
            (lambda rng: Doc(PROSE + pools.digits(rng, 9), "x/ata.pdf"), "filename is a path"),
            (lambda rng: Doc(PROSE + [][rng.randrange(2)], "ata.pdf"), "render raised IndexError"),
            (lambda rng: PROSE + pools.digits(rng, 9), "render raised AttributeError"),
        ],
    )
    def test_a_render_that_breaks_a_rule_is_reported(
        self, render: Callable[[random.Random], Doc], complaint: str
    ) -> None:
        found = problems(a_template(render))
        assert len(found) == 1
        assert complaint in found[0]

    def test_a_fault_in_every_render_is_reported_once_with_its_first_seed(self) -> None:
        found = problems(a_template(lambda rng: Doc(PROSE + pools.digits(rng, 9), "ata")))
        assert len(found) == 1
        assert found[0].endswith("(seed 0 and 19 more)")

    @pytest.mark.parametrize(
        ("changes", "complaint"),
        [
            ({"category": "invoices", "id": "pt/invoices/x"}, "unknown category 'invoices'"),
            ({"lang": "es", "id": "es/triage/x"}, "unknown language 'es'"),
            ({"id": "pt/bills/meeting-minutes"}, "should be pt/triage/some-name"),
            ({"id": "pt/triage/Meeting_Minutes"}, "should be pt/triage/some-name"),
            ({"id": "meeting-minutes"}, "should be pt/triage/some-name"),
            ({"imitates": "  "}, "`imitates` is empty"),
        ],
    )
    def test_a_label_that_breaks_a_rule_is_reported(
        self, changes: dict[str, object], complaint: str
    ) -> None:
        found = problems(a_template(fine, **changes))
        assert len(found) == 1
        assert complaint in found[0]

    @pytest.mark.parametrize("category", [*CATEGORIES, TRIAGE])
    def test_every_category_of_the_taxonomy_is_accepted(self, category: str) -> None:
        assert problems(a_template(fine, category=category, id=f"pt/{category}/x")) == []

    @pytest.mark.parametrize(
        "text",
        [
            "SAMPLE",
            "see the examples below",
            "Lorem ipsum dolor",
            "a fictitious company",
            "synthetic data",
            "test_document",
            "sample2",
            "dados de teste",
            "por exemplo",
            "DOCUMENTO FICTÍCIO",
            "empresa ficticia",
            "amostra grátis",
            "óleo sintético",
        ],
    )
    def test_a_word_that_gives_the_game_away_is_caught(self, text: str) -> None:
        assert marker(text) is not None

    @pytest.mark.parametrize(
        "text",
        [
            "TESTEMUNHAS:",
            "atestado médico",
            "the latest contest",
            "protesto em cartório",
            "last will and testament",
            "amostragem",
            "exemplar único",
            "sampling rate",
        ],
    )
    def test_a_word_that_merely_contains_one_is_left_alone(self, text: str) -> None:
        assert marker(text) is None

    def test_an_id_used_twice_is_reported(self) -> None:
        one = a_template(fine)
        found = _module_problems("_example", [one, one], {})
        assert found == ["pt/triage/meeting-minutes: id already used in module _example"]

    def test_a_held_out_template_outside_its_module_is_reported(self) -> None:
        """The module's name is the only warning a keyword writer gets before reading it."""
        found = _module_problems("_example", [a_template(fine, held_out=True)], {})
        assert len(found) == 1
        assert "held-out templates live in held_out_* modules" in found[0]
        templates.templates_in("held_out_pt")
        assert _module_problems("held_out_pt", [a_template(fine)], {}) != []

    @pytest.mark.parametrize(
        "source",
        ["day = dt.date.today()", "stamp = datetime.now(tz)", "datetime.utcnow()", "time.time()"],
    )
    def test_a_module_that_reads_the_clock_is_spotted(self, source: str) -> None:
        assert _CLOCK.search(source)

    @pytest.mark.parametrize(
        "source",
        ["due = issued + dt.timedelta(days=3)", "pools.date(rng)", "runtime.start()", "f'{now}'"],
    )
    def test_code_that_only_looks_like_it_does_not_trip_the_search(self, source: str) -> None:
        assert not _CLOCK.search(source)

    def test_documents_that_differ_between_two_builds_are_named(self) -> None:
        """What `check` does with the corpus a second interpreter built."""

        def line(template_id: str, seed: int, text: str) -> str:
            return json.dumps({"id": template_id, "seed": seed, "text": text})

        mine = [line("pt/bills/a", 0, "x"), line("pt/bills/a", 1, "y"), line("pt/bills/b", 0, "z")]
        same = [*mine, line("en/bills/added-meanwhile", 0, "w")]
        assert changed_ids(mine, same) == []
        other = [line("pt/bills/a", 0, "x"), line("pt/bills/a", 1, "Y"), line("pt/bills/b", 0, "z")]
        assert changed_ids(mine, other) == ["pt/bills/a"]


class TestCommands:
    def test_check_passes_the_worked_examples(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["check", "--only", "_example"]) == 0
        out = capsys.readouterr().out
        assert "_example: 2 templates, 1 hard (bills 1, receipts 1): ok\n" in out
        assert out.endswith("checked 1 module, 2 templates: ok\n")

    def test_check_takes_a_path_where_it_wants_a_module(self) -> None:
        assert main(["check", "--only", "bench/corpus/templates/_example.py"]) == 0

    def test_check_fails_on_a_module_it_cannot_load(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["check", "--only", "no_such_module"]) == 1
        out = capsys.readouterr().out
        assert "FAIL could not be checked: ModuleNotFoundError" in out
        assert out.endswith("checked 1 module, 0 templates: 1 problem\n")

    def test_the_corpus_passes_its_own_check(self, capsys: pytest.CaptureFixture[str]) -> None:
        """The gate for every template anybody adds: it runs with the rest of the suite."""
        assert main(["check"]) == 0, capsys.readouterr().out

    def test_build_writes_one_json_line_per_document(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        out = tmp_path / "corpus"
        arguments = ["build", "--seed", "7", "--renders", "2", "--out", str(out)]
        assert main([*arguments, "--only", "_example"]) == 0
        assert "wrote 4 documents from 2 templates" in capsys.readouterr().out

        rows = [
            json.loads(line) for line in (out / "corpus.jsonl").read_text("utf-8").split("\n")[:-1]
        ]
        assert [(row["id"], row["seed"]) for row in rows] == [
            ("pt/receipts/pharmacy-coupon", 7),
            ("pt/receipts/pharmacy-coupon", 8),
            ("en/bills/broadband-bill", 7),
            ("en/bills/broadband-bill", 8),
        ]
        by_id = {template.id: template for template in templates.templates_in("_example")}
        for row in rows:
            template = by_id[row["id"]]
            doc = template.doc(row["seed"])
            assert row == {
                "id": template.id,
                "lang": template.lang,
                "category": template.category,
                "hard": template.hard,
                "held_out": False,
                "seed": row["seed"],
                "filename": doc.filename,
                "media_type": "application/pdf",
                "text": doc.text,
            }

    def test_show_prints_the_document_and_what_it_claims_to_be(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["show", "en/bills/broadband-bill", "--seed", "3"]) == 0
        out = capsys.readouterr().out
        template = next(
            one for one in templates.templates_in("_example") if one.id == "en/bills/broadband-bill"
        )
        assert out.endswith(template.doc(3).text + "\n")
        assert "imitates:  monthly home broadband bill" in out
        assert "label:     bills, en, plain" in out

    def test_show_lists_what_exists_when_the_id_is_wrong(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["show", "en/bills/no-such-bill"]) == 2
        assert "pt/receipts/pharmacy-coupon" in capsys.readouterr().err
