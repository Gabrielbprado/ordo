"""The first configuration made by the window, without the window.

None of this needs Qt.  `test_gui_setup_window.py` goes through the window itself.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.config.loader import load_config
from ordo.errors import ConfigError
from ordo.gui.setup import Folders, Made, create, first_folders, problem_with, what_it_creates

not_root = pytest.mark.skipif(os.getuid() == 0, reason="root may do everything")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Somebody who has never used ordo."""
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    return root


def desktop_says(home: Path, **folders: str) -> None:
    (home / ".config").mkdir(exist_ok=True)
    lines = [f'XDG_{name}_DIR="{value}"\n' for name, value in folders.items()]
    (home / ".config" / "user-dirs.dirs").write_text("".join(lines), encoding="utf-8")


def config_file(home: Path) -> Path:
    return home / ".config" / "ordo" / "config.toml"


def everything_in(home: Path) -> list[Path]:
    return sorted(home.rglob("*"))


class TestTheSuggestion:
    def test_the_folders_have_the_names_of_the_desktop(self, home: Path) -> None:
        desktop_says(home, DOWNLOAD="$HOME/Transferências", DOCUMENTS="$HOME/Documentos")
        assert first_folders() == Folders(home / "Transferências", home / "Documentos")

    @pytest.mark.parametrize("value", ["$HOME/", "{home}", "{home}/"])
    def test_a_desktop_without_a_downloads_folder_does_not_suggest_the_home_folder(
        self, home: Path, value: str
    ) -> None:
        desktop_says(home, DOWNLOAD=value.format(home=home), DOCUMENTS="$HOME/Documents")
        folders = first_folders()
        assert folders.look_at is None
        look_at, organized = problem_with(folders)
        assert "Choose the folder to look at." in look_at
        assert organized == ""


class TestTheFile:
    @pytest.mark.parametrize(
        "names", [("Downloads", "Documents"), ("Transferências", "Ana's [x] #1 é")]
    )
    def test_it_is_the_one_of_init(self, home: Path, names: tuple[str, str]) -> None:
        for name in names:
            (home / name).mkdir(exist_ok=True)
        if names[0] != "Downloads":
            desktop_says(home, DOWNLOAD=f"$HOME/{names[0]}", DOCUMENTS=f"$HOME/{names[1]}")
        folders = first_folders()
        assert folders == Folders(home / names[0], home / names[1])

        assert create(folders, config_file(home)) == Made()
        ours, made = config_file(home).read_bytes(), everything_in(home)
        config_file(home).unlink()
        for folder in sorted((home / names[1]).rglob("*"), reverse=True):
            folder.rmdir()
        result = CliRunner().invoke(app, ["init", "--yes"])

        assert result.exit_code == 0, result.output
        assert ours == config_file(home).read_bytes()
        assert made == everything_in(home)
        assert list(config_file(home).parent.iterdir()) == [config_file(home)]

    def test_what_it_creates_is_said_first(self, home: Path) -> None:
        folders = first_folders()
        said = what_it_creates(folders, config_file(home))
        before = everything_in(home)

        create(folders, config_file(home))

        roots = load_config(config_file(home)).allowed_roots
        assert f"{len(roots)} folders in {folders.organized}: " in said
        listed = said.partition(f"{folders.organized}: ")[2].partition(". ")[0].split(", ")
        assert [folders.organized / name for name in listed] == list(roots)
        assert str(config_file(home)) in said
        leaves = {
            path
            for path in set(everything_in(home)) - set(before)
            if path.is_file() or not any(path.iterdir())
        }
        assert leaves == {config_file(home), *roots}

    @pytest.mark.parametrize("name", ["$HOME", "a\\b", 'a"b', "a\nb", "bad\udcff"])
    def test_a_name_that_the_file_cannot_hold_is_refused(self, home: Path, name: str) -> None:
        """It would be read back as another folder, or not at all."""
        (home / name).mkdir()
        before = everything_in(home)
        for folders in (
            Folders(home / name, home / "Documents"),
            Folders(home / "Downloads", home / name),
        ):
            with pytest.raises(ConfigError, match="cannot hold the name"):
                create(folders, config_file(home))
            assert everything_in(home) == before


class TestAFolderThatCannotBe:
    def refused(self, home: Path, folders: Folders) -> tuple[str, str]:
        """What is said of each, after checking that nothing is created."""
        before = everything_in(home)
        with pytest.raises(ConfigError):
            create(folders, config_file(home))
        assert everything_in(home) == before
        return problem_with(folders)

    def test_looking_at_one_that_does_not_exist(self, home: Path) -> None:
        look_at, organized = self.refused(home, Folders(home / "gone", home / "Documents"))
        assert look_at == f"{home}/gone does not exist. Choose another folder to look at."
        assert organized == ""

    def test_looking_at_a_file(self, home: Path) -> None:
        (home / "file").touch()
        look_at, _ = self.refused(home, Folders(home / "file", home / "Documents"))
        assert "Not a directory" in look_at

    @not_root
    def test_looking_at_one_that_may_not_be_read(self, home: Path) -> None:
        (home / "Downloads").chmod(0)
        try:
            look_at, _ = self.refused(home, Folders(home / "Downloads", home / "Documents"))
        finally:
            (home / "Downloads").chmod(0o700)
        assert "Permission denied" in look_at

    @not_root
    @pytest.mark.parametrize("name", ["Documents", "Documents/new/deeper"])
    def test_organizing_where_nothing_may_be_created(self, home: Path, name: str) -> None:
        (home / "Documents").mkdir()
        (home / "Documents").chmod(0o500)
        try:
            look_at, organized = self.refused(home, Folders(home / "Downloads", home / name))
        finally:
            (home / "Documents").chmod(0o700)
        assert look_at == ""
        assert organized.startswith(f"ordo may not create anything in {home}/Documents. ")

    def test_organizing_where_a_file_is_in_the_way(self, home: Path) -> None:
        (home / "Documents").mkdir()
        (home / "Documents" / "pessoal").touch()
        _, organized = self.refused(home, Folders(home / "Downloads", home / "Documents"))
        assert f"{home}/Documents/pessoal is in the way" in organized

    @pytest.mark.parametrize("inside", ["", "sorted", "link"])
    def test_organizing_inside_the_folder_to_look_at(self, home: Path, inside: str) -> None:
        downloads = home / "Downloads"
        folder = downloads / inside
        if inside == "link":
            folder = home / "elsewhere"
            folder.symlink_to(downloads)
        _, organized = self.refused(home, Folders(downloads, folder))
        assert "would be inside the folder to look at" in organized

    def test_organizing_in_a_folder_of_the_system(self, home: Path) -> None:
        _, organized = self.refused(home, Folders(home / "Downloads", Path("/etc/ordo-test")))
        assert organized.startswith("/etc/ordo-test cannot be used: ")

    def test_a_name_is_spelled_out(self, home: Path) -> None:
        odd = home / "a\x1b[31m\u202eb\nc"
        look_at, _ = problem_with(Folders(odd, home / "Documents"))
        assert "a\\x1b[31m\\u202eb\\nc does not exist." in look_at


class TestSomethingHappensMeanwhile:
    @pytest.mark.parametrize("body", ["somebody else's", ""])
    def test_a_configuration_that_got_there_is_never_replaced(self, home: Path, body: str) -> None:
        config_file(home).parent.mkdir(parents=True)
        config_file(home).write_text(body, encoding="utf-8")
        before = everything_in(home)

        made = create(first_folders(), config_file(home))

        assert not made.ours
        assert made.notice is not None
        assert "was left as it is" in made.notice[0]
        assert str(config_file(home)) in made.notice[1]
        assert config_file(home).read_text(encoding="utf-8") == body
        assert everything_in(home) == before

    def test_folders_that_cannot_be_created_after_the_configuration_was(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The disk is as it was looked at, until the configuration is there.
        def fsync(_fd: int) -> None:
            (home / "Documents" / "leitura").touch()

        (home / "Documents").mkdir()
        monkeypatch.setattr("ordo.cli.commands.setup.os.fsync", fsync)

        made = create(first_folders(), config_file(home))

        assert made.ours
        assert made.notice is not None
        what, details = made.notice
        assert what == "The configuration was created, but not every folder was."
        assert str(config_file(home)) in details
        assert "Documents/leitura" in details
        assert "No file was moved." in details
        assert load_config(config_file(home)).watch[0].path == home / "Downloads"
        assert (home / "Documents" / "pessoal").is_dir()
        assert not (home / "Documents" / "software").exists()

    @not_root
    def test_the_configuration_cannot_be_written(self, home: Path) -> None:
        (home / ".config").mkdir()
        (home / ".config").chmod(0o500)
        before = everything_in(home)
        try:
            with pytest.raises(OSError, match="Permission denied"):
                create(first_folders(), config_file(home))
        finally:
            (home / ".config").chmod(0o700)
        assert everything_in(home) == before
