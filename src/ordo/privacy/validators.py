"""Checksums, for the identifiers that carry one.

Every function here answers one question — *is this run of characters really
what its shape suggests?* — and the whole redaction layer is built on the gap
between those two things.  A regular expression can only assert shape, and
shape alone is not evidence: an invoice number of eleven digits is
indistinguishable from a CPF by pattern and entirely distinguishable by
arithmetic.  So a pattern is allowed to *propose* a span and only a validator
is allowed to *accept* one.  That split is what keeps ordo from redacting the
order numbers out of a receipt and calling it privacy.

**The repeated-digit blacklists are not cosmetic.**  `111.111.111-11` passes
the CPF check digits, as do the other nine repdigits, and they are the numbers
people type into forms that demand a CPF they do not want to give.  A checksum
alone would accept them; the excerpt would lose a placeholder-worth of signal
to a number that was never anybody's.

Nothing here imports from ordo, raises, or keeps state.  Every function is
total: any string at all is a legal argument, and the answer is `False` when
the question does not apply.  That is what lets the property tests state the
false-positive rule as a law — *an eleven-digit run is redacted if and only if
`is_valid_cpf` accepts it* — rather than sample it.
"""

from __future__ import annotations

import math
from collections import Counter

__all__ = [
    "ASSIGNED_DDDS",
    "digits_of",
    "is_assigned_ddd",
    "is_valid_cnpj",
    "is_valid_cpf",
    "is_valid_iban",
    "passes_luhn",
    "shannon_entropy",
]

#: ASCII digits, checked explicitly rather than with `str.isdigit()`.
#:
#: `"٣".isdigit()` is true and `int("٣")` is 3, so a CPF written in
#: Arabic-Indic digits would validate and then be replaced by a placeholder
#: whose offsets were computed against a different notion of "digit".  The
#: excerpt this runs on is arbitrary text from an arbitrary file, so the narrow
#: definition is the safe one.
_ASCII_DIGITS = frozenset("0123456789")

#: Characters a human writes *inside* an identifier.  Anything else in the
#: candidate means it is not one identifier but a fragment of something longer.
#:
#: The non-breaking space is here because `pdftotext` emits it between digit
#: groups often enough to matter, and a CPF that survives redaction because its
#: thousands separator was U+00A0 rather than U+0020 is a real leak.
_SEPARATORS = frozenset({".", "-", "/", " ", "\u00a0"})

_WITHOUT_SEPARATORS = dict.fromkeys(map(ord, _SEPARATORS))

#: What each digit counts for in the Luhn sum: itself, and in every second place
#: its double, less nine when that has two digits.
_LUHN_PLAIN = bytes.maketrans(b"0123456789", bytes(range(10)))
_LUHN_DOUBLED = bytes.maketrans(b"0123456789", bytes((0, 2, 4, 6, 8, 1, 3, 5, 7, 9)))

_CPF_LENGTH = 11
_CNPJ_LENGTH = 14

#: What a CNPJ is written with.  Since July 2026 the first twelve positions may
#: hold letters; the two check digits are always digits.  Lower case is
#: accepted because people type it, and is read as the capital it stands for.
_CNPJ_CHARACTERS = frozenset("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")

#: CNPJ weights run 2..9 twice from the right, which is conventionally written
#: left to right as these two rows.  The second is the first shifted by one,
#: because the second check digit is computed over the number plus the first.
_CNPJ_WEIGHTS_FIRST = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_CNPJ_WEIGHTS_SECOND = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)

#: Every character counts as its ASCII code minus this, which leaves a digit
#: worth itself and makes `A` 17.
_CNPJ_VALUE_OFFSET = 48

_IBAN_MIN_LENGTH = 15
_IBAN_MAX_LENGTH = 34
_IBAN_COUNTRY_LENGTH = 2
_IBAN_CHECK_LENGTH = 4
_IBAN_MODULUS = 97
_IBAN_REMAINDER = 1
#: Letters map to 10..35 in the IBAN rearrangement.
_IBAN_LETTER_OFFSET = 10
_ALPHABET_A = ord("A")

#: Area codes that Anatel has actually assigned.  The gaps are real — there is
#: no 20, no 36, no 52 — and they are the only negative evidence available for
#: a phone number, which carries no check digit of its own.
#:
#: The evidence is asymmetric and the detector treats it that way: an
#: unassigned code is a strong reason to leave a number alone, while an
#: assigned one is weak support, since two thirds of all two-digit pairs are
#: assigned.  That is why a phone span loses every tie it enters.
ASSIGNED_DDDS: frozenset[int] = frozenset(
    (
        *range(11, 20),  # São Paulo
        21, 22, 24, 27, 28,  # Rio de Janeiro, Espírito Santo
        31, 32, 33, 34, 35, 37, 38,  # Minas Gerais
        *range(41, 50),  # Paraná, Santa Catarina
        51, 53, 54, 55,  # Rio Grande do Sul
        *range(61, 70),  # Centro-Oeste, Acre, Rondônia, Tocantins
        71, 73, 74, 75, 77, 79,  # Bahia, Sergipe
        *range(81, 90),  # Nordeste
        *range(91, 100),  # Norte, Maranhão
    )
)  # fmt: skip


def digits_of(candidate: str) -> str | None:
    """The digits of `candidate`, or `None` if it holds anything else.

    Separators a human writes inside an identifier are dropped; every other
    character means this is not a whole identifier, and returning `None` says
    so without the caller having to distinguish "no digits" from "not a
    number".
    """
    kept = candidate.translate(_WITHOUT_SEPARATORS)
    return kept if _ASCII_DIGITS.issuperset(kept) else None


def is_valid_cpf(candidate: str) -> bool:
    """Whether `candidate` is a CPF, by its two mod-11 check digits."""
    digits = digits_of(candidate)
    if digits is None or len(digits) != _CPF_LENGTH or _is_repdigit(digits):
        return False

    numbers = [int(digit) for digit in digits]
    first = _mod11_digit(numbers[:9], start=10)
    second = _mod11_digit(numbers[:10], start=11)
    return numbers[9] == first and numbers[10] == second


def is_valid_cnpj(candidate: str) -> bool:
    """Whether `candidate` is a CNPJ, by its two mod-11 check digits.

    Covers both the all-digit form and the one with letters.  They share one
    rule, published by the Receita Federal (question 14, with the worked
    example `12.ABC.345/01DE-35`):
    https://www.gov.br/receitafederal/pt-br/centrais-de-conteudo/publicacoes/perguntas-e-respostas/cnpj/cnpj-alfanumerico.pdf
    """
    kept = "".join(character for character in candidate if character not in _SEPARATORS)
    if len(kept) != _CNPJ_LENGTH or not _CNPJ_CHARACTERS.issuperset(kept):
        return False
    if digits_of(kept[12:]) is None or _is_repdigit(kept):
        return False

    numbers = [ord(character) - _CNPJ_VALUE_OFFSET for character in kept.upper()]
    first = _weighted_mod11(numbers[:12], _CNPJ_WEIGHTS_FIRST)
    second = _weighted_mod11(numbers[:13], _CNPJ_WEIGHTS_SECOND)
    return numbers[12] == first and numbers[13] == second


def passes_luhn(candidate: str) -> bool:
    """Whether `candidate` satisfies the Luhn checksum.

    Luhn catches every single-digit error and almost every transposition, which
    is all a payment card offers: there is no issuer lookup here, and none is
    wanted — the point is to decide whether to redact, not to accept a payment.
    """
    digits = digits_of(candidate)
    if digits is None or not digits or _is_repdigit(digits):
        return False

    codes = digits.encode("ascii")
    total = sum(codes[-1::-2].translate(_LUHN_PLAIN)) + sum(codes[-2::-2].translate(_LUHN_DOUBLED))
    return total % 10 == 0


def is_valid_iban(candidate: str) -> bool:
    """Whether `candidate` is an IBAN, by the mod-97 rule of ISO 13616.

    Length is checked only against the range every country falls in, not
    against a per-country table: mod-97 already rejects all but one in
    ninety-seven wrong strings, and a country missing from a table would not be
    found at all.  Redaction has such a table, but only to know where an IBAN
    ends when more letters or digits come after it.
    """
    compact = "".join(candidate.split()).replace("-", "").upper()
    if not _IBAN_MIN_LENGTH <= len(compact) <= _IBAN_MAX_LENGTH:
        return False
    if not compact.isascii() or not compact.isalnum():
        return False

    country = compact[:_IBAN_COUNTRY_LENGTH]
    check = compact[_IBAN_COUNTRY_LENGTH:_IBAN_CHECK_LENGTH]
    if not country.isalpha() or not check.isdigit():
        return False

    rearranged = compact[_IBAN_CHECK_LENGTH:] + compact[:_IBAN_CHECK_LENGTH]
    expanded = "".join(
        str(ord(character) - _ALPHABET_A + _IBAN_LETTER_OFFSET)
        if character.isalpha()
        else character
        for character in rearranged
    )
    return int(expanded) % _IBAN_MODULUS == _IBAN_REMAINDER


def is_assigned_ddd(code: str) -> bool:
    """Whether `code` is an area code that exists.  See `ASSIGNED_DDDS`."""
    digits = digits_of(code)
    if digits is None or len(digits) != 2:  # noqa: PLR2004 — a DDD is two digits
        return False
    return int(digits) in ASSIGNED_DDDS


def shannon_entropy(text: str) -> float:
    """Bits of entropy per character, over `text`'s own symbol distribution.

    Used as the last resort for secrets that have no prefix and no checksum: a
    long random string looks like nothing in particular, and the one thing that
    separates it from a long word is that its characters are evenly spread.  An
    empty string is zero rather than an error, because this is a heuristic in a
    total function and a caller should not have to guard it.
    """
    if not text:
        return 0.0
    length = len(text)
    return -sum((count / length) * math.log2(count / length) for count in Counter(text).values())


def _is_repdigit(digits: str) -> bool:
    """Whether every digit is the same.  See the module docstring."""
    return len(set(digits)) == 1


def _mod11_digit(numbers: list[int], *, start: int) -> int:
    """One CPF check digit: descending weights from `start`, mod 11."""
    total = sum(number * (start - index) for index, number in enumerate(numbers))
    remainder = total * 10 % 11
    return 0 if remainder == 10 else remainder  # noqa: PLR2004 — the mod-11 rule


def _weighted_mod11(numbers: list[int], weights: tuple[int, ...]) -> int:
    """One CNPJ check digit: fixed weights, mod 11, with 10 and 11 folding to 0."""
    total = sum(number * weight for number, weight in zip(numbers, weights, strict=True))
    remainder = total % 11
    return 0 if remainder < 2 else 11 - remainder  # noqa: PLR2004 — the mod-11 rule
