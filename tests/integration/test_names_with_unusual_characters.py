"""Names with characters that a terminal obeys, in every command that shows one.

They are shown spelled out.  What is on disk, in the journal and in the output
for another program keeps the characters it has.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from rich.color import ColorSystem
from typer.testing import CliRunner

from ordo.cli import render
from ordo.cli.main import app, main
from ordo.extract.runner import ExtractionOutcome, extract_text
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.planner import plan_operation

#: How each is shown.
NAMES = {
    "foto\x1b]52;c;b2k=\x1b\\\x1b[2K\x9b\u202e.txt": (
        r"foto\x1b]52;c;b2k=\x1b\\x1b[2K\x9b\u202e.txt"
    ),
    "nota\n#9 restored\r\t\x07\x7f\u2066fim\u2069.txt": (
        r"nota\n#9 restored\r\t\x07\x7f\u2066fim\u2069.txt"
    ),
}
NAMED = pytest.mark.parametrize("name", NAMES, ids=["sequences", "lines"])
ORDINARY = [
    "Relatório de março.txt",
    "férias 🏖️ 🇧🇷.txt",
    "تقرير سنوي.txt",
    "דוח \u200fשנה.txt",
]

_COLOUR = re.compile(r"\x1b\[[0-9;]*m")
_OBEYED = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


@pytest.fixture(params=[False, True], ids=["plain", "colour"])
def colour(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    on: bool = request.param
    monkeypatch.setattr(render.console, "_color_system", ColorSystem.STANDARD if on else None)
    return on


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, colour: bool) -> Path:
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(home / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert ("\x1b[" in raw("init", "--yes")) is colour
    set_mode(home, "auto")
    return home


def raw(*args: str, exit_code: int = 0, typed: str | None = None) -> str:
    result = CliRunner().invoke(app, list(args), input=typed)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.output
    assert result.exit_code == exit_code, ascii(result.output)
    return result.output


def ordo(*args: str, exit_code: int = 0, typed: str | None = None) -> str:
    """The text on the screen, once it is known to be nothing but text."""
    output = _COLOUR.sub("", raw(*args, exit_code=exit_code, typed=typed))
    assert not _OBEYED.search(output), ascii(output)
    return output


def set_mode(home: Path, mode: str) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    for other in ("shadow", "assisted", "auto"):
        text = text.replace(f'mode = "{other}"', f'mode = "{mode}"')
    config.write_text(text, encoding="utf-8")


def downloaded(home: Path, name: str, content: str = "conteudo\n") -> Path:
    path = home / "Downloads" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def recorded(home: Path, source: Path, said: str) -> None:
    """An operation in the queue whose every free text is `said`."""
    with Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3") as journal:
        journal.record(
            PlannedOperation(
                source_path=source,
                planned_path=home / "Documents" / source.name,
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


@NAMED
class TestAFile:
    def test_scan(self, home: Path, name: str) -> None:
        source = downloaded(home, name)

        assert NAMES[name] in ordo("scan", str(home / "Downloads"))
        assert source.is_file()

    def test_scan_apply(self, home: Path, name: str) -> None:
        downloaded(home, name)

        output = ordo("scan", str(home / "Downloads"), "--apply")

        assert NAMES[name] in output
        assert "1 moved" in output

    def test_scan_on_one_that_is_still_changing(
        self, home: Path, name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloaded(home, name)
        monkeypatch.setattr("ordo.cli.commands.organize.may_still_change", lambda *_: True)

        assert f"left where they are: {NAMES[name]}." in ordo("scan", str(home / "Downloads"))

    def test_scan_on_one_that_fails(
        self, home: Path, name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = downloaded(home, name)

        def refuse(*_: object, **__: object) -> None:
            raise OSError(f"cannot read {source}")

        monkeypatch.setattr("ordo.cli.commands.organize.plan_operation", refuse)

        assert ordo("scan", str(home / "Downloads")).count(NAMES[name]) == 2

    def test_run_and_undo(self, home: Path, name: str) -> None:
        source = downloaded(home, name)

        assert f"~/Downloads/{NAMES[name]}" in ordo("run", str(source))
        assert not source.exists()

        assert f"restored to ~/Downloads/{NAMES[name]}" in ordo("undo", "--last")
        assert source.is_file()

    def test_an_undo_that_is_refused(self, home: Path, name: str) -> None:
        folder = downloaded(home, f"{name}/nota.txt").parent
        ordo("run", str(folder / "nota.txt"))
        folder.chmod(0o500)

        output = ordo("undo", "--last", exit_code=1)

        folder.chmod(0o700)
        assert "• #1 not undone: " in output
        assert f"/{NAMES[name]}; check its permissions" in output

    def test_an_undo_that_finds_two_names(self, home: Path, name: str) -> None:
        source = downloaded(home, name)
        ordo("run", str(source))
        [filed] = [path for path in (home / "Documents").rglob("*") if path.is_file()]
        source.hardlink_to(filed)

        output = ordo("undo", "--last", exit_code=1)

        assert f"/Downloads/{NAMES[name]}, but " in output
        assert f"/{filed.name} is still there. Both names" in output

    def test_run_on_one_that_another_run_takes(
        self, home: Path, name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = downloaded(home, name)

        def too_late(*args: Any, **kwargs: Any) -> Any:
            monkeypatch.setattr("ordo.cli.commands.organize.plan_operation", plan_operation)
            ordo("run", str(source))
            return plan_operation(*args, **kwargs)

        monkeypatch.setattr("ordo.cli.commands.organize.plan_operation", too_late)

        output = ordo("run", str(source))

        assert "another ordo run is taking care of " in output
        assert f"/Downloads/{NAMES[name]}; nothing was done here." in output

    def test_run_on_one_that_is_skipped(self, home: Path, name: str) -> None:
        source = downloaded(home, f"{name}.part")

        assert f"skipped ~/Downloads/{NAMES[name]}.part: " in ordo("run", str(source))

    @pytest.mark.parametrize("command", ["run", "extract"])
    def test_one_that_does_not_exist(self, home: Path, command: str, name: str) -> None:
        output = ordo(command, str(home / "Downloads" / name), exit_code=1)

        assert f"/Downloads/{NAMES[name]} is not a file." in output

    def test_one_argument_too_many(self, home: Path, name: str) -> None:
        source = downloaded(home, name)

        output = ordo("run", "a.txt", source.name, exit_code=2)

        # Newer versions of typer spell these three themselves, as numbers.
        for ours, typers in ((r"\n", r"\x0a"), (r"\r", r"\x0d"), (r"\t", r"\x09")):
            output = output.replace(typers, ours)
        assert NAMES[name] in output

    def test_the_queue(self, home: Path, name: str) -> None:
        set_mode(home, "assisted")
        source = downloaded(home, name)
        shown = f"~/Downloads/{NAMES[name]}"

        assert shown in ordo("run", str(source))
        assert NAMES[name] in ordo("review", "--list")
        assert shown in ordo("explain", "1")
        assert NAMES[name] in ordo("history")
        output = ordo("review", typed="a\n")
        assert shown in output
        assert "✓ #1 moved → " in output

    def test_an_approval_that_is_refused(self, home: Path, name: str) -> None:
        set_mode(home, "assisted")
        source = downloaded(home, name)
        ordo("run", str(source))
        source.unlink()

        assert NAMES[name] in ordo("review", "--list")
        assert ordo("explain", "1").count(NAMES[name]) == 2
        assert NAMES[name] in ordo("review", "--approve", "1", exit_code=1)

    def test_what_a_model_wrote(self, home: Path, name: str) -> None:
        recorded(home, downloaded(home, "nota.txt"), name)

        assert ordo("explain", "1").count(NAMES[name]) == 2
        assert ordo("review", typed="s\n").count(NAMES[name]) == 2

    def test_what_is_kept_does_not_change(self, home: Path, name: str) -> None:
        source = downloaded(home, name)
        ordo("scan", str(source.parent))

        with Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3") as journal:
            [record] = journal.recent(limit=5)
        assert record.source_name == name
        assert record.source_path == source
        assert [path.name for path in source.parent.iterdir()] == [name]


@NAMED
class TestExtractAndExport:
    def test_extract(self, home: Path, name: str) -> None:
        source = downloaded(home, name, "um\ndois\n")

        output = ordo("extract", str(source))

        assert f"~/Downloads/{NAMES[name]}" in output
        assert output.endswith("\num\ndois\n")

    def test_what_was_read_about_a_file(
        self, home: Path, name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = downloaded(home, "nota.txt", "um\n")

        def read(*args: Any, **kwargs: Any) -> ExtractionOutcome:
            outcome = extract_text(*args, **kwargs)
            assert outcome.text is not None
            text = replace(outcome.text, text=f"um\n\t{name}", metadata=(("title", name),))
            return replace(outcome, text=text)

        monkeypatch.setattr("ordo.cli.commands.inspect.extract_text", read)

        output = ordo("extract", str(source))

        assert f"title  {NAMES[name]}" in output
        # In the excerpt a line break is a line break.
        assert "\num\n        " in output
        excerpt = NAMES[name].replace(r"\n", "\n").replace(r"\t", " ")
        assert excerpt in re.sub(" +", " ", output)
        assert json.loads(ordo("extract", "--json", str(source)))["text"] == f"um\n\t{name}"
        assert raw("extract", "--raw", str(source)) == f"um\n\t{name}\n"

    def test_extract_as_json(self, home: Path, name: str) -> None:
        source = downloaded(home, name, "um\n\tdois\n")

        output = ordo("extract", "--json", str(source))

        assert json.loads(output)["path"] == str(source)

    def test_export(self, home: Path, name: str) -> None:
        source = downloaded(home, name)
        recorded(home, source, name)

        [operation] = json.loads(ordo("export"))["operations"]

        assert operation["source_path"] == str(source)
        assert operation["reasoning"] == name

        copy = home / name
        assert f"/{NAMES[name]} (" in ordo("export", "--output", str(copy))
        assert json.loads(copy.read_text(encoding="utf-8"))["operations"] == [operation]
        assert f"/{NAMES[name]} already exists." in ordo(
            "export", "--output", str(copy), exit_code=1
        )


@NAMED
class TestAFolder:
    def test_scan(self, home: Path, name: str) -> None:
        folder = downloaded(home, f"{name}/nota.txt").parent

        output = ordo("scan", str(folder))

        assert f"~/Downloads/{NAMES[name]} — 1 file(s)" in output
        assert f"ordo scan ~/Downloads/{NAMES[name]} --apply" in output

    def test_scan_when_it_is_empty(self, home: Path, name: str) -> None:
        folder = home / "Downloads" / name
        folder.mkdir()

        assert f"no eligible files in ~/Downloads/{NAMES[name]}" in ordo("scan", str(folder))
        assert f"/{NAMES[name]}/x is not a directory." in ordo(
            "scan", str(folder / "x"), exit_code=1
        )

    def test_where_the_configuration_is(self, home: Path, name: str) -> None:
        config = home / name / "config.toml"

        assert f"/{NAMES[name]}/config.toml" in ordo(
            "--config", str(config), "history", "--since", "x", exit_code=1
        ) + ordo("--config", str(config), "init", "--yes")
        assert f"/{NAMES[name]}/config.toml — valid" in ordo("--config", str(config), "doctor")
        assert f"/{NAMES[name]}/config.toml already exists." in ordo(
            "--config", str(config), "init", exit_code=1
        )


@NAMED
@pytest.mark.parametrize("command", ["review", "doctor"])
def test_a_configuration_that_cannot_be_read(
    home: Path,
    name: str,
    command: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Through `main`, which prints what the command could not."""
    folder = home / name
    folder.mkdir()
    (folder / "config.toml").write_text("nada", encoding="utf-8")
    downloaded(home, "nota.txt")
    recorded(home, home / "Downloads" / "nota.txt", "x")
    options = ["--list"] if command == "review" else []
    argv = ["ordo", "-c", str(folder / "config.toml"), command, *options]
    monkeypatch.setattr("sys.argv", argv)

    with pytest.raises(SystemExit) as stopped:
        main()

    assert stopped.value.code == 1
    output = _COLOUR.sub("", capsys.readouterr().out)
    assert not _OBEYED.search(output), ascii(output)
    assert f"/{NAMES[name]}/config.toml is not valid TOML" in output


def test_the_questions_of_init(home: Path) -> None:
    # TOML does not take the others in a string, so `init` stops at them.
    name, shown = "fotos\x9b\u202e", r"fotos\x9b\u202e"
    (home / name).mkdir()
    (home / ".config" / "user-dirs.dirs").write_text(
        f'XDG_DOWNLOAD_DIR="$HOME/{name}"\nXDG_DOCUMENTS_DIR="$HOME/d{name}"\n', encoding="utf-8"
    )
    config = home / "config.toml"

    output = ordo("--config", str(config), "init", typed="\n\n" + "y\n" * 50)

    assert f"Folder to watch ({home}/{shown}): " in output
    assert f"Where organized files should go ({home}/d{shown}): " in output
    assert f"→ {home}/d{shown}/" in output
    # The answer is the folder itself, not the way it is shown.
    assert (home / f"d{name}").is_dir()

    output = ordo("--config", str(config), "doctor")

    assert f"watching ~/{shown} " in output
    assert f"destination ~/d{shown}/" in output


@NAMED
def test_what_a_remote_provider_is_called(home: Path, name: str) -> None:
    model = json.dumps(name).replace("\x7f", "\\u007f")
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    remote = f'provider = "remote"\nhost = "https://api.example.com/v1"\nmodel = {model}\n'
    text = text[: text.index("[classify]")] + f"[classify]\nenabled = true\n{remote}"
    config.write_text(text, encoding="utf-8")

    assert NAMES[name] in ordo("consent", typed="agree\n")
    assert NAMES[name] in ordo("consent", "--show")


@pytest.mark.parametrize("name", ORDINARY)
def test_an_ordinary_name_is_shown_as_it_is(home: Path, name: str) -> None:
    set_mode(home, "assisted")
    source = downloaded(home, name)

    assert name in ordo("scan", str(source.parent))
    assert name in ordo("run", str(source))
    assert name in ordo("review", "--list")
    assert name in ordo("history")
    assert name in ordo("extract", str(source))
    assert name in ordo("extract", "--json", str(source))
    assert name in ordo("export")
