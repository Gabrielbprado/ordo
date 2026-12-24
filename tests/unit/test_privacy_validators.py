"""The arithmetic that decides whether a run of digits is really an identifier.

These tests carry more weight than their size suggests.  Everything the
redaction layer promises rests on the claim that a checksum separates a CPF
from an invoice number, so the cases here are the specific ones named in the
design: valid and invalid CPFs, the repdigits a checksum alone would accept,
CNPJ, Luhn passing and failing, and area codes that do and do not exist.
"""

from __future__ import annotations

import pytest

from ordo.privacy.validators import (
    ASSIGNED_DDDS,
    digits_of,
    is_assigned_ddd,
    is_valid_cnpj,
    is_valid_cpf,
    is_valid_iban,
    passes_luhn,
    shannon_entropy,
)

#: Two CPFs whose check digits are correct, in both notations people use.
VALID_CPFS = ("529.982.247-25", "52998224725", "111.444.777-35", "11144477735")

#: An eleven-digit number that is not a CPF is the false positive that matters:
#: invoice and order numbers of exactly this shape are everywhere in the kind of
#: document ordo reads, and redacting them would destroy the text's meaning.
#:
#: They are fixed rather than generated for a reason worth knowing: roughly one
#: in a hundred random eleven-digit runs *does* satisfy mod 11, so a randomly
#: chosen "invalid" example is a flaky test waiting to happen.  Two of the first
#: three tried here turned out to be real CPFs.
NOT_CPFS = ("529.982.247-26", "12345678901", "11122233344")


class TestCpf:
    """Two mod-11 check digits, and the repdigits they do not catch."""

    @pytest.mark.parametrize("candidate", VALID_CPFS)
    def test_a_real_cpf_is_accepted(self, candidate: str) -> None:
        assert is_valid_cpf(candidate) is True

    @pytest.mark.parametrize("candidate", NOT_CPFS)
    def test_eleven_digits_are_not_enough(self, candidate: str) -> None:
        assert is_valid_cpf(candidate) is False

    @pytest.mark.parametrize("repdigit", ["111.111.111-11", "00000000000", "99999999999"])
    def test_a_repeated_digit_is_refused_though_the_checksum_accepts_it(
        self, repdigit: str
    ) -> None:
        """`111.111.111-11` passes mod 11.  It is still nobody's CPF."""
        assert is_valid_cpf(repdigit) is False

    def test_the_wrong_length_is_not_a_cpf(self) -> None:
        assert is_valid_cpf("5299822472") is False
        assert is_valid_cpf("529982247255") is False

    def test_anything_that_is_not_digits_and_separators_is_refused(self) -> None:
        assert is_valid_cpf("529.982.247-25a") is False
        assert is_valid_cpf("") is False

    def test_arabic_indic_digits_do_not_count(self) -> None:
        """`int()` would read them; the offsets of a placeholder would not."""
        assert is_valid_cpf("٥٢٩٩٨٢٢٤٧٢٥") is False


class TestCnpj:
    def test_a_real_cnpj_is_accepted(self) -> None:
        assert is_valid_cnpj("11.222.333/0001-81") is True
        assert is_valid_cnpj("11222333000181") is True

    def test_a_fourteen_digit_order_number_is_not_a_cnpj(self) -> None:
        assert is_valid_cnpj("12345678901234") is False

    def test_a_wrong_check_digit_is_refused(self) -> None:
        assert is_valid_cnpj("11.222.333/0001-82") is False

    def test_a_repeated_digit_is_refused(self) -> None:
        assert is_valid_cnpj("11111111111111") is False

    def test_a_cpf_is_not_a_cnpj(self) -> None:
        assert is_valid_cnpj("529.982.247-25") is False

    @pytest.mark.parametrize("written", ["12.ABC.345/01DE-35", "12ABC34501DE35"])
    def test_the_example_the_receita_federal_publishes_is_accepted(self, written: str) -> None:
        assert is_valid_cnpj(written) is True

    def test_lower_case_is_the_same_number(self) -> None:
        assert is_valid_cnpj("12.abc.345/01de-35") is True

    @pytest.mark.parametrize("check", [f"{n:02d}" for n in range(100) if n != 35])
    def test_every_other_pair_of_check_digits_is_refused(self, check: str) -> None:
        assert is_valid_cnpj(f"12.ABC.345/01DE-{check}") is False

    @pytest.mark.parametrize(
        "changed",
        ["12.ABD.345/01DE-35", "12.BAC.345/01DE-35", "12.ABC.345/01ED-35", "13.ABC.345/01DE-35"],
    )
    def test_a_changed_or_swapped_letter_is_refused(self, changed: str) -> None:
        assert is_valid_cnpj(changed) is False

    @pytest.mark.parametrize(
        ("written", "why"),
        [
            ("00.000.000/00F0-00", "F is 22: 22 * 3 and then 22 * 4 leave 0, twice"),
            ("00.000.000/000A-04", "A is 17: 17 * 2 leaves 1, then 17 * 3 leaves 7"),
        ],
    )
    def test_a_remainder_of_zero_or_one_makes_the_check_digit_zero(
        self, written: str, why: str
    ) -> None:
        assert is_valid_cnpj(written) is True, why

    @pytest.mark.parametrize("written", ["12.ABC.345/01DE-3F", "12.ABC.345/01DE-F5"])
    def test_a_check_digit_is_never_a_letter(self, written: str) -> None:
        assert is_valid_cnpj(written) is False

    @pytest.mark.parametrize("letter", ["Á", "\uff21", "\u0410", "ß", "\u0131", "\u0663", "_"])
    def test_only_plain_letters_and_digits_count(self, letter: str) -> None:
        assert is_valid_cnpj(f"12.{letter}BC.345/01DE-35") is False


class TestLuhn:
    def test_a_card_that_checks_out_passes(self) -> None:
        assert passes_luhn("4111111111111111") is True
        assert passes_luhn("4111 1111 1111 1111") is True

    def test_one_wrong_digit_fails(self) -> None:
        assert passes_luhn("4111111111111112") is False

    def test_a_sixteen_digit_number_that_is_not_a_card_fails(self) -> None:
        assert passes_luhn("1234567812345678") is False

    def test_all_zeroes_are_refused_though_the_sum_is_zero(self) -> None:
        assert passes_luhn("0000000000000000") is False

    def test_an_empty_candidate_is_not_a_card(self) -> None:
        assert passes_luhn("") is False


class TestIban:
    def test_the_canonical_example_is_accepted(self) -> None:
        assert is_valid_iban("GB82 WEST 1234 5698 7654 32") is True
        assert is_valid_iban("GB82WEST12345698765432") is True

    def test_a_changed_digit_fails_mod_97(self) -> None:
        assert is_valid_iban("GB82WEST12345698765431") is False

    def test_something_too_short_is_not_an_iban(self) -> None:
        assert is_valid_iban("GB82WEST") is False

    def test_a_check_field_that_is_not_numeric_is_refused(self) -> None:
        assert is_valid_iban("GBXXWEST12345698765432") is False


class TestDdd:
    def test_an_assigned_code_is_recognised(self) -> None:
        assert is_assigned_ddd("11") is True
        assert is_assigned_ddd("85") is True

    @pytest.mark.parametrize("code", ["20", "36", "52", "10", "00"])
    def test_the_gaps_are_real(self, code: str) -> None:
        """Anatel never assigned these, so a number carrying one is not a phone."""
        assert is_assigned_ddd(code) is False

    def test_the_table_is_the_size_it_should_be(self) -> None:
        """A guard against a typo silently widening or narrowing the set."""
        assert len(ASSIGNED_DDDS) == 67

    def test_something_that_is_not_two_digits_is_refused(self) -> None:
        assert is_assigned_ddd("119") is False
        assert is_assigned_ddd("") is False


class TestEntropy:
    def test_random_looking_text_scores_higher_than_prose(self) -> None:
        secret = "kJ8vQx2mZpL9nR4tYw7bHc3sVf6gDa1e"
        prose = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        assert shannon_entropy(secret) > shannon_entropy(prose)

    def test_a_single_repeated_character_carries_no_information(self) -> None:
        assert shannon_entropy("aaaa") == 0.0

    def test_an_empty_string_is_zero_rather_than_an_error(self) -> None:
        assert shannon_entropy("") == 0.0


class TestDigitsOf:
    def test_separators_are_dropped(self) -> None:
        assert digits_of("529.982.247-25") == "52998224725"

    def test_a_non_breaking_space_is_a_separator(self) -> None:
        """`pdftotext` emits it between digit groups, and a leak is a leak."""
        assert digits_of("529\u00a0982\u00a0247") == "529982247"

    def test_anything_else_makes_it_not_a_number(self) -> None:
        assert digits_of("529x982") is None
