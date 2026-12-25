"""With `provider = "local"`, text is only sent to a model that runs here.

Ollama answers on this machine for models that run on its own servers too, so
the address says nothing about them.  The Ollama here is a small server on a
loopback port that keeps everything it is sent, because the question is what
it received and not which function was called.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ordo.classify.embed import Embedder
from ordo.classify.providers import (
    CircuitBreaker,
    CloudModelError,
    LocalModelCheck,
    OllamaProvider,
    ProviderError,
)
from ordo.cli.main import app
from ordo.errors import ClassificationError

TEXT = "Contrato de Ana Exemplo"
MESSAGES = [{"role": "user", "content": TEXT}]
SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}

CHAT_MODEL = "chat-model:7b"
EMBEDDING_MODEL = "embedding-model"

HERE = (200, {"details": {"family": "made-up"}})
REMOTE_HOST: dict[str, Any] = {"details": {}, "remote_host": "https://ollama.example:443"}
REMOTE_MODEL: dict[str, Any] = {"details": {}, "remote_model": "made-up:120b"}

#: Replies that do not say where the model runs, whatever else they are.
UNCLEAR = [
    pytest.param((404, {"error": "model not found"}), id="404"),
    pytest.param((403, {"error": "cloud is disabled"}), id="403"),
    pytest.param((500, {"error": "made up"}), id="500"),
    pytest.param((200, b"<html>not Ollama</html>"), id="not-json"),
    pytest.param((200, b""), id="empty"),
    pytest.param((200, b"\xff\xfe"), id="not-text"),
    pytest.param((200, []), id="a-list"),
    pytest.param((200, {}), id="empty-object"),
    pytest.param((200, {"error": "made up"}), id="error-with-200"),
    pytest.param((200, {"details": "made up"}), id="details-not-an-object"),
    pytest.param(None, id="not-http"),
]

Reply = tuple[int, object] | None


class FakeOllama:
    """Answers every route, and keeps each path and body it receives."""

    def __init__(self) -> None:
        #: What `/api/show` says about a model: `HERE` unless a test says so.
        self.show: dict[str, Reply] = {}
        self.chat_status = 200
        self.received: list[tuple[str, Any]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                """Silence, so a failing test's output is the failure."""

            def do_GET(self) -> None:
                self._answer(None)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                self._answer(json.loads(self.rfile.read(length)))

            def _answer(self, sent: Any) -> None:
                fake.received.append((self.path, sent))
                reply = fake.reply(self.path, sent)
                if reply is None:
                    self.wfile.write(b"this is not HTTP\r\n\r\n")
                    return
                status, body = reply
                encoded = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def reply(self, path: str, sent: Any) -> Reply:
        if path == "/api/show":
            return self.show.get(sent["model"], HERE)
        if path == "/api/chat":
            answer = {
                "destination": "_triagem",
                "title_slug": "contrato",
                "doc_date": None,
                "confidence": 0.9,
                "reasoning": "made up",
            }
            return self.chat_status, {"message": {"content": json.dumps(answer)}}
        if path == "/api/embed":
            return 200, {"embeddings": [[1.0, 2.0]]}
        return 200, {"models": [{"name": CHAT_MODEL}, {"name": EMBEDDING_MODEL}]}

    @property
    def routes(self) -> list[str]:
        return [path for path, _ in self.received]

    @property
    def asked(self) -> list[Any]:
        """What each question about a model held, in order."""
        return [sent for path, sent in self.received if path == "/api/show"]

    def got_text(self) -> bool:
        return any(TEXT in json.dumps(sent) for _, sent in self.received)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOllama]:
    # The wait before a second attempt is not what these tests are about.
    monkeypatch.setattr("ordo.classify.providers._BACKOFF_SECONDS", 0.0)
    server = FakeOllama()
    yield server
    server.close()


def chat(ollama: FakeOllama) -> None:
    OllamaProvider(model=CHAT_MODEL, host=ollama.host).complete(MESSAGES, schema=SCHEMA)


def embed(ollama: FakeOllama) -> None:
    Embedder(model=CHAT_MODEL, host=ollama.host).embed(TEXT)


CALLS = [pytest.param(chat, "/api/chat", id="chat"), pytest.param(embed, "/api/embed", id="embed")]

Call = Callable[[FakeOllama], None]


class TestBeforeTheFirstText:
    @pytest.mark.parametrize(("call", "route"), CALLS)
    def test_the_question_holds_the_name_of_the_model_and_nothing_else(
        self, ollama: FakeOllama, call: Call, route: str
    ) -> None:
        call(ollama)

        assert ollama.routes == ["/api/show", route]
        assert ollama.asked == [{"model": CHAT_MODEL}]

    @pytest.mark.parametrize("described", [REMOTE_HOST, REMOTE_MODEL, REMOTE_HOST | REMOTE_MODEL])
    @pytest.mark.parametrize(("call", "route"), CALLS)
    def test_a_copied_name_does_not_hide_a_model_that_runs_elsewhere(
        self, ollama: FakeOllama, call: Call, route: str, described: dict[str, Any]
    ) -> None:
        ollama.show[CHAT_MODEL] = (200, described)

        with pytest.raises(CloudModelError, match="runs on Ollama's servers"):
            call(ollama)

        assert ollama.routes == ["/api/show"]

    @pytest.mark.parametrize("nothing", [None, ""])
    def test_a_remote_field_with_nothing_in_it_is_not_a_cloud_model(
        self, ollama: FakeOllama, nothing: str | None
    ) -> None:
        described: dict[str, Any] = {"details": {}, "remote_host": nothing, "remote_model": nothing}
        ollama.show[CHAT_MODEL] = (200, described)

        chat(ollama)

        assert ollama.routes == ["/api/show", "/api/chat"]

    @pytest.mark.parametrize("reply", UNCLEAR)
    @pytest.mark.parametrize(("call", "route"), CALLS)
    def test_without_a_clear_answer_no_text_is_sent(
        self, ollama: FakeOllama, call: Call, route: str, reply: Reply
    ) -> None:
        ollama.show[CHAT_MODEL] = reply

        with pytest.raises(ClassificationError):
            call(ollama)

        assert set(ollama.routes) == {"/api/show"}

    def test_a_name_that_says_it_is_enough(self, ollama: FakeOllama) -> None:
        """The configuration refuses these; objects built by hand do too."""
        with pytest.raises(CloudModelError):
            OllamaProvider(model="x:cloud", host=ollama.host).complete(MESSAGES, schema=SCHEMA)
        with pytest.raises(CloudModelError):
            Embedder(model="x:20b-cloud", host=ollama.host).embed(TEXT)

        assert ollama.received == []


class TestRemembering:
    def test_an_answer_is_asked_for_once(self, ollama: FakeOllama) -> None:
        provider = OllamaProvider(model=CHAT_MODEL, host=ollama.host)
        for _ in range(3):
            provider.complete(MESSAGES, schema=SCHEMA)

        assert ollama.routes == ["/api/show"] + ["/api/chat"] * 3

    def test_a_failed_question_is_asked_again(self, ollama: FakeOllama) -> None:
        """Ollama may only have been starting."""
        provider = OllamaProvider(model=CHAT_MODEL, host=ollama.host)
        ollama.show[CHAT_MODEL] = (404, {})
        with pytest.raises(ProviderError):
            provider.complete(MESSAGES, schema=SCHEMA)

        ollama.show[CHAT_MODEL] = HERE
        provider.complete(MESSAGES, schema=SCHEMA)

        assert ollama.routes == ["/api/show", "/api/show", "/api/chat"]

    def test_one_model_that_runs_here_does_not_clear_another(self, ollama: FakeOllama) -> None:
        check = LocalModelCheck()
        ollama.show["other"] = (200, REMOTE_HOST)

        check.require(host=ollama.host, model=CHAT_MODEL)
        with pytest.raises(CloudModelError):
            check.require(host=ollama.host, model="other")


class TestTheCircuitBreaker:
    def test_a_cloud_model_is_not_an_outage(self, ollama: FakeOllama) -> None:
        """The reason stays the reason: it never turns into "not responding"."""
        ollama.show[CHAT_MODEL] = (200, REMOTE_HOST)
        provider = OllamaProvider(model=CHAT_MODEL, host=ollama.host, breaker=CircuitBreaker(1, 30))

        for _ in range(3):
            with pytest.raises(CloudModelError):
                provider.complete(MESSAGES, schema=SCHEMA)

        assert not provider.breaker.is_open()
        assert ollama.routes == ["/api/show"]

    def test_a_question_that_fails_counts_like_a_chat_that_fails(self, ollama: FakeOllama) -> None:
        ollama.show[CHAT_MODEL] = (404, {})
        provider = OllamaProvider(model=CHAT_MODEL, host=ollama.host, breaker=CircuitBreaker(2, 30))

        for _ in range(5):
            with pytest.raises(ProviderError):
                provider.complete(MESSAGES, schema=SCHEMA)

        assert provider.breaker.is_open()
        assert ollama.routes == ["/api/show"] * 2

    def test_one_file_never_counts_twice(self, ollama: FakeOllama) -> None:
        ollama.chat_status = 404
        provider = OllamaProvider(model=CHAT_MODEL, host=ollama.host, breaker=CircuitBreaker(2, 30))

        with pytest.raises(ProviderError):
            provider.complete(MESSAGES, schema=SCHEMA)

        assert not provider.breaker.is_open()


runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ollama: FakeOllama) -> Path:
    """An initialized home whose configuration uses the fake Ollama."""
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "400")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    invoke("init", "--yes")
    configure(
        root,
        ("enabled = false", "enabled = true"),
        ('host = "http://127.0.0.1:11434"', f'host = "{ollama.host}"'),
        ('model = "qwen2.5:7b"', f'model = "{CHAT_MODEL}"'),
        ('embedding_model = "bge-m3"', f'embedding_model = "{EMBEDDING_MODEL}"'),
    )
    return root


def configure(home: Path, *changes: tuple[str, str]) -> None:
    path = home / ".config" / "ordo" / "config.toml"
    body = path.read_text(encoding="utf-8")
    for before, after in changes:
        assert body.count(before) == 1, before
        body = body.replace(before, after)
    path.write_text(body, encoding="utf-8")


NEIGHBOURS = ("neighbours = false", "neighbours = true")


def invoke(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


def scan(home: Path, files: int = 3) -> None:
    for number in range(files):
        path = home / "Downloads" / f"coisa-{number}.qwerty"
        path.write_text(f"{TEXT}, {number}", encoding="utf-8")
    invoke("scan", str(home / "Downloads"))


class TestAScan:
    def test_a_folder_costs_one_question(self, home: Path, ollama: FakeOllama) -> None:
        scan(home)

        assert ollama.routes == ["/api/show"] + ["/api/chat"] * 3
        assert ollama.got_text()

    def test_each_model_costs_one_question(self, home: Path, ollama: FakeOllama) -> None:
        configure(home, NEIGHBOURS)
        scan(home)

        assert ollama.asked == [{"model": EMBEDDING_MODEL}, {"model": CHAT_MODEL}]
        assert ollama.routes.count("/api/embed") == 3
        assert ollama.routes.count("/api/chat") == 3

    def test_one_model_for_both_is_asked_about_once(self, home: Path, ollama: FakeOllama) -> None:
        both = (f'embedding_model = "{EMBEDDING_MODEL}"', f'embedding_model = "{CHAT_MODEL}"')
        configure(home, NEIGHBOURS, both)
        scan(home)

        assert ollama.asked == [{"model": CHAT_MODEL}]

    def test_a_model_that_runs_elsewhere_gets_no_text(self, home: Path, ollama: FakeOllama) -> None:
        ollama.show[CHAT_MODEL] = (200, REMOTE_HOST)
        scan(home)

        assert ollama.routes == ["/api/show"]
        for operation in ("1", "2", "3"):
            explained = invoke("explain", operation)
            assert "_triagem" in explained
            assert "runs on Ollama's servers" in explained

    def test_an_embedding_model_that_runs_elsewhere_gets_no_text(
        self, home: Path, ollama: FakeOllama
    ) -> None:
        """And the classifier is not asked instead: the person has to know."""
        configure(home, NEIGHBOURS)
        ollama.show[EMBEDDING_MODEL] = (200, REMOTE_HOST)
        scan(home)

        assert ollama.routes == ["/api/show"]
        explained = invoke("explain", "1")
        assert "_triagem" in explained
        assert f"{EMBEDDING_MODEL} runs on Ollama's servers" in explained

    @pytest.mark.parametrize("reply", UNCLEAR)
    def test_without_a_clear_answer_no_text_is_sent(
        self, home: Path, ollama: FakeOllama, reply: Reply
    ) -> None:
        configure(home, NEIGHBOURS)
        ollama.show = {CHAT_MODEL: reply, EMBEDDING_MODEL: reply}
        scan(home)

        assert set(ollama.routes) == {"/api/show"}
        assert "_triagem" in invoke("explain", "1")

    def test_an_unclear_embedding_model_is_only_skipped(
        self, home: Path, ollama: FakeOllama
    ) -> None:
        configure(home, NEIGHBOURS)
        ollama.show[EMBEDDING_MODEL] = (404, {})
        scan(home, files=1)

        assert ollama.routes == ["/api/show", "/api/show", "/api/chat"]

    def test_the_reason_is_not_remembered_for_the_file(
        self, home: Path, ollama: FakeOllama
    ) -> None:
        ollama.show[CHAT_MODEL] = (200, REMOTE_HOST)
        scan(home, files=1)
        ollama.show[CHAT_MODEL] = HERE
        ollama.received.clear()

        scan(home, files=1)

        assert ollama.routes == ["/api/show", "/api/chat"]


class TestDoctor:
    def test_a_model_that_runs_here_is_ready(self, home: Path, ollama: FakeOllama) -> None:
        configure(home, NEIGHBOURS)
        output = invoke("doctor")

        assert "reachable, and the model is pulled" in output
        assert f"{EMBEDDING_MODEL} on this machine" in output
        assert "/api/chat" not in ollama.routes
        assert "/api/embed" not in ollama.routes

    @pytest.mark.parametrize(
        ("reply", "reason"),
        [((200, REMOTE_HOST), "runs on Ollama's servers"), ((500, {}), "answered 500")],
    )
    def test_a_model_that_would_get_no_text_is_not_ready(
        self, home: Path, ollama: FakeOllama, reply: Reply, reason: str
    ) -> None:
        ollama.show[CHAT_MODEL] = reply
        output = invoke("doctor")

        assert "the model is pulled" not in output
        assert reason in output

    def test_so_is_the_embedding_model(self, home: Path, ollama: FakeOllama) -> None:
        configure(home, NEIGHBOURS)
        ollama.show[EMBEDDING_MODEL] = (200, REMOTE_HOST)
        output = invoke("doctor")

        assert f"{EMBEDDING_MODEL} runs on Ollama's servers" in output
        assert f"{EMBEDDING_MODEL} on this machine" not in output
        assert "what neither a rule nor the words in a file settle goes to triage" in output

    def test_an_unclear_embedding_model_does_not_promise_triage(
        self, home: Path, ollama: FakeOllama
    ) -> None:
        """The classifier is still asked, so files can still be placed."""
        configure(home, NEIGHBOURS)
        ollama.show[EMBEDDING_MODEL] = (404, {})
        output = invoke("doctor")

        assert "answered 404" in output
        assert "goes to triage" not in output

    def test_nothing_is_asked_while_classification_is_off(
        self, home: Path, ollama: FakeOllama
    ) -> None:
        configure(home, NEIGHBOURS, ("enabled = true", "enabled = false"))
        invoke("doctor")

        assert ollama.received == []
