"""Property tests for `safe_move`.

Two invariants, both of which are promises made in the README:

* **Nothing is ever overwritten.** Whatever was in the destination directory
  before a move is byte-for-byte identical after it.
* **Nothing is ever lost.** The source's content is readable somewhere
  afterwards — at the destination, or in the trash if it was a duplicate.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ordo.safety.fsops import safe_move

NAMES = st.sampled_from(["nota.pdf", "nota-2.pdf", "backup.tar.gz", "a.txt", "relatorio.pdf"])
CONTENT = st.sampled_from(["um", "dois", "tres", "conteudo repetido", ""])

SETTINGS = settings(
    max_examples=150,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@given(
    existing=st.lists(st.tuples(NAMES, CONTENT), max_size=4, unique_by=lambda pair: pair[0]),
    source_name=NAMES,
    source_content=CONTENT,
)
@SETTINGS
def test_move_never_disturbs_what_was_already_there(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    existing: list[tuple[str, str]],
    source_name: str,
    source_content: str,
) -> None:
    base = tmp_path_factory.mktemp("case")
    monkeypatch.setenv("XDG_DATA_HOME", str(base / "xdg"))
    downloads = base / "Downloads"
    documents = base / "Documentos"
    downloads.mkdir()
    documents.mkdir()

    for name, content in existing:
        (documents / name).write_text(content, encoding="utf-8")
    before = {p.name: p.read_bytes() for p in documents.iterdir()}

    source = downloads / source_name
    source.write_text(source_content, encoding="utf-8")

    outcome = safe_move(source, documents / source_name, allowed_roots=[documents])

    after = {p.name: p.read_bytes() for p in documents.iterdir()}
    for untouched, original_bytes in before.items():
        assert after[untouched] == original_bytes, f"{untouched} was modified by the move"

    assert not source.exists(), "the source must not be left behind after a successful move"

    if outcome.deduplicated:
        # The bytes are still at the destination that already held them, and
        # the source went to the trash rather than being destroyed.
        assert after[outcome.destination.name] == source_content.encode()
        trashed = base / "xdg" / "Trash" / "files"
        assert any(p.read_bytes() == source_content.encode() for p in trashed.iterdir())
    else:
        assert outcome.destination.name not in before
        assert after[outcome.destination.name] == source_content.encode()


@given(
    first=CONTENT,
    second=CONTENT,
    third=CONTENT,
)
@SETTINGS
def test_repeated_moves_of_the_same_name_never_collide(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    first: str,
    second: str,
    third: str,
) -> None:
    base = tmp_path_factory.mktemp("repeat")
    monkeypatch.setenv("XDG_DATA_HOME", str(base / "xdg"))
    downloads = base / "Downloads"
    documents = base / "Documentos"
    downloads.mkdir()
    documents.mkdir()

    seen: list[Path] = []
    for content in (first, second, third):
        source = downloads / "nota.pdf"
        source.write_text(content, encoding="utf-8")
        outcome = safe_move(source, documents / "nota.pdf", allowed_roots=[documents])
        seen.append(outcome.destination)

    # Distinct contents must land on distinct paths; identical ones collapse
    # onto the path that already held them.
    distinct_contents = len({first, second, third})
    assert len({p.name for p in seen}) == distinct_contents
    for path in seen:
        assert path.exists()
