"""Property tests for the path safety layer.

The invariant these tests defend is the one the whole project rests on:

    For *any* input string, `resolve_safe_destination` either returns a path
    inside an allowed root, or raises `SafetyError`.  There is no third
    outcome — no "best effort" path, no silent fallback, no exception type
    that a caller might reasonably catch and continue past.

Unit tests cover the payloads we thought of.  These cover the ones we did not.
"""

from __future__ import annotations

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ordo.errors import SafetyError
from ordo.safety.paths import (
    MAX_COMPONENT_BYTES,
    reject_hostile_component,
    sanitize_component,
    sanitize_filename,
)
from ordo.safety.paths import resolve_safe_destination as resolve

# Unicode with no exclusions: control characters, surrogates, separators,
# right-to-left overrides, the lot.
ANY_TEXT = st.text(min_size=0, max_size=300)

# Text weighted towards things that look like path attacks, mixed with names
# that are meant to survive, so the accepting branch is exercised too.
PATH_ISH = st.one_of(
    ANY_TEXT,
    st.lists(
        st.sampled_from(["..", ".", "/", "\\", "~", "\x00", "etc", "passwd", "%2e%2e", "..;"]),
        min_size=1,
        max_size=8,
    ).map("".join),
    st.from_regex(r"\A[a-z0-9][a-z0-9._-]{0,40}\.(pdf|txt|zip)\Z", fullmatch=True),
)

SETTINGS = settings(max_examples=400, deadline=None)


@given(filename=PATH_ISH)
@SETTINGS
def test_resolution_either_stays_inside_the_root_or_raises(filename: str) -> None:
    root = Path("/tmp/ordo-property-root")
    try:
        result = resolve(root=root, filename=filename, allowed_roots=[root], home=Path("/home/x"))
    except SafetyError:
        return
    assert result.is_absolute()
    assert result.is_relative_to(root)
    assert result != root
    # Whatever survived must be a single component below the root.
    assert len(result.relative_to(root).parts) == 1


@given(parts=st.lists(PATH_ISH, min_size=1, max_size=4), filename=PATH_ISH)
@SETTINGS
def test_subdirectories_cannot_escape_either(parts: list[str], filename: str) -> None:
    root = Path("/tmp/ordo-property-root")
    try:
        result = resolve(
            root=root,
            relative_parts=parts,
            filename=filename,
            allowed_roots=[root],
            home=Path("/home/x"),
        )
    except SafetyError:
        return
    assert result.is_relative_to(root)
    assert result != root


@given(raw=ANY_TEXT)
@SETTINGS
def test_sanitize_component_output_is_always_a_safe_component(raw: str) -> None:
    try:
        result = sanitize_component(raw)
    except SafetyError:
        return
    assert result == reject_hostile_component(result)
    assert set(result) <= set("abcdefghijklmnopqrstuvwxyz0123456789._-")
    assert len(result.encode()) <= MAX_COMPONENT_BYTES
    assert not result.startswith((".", "-"))
    assert Path(result).name == result


@given(raw=ANY_TEXT)
@SETTINGS
def test_sanitize_filename_output_is_always_a_safe_component(raw: str) -> None:
    try:
        result = sanitize_filename(raw)
    except SafetyError:
        return
    assert result == reject_hostile_component(result)
    assert len(result.encode()) <= MAX_COMPONENT_BYTES
    assert Path(result).name == result


@given(raw=ANY_TEXT)
@SETTINGS
def test_sanitize_output_is_idempotent(raw: str) -> None:
    # Re-sanitizing an already-safe name must not keep eroding it, or repeated
    # passes through the pipeline would slowly mangle filenames.
    try:
        once = sanitize_component(raw)
    except SafetyError:
        return
    assert sanitize_component(once) == once


@given(raw=ANY_TEXT)
@SETTINGS
def test_accepted_components_are_returned_verbatim(raw: str) -> None:
    # `reject_hostile_component` must never quietly repair its input; anything
    # it returns has to be exactly what it was given.
    try:
        result = reject_hostile_component(raw)
    except SafetyError:
        return
    assert result == raw
