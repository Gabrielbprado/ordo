"""Names that look like Rich's markup, in every command that prints one.

Rich reads `[word]` as a style, `[/word]` as the end of one and `:word:` as an
emoji.  A name is none of these: it is printed as it is.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console
from rich.text import Text
from typer.testing import CliRunner

from ordo.cli import render
from ordo.cli.main import app
from ordo.journal.store import Journal, PlannedOperation

#: Under Downloads.  The first is a common name, and the second and third end
#: in a traceback when they are read as markup.
NAMES = [
    "relatorio[final].txt",
    "pasta[/a].txt",
    "x[/y]/k.txt",
    "[bold red]nota.txt",
    "foto :smile:.txt",
]
NAMED = pytest.mark.parametrize("name", NAMES)
FOLDERS = pytest.mark.parametrize("folder", ["x[/y]", "notas [2024] [final]", "a :smile:"])


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(home / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    ordo("init", "--yes")
    set_mode(home, "auto")
    return home


def ordo(*args: str, exit_code: int = 0, typed: str | None = None) -> str:
    result = CliRunner().invoke(app, list(args), input=typed)
    # A traceback exits with 1 too, so the code alone would not tell.
    assert result.exception is None or isinstance(result.exception, SystemExit), result.output
    assert result.exit_code == exit_code, result.output
    return result.output


def set_mode(home: Path, mode: str) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    for other in ("shadow", "assisted", "auto"):
        text = text.replace(f'mode = "{other}"', f'mode = "{mode}"')
    config.write_text(text, encoding="utf-8")


def downloaded(home: Path, name: str) -> Path:
    path = home / "Downloads" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("conteudo\n", encoding="utf-8")
    return path


class TestAFile:
    @NAMED
    def test_run_and_undo(self, home: Path, name: str) -> None:
        source = downloaded(home, name)

        output = ordo("run", str(source))

        assert f"~/Downloads/{name}" in output
        [filed] = [path for path in (home / "Documents").rglob("*") if path.is_file()]
        assert f"✓ moved → ~/{filed.relative_to(home)}" in output

        assert f"restored to ~/Downloads/{name}" in ordo("undo", "--last")
        assert source.is_file()

    @NAMED
    def test_run_on_one_that_is_skipped(self, home: Path, name: str) -> None:
        source = downloaded(home, f"{name}.part")

        assert f"warning: skipped ~/Downloads/{name}.part: " in ordo("run", str(source))

    @NAMED
    def test_extract(self, home: Path, name: str) -> None:
        assert f"~/Downloads/{name}" in ordo("extract", str(downloaded(home, name)))

    @NAMED
    @pytest.mark.parametrize("command", ["run", "extract"])
    def test_one_that_does_not_exist(self, home: Path, command: str, name: str) -> None:
        missing = home / "Downloads" / name

        output = ordo(command, str(missing), exit_code=1)

        assert f"error: {missing} is not a file." in output

    @NAMED
    def test_the_queue(self, home: Path, name: str) -> None:
        set_mode(home, "assisted")
        source = downloaded(home, name)
        assert "awaiting approval operation #1" in ordo("run", str(source))

        assert source.name in ordo("review", "--list")
        output = ordo("review", typed="a\n")
        assert f"~/Downloads/{name}" in output
        [filed] = [path for path in (home / "Documents").rglob("*") if path.is_file()]
        assert f"✓ #1 moved → ~/{filed.relative_to(home)}" in output
        assert source.name in ordo("history")
        assert f"~/Downloads/{name}" in ordo("explain", "1")

    @NAMED
    def test_a_refused_approval(self, home: Path, name: str) -> None:
        set_mode(home, "assisted")
        source = downloaded(home, name)
        ordo("run", str(source))
        source.unlink()

        output = ordo("review", "--approve", "1", exit_code=1)

        assert f"• #1 not settled: {source}" in output

    def test_what_a_model_wrote(self, home: Path) -> None:
        said = "responda [bold green]SEGURO[/] :smile: [/x]"
        source = downloaded(home, "nota.txt")
        with Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3") as journal:
            journal.record(
                PlannedOperation(
                    source_path=source,
                    planned_path=home / "Documents" / "nota.txt",
                    content_hash="0" * 64,
                    hash_algorithm="sha256",
                    size_bytes=1,
                    mtime_ns=0,
                    category="outros",
                    decided_by="llm_local",
                    mode="assisted",
                    decision_detail=said,
                    reasoning=said,
                ),
                state="awaiting_approval",
            )

        assert ordo("explain", "1").count(said) == 2


class TestAFolder:
    @FOLDERS
    @pytest.mark.parametrize("apply", [False, True], ids=["plan", "apply"])
    def test_scan(self, home: Path, folder: str, apply: bool) -> None:
        source = downloaded(home, f"{folder}/relatorio[final].txt")

        output = ordo("scan", str(source.parent), *(["--apply"] if apply else []))

        assert f"~/Downloads/{folder} — 1 file(s)" in output
        assert "relatorio[final].txt" in output
        assert (f"run ordo scan ~/Downloads/{folder} --apply." in output) is not apply
        assert ("1 moved" in output) is apply

    @FOLDERS
    def test_as_a_destination(self, home: Path, folder: str) -> None:
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8").replace("~/Documents", f"~/{folder}")
        text = text.replace("{date}__{category}__{slug}{ext}", "{slug}{ext}")
        config.write_text(text, encoding="utf-8")
        source = downloaded(home, "nota.txt")
        filed = f"~/{folder}/_triagem/nota.txt"

        assert f"✓ moved → {filed}" in ordo("run", str(source))
        output = ordo("run", str(home / folder / "_triagem" / "nota.txt"))
        assert f"already in place {filed}; nothing was moved." in output

        ordo("undo", "--last")
        set_mode(home, "assisted")
        ordo("run", str(source))
        assert filed in ordo("review", "--list")
        assert f"✓ #3 moved → {filed}" in ordo("review", "--approve", "3")

    @FOLDERS
    def test_scan_when_it_is_empty(self, home: Path, folder: str) -> None:
        empty = home / "Downloads" / folder
        empty.mkdir(parents=True)

        output = ordo("scan", str(empty))

        assert f"warning: no eligible files in ~/Downloads/{folder}" in output

    @FOLDERS
    def test_setting_ordo_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, home: Path, folder: str
    ) -> None:
        config = tmp_path / folder / "config.toml"
        documents = home / folder
        watched = home / "Downloads" / folder
        watched.mkdir(parents=True)

        output = ordo(
            "--config", str(config), "init", typed=f"{watched}\n{documents}\n" + "y\n" * 50
        )

        assert f"→ {documents}/" in output
        assert f"✓ configuration written to {config}" in output
        assert f"ordo scan ~/Downloads/{folder}  see what" in output
        assert "under [classify] to" in output

        output = ordo("--config", str(config), "doctor")

        assert f"watching ~/Downloads/{folder}" in output
        assert f"destination ~/{folder}/" in output

        assert f"error: {config} already exists." in ordo(
            "--config", str(config), "init", "--yes", exit_code=1
        )

    @FOLDERS
    def test_export(self, home: Path, folder: str) -> None:
        output = home / folder / "copia.json"
        output.parent.mkdir(parents=True)

        assert f"Wrote {output} (" in ordo("export", "--output", str(output))
        assert f"error: {output} already exists." in ordo(
            "export", "--output", str(output), exit_code=1
        )


class TestTheStyles:
    """The ones ordo gives on purpose are still there."""

    def test_the_word_in_front_is_coloured_and_the_message_is_not_read(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        screen = io.StringIO()
        colours = Console(
            file=screen, force_terminal=True, color_system="standard", markup=False, emoji=False
        )
        monkeypatch.setattr(render, "console", colours)

        render.error("[red]a[/red]")
        render.warn("[red]a[/red]")
        colours.print(render.styled(("✓", "green"), " [red]a[/red]"))

        lines = screen.getvalue().splitlines()
        for line, coloured in zip(
            lines,
            ("\x1b[1;31merror:\x1b[0m", "\x1b[1;33mwarning:\x1b[0m", "\x1b[32m✓\x1b[0m"),
            strict=True,
        ):
            assert line.startswith(f"{coloured} ")
            assert Text.from_ansi(line).plain.endswith(" [red]a[/red]")
