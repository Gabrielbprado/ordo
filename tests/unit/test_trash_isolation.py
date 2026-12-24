"""No test reaches the trash of whoever runs it: `trash_mounts` in `conftest.py`."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from tests.conftest import TMPFS

from ordo.trash import _top_directory, trash_file


def make_file(directory: Path, name: str) -> Path:
    path = directory / name
    path.write_text("conteudo", encoding="utf-8")
    return path


def test_the_home_trash_is_temporary_by_default(tmp_path: Path) -> None:
    entry = trash_file(make_file(tmp_path, "nota.pdf"))
    assert entry.trashed_path.is_relative_to(tmp_path)


def test_a_home_trash_outside_the_temporary_folders_fails_the_test(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = make_file(tmp_path, "nota.pdf")
    outside = tmp_path_factory.getbasetemp().parent / "somebody-elses-data"
    monkeypatch.setenv("XDG_DATA_HOME", str(outside))

    with pytest.raises(pytest.fail.Exception, match="outside its temporary folders"):
        trash_file(source)

    assert source.exists()
    assert not outside.exists()


@pytest.mark.usefixtures("other_fs")
def test_a_trash_at_the_top_of_a_real_mount_fails_the_test() -> None:
    # Not under `other_fs`, so its trash would be the one of the whole disk.
    with tempfile.TemporaryDirectory(dir=TMPFS, prefix="ordo-test-") as raw:
        source = make_file(Path(raw), "nota.pdf")

        with pytest.raises(pytest.fail.Exception, match=str(TMPFS)):
            trash_file(source)

        assert source.exists()


def test_the_top_of_a_mount_is_found_from_inside_it(other_fs: Path) -> None:
    # The function itself, which the fixtures replace while a test runs.
    folder = other_fs / "a" / "b"
    folder.mkdir(parents=True)
    assert _top_directory(folder) == TMPFS
    assert _top_directory(make_file(folder, "nota.pdf")) == TMPFS
