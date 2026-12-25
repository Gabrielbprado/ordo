"""With `[extract] enabled = false`, no model is asked about any file.

The server here is on a loopback port and keeps everything it is sent, because
the question is what it received and not which function was called.  It speaks
for Ollama and for an OpenAI-compatible API.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from tests.integration.test_model_runs_here import (
    CHAT_MODEL,
    EMBEDDING_MODEL,
    TEXT,
    FakeOllama,
    Reply,
)

runner = CliRunner()

NAME = "coisa.qwerty"


class FakeModels(FakeOllama):
    """The same server, answering for a remote provider as well."""

    def reply(self, path: str, sent: Any) -> Reply:
        if path == "/v1/chat/completions":
            _, answer = super().reply("/api/chat", sent) or (0, {})
            return 200, {"choices": [answer]}
        return super().reply(path, sent)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeModels]:
    monkeypatch.setattr("ordo.classify.providers._BACKOFF_SECONDS", 0.0)
    monkeypatch.setenv("ORDO_API_KEY", "made-up")
    fake = FakeModels()
    yield fake
    fake.close()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("COLUMNS", "400")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / ".local" / "share"))
    for name in ("Downloads", "state", "Documentos/_triagem", "Documentos/imagens"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "Downloads" / NAME).write_text(TEXT, encoding="utf-8")
    return tmp_path


def configure(home: Path, server: FakeModels, provider: str, *, extract: bool) -> None:
    kind = "remote" if provider == "remote" else "local"
    host = f"{server.host}/v1" if provider == "remote" else server.host
    (home / "config.toml").write_text(
        f"""
version = 1
mode = "auto"

[[watch]]
path = "{home}/Downloads"

[triage]
destination = "{home}/Documentos/_triagem"

[[categories]]
slug = "imagens"
label = "Imagens"
destination = "{home}/Documentos/imagens"

[[rules]]
name = "images"
category = "imagens"
extensions = ["png"]

[extract]
enabled = {str(extract).lower()}

[classify]
enabled = true
provider = "{kind}"
host = "{host}"
model = "{CHAT_MODEL}"
embedding_model = "{EMBEDDING_MODEL}"
neighbours = {str(provider == "neighbours").lower()}
""",
        encoding="utf-8",
    )


def invoke(home: Path, *args: str, stdin: str | None = None) -> str:
    config, state = str(home / "config.toml"), str(home / "state")
    result = runner.invoke(app, ["-c", config, "--state-dir", state, *args], input=stdin)
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


PROVIDERS = pytest.mark.parametrize("provider", ["local", "neighbours", "remote"])
COMMANDS = pytest.mark.parametrize(
    "command",
    [
        pytest.param(("scan", "Downloads"), id="scan"),
        pytest.param(("scan", "Downloads", "--apply"), id="scan-apply"),
        pytest.param(("run", f"Downloads/{NAME}", "--dry-run"), id="run-dry-run"),
        pytest.param(("run", f"Downloads/{NAME}"), id="run"),
    ],
)


def organize(home: Path, command: tuple[str, ...]) -> None:
    name, path, *options = command
    invoke(home, name, str(home / path), *options)


@PROVIDERS
@COMMANDS
class TestOrganizing:
    def test_nothing_is_sent(
        self, home: Path, server: FakeModels, provider: str, command: tuple[str, ...]
    ) -> None:
        configure(home, server, provider, extract=False)
        if provider == "remote":
            invoke(home, "consent", stdin="agree\n")

        organize(home, command)

        assert server.received == []
        explained = invoke(home, "explain", "1")
        assert "_triagem" in explained
        assert "nothing looks inside files" in explained

    def test_with_extraction_on_the_same_server_gets_the_text(
        self, home: Path, server: FakeModels, provider: str, command: tuple[str, ...]
    ) -> None:
        """Otherwise the test above would pass with a server nothing can reach."""
        configure(home, server, provider, extract=True)
        if provider == "remote":
            invoke(home, "consent", stdin="agree\n")

        organize(home, command)

        assert server.got_text()


@PROVIDERS
def test_an_answer_from_before_is_not_used(home: Path, server: FakeModels, provider: str) -> None:
    configure(home, server, provider, extract=True)
    if provider == "remote":
        invoke(home, "consent", stdin="agree\n")
    invoke(home, "scan", str(home / "Downloads"))
    server.received.clear()

    configure(home, server, provider, extract=False)
    invoke(home, "run", str(home / "Downloads" / NAME))

    assert server.received == []
    operations = json.loads(invoke(home, "export"))["operations"]
    last = max(operations, key=lambda operation: operation["id"])
    assert last["decided_by"] == "fallback"


def test_a_rule_still_decides(home: Path, server: FakeModels) -> None:
    configure(home, server, "local", extract=False)
    (home / "Downloads" / "foto.png").write_text(TEXT, encoding="utf-8")

    invoke(home, "scan", str(home / "Downloads"), "--apply")

    assert len(list((home / "Documentos" / "imagens").iterdir())) == 1
    assert server.received == []


def test_a_remote_provider_nothing_is_sent_to_needs_no_consent(
    home: Path, server: FakeModels, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ORDO_API_KEY")
    configure(home, server, "remote", extract=False)

    invoke(home, "scan", str(home / "Downloads"))
    output = invoke(home, "doctor")

    assert "consent" not in output
    assert "ORDO_API_KEY" not in output
    assert server.received == []


@PROVIDERS
def test_doctor_says_that_the_model_is_not_used(
    home: Path, server: FakeModels, provider: str
) -> None:
    configure(home, server, provider, extract=False)

    output = invoke(home, "doctor")

    assert "the model is not used: enabled = false under [extract]" in output
    assert "resemblance" not in output
    assert "Excerpts leave this machine" not in output
    assert server.received == []
