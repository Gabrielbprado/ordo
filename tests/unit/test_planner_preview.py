"""Previewing where a planned move would land without moving it (#12)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ordo.errors import FileSystemError
from ordo.journal.store import PlannedOperation
from ordo.pipeline.planner import preview_operation
from ordo.safety.fsops import HASH_ALGORITHM, hash_file


def operation_for(source: Path, destination: Path) -> PlannedOperation:
    digest, size = hash_file(source)
    return PlannedOperation(
        source_path=source,
        planned_path=destination,
        content_hash=digest,
        hash_algorithm=HASH_ALGORITHM,
        size_bytes=size,
        mtime_ns=source.stat().st_mtime_ns,
        category="imagens",
        decided_by="rule",
        mode="shadow",
    )


def test_free_destination_is_planned(tmp_path: Path) -> None:
    source = tmp_path / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    destination = tmp_path / "Imagens" / "foto.png"

    preview = preview_operation(operation_for(source, destination))

    assert preview.final_path == destination
    assert preview.state == "planned"


def test_taken_destination_gets_the_next_numbered_name(tmp_path: Path) -> None:
    source = tmp_path / "foto.png"
    source.write_text("imagem nova", encoding="utf-8")
    destination = tmp_path / "Imagens" / "foto.png"
    destination.parent.mkdir()
    destination.write_text("outra imagem", encoding="utf-8")

    preview = preview_operation(operation_for(source, destination))

    assert preview.final_path == destination.with_name("foto-2.png")
    assert preview.state == "collision"


def test_identical_destination_is_a_duplicate(tmp_path: Path) -> None:
    source = tmp_path / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    destination = tmp_path / "Imagens" / "foto.png"
    destination.parent.mkdir()
    destination.write_text("imagem", encoding="utf-8")

    preview = preview_operation(operation_for(source, destination))

    assert preview.final_path == destination
    assert preview.state == "duplicate"


def test_file_already_at_destination_is_in_place(tmp_path: Path) -> None:
    source = tmp_path / "foto.png"
    source.write_text("imagem", encoding="utf-8")

    preview = preview_operation(operation_for(source, source))

    assert preview.final_path == source
    assert preview.state == "in_place"


def test_source_already_at_destination_stays_in_place_when_occupied(tmp_path: Path) -> None:
    source = tmp_path / "foto.png"
    source.write_text("imagem", encoding="utf-8")

    occupied = {source: (source.stat().st_size, hash_file(source)[0])}
    preview = preview_operation(operation_for(source, source), occupied=occupied)

    assert preview.final_path == source
    assert preview.state == "in_place"


def test_unreadable_destination_falls_through_to_next_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "foto.png"
    source.write_text("conteudo-a", encoding="utf-8")
    destination = tmp_path / "Imagens" / "foto.png"
    destination.parent.mkdir()
    destination.write_text("conteudo-b", encoding="utf-8")

    def unreadable(path: Path, algorithm: str) -> tuple[str, int]:
        raise FileSystemError(f"cannot read {path}")

    monkeypatch.setattr("ordo.pipeline.planner.hash_file", unreadable)
    preview = preview_operation(operation_for(source, destination))

    assert preview.final_path == destination.with_name("foto-2.png")
    assert preview.state == "collision"


def test_second_planned_file_with_same_destination_is_suffixed(tmp_path: Path) -> None:
    first = tmp_path / "a.png"
    second = tmp_path / "b.png"
    first.write_text("primeira", encoding="utf-8")
    second.write_text("segunda", encoding="utf-8")
    destination = tmp_path / "Imagens" / "foto.png"

    occupied = {destination: (first.stat().st_size, hash_file(first)[0])}
    preview = preview_operation(operation_for(second, destination), occupied=occupied)

    assert preview.final_path == destination.with_name("foto-2.png")
    assert preview.state == "collision"


def test_second_planned_file_with_same_content_is_a_duplicate(tmp_path: Path) -> None:
    first = tmp_path / "a.png"
    second = tmp_path / "b.png"
    first.write_text("igual", encoding="utf-8")
    second.write_text("igual", encoding="utf-8")
    destination = tmp_path / "Imagens" / "foto.png"

    occupied = {destination: (first.stat().st_size, hash_file(first)[0])}
    preview = preview_operation(operation_for(second, destination), occupied=occupied)

    assert preview.final_path == destination
    assert preview.state == "duplicate"


def test_a_source_in_use_says_why_only_when_a_copy_is_needed(
    tmp_path: Path, other_fs: Path
) -> None:
    source = tmp_path / "foto.png"
    source.write_text("imagem", encoding="utf-8")
    here = operation_for(source, tmp_path / "foto-nova.png")
    there = operation_for(source, other_fs / "foto.png")

    with source.open("ab"):
        assert preview_operation(here).state == "planned"
        in_use = preview_operation(there)
    done = preview_operation(there)

    assert (in_use.final_path, in_use.state) == (other_fs / "foto.png", "in_use")
    assert in_use.reason is not None
    assert "may still be writing" in in_use.reason
    assert (done.state, done.reason) == ("planned", None)
