"""Property tests for redaction.

The suite's shape elsewhere is "for any input, a valid result or the declared
exception, never a third outcome".  Redaction raises nothing, so here it reads
as four laws instead: redacting is idempotent, it leaves nothing behind that it
would have taken, an eleven-digit run is redacted as a CPF *exactly when* the
check digits say so, and a real CPF never survives contact with arbitrary text.

The third is the one worth having.  Example-based tests can only sample the
false-positive boundary, and the boundary is the whole design — a pattern
proposes, arithmetic decides.  Stated as an `if and only if` over every
eleven-digit string hypothesis can find, it is a law rather than a handful of
numbers somebody happened to think of.
"""

from __future__ import annotations

import time
import unicodedata
from itertools import pairwise
from typing import Literal

from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from ordo.privacy.redaction import (
    PlaceholderKind,
    Redaction,
    Redactor,
    Span,
    find_spans,
    placeholder_for,
    resolve_spans,
)
from ordo.privacy.validators import is_valid_cpf

SETTINGS = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

REDACTOR = Redactor()

#: The longest placeholder is `[TOKEN]`, at seven characters.  Nothing this
#: writes can be longer than that per span.
MAX_PLACEHOLDER = 7

#: Text that is not digits, so embedding an identifier in it cannot break the
#: digit boundaries the detectors rely on — the point of the leak property is
#: the redactor, not the arithmetic of `(?<!\d)`.
NON_DIGIT = st.text(alphabet=st.characters(blacklist_categories=("Nd", "Cc", "Cs")), max_size=60)

ELEVEN_DIGITS = st.text(alphabet="0123456789", min_size=11, max_size=11)

ANY_TEXT = st.text(max_size=400)

#: Pieces of an address, with letters that may be written with a mark apart.
WORD = st.text(alphabet="abcxyzáâãçéíñöúÇÉøßжйλώ", min_size=1, max_size=8)

ADDRESS = st.builds(
    lambda name, mark, domain: f"{mark.join(name)}@{'.'.join(domain)}",
    name=st.lists(WORD, min_size=1, max_size=3),
    mark=st.sampled_from(["", ".", "_", "-", "+", "'", "\u2019"]),
    domain=st.lists(WORD, min_size=2, max_size=5),
)

KINDS: tuple[PlaceholderKind, ...] = ("CPF", "CNPJ", "CARD", "EMAIL", "PHONE", "TOKEN")


def _cpf_from(prefix: str) -> str:
    """A CPF with correct check digits, built from nine chosen digits."""
    numbers = [int(digit) for digit in prefix]
    first = (sum(value * (10 - index) for index, value in enumerate(numbers)) * 10 % 11) % 10
    with_first = [*numbers, first]
    second = (sum(value * (11 - index) for index, value in enumerate(with_first)) * 10 % 11) % 10
    return f"{prefix}{first}{second}"


def _cnpj_check_digits(prefix: str) -> str:
    """The two check digits, by the published rule: weights 2 to 9 from the right."""
    written = prefix
    for _ in range(2):
        total = sum(
            (ord(character) - 48) * (2 + index % 8)
            for index, character in enumerate(reversed(written))
        )
        written += str(0 if total % 11 < 2 else 11 - total % 11)
    return written[-2:]


@given(text=ANY_TEXT)
@SETTINGS
def test_redacting_twice_changes_nothing_the_first_pass_did_not(text: str) -> None:
    once = REDACTOR.redact(text)
    twice = REDACTOR.redact(once.text)
    assert twice.text == once.text


@given(text=ANY_TEXT)
@SETTINGS
def test_nothing_it_would_have_taken_is_left_behind(text: str) -> None:
    """The output must contain no span the detectors still accept."""
    assert find_spans(REDACTOR.redact(text).text) == ()


@given(digits=ELEVEN_DIGITS)
@SETTINGS
def test_eleven_digits_are_redacted_as_a_cpf_exactly_when_the_checksum_agrees(
    digits: str,
) -> None:
    """The false-positive law, stated rather than sampled."""
    result = REDACTOR.redact(f"documento {digits} fim")
    assert (placeholder_for("CPF") in result.text) is is_valid_cpf(digits)


@given(
    prefix=st.text(alphabet="0123456789", min_size=9, max_size=9), before=NON_DIGIT, after=NON_DIGIT
)
@SETTINGS
def test_a_real_cpf_never_survives(prefix: str, before: str, after: str) -> None:
    cpf = _cpf_from(prefix)
    assume(is_valid_cpf(cpf))
    result = REDACTOR.redact(f"{before} {cpf} {after}")
    assert cpf not in result.text


@given(
    prefix=st.text(alphabet="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=12, max_size=12),
    before=NON_DIGIT,
    after=NON_DIGIT,
)
@SETTINGS
def test_a_real_cnpj_with_letters_never_survives(prefix: str, before: str, after: str) -> None:
    check = _cnpj_check_digits(prefix)
    bare = f"{prefix}{check}"
    assume(not prefix.isdigit())
    written = f"{prefix[:2]}.{prefix[2:5]}.{prefix[5:8]}/{prefix[8:]}-{check}"
    for cnpj in (bare, written):
        assert cnpj not in REDACTOR.redact(f"{before} {cnpj} {after}").text


@given(
    address=ADDRESS,
    form=st.sampled_from(["NFC", "NFD"]),
    before=NON_DIGIT,
    after=NON_DIGIT,
)
@SETTINGS
def test_no_part_of_an_email_survives(
    address: str, form: Literal["NFC", "NFD"], before: str, after: str
) -> None:
    """Exact, because a piece of the name left beside `[EMAIL]` is the failure."""
    written = unicodedata.normalize(form, address)
    expected = f"{REDACTOR.redact(before).text} [EMAIL] {REDACTOR.redact(after).text}"
    assert REDACTOR.redact(f"{before} {written} {after}").text == expected


@given(text=ANY_TEXT)
@SETTINGS
def test_it_is_total_and_cannot_grow_without_bound(text: str) -> None:
    result = REDACTOR.redact(text)
    assert isinstance(result, Redaction)
    assert len(result.text) <= len(text) + MAX_PLACEHOLDER * result.total
    assert result.total == sum(count for _, count in result.counts)


@given(
    spans=st.lists(
        st.tuples(
            st.integers(min_value=0, max_value=200),
            st.integers(min_value=1, max_value=50),
            st.sampled_from(KINDS),
        ),
        max_size=20,
    )
)
@SETTINGS
def test_resolution_yields_sorted_disjoint_spans_that_cover_every_input(
    spans: list[tuple[int, int, PlaceholderKind]],
) -> None:
    """Disjointness makes replacement safe; coverage makes it complete.

    Coverage is the load-bearing half.  A resolver that dropped a losing span
    instead of merging it could leave the tail of an overlapping one in clear,
    which is the quiet failure this rules out.
    """
    proposed = tuple(
        Span(start=start, end=start + length, kind=kind) for start, length, kind in spans
    )
    resolved = resolve_spans(proposed)

    assert list(resolved) == sorted(resolved, key=lambda span: span.start)
    for earlier, later in pairwise(resolved):
        assert earlier.end <= later.start
    for span in proposed:
        assert any(
            covering.start <= span.start and span.end <= covering.end for covering in resolved
        )


def test_no_pattern_backtracks_catastrophically() -> None:
    """Bounded repetition, checked against the inputs that would expose it.

    Not a hypothesis property: the failure mode is wall-clock, and a generated
    example that happens to be slow would be indistinguishable from a machine
    under load.  These are the shapes that break an unbounded pattern.
    """
    hostile = [
        "9" * 4000,
        "1" * 2000 + "-" * 2000,
        ("1234567890" + " ") * 300,
        "a" * 4000,
        ("A" * 40 + "@") * 90,
        "eyJ" + "a" * 3000,
        "-" * 4000,
        ("529.982.247-2" * 300),
        ("12.ABC.345/01DE-3" * 240),
        ("AB CDE FGH IJKL " * 250),
        "é" * 4000,
        "e\u0301" * 2000,
        "a'" * 2000,
        ("é" * 64 + "@") * 61,
        "é@" + "-" * 3998,
        ("é@" + ("é" * 63 + ".") * 4) * 15,
        "4111 " * 800,
        "GB82 WEST " * 400,
    ]
    started = time.monotonic()
    for text in hostile:
        REDACTOR.redact(text)
    assert time.monotonic() - started < 5.0
