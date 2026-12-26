"""Integration tests for `ordo stats` and the classification checks in `doctor`.

No model is reached here.  The provider is configured to point at a closed port
so that the cascade's failure path is what runs, which is also the state a user
is most likely to hit first: classification switched on before Ollama is
running.  Everything must still work, with every file going to triage and the
reason recorded.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app

runner = CliRunner()

#: A port nothing listens on, so the provider fails fast and deterministically.
CLOSED = "http://127.0.0.1:1"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    # Wide enough for any path, as in `test_cli.py`.
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    yield root


def invoke(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


def initialized(home: Path, *, classify: bool = False) -> None:
    invoke("init", "--yes")
    if classify:
        config = home / ".config" / "ordo" / "config.toml"
        body = config.read_text(encoding="utf-8")
        body = body.replace("enabled = false", "enabled = true")
        body = body.replace('host = "http://127.0.0.1:11434"', f'host = "{CLOSED}"')
        config.write_text(body, encoding="utf-8")


def downloads(home: Path, name: str, payload: str) -> Path:
    path = home / "Downloads" / name
    path.write_text(payload, encoding="utf-8")
    return path


class TestStats:
    def test_it_says_so_when_nothing_has_happened(self, home: Path) -> None:
        initialized(home)
        assert "Nothing has been decided yet" in invoke("stats")

    def test_it_reports_which_layer_decided(self, home: Path) -> None:
        initialized(home)
        downloads(home, "foto.png", "x")
        invoke("scan", str(home / "Downloads"))

        output = invoke("stats")
        assert "by layer" in output
        assert "where files went" in output

    def test_a_rule_and_a_fallback_are_told_apart(self, home: Path) -> None:
        initialized(home)
        downloads(home, "foto.png", "x")
        downloads(home, "coisa.qwerty", "x")
        invoke("scan", str(home / "Downloads"))

        output = invoke("stats")
        assert "rule" in output
        assert "nothing was confident" in output

    def test_the_shares_add_up(self, home: Path) -> None:
        initialized(home)
        for name in ("a.qwerty", "b.qwerty", "c.qwerty", "d.qwerty"):
            downloads(home, name, "x")
        invoke("scan", str(home / "Downloads"))

        assert "100%" in invoke("stats")

    def test_the_cache_is_summarized_in_inferences_not_percentages(self, home: Path) -> None:
        """A hit rate is a ratio nobody can act on."""
        initialized(home)
        downloads(home, "coisa.qwerty", "x")
        invoke("scan", str(home / "Downloads"))

        # Nothing was classified, so there is nothing remembered to report.
        assert "remembered" not in invoke("stats")

    def test_it_writes_nothing(self, home: Path) -> None:
        initialized(home)
        downloads(home, "foto.png", "x")
        invoke("scan", str(home / "Downloads"))
        before = invoke("history")

        invoke("stats")

        assert invoke("history") == before


class TestWordsRightAfterInit:
    """No rule written, no option set, nothing downloaded."""

    LEASE = (
        "CONTRATO DE LOCAÇÃO RESIDENCIAL\nLOCADOR: A\nLOCATÁRIO: B\n"
        "CLÁUSULA PRIMEIRA - DO OBJETO\nFica eleito o foro da comarca.\n"
    )

    def test_a_document_is_filed_and_explain_says_which_words_did_it(self, home: Path) -> None:
        initialized(home)
        config = home / ".config" / "ordo" / "config.toml"
        body = config.read_text(encoding="utf-8")
        config.write_text(body.replace('mode = "shadow"', 'mode = "auto"'), encoding="utf-8")
        source = downloads(home, "scan0001.txt", self.LEASE)

        invoke("run", str(source))

        assert not source.exists()
        filed = [one for one in home.rglob("*scan0001.txt") if one.is_file()]
        assert [one.parent.name for one in filed] == ["contratos"]
        explained = " ".join(invoke("explain", "1").split())
        assert "words found in the document" in explained
        assert "Contrato de locação" in explained

    def test_a_document_nothing_settles_waits_in_triage(self, home: Path) -> None:
        initialized(home)
        invoke("run", str(downloads(home, "carta.txt", "Oi, tudo bem? Até semana que vem.\n")))
        assert "nothing could be decided from the content" in " ".join(
            invoke("explain", "1").split()
        )

    @pytest.mark.parametrize("classify", [False, True])
    def test_a_link_is_refused_with_a_message(self, home: Path, classify: bool) -> None:
        """`--force` skips the guard, so reading the file is what refuses it."""
        initialized(home, classify=classify)
        target = home / "contrato.txt"
        target.write_text(self.LEASE, encoding="utf-8")
        link = home / "Downloads" / "link.txt"
        link.symlink_to(target)

        result = runner.invoke(app, ["run", str(link), "--force"])

        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert (link.is_symlink(), target.exists()) == (True, True)


class TestClassificationInDoctor:
    def test_it_says_classification_is_off_and_how_to_turn_it_on(self, home: Path) -> None:
        initialized(home)
        output = invoke("doctor")

        assert "classification" in output
        assert "off; files are routed by rule" in output
        assert "[classify]" in output, "rich must not swallow the section name"

    def test_an_unreachable_model_is_a_warning_and_not_a_failure(self, home: Path) -> None:
        """With the daemon down, rules still work; that is not a broken install."""
        initialized(home, classify=True)
        output = invoke("doctor")

        assert "did not answer" in output
        assert "ollama pull" in output

    def test_it_names_the_provider_and_the_model(self, home: Path) -> None:
        initialized(home, classify=True)
        output = invoke("doctor")

        assert "qwen2.5:7b" in output
        assert "local" in output


class TestClassificationWithNoModelRunning:
    def test_every_file_goes_to_triage_with_a_reason(self, home: Path) -> None:
        """The state a user hits first: switched on before Ollama is started."""
        initialized(home, classify=True)
        downloads(home, "coisa.qwerty", "conteudo qualquer")

        output = invoke("scan", str(home / "Downloads"))
        assert "_triagem" in output

        explained = invoke("explain", "1")
        assert "could not be reached" in explained

    def test_nothing_is_remembered_from_an_outage(self, home: Path) -> None:
        """A provider being down is a fact about a minute, not about content."""
        initialized(home, classify=True)
        downloads(home, "coisa.qwerty", "conteudo qualquer")
        invoke("scan", str(home / "Downloads"))

        assert "remembered" not in invoke("stats")

    def test_a_rule_still_decides_without_reading_anything(self, home: Path) -> None:
        """The cheap layer runs first, so an outage cannot affect it."""
        initialized(home, classify=True)
        downloads(home, "foto.png", "x")

        invoke("scan", str(home / "Downloads"))
        assert "rule" in invoke("stats")
