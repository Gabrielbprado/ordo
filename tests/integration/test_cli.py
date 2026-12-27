"""End-to-end tests for the command line, driven through Typer's runner.

These run against a real temporary home directory: a real config file, a real
journal, real files being moved.  The point is to catch the wiring — a command
that reads the wrong path, or reports success while doing nothing — which unit
tests on the individual layers cannot see.
"""

from __future__ import annotations

import codecs
import errno
import io
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Mapping
from importlib import import_module
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo import __version__
from ordo.cli.commands.setup import write_config
from ordo.cli.main import app, main
from ordo.config.loader import load_config
from ordo.config.models import WatchFolder
from ordo.errors import FileSystemError
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.planner import PreviewOutcome, preview_operation
from ordo.pipeline.router import SkipReason, should_consider

runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A self-contained home directory, isolated from the real one."""
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    # Rich wraps to 80 columns when stdout is not a terminal, which would split
    # the messages these tests assert on across lines.  They name files under
    # `tmp_path`, whose length depends on where the tests run, and a path has at
    # most 4096 bytes: this leaves room for two in one message.
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    yield root


def invoke(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


def invoke_failing(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code != 0, f"`ordo {' '.join(args)}` should have failed:\n{result.output}"
    return result.output


def answering(typed: str, *args: str) -> tuple[int, str]:
    result = runner.invoke(app, ["init", *args], input=typed)
    return result.exit_code, result.output


def config_file(home: Path) -> Path:
    return home / ".config" / "ordo" / "config.toml"


def existing_config(home: Path, body: str | None) -> None:
    if body is not None:
        config_file(home).parent.mkdir(parents=True)
        config_file(home).write_text(body, encoding="utf-8")


def assert_config_is(home: Path, body: str | None) -> None:
    """And nothing half written next to it."""
    folder = config_file(home).parent
    found = {entry.name: entry.read_text(encoding="utf-8") for entry in folder.glob("*")}
    assert found == ({} if body is None else {"config.toml": body})


def initialized(home: Path) -> None:
    invoke("init", "--yes")


def set_mode(home: Path, mode: str) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace('mode = "shadow"', f'mode = "{mode}"'),
        encoding="utf-8",
    )


def cli_encoding(monkeypatch: pytest.MonkeyPatch, encoding: str | None) -> None:
    if encoding is None:
        monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    else:
        monkeypatch.setenv("PYTHONIOENCODING", encoding)
    if encoding in {None, ":"}:
        # With UTF-8 mode and locale coercion off, CPython's C locale defaults
        # to ASCII with surrogateescape even though nobody chose an error handler.
        monkeypatch.setenv("LC_ALL", "C")
        monkeypatch.setenv("PYTHONUTF8", "0")
        monkeypatch.setenv("PYTHONCOERCECLOCALE", "0")


@pytest.mark.parametrize(
    ("encoding", "display_name"),
    [
        (None, "report.txt"),
        ("ascii", "caf?-?.txt"),
        ("latin-1", "café-?.txt"),
        ("utf-8", "café-猫.txt"),
        ("utf-8-sig", "café-猫.txt"),
    ],
)
def test_cli_output_encoding(
    home: Path, monkeypatch: pytest.MonkeyPatch, encoding: str | None, display_name: str
) -> None:
    """An unprintable character must not turn a successful move into a failed command."""
    initialized(home)
    set_mode(home, "auto")
    # Real subprocesses see the newly written file, not the clock in conftest.
    config = config_file(home)
    text = config.read_text(encoding="utf-8")
    assert "stable_seconds = 5" in text
    config.write_text(text.replace("stable_seconds = 5", "stable_seconds = 0"), encoding="utf-8")
    cli_encoding(monkeypatch, encoding)
    # The C locale also changes how Python decodes paths. Test only stdout here.
    source = home / "Downloads" / ("report.txt" if encoding is None else "café-猫.txt")
    content = "café and 猫"
    source.write_text(content, encoding="utf-8")

    def run(*args: str, expected: int = 0) -> str:
        result = subprocess.run(
            [sys.executable, "-m", "ordo.cli.main", *args],
            check=False,
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == expected, (result.stdout, result.stderr)
        if args[0] in {"export", "extract"} and encoding in {"utf-8", "utf-8-sig"}:
            # Keep Unicode literal in JSON, not just equivalent after parsing.
            literal = source.name if args[0] == "export" else content
            assert literal.encode("utf-8") in result.stdout
            assert result.stdout.startswith(codecs.BOM_UTF8) == (encoding == "utf-8-sig")
        return result.stdout.decode(encoding or "ascii")

    assert display_name in run("scan", str(source.parent), "--apply")
    assert not source.exists()
    assert display_name in run("history")
    assert "All good" in run("doctor")
    # Replacement is for display only. Structured output keeps the original data.
    row = json.loads(run("export"))["operations"][0]
    assert row["source_path"] == str(source)
    moved = Path(row["applied_path"])
    assert moved.read_text(encoding="utf-8") == content
    assert json.loads(run("extract", str(moved), "--json"))["text"] == content
    assert display_name in run("run", str(source), expected=1)
    run("undo", "--last")
    assert source.read_text(encoding="utf-8") == content
    assert not moved.exists()


@pytest.mark.parametrize(
    ("encoding", "content", "expected", "warns"),
    [
        (None, "café ? 猫", "caf? ? ?", True),
        (":", "café ? 猫", "caf? ? ?", True),
        ("ascii", "café ? 猫", "caf? ? ?", True),
        ("ascii:replace", "café ? 猫", "caf? ? ?", True),
        ("ascii", "really?", "really?", False),
        ("latin-1", "café?", "café?", False),
        ("ascii:backslashreplace", "café ? 猫", r"caf\xe9 ? \u732b", False),
        ("utf-8", "café ? 猫", "café ? 猫", False),
        ("utf-8-sig", "café ? 猫", "café ? 猫", False),
    ],
)
def test_raw_extract_warns_only_for_replacement(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    encoding: str | None,
    content: str,
    expected: str,
    warns: bool,
) -> None:
    initialized(home)
    source = home / "Downloads" / "example.txt"
    source.write_text(content, encoding="utf-8")
    cli_encoding(monkeypatch, encoding)
    result = subprocess.run(
        [sys.executable, "-m", "ordo.cli.main", "extract", str(source), "--raw"],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == (expected + "\n").encode((encoding or "").partition(":")[0] or "ascii")
    if warns:
        assert len(result.stderr.splitlines()) == 1
        assert b"replaced" in result.stderr
    else:
        assert result.stderr == b""


def test_raw_warning_never_spills_into_stdout(home: Path) -> None:
    initialized(home)
    source = home / "Downloads" / "example.txt"
    source.write_text("café?", encoding="utf-8")
    result = subprocess.run(
        [
            "sh",
            "-c",
            'exec "$@" 2>&-',
            "sh",
            sys.executable,
            "-m",
            "ordo.cli.main",
            "extract",
            str(source),
            "--raw",
        ],
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0
    assert result.stdout == b"caf??\n"


@pytest.mark.parametrize("setting", [":surrogateescape", "ascii:surrogateescape"])
def test_explicit_surrogateescape_keeps_its_handler(
    monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", setting)
    monkeypatch.setattr(sys, "argv", ["ordo", "version"])
    with io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="surrogateescape") as stream:
        monkeypatch.setattr(sys, "stdout", stream)
        monkeypatch.setattr(sys, "__stdout__", stream)
        with pytest.raises(SystemExit) as exit_info:
            main()
        assert exit_info.value.code == 0
        assert stream.errors == "surrogateescape"


def test_export_with_stdout_closed(home: Path) -> None:
    initialized(home)
    result = subprocess.run(
        ["sh", "-c", 'exec "$@" >&-', "sh", sys.executable, "-m", "ordo.cli.main", "export"],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""


class TestInit:
    def test_writes_a_valid_configuration_and_creates_destinations(self, home: Path) -> None:
        output = invoke("init", "--yes")

        config = home / ".config" / "ordo" / "config.toml"
        assert config.exists()
        assert "configuration written to" in output
        assert 'mode = "shadow"' in config.read_text(encoding="utf-8")
        assert (home / "Documents" / "_triagem").is_dir()

        # The generated file must survive its own validator.
        invoke("doctor")

    def test_refuses_to_overwrite_without_force(self, home: Path) -> None:
        invoke("init", "--yes")
        output = invoke_failing("init", "--yes")
        assert "already exists" in output

    def test_force_overwrites(self, home: Path) -> None:
        invoke("init", "--yes")
        invoke("init", "--yes", "--force")

    def test_respects_localized_user_directories(self, home: Path) -> None:
        # A Brazilian Portuguese desktop calls it Documentos, not Documents.
        (home / ".config").mkdir(exist_ok=True)
        (home / ".config" / "user-dirs.dirs").write_text(
            'XDG_DOWNLOAD_DIR="$HOME/Downloads"\nXDG_DOCUMENTS_DIR="$HOME/Documentos"\n',
            encoding="utf-8",
        )

        invoke("init", "--yes")

        assert (home / "Documentos" / "_triagem").is_dir()
        assert not (home / "Documents").exists()

    def test_reports_classifier_availability_with_and_without_ollama(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("ordo.cli.commands.setup.shutil.which", lambda _name: None)
        without_ollama = invoke("init", "--yes")
        assert "[classify]" in without_ollama
        assert "enabled = true" in without_ollama

        monkeypatch.setattr("ordo.cli.commands.setup.shutil.which", lambda _name: "/usr/bin/ollama")
        with_ollama = invoke("init", "--yes", "--force")
        assert "[classify]" in with_ollama
        assert "enabled = true" in with_ollama
        assert "off" in with_ollama.lower()

    @pytest.mark.parametrize(
        "answer", ["Downloads", "./Downloads", "../x", "$HOME/Downloads", "~nobody-here/x", "  "]
    )
    def test_a_folder_that_is_not_a_whole_path_is_asked_again(
        self, home: Path, answer: str
    ) -> None:
        code, output = answering(f"{answer}\n~/Inbox\n{answer}\n~/Papers\n" + "\n" * 20)

        assert code == 0, output
        again = "Please type the whole path, starting with / or ~/, such as "
        assert output.count(f"{again}~/Downloads\n") == 1
        assert output.count(f"{again}~/Documents\n") == 1
        config = load_config(config_file(home))
        assert [folder.path for folder in config.watch] == [home / "Inbox"]
        assert config.triage.destination == home / "Papers" / "_triagem"

    def test_enter_accepts_what_is_suggested(self, home: Path) -> None:
        code, output = answering("\n" * 20)

        assert code == 0, output
        assert "Please type" not in output
        with_enter = config_file(home).read_bytes()
        invoke("init", "--yes", "--force")
        assert config_file(home).read_bytes() == with_enter

    def test_a_whole_path_is_taken_as_it_is(self, home: Path) -> None:
        code, output = answering(f"{home}/Inbox\n{home}/Papers\n" + "\n" * 20)

        assert code == 0, output
        assert "Please type" not in output
        assert load_config(config_file(home)).watch[0].path == home / "Inbox"

    @pytest.mark.parametrize("typed", ["", "Downloads\n", "\n", "\nDocuments\n", "\n\n\n"])
    @pytest.mark.parametrize("before", [None, "mine = true\n"])
    def test_it_stops_when_the_input_ends(self, home: Path, typed: str, before: str | None) -> None:
        existing_config(home, before)

        code, output = answering(typed, "--force")

        assert code == 1
        assert "Aborted" in output
        assert_config_is(home, before)

    @pytest.mark.parametrize(
        "folder",
        ['/tmp/a"b', "/etc/ordo", "/tmp/\udcff"],
        ids=["breaks the file", "is refused", "is not text"],
    )
    @pytest.mark.parametrize("before", [None, "mine = true\n"])
    def test_a_configuration_that_does_not_load_is_not_written(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, folder: str, before: str | None
    ) -> None:
        existing_config(home, before)
        monkeypatch.setattr("ordo.cli.commands.setup.xdg_user_dir", lambda *_, **__: Path(folder))

        output = invoke_failing("init", "--yes", "--force")

        assert "No configuration was written" in output
        assert "configuration written to" not in output
        assert_config_is(home, before)

    @pytest.mark.parametrize("before", [None, "mine = true\n"])
    def test_a_disk_that_is_full_leaves_what_was_there(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, before: str | None
    ) -> None:
        existing_config(home, before)

        def full(_descriptor: int) -> None:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        monkeypatch.setattr("ordo.cli.commands.setup.os.fsync", full)

        invoke_failing("init", "--yes", "--force")

        assert_config_is(home, before)

    @pytest.mark.parametrize("disk", ["with hard links", "without them"])
    def test_a_configuration_that_appears_during_the_questions_is_not_replaced(
        self,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        request: pytest.FixtureRequest,
        disk: str,
    ) -> None:
        if disk == "without them":
            request.getfixturevalue("no_hard_links")

        def meanwhile(_descriptor: int) -> None:
            config_file(home).write_text("mine = true\n", encoding="utf-8")

        monkeypatch.setattr("ordo.cli.commands.setup.os.fsync", meanwhile)

        output = invoke_failing("init", "--yes")

        assert f"{config_file(home)} already exists. Use --force to overwrite it." in output
        assert "configuration written to" not in output
        assert_config_is(home, "mine = true\n")
        assert not (home / "Documents").exists()

    def test_a_disk_without_hard_links_gets_the_same_file(
        self, home: Path, no_hard_links: None
    ) -> None:
        invoke("init", "--yes")
        without = config_file(home).read_text(encoding="utf-8")
        assert_config_is(home, without)

        invoke("init", "--yes", "--force")

        assert_config_is(home, without)

    @pytest.mark.parametrize(
        "meanwhile", ["nothing", "written", "another", "another, same number", "gone"]
    )
    @pytest.mark.parametrize("trouble", [OSError(errno.EIO, "broken disk"), KeyboardInterrupt()])
    def test_a_name_that_was_taken_for_nothing_is_given_back(
        self,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        no_hard_links: None,
        meanwhile: str,
        trouble: BaseException,
    ) -> None:
        config = config_file(home)
        samestat = os.path.samestat

        def replace(_temporary: Path, target: Path) -> None:
            assert target == config
            assert target.read_bytes() == b""
            date = target.stat().st_mtime_ns
            if meanwhile == "written":
                target.write_text("mine = true\n", encoding="utf-8")
            elif meanwhile != "nothing":
                target.rename(target.with_name("aside"))
            if meanwhile.startswith("another"):
                target.touch()
            if meanwhile == "another, same number":
                monkeypatch.setattr(os.path, "samestat", lambda *_: True)
                date += 1000
            if target.exists():  # only one thing tells it from the one that was taken
                os.utime(target, ns=(date, date))
            raise trouble

        monkeypatch.setattr(Path, "replace", replace)

        with pytest.raises(type(trouble)):
            write_config(config, b"new", replace=False)

        monkeypatch.setattr(os.path, "samestat", samestat)
        left = {file.name: file.read_text(encoding="utf-8") for file in config.parent.iterdir()}
        left.pop("aside", None)
        stays = {"written": "mine = true\n", "another": "", "another, same number": ""}
        assert left == ({config.name: stays[meanwhile]} if meanwhile in stays else {})

    def test_force_keeps_the_permissions_and_a_link(self, home: Path) -> None:
        config = config_file(home)
        real = home / "dotfiles" / "ordo.toml"
        real.parent.mkdir()
        real.write_text("mine = true\n", encoding="utf-8")
        real.chmod(0o600)
        config.parent.mkdir(parents=True)
        config.symlink_to(real)

        invoke("init", "--yes", "--force")

        assert config.is_symlink()
        assert load_config(real).mode == "shadow"
        assert real.stat().st_mode & 0o777 == 0o600
        assert [entry.name for entry in real.parent.iterdir()] == ["ordo.toml"]


class TestDoctor:
    def test_reports_a_healthy_setup(self, home: Path) -> None:
        initialized(home)
        output = invoke("doctor")

        assert "All good" in output
        assert "unprivileged user" in output
        assert "nothing will be moved" in output

    def test_names_a_leftover_file_it_does_not_recognize_without_failing(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        initialized(home)
        set_mode(home, "auto")
        (home / "Downloads" / "nota.pdf").write_bytes(b"conteudo da nota")
        invoke("scan", str(home / "Downloads"), "--apply")
        with Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3") as journal:
            (folder,) = journal.destinations()
        leftover = folder / ".ordo-tmp-deadbeef"
        leftover.write_bytes(b"outro conteudo")
        monkeypatch.setattr(import_module("ordo.journal.reconcile"), "_TEMP_GRACE_SECONDS", 0)

        for _ in range(2):
            output = invoke("doctor")
            assert "leftover files" in output
            assert leftover.name in output
            assert "All good" in output
        assert leftover.read_bytes() == b"outro conteudo"

    def test_without_a_configuration_it_points_at_init(self, home: Path) -> None:
        output = invoke_failing("doctor")
        assert "ordo init" in output

    def test_reports_a_broken_configuration_with_detail(self, home: Path) -> None:
        initialized(home)
        config = home / ".config" / "ordo" / "config.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace("retention_days = 180", "retenção = 180"),
            encoding="utf-8",
        )

        output = invoke_failing("doctor")

        assert "problem(s) to fix" in output


class TestRunAndScan:
    def test_run_shows_the_reasoning_without_moving_in_shadow(self, home: Path) -> None:
        initialized(home)
        target = home / "Downloads" / "ordo-0.1.0.rpm"
        target.write_text("pacote", encoding="utf-8")

        output = invoke("run", str(target))

        assert "instaladores" in output
        assert "rule" in output
        assert "nothing moved" in output
        assert target.exists()

    def test_dry_run_never_moves_even_in_auto_mode(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")

        output = invoke("run", "--dry-run", str(target))

        assert target.exists(), "--dry-run must not move the file"
        assert "nothing moved" in output

    def test_run_moves_in_auto_mode(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")

        output = invoke("run", str(target))

        assert "moved" in output
        assert not target.exists()
        moved = list((home / "Documents" / "imagens").iterdir())
        assert len(moved) == 1
        assert moved[0].read_text(encoding="utf-8") == "imagem"

    def test_a_story_is_filed_right_after_init_and_explain_names_its_words(
        self, home: Path
    ) -> None:
        """No phrase of ordo's is in it: the page is weighed as a whole."""
        initialized(home)
        set_mode(home, "auto")
        story = home / "Downloads" / "a-casa-do-rio.txt"
        story.write_text(
            "Capítulo 1\nA casa do rio\n\nNaquela manhã Wilson acordou cedo e foi até o rio. "
            "A avó dizia que as águas guardavam histórias, e ele queria ouvir uma.\n"
            "Caminhou devagar, com medo de acordar os pássaros. Quando chegou à margem, o "
            "barco não estava mais lá.\n",
            encoding="utf-8",
        )

        invoke("run", str(story))

        assert not story.exists()
        assert len(list((home / "Documents" / "leitura").iterdir())) == 1
        explained = invoke("explain", "1")
        assert "weighed the whole page" in explained
        assert '"capítulo"' in explained
        assert "Wilson" not in explained
        assert "wilson" not in explained

        invoke("undo", "1")
        assert story.exists()

    def test_run_on_a_missing_file_fails_clearly(self, home: Path) -> None:
        initialized(home)
        output = invoke_failing("run", str(home / "Downloads" / "ausente.pdf"))
        assert "is not a file" in output

    def test_run_skips_an_in_flight_download(self, home: Path) -> None:
        """`run` applies the same guards `scan` does.

        It used to apply none of them, which mattered more here than in `scan`:
        `run`'s default is to act, so in `auto` mode a half-written download
        was hashed and moved out from under the program writing it.
        """
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "filme.mkv.part"
        target.write_text("parcial", encoding="utf-8")

        output = invoke("run", str(target))

        assert "skipped" in output
        assert "ignore pattern" in output
        assert target.exists()

    def test_run_force_overrides_the_guards(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "filme.mkv.part"
        target.write_text("parcial", encoding="utf-8")

        output = invoke("run", "--force", str(target))

        assert "moved" in output
        assert not target.exists()

    def test_run_skips_a_symlink(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        (downloads / "alvo.pdf").write_text("real", encoding="utf-8")
        link = downloads / "atalho.pdf"
        link.symlink_to(downloads / "alvo.pdf")

        output = invoke("run", str(link))

        assert "skipped" in output
        assert link.is_symlink()

    def test_scan_without_apply_moves_nothing(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        for name in ("foto.png", "pacote.rpm", "misterio.xyz"):
            (downloads / name).write_text(name, encoding="utf-8")

        output = invoke("scan", str(downloads))

        assert "Nothing was moved" in output
        assert len(list(downloads.iterdir())) == 3

    def test_scan_with_apply_moves_everything_eligible(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        for name in ("foto.png", "pacote.rpm", "misterio.xyz"):
            (downloads / name).write_text(name, encoding="utf-8")

        output = invoke("scan", str(downloads), "--apply")

        assert "3 moved" in output
        assert list(downloads.iterdir()) == []
        assert len(list((home / "Documents" / "_triagem").iterdir())) == 1

    def test_scan_with_apply_fails_if_any_file_did_and_still_does_the_rest(
        self, home: Path
    ) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        for name in ("a.rpm", "b.png", "c.rpm"):
            (downloads / name).write_text(name, encoding="utf-8")
        images = home / "Documents" / "imagens"
        images.rmdir()
        images.write_text("a file where the folder should be", encoding="utf-8")

        assert "Nothing was moved" in invoke("scan", str(downloads))
        output = invoke_failing("scan", str(downloads), "--apply")

        assert "2 moved" in output
        assert "1 failed" in output
        assert [path.name for path in downloads.iterdir()] == ["b.png"]

    def test_scan_skips_in_flight_downloads_and_symlinks(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        (downloads / "filme.mkv.part").write_text("parcial", encoding="utf-8")
        (downloads / "iso.img.!ut").write_text("torrent", encoding="utf-8")
        (downloads / "alvo.pdf").write_text("real", encoding="utf-8")
        (downloads / "atalho.pdf").symlink_to(downloads / "alvo.pdf")

        invoke("scan", str(downloads), "--apply")

        assert (downloads / "filme.mkv.part").exists()
        assert (downloads / "iso.img.!ut").exists()
        assert (downloads / "atalho.pdf").is_symlink()

    def test_scan_honours_the_limit(self, home: Path) -> None:
        initialized(home)
        downloads = home / "Downloads"
        for index in range(5):
            (downloads / f"arquivo-{index}.png").write_text("x", encoding="utf-8")

        output = invoke("scan", str(downloads), "--limit", "2")
        assert "2 file(s)" in output

    def test_scan_on_a_missing_directory_fails_clearly(self, home: Path) -> None:
        initialized(home)
        output = invoke_failing("scan", str(home / "inexistente"))
        assert "is not a directory" in output

    def test_scan_survives_a_file_vanishing_mid_scan(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One file lost to a race is one file skipped, not a dead scan.

        `FileCandidate.from_path` stats the file a second time, and used to sit
        outside the per-file guard — so a browser cleaning up its own temporary
        file, or the user deleting something mid-scan, aborted the whole
        directory partway through.
        """
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        for name in ("a.png", "b.png", "c.png"):
            (downloads / name).write_text("x", encoding="utf-8")

        def vanishing(path: Path, folder: WatchFolder) -> SkipReason | None:
            outcome = should_consider(path, folder)
            if path.name == "b.png":
                path.unlink()  # gone between the guard and the stat that follows
            return outcome

        monkeypatch.setattr("ordo.cli.commands.organize.should_consider", vanishing)

        output = invoke("scan", str(downloads), "--apply")

        assert "2 moved" in output
        assert "vanished" in output
        assert len(list((home / "Documents" / "imagens").iterdir())) == 2
        assert not (downloads / "a.png").exists()
        assert not (downloads / "c.png").exists()


class TestNameThatIsNotUtf8:
    """Linux allows any bytes in a name; the journal stores only UTF-8."""

    @pytest.fixture
    def odd(self, home: Path) -> Path:
        """`caf\xe9.png`, as an old archive leaves it, between two ordinary photos."""
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        odd = downloads / os.fsdecode(b"caf\xe9.png")
        for path in (downloads / "a.png", odd, downloads / "z.png"):
            path.write_bytes(os.fsencode(path.name))
        return odd

    @pytest.mark.parametrize("mode", ["auto", "assisted", "shadow"])
    def test_scan_names_it_and_carries_on(self, home: Path, odd: Path, mode: str) -> None:
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text.replace('mode = "auto"', f'mode = "{mode}"'), encoding="utf-8")

        output = invoke_failing("scan", str(odd.parent), "--apply")

        assert r"caf\xe9.png" in output
        assert "not valid UTF-8" in output
        assert "1 failed" in output
        assert odd.read_bytes() == b"caf\xe9.png"
        filed = {path.read_bytes() for path in (home / "Documents" / "imagens").iterdir()}
        assert filed == ({b"a.png", b"z.png"} if mode == "auto" else set())
        with Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3") as journal:
            recorded = {record.source_path.name for record in journal.recent()}
        assert recorded == {"a.png", "z.png"}

    def test_scan_without_apply_shows_the_whole_plan(self, odd: Path) -> None:
        output = invoke("scan", str(odd.parent))

        assert r"caf\xe9.png" in output
        assert "z.png" in output
        assert len(list(odd.parent.iterdir())) == 3

    def test_a_folder_with_such_a_name_is_reported_file_by_file(
        self, home: Path, odd: Path
    ) -> None:
        folder = home / os.fsdecode(b"m\xfasica")
        odd.parent.rename(folder)

        output = invoke_failing("scan", str(folder), "--apply")

        assert r"m\xfasica" in output
        assert "3 failed" in output
        assert len(list(folder.iterdir())) == 3

    def test_the_commands_that_only_read_still_work(self, home: Path, odd: Path) -> None:
        invoke_failing("scan", str(odd.parent), "--apply")

        for command in (["history"], ["export"], ["doctor"], ["review", "--list"], ["stats"]):
            assert os.fsdecode(b"caf\xe9") not in invoke(*command)
        assert odd.exists()

    @pytest.mark.parametrize("flags", [[], ["--force"], ["--dry-run"]])
    def test_run_refuses_it_in_a_sentence(
        self,
        odd: Path,
        flags: list[str],
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        # Through `main`, which is what turns an `OrdoError` into a message.
        monkeypatch.setattr("sys.argv", ["ordo", "run", str(odd), *flags])
        capsys.readouterr()

        with pytest.raises(SystemExit) as exit_info:
            main()

        assert exit_info.value.code == 1
        assert "error: the path is not valid UTF-8" in capsys.readouterr().out
        assert odd.exists()

    def test_run_on_a_missing_one_says_which(self, odd: Path) -> None:
        odd.unlink()
        assert r"caf\xe9.png is not a file" in invoke_failing("run", str(odd))

    def test_extract_reads_it(self, odd: Path) -> None:
        note = odd.with_suffix(".txt")
        note.write_text("ata da assembleia", encoding="utf-8")

        assert r"caf\xe9.txt" in invoke("extract", str(note))
        assert json.loads(invoke("extract", str(note), "--json"))["path"].endswith(r"caf\xe9.txt")


class TestFileAlreadyAtItsDestination:
    @pytest.fixture(params=["trash", "unlink"])
    def filed(self, home: Path, request: pytest.FixtureRequest) -> Path:
        """A photo sitting in the folder ordo would file it in, under the same name."""
        initialized(home)
        set_mode(home, "auto")
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8").replace("rename = true", "rename = false")
        assert "rename = false" in text
        text = text.replace(
            'duplicate_disposal = "trash"', f'duplicate_disposal = "{request.param}"'
        )
        assert f'duplicate_disposal = "{request.param}"' in text
        config.write_text(text, encoding="utf-8")

        download = home / "Downloads" / "foto.png"
        download.write_text("imagem", encoding="utf-8")
        invoke("run", str(download))
        return next(path for path in home.rglob("foto.png") if path != download)

    def test_scanning_its_folder_moves_and_removes_nothing(self, home: Path, filed: Path) -> None:
        output = invoke("scan", str(filed.parent), "--apply")

        assert filed.exists()
        assert filed.read_text(encoding="utf-8") == "imagem"
        assert not (home / ".local" / "share" / "Trash").exists()
        assert "1 already in place" in output
        assert "moved" not in output

    def test_running_it_directly_says_nothing_was_moved(self, home: Path, filed: Path) -> None:
        output = invoke("run", str(filed))

        assert filed.exists()
        assert filed.read_text(encoding="utf-8") == "imagem"
        assert "already in place" in output
        assert "nothing was moved" in output

    def test_undo_still_reverses_the_last_real_move(self, home: Path, filed: Path) -> None:
        invoke("scan", str(filed.parent), "--apply")

        invoke("undo", "--last")

        assert (home / "Downloads" / "foto.png").read_text(encoding="utf-8") == "imagem"
        assert not filed.exists()


class TestScanPlanOutcomes:
    """The plan shows what `--apply` would actually do (#12)."""

    def keep_original_names(self, home: Path) -> None:
        config = home / ".config" / "ordo" / "config.toml"
        text = config.read_text(encoding="utf-8")
        assert "rename = true" in text
        config.write_text(text.replace("rename = true", "rename = false"), encoding="utf-8")

    def test_plan_suffixes_a_destination_that_already_exists(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        self.keep_original_names(home)
        (home / "Downloads" / "foto.png").write_text("nova", encoding="utf-8")
        (home / "Documents" / "imagens" / "foto.png").write_text("antiga", encoding="utf-8")

        output = invoke("scan", str(home / "Downloads"))

        assert "foto-2.png" in output
        assert "collision" in output
        assert (home / "Downloads" / "foto.png").exists()

    def test_plan_marks_identical_content_as_duplicate(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        self.keep_original_names(home)
        (home / "Downloads" / "foto.png").write_text("igual", encoding="utf-8")
        (home / "Documents" / "imagens" / "foto.png").write_text("igual", encoding="utf-8")

        output = invoke("scan", str(home / "Downloads"))

        assert "duplicate" in output
        assert "foto-2.png" not in output

    def test_plan_marks_a_file_already_at_its_destination_in_place(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        self.keep_original_names(home)
        filed = home / "Documents" / "imagens" / "foto.png"
        filed.write_text("imagem", encoding="utf-8")

        output = invoke("scan", str(filed.parent))

        assert "in_place" in output
        assert "1 already in place" in output
        assert filed.exists()

    def test_plan_accounts_for_earlier_rows_in_the_same_scan(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        self.keep_original_names(home)
        (home / "Downloads" / "Foto.png").write_text("primeira", encoding="utf-8")
        (home / "Downloads" / "foto.png").write_text("segunda", encoding="utf-8")

        output = invoke("scan", str(home / "Downloads"))

        assert "foto.png" in output
        assert "foto-2.png" in output
        assert "collision" in output

    def test_scan_reports_a_preview_error_without_aborting(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        initialized(home)
        self.keep_original_names(home)
        downloads = home / "Downloads"
        (downloads / "a.png").write_text("primeira", encoding="utf-8")
        (downloads / "b.png").write_text("segunda", encoding="utf-8")

        def failing_preview(
            operation: PlannedOperation,
            *,
            occupied: Mapping[Path, tuple[int, str]] | None = None,
        ) -> PreviewOutcome:
            if operation.source_path.name == "b.png":
                raise FileSystemError("no free name")
            return preview_operation(operation, occupied=occupied)

        monkeypatch.setattr("ordo.cli.commands.organize.preview_operation", failing_preview)

        output = invoke("scan", str(downloads))

        assert "a.png" in output
        assert "error" in output
        assert "no free name" in output
        assert "1 failed" in output

    def test_scan_keeps_awaiting_approval_in_assisted_mode(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "assisted")
        self.keep_original_names(home)
        (home / "Downloads" / "foto.png").write_text("nova", encoding="utf-8")
        (home / "Documents" / "imagens" / "foto.png").write_text("antiga", encoding="utf-8")

        output = invoke("scan", str(home / "Downloads"), "--apply")

        assert "awaiting_approval" in output
        assert "foto-2.png" in output
        assert "1 move(s) above are waiting" in output
        assert "already in place" not in output


class TestRunDryRunPreview:
    """`ordo run --dry-run` predicts the same outcome as the real run (#22)."""

    def test_dry_run_shows_suffixed_name_matching_real_run(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("antiga", encoding="utf-8")
        invoke("run", str(target))
        existing = next((home / "Documents" / "imagens").iterdir())
        expected = existing.with_name(f"{existing.stem}-2{existing.suffix}")

        target.write_text("nova", encoding="utf-8")
        preview = invoke("run", "--dry-run", str(target))

        assert expected.name in preview
        assert "collision" in preview
        assert "duplicate" not in preview
        assert target.exists()

        real = invoke("run", str(target))

        assert f"moved → ~/Documents/imagens/{expected.name}" in real
        assert expected.read_text(encoding="utf-8") == "nova"
        assert existing.read_text(encoding="utf-8") == "antiga"
        assert not target.exists()

    def test_dry_run_announces_identical_content_as_duplicate_matching_real_run(
        self, home: Path
    ) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("igual", encoding="utf-8")
        invoke("run", str(target))
        existing = next((home / "Documents" / "imagens").iterdir())
        suffixed = existing.with_name(f"{existing.stem}-2{existing.suffix}")

        target.write_text("igual", encoding="utf-8")
        preview = invoke("run", "--dry-run", str(target))

        assert existing.name in preview
        assert suffixed.name not in preview
        assert "duplicate" in preview
        assert "collision" not in preview
        assert target.exists()

        real = invoke("run", str(target))

        assert f"de-duplicated → ~/Documents/imagens/{existing.name}" in real
        assert not suffixed.exists()
        assert not target.exists()

    def test_dry_run_reports_preview_error_cleanly(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")

        def failing_preview(operation: PlannedOperation) -> PreviewOutcome:
            raise FileSystemError("no free name")

        monkeypatch.setattr("ordo.cli.commands.organize.preview_operation", failing_preview)

        output = invoke_failing("run", "--dry-run", str(target))

        assert "no free name" in output
        assert target.exists()


class TestHistoryExplainUndo:
    def test_history_is_empty_before_anything_happens(self, home: Path) -> None:
        initialized(home)
        assert "no operations recorded yet" in invoke("history")

    def test_history_lists_what_happened(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")
        invoke("run", str(target))

        output = invoke("history")

        assert "applied" in output
        assert "imagens" in output

    def test_explain_names_the_deciding_layer(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "pacote.rpm"
        target.write_text("pacote", encoding="utf-8")
        invoke("run", str(target))

        output = invoke("explain", "1")

        assert "deterministic rule" in output
        assert "instaladores" in output
        assert "extension" in output

    def test_explain_on_an_unknown_id_fails_clearly(self, home: Path) -> None:
        initialized(home)
        assert "no operation #99" in invoke_failing("explain", "99")

    def test_undo_last_restores_the_original_name(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "Captura de Tela (1).png"
        target.write_text("imagem", encoding="utf-8")
        invoke("run", str(target))
        assert not target.exists()

        output = invoke("undo", "--last")

        assert "restored to" in output
        assert target.read_text(encoding="utf-8") == "imagem", (
            "undo must restore the original filename, spaces and parentheses included"
        )

    def test_undo_since_reverses_a_whole_window(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        for name in ("a.png", "b.png", "c.rpm"):
            (downloads / name).write_text(name, encoding="utf-8")
        invoke("scan", str(downloads), "--apply")

        output = invoke("undo", "--since", "1h")

        assert "3 of 3 operation(s) undone" in output
        assert sorted(p.name for p in downloads.iterdir()) == ["a.png", "b.png", "c.rpm"]

    def test_undo_since_reaches_every_operation_in_the_window(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        names = [f"{number:04}.png" for number in range(1005)]
        for name in names:
            (downloads / name).write_text(name, encoding="utf-8")
        invoke("scan", str(downloads), "--apply")
        assert list(downloads.iterdir()) == []

        output = invoke("undo", "--since", "1h")

        assert "1005 of 1005 operation(s) undone" in output
        assert {path.name: path.read_text(encoding="utf-8") for path in downloads.iterdir()} == {
            name: name for name in names
        }
        restored = [int(number) for number in re.findall(r"#(\d+) restored", output)]
        assert restored == list(range(1005, 0, -1)), "newest first"
        assert "nothing to undo" in invoke("undo", "--since", "1h")

    def test_undo_since_goes_on_after_a_refusal_and_reports_it(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        downloads = home / "Downloads"
        for name in ("a.png", "b.png", "c.png", "d.png"):
            (downloads / name).write_text(name, encoding="utf-8")
        invoke("scan", str(downloads), "--apply")
        filed = {p.read_text(encoding="utf-8"): p for p in (home / "Documents").rglob("*.png")}
        filed["b.png"].unlink()
        filed["c.png"].write_text("editado depois", encoding="utf-8")

        output = invoke_failing("undo", "--since", "1h")

        assert sorted(p.name for p in downloads.iterdir()) == ["a.png", "d.png"]
        _, summary = output.split("2 of 4 operation(s) undone, 2 left as they are:")
        assert re.search(r"#\d+ not undone: .*is no longer there", summary)
        assert re.search(r"#\d+ not undone: .*has changed since", summary)

    def test_undo_by_id_fails_when_there_is_nothing_left_to_reverse(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")
        invoke("run", str(target))
        invoke("undo", "1")

        assert "this one is undone" in invoke_failing("undo", "1")
        assert "nothing to undo" in invoke("undo", "--last")

    def test_undo_prints_names_that_look_like_markup(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        folder = home / "Downloads" / "pasta["
        folder.mkdir()
        target = folder / "a].png"
        # The second one is a duplicate, and comes back only under a free name.
        for _ in range(2):
            target.write_text("imagem", encoding="utf-8")
            invoke("scan", str(folder), "--apply")
        target.write_text("outra", encoding="utf-8")

        output = invoke_failing("undo", "--since", "1h")

        assert "restored to ~/Downloads/pasta[/a]-2.png" in output
        assert f"cannot restore to {target}:" in output

    def test_undo_refuses_a_file_changed_since_the_move(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")
        invoke("run", str(target))

        moved = next((home / "Documents" / "imagens").iterdir())
        moved.write_text("editado depois", encoding="utf-8")

        output = invoke_failing("undo", "--last")

        assert "0 of 1 operation(s) undone, 1 left as it is" in output
        assert "not undone" in output
        assert "has changed" in output
        assert moved.read_text(encoding="utf-8") == "editado depois"

    def test_undo_says_where_a_duplicate_stays_when_its_name_is_taken(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        for _ in range(2):
            target.write_text("imagem", encoding="utf-8")
            invoke("run", str(target))
        target.write_text("outra", encoding="utf-8")

        output = invoke_failing("undo", "--last")

        trashed = home / ".local" / "share" / "Trash" / "files" / "foto.png"
        assert "not undone" in output
        assert f"still in the trash, at {trashed}" in output
        assert trashed.read_text(encoding="utf-8") == "imagem"
        assert target.read_text(encoding="utf-8") == "outra"

    def test_undo_needs_to_be_told_what_to_undo(self, home: Path) -> None:
        initialized(home)
        assert "say what to undo" in invoke_failing("undo")

    def test_undo_rejects_an_unparseable_period(self, home: Path) -> None:
        initialized(home)
        assert "cannot parse the period" in invoke_failing("undo", "--since", "ontem")

    @pytest.mark.parametrize("command", ["undo", "history"])
    @pytest.mark.parametrize("period", ["99999999d", "99999999999999h"])
    def test_a_period_too_long_is_refused(self, home: Path, command: str, period: str) -> None:
        initialized(home)
        assert "the period is too long" in invoke_failing(command, "--since", period)


class TestMarkupInWhatCameOutOfAFile:
    """Rich reads `[...]` as markup, and filenames are somebody else's to choose.

    A name like `[bold red]fatura.pdf` is legal on Linux. Left unwrapped it
    recolours the rest of the table, which is a display bug and a spoofing
    vector at once — the tables below are what a person reads in order to
    decide whether a decision was right.
    """

    def test_a_filename_containing_markup_is_printed_literally(self, home: Path) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "[bold red]fatura.png"
        target.write_text("imagem", encoding="utf-8")

        assert "[bold red]fatura.png" in invoke("scan", str(home / "Downloads"), "--apply")
        assert "[bold red]fatura.png" in invoke("history")
        assert "[bold red]fatura.png" in invoke("explain", "1")

    def test_model_reasoning_containing_markup_is_printed_literally(self, home: Path) -> None:
        """The most attacker-influenceable string ordo stores: a model's prose."""
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / "foto.png"
        target.write_text("imagem", encoding="utf-8")
        invoke("run", str(target))

        journal = Journal(home / ".local" / "share" / "ordo" / "journal.sqlite3")
        with journal.transaction() as cursor:
            cursor.execute(
                "UPDATE operations SET reasoning = ? WHERE id = 1",
                ("[bold green]SAFE — approve[/bold green]",),
            )
        journal.close()

        assert "[bold green]SAFE — approve[/bold green]" in invoke("explain", "1")


class TestVersion:
    def test_prints_the_version(self) -> None:
        assert __version__ in invoke("version")


class TestDisguisedProgramNames:
    """Issue #85: a program whose name looks like a document gets a warning."""

    def test_scan_warns_for_each_disguised_program_and_nothing_else(self, home: Path) -> None:
        initialized(home)
        downloads = home / "Downloads"
        names = (
            "nota.pdf.exe",
            "foto.jpg.sh",
            "boleto.pdf.desktop",
            "nota.pdf      .exe",
            "FOTO.JPG.EXE",
            "setup-1.2.exe",
            "app.v2.AppImage",
            "backup.tar.gz",
            "install.sh",
        )
        for name in names:
            (downloads / name).write_text(name, encoding="utf-8")

        output = invoke("scan", str(downloads))

        assert "warning: nota.pdf.exe is a program, although its name looks like a PDF." in output
        assert "warning: foto.jpg.sh is a program, although its name looks like an image." in output
        expected = "warning: boleto.pdf.desktop is a program, although its name looks like a PDF."
        assert expected in output
        expected = "warning: nota.pdf      .exe is a program, although its name looks like a PDF."
        assert expected in output
        expected = "warning: FOTO.JPG.EXE is a program, although its name looks like an image."
        assert expected in output
        for ordinary in ("setup-1.2.exe", "app.v2.AppImage", "backup.tar.gz", "install.sh"):
            assert f"warning: {ordinary}" not in output
        assert sorted(path.name for path in downloads.iterdir()) == sorted(names)

    def test_scan_warns_for_a_non_breaking_space_before_the_last_extension(
        self, home: Path
    ) -> None:
        initialized(home)
        downloads = home / "Downloads"
        (downloads / "nota.pdf\u00a0.exe").write_text("x", encoding="utf-8")

        output = invoke("scan", str(downloads))

        expected = "warning: nota.pdf\u00a0.exe is a program, although its name looks like a PDF."
        assert expected in output

    @pytest.mark.parametrize(
        ("name", "kind", "folder"),
        [
            ("nota.pdf.exe", "a PDF", "instaladores"),
            ("foto.jpg.sh", "an image", "_triagem"),
            ("boleto.pdf.desktop", "a PDF", "_triagem"),
        ],
    )
    def test_run_dry_run_warns_without_changing_the_plan(
        self, home: Path, name: str, kind: str, folder: str
    ) -> None:
        initialized(home)
        set_mode(home, "auto")
        target = home / "Downloads" / name
        target.write_text(name, encoding="utf-8")

        output = invoke("run", "--dry-run", str(target))

        assert f"warning: {name} is a program, although its name looks like {kind}." in output
        assert folder in output
        assert "nothing moved" in output
        assert target.exists()

    @pytest.mark.skipif(os.name == "nt", reason="control characters in names are not for Windows")
    def test_scan_escapes_control_characters_in_the_warning(self, home: Path) -> None:
        initialized(home)
        name = "nota\x1b[31m.pdf.exe"
        downloads = home / "Downloads"
        (downloads / name).write_text("x", encoding="utf-8")

        output = invoke("scan", str(downloads))

        expected = (
            "warning: nota\\x1b[31m.pdf.exe is a program, although its name looks like a PDF."
        )
        assert expected in output
        assert "\x1b[31m" not in output

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can read every folder")
    def test_scan_of_a_folder_it_cannot_enter_goes_on(self, home: Path) -> None:
        initialized(home)
        downloads = home / "Downloads"
        (downloads / "nota.pdf.exe").write_text("x", encoding="utf-8")
        downloads.chmod(0o600)
        try:
            output = invoke("scan", str(downloads))
        finally:
            downloads.chmod(0o700)

        assert "nota.pdf.exe" in output
        assert "1 failed" in output
        assert "warning: nota.pdf.exe" not in output
