"""Property tests for extraction.

The shape is the one the rest of the suite uses: for any input at all, either a
valid result or the declared exception, and never a third outcome.  Here that
reads as — for arbitrary bytes under an arbitrary name, `extract_text` either
reports a failure or returns an excerpt that is within the ceiling, free of
anything that renders differently from how it reads, and attributed to an
extractor the registry knows about.  Nothing but a `SafetyError` may escape.

That single property covers what the example-based tests can only sample: the
excerpt ceiling, the control-character stripping, the "no third outcome" rule
and the promise that a hostile file cannot make the runner raise.
"""

from __future__ import annotations

import re
import unicodedata

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from ordo.errors import ExtractionError, SafetyError
from ordo.extract.base import ExtractLimits
from ordo.extract.builtins.image import read_metadata
from ordo.extract.registry import Registry, build_registry, builtin_extractors
from ordo.extract.runner import extract_text
from ordo.extract.text import clean_text, normalize_text, strip_tags, truncate_text

SETTINGS = settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

#: Bytes that will sometimes be recognisable and usually will not.  The
#: prefixes are there so the generator reaches the format branches rather than
#: only ever producing unclassifiable noise.
PAYLOAD = st.one_of(
    st.binary(min_size=0, max_size=4096),
    st.text(max_size=2000).map(lambda s: s.encode("utf-8", errors="ignore")),
    st.sampled_from(
        [
            b"%PDF-1.4\n",
            b"PK\x03\x04",
            b"\xff\xd8\xff\xe0",
            b"\x89PNG\r\n\x1a\n",
            b"II*\x00",
            b"\x1f\x8b",
            b"\x00" * 64,
            b"\xef\xbb\xbf",
        ]
    ).flatmap(
        lambda prefix: st.binary(max_size=512).map(lambda rest: prefix + rest),
    ),
)

NAMES = st.sampled_from(
    ["a.txt", "a.pdf", "a.docx", "a.zip", "a.jpg", "a.png", "a.bin", "sem-extensao", "a.csv"]
)

#: Categories that must never survive into an excerpt.  `Cc` covers NUL and the
#: escape that opens a terminal sequence; `Cf` covers the bidirectional
#: overrides and the zero-width characters.
FORBIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs"})


def registry_without_external_tools() -> Registry:
    """Every built-in except the one that spawns a process.

    Random bytes beginning `%PDF-` would otherwise run poppler a few hundred
    times, which is slow and tests the sandbox rather than the invariant.  The
    PDF path has its own end-to-end test against the real tool.
    """
    return Registry(extractors=tuple(e for e in builtin_extractors() if e.name != "pdf"))


def assert_clean(text: str, ceiling: int) -> None:
    """The excerpt contract, asserted in one place."""
    assert len(text) <= ceiling
    assert text == unicodedata.normalize("NFC", text)
    for char in text:
        if char in "\t\n":
            continue
        assert unicodedata.category(char) not in FORBIDDEN_CATEGORIES, (
            f"{char!r} (category {unicodedata.category(char)}) survived normalization"
        )


@given(payload=PAYLOAD, name=NAMES, ceiling=st.integers(min_value=200, max_value=4000))
@SETTINGS
def test_either_a_bounded_clean_excerpt_or_a_stated_failure(
    tmp_path_factory: pytest.TempPathFactory,
    payload: bytes,
    name: str,
    ceiling: int,
) -> None:
    path = tmp_path_factory.mktemp("extract") / name
    path.write_bytes(payload)

    registry = registry_without_external_tools()
    limits = ExtractLimits(max_chars=ceiling, timeout_seconds=5.0)

    try:
        outcome = extract_text(path, registry=registry, limits=limits)
    except SafetyError:
        # The one exception permitted to escape, and it cannot happen for a
        # regular file we just wrote — but asserting the rule beats assuming it.
        return

    if outcome.text is None:
        assert outcome.failure, "a failure must always say why"
        assert outcome.excerpt_hash is None
        return

    assert outcome.failure is None
    assert outcome.text.extractor in registry.names()
    assert outcome.excerpt_hash
    assert_clean(outcome.text.text, ceiling)
    assert outcome.text.text.strip(), "an empty excerpt should have been a failure"


@given(payload=PAYLOAD, name=NAMES)
@SETTINGS
def test_the_pdf_path_holds_the_same_contract(
    tmp_path_factory: pytest.TempPathFactory,
    payload: bytes,
    name: str,
) -> None:
    """The same property with the real tool in play, run less often."""
    path = tmp_path_factory.mktemp("extract-pdf") / name
    path.write_bytes(payload)

    limits = ExtractLimits(max_chars=1000, timeout_seconds=10.0)
    try:
        outcome = extract_text(path, registry=build_registry(), limits=limits)
    except SafetyError:
        return

    if outcome.text is not None:
        assert_clean(outcome.text.text, 1000)


@given(text=st.text(max_size=2000))
@example(text="a\u200b\u0301")
@settings(max_examples=400, deadline=None)
def test_normalization_is_idempotent(text: str) -> None:
    once = normalize_text(text)
    assert normalize_text(once) == once


@given(text=st.text(max_size=2000))
@example(text="a\u200b\u0301")
@example(text="\U0001d160")
@example(text="\U0001d160\ufb2c" * 3)
@settings(max_examples=400, deadline=None)
def test_normalization_removes_every_forbidden_category(text: str) -> None:
    # NFC can lengthen a text by itself; nothing else here may.
    assert_clean(normalize_text(text), len(unicodedata.normalize("NFC", text)))


@given(text=st.text(alphabet="ab1 \t\n\u0301\u200b\u3164\x00é", max_size=60))
@example(text="a\u200b\u0301")
@settings(max_examples=400, deadline=None)
def test_seams_do_not_change_the_text_and_stay_inside_it(text: str) -> None:
    cleaned, seams = clean_text(text)
    plain = "".join(char for char in text if char not in "\u200b\u3164\x00")
    assert cleaned == normalize_text(plain)
    assert list(seams) == sorted(set(seams))
    assert all(0 <= seam < len(cleaned) for seam in seams)


@given(text=st.text(max_size=3000), ceiling=st.integers(min_value=1, max_value=3000))
@settings(max_examples=400, deadline=None)
def test_truncation_never_exceeds_its_ceiling(text: str, ceiling: int) -> None:
    cut, truncated = truncate_text(text, max_chars=ceiling)
    assert len(cut) <= ceiling
    assert truncated == (len(text) > ceiling)


@given(markup=st.text(max_size=2000))
@settings(max_examples=400, deadline=None)
def test_stripping_tags_leaves_no_complete_tag(markup: str) -> None:
    """Whatever survives, none of it is still a tag."""
    assert re.search(r"<[^>]*>", strip_tags(markup)) is None


@given(payload=st.binary(max_size=4096))
@settings(max_examples=400, deadline=None)
def test_reading_image_metadata_never_raises_anything_unexpected(payload: bytes) -> None:
    """A hand-written parser over hostile bytes must fail one way only."""
    try:
        kind, pairs = read_metadata(payload)
    except ExtractionError:
        return

    assert kind
    for key, value in pairs:
        assert isinstance(key, str)
        assert isinstance(value, str)
        assert len(value) <= 256
