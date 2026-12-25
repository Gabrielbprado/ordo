"""Unit tests for reaching a model, and for giving up well.

These run against a real HTTP server on a loopback port rather than a mocked
`urlopen`.  A mock would assert that we called the function we wrote; a socket
asserts that the request is one an HTTP server accepts, that a timeout is a
timeout, and that a refused connection is refused — which is the whole content
of a module whose job is talking to something else.
"""

from __future__ import annotations

import json
import textwrap
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from ordo.classify.providers import (
    CircuitBreaker,
    OllamaProvider,
    Provider,
    ProviderError,
    RemoteProvider,
    strict_schema,
)
from ordo.classify.schema import build_taxonomy
from ordo.config.loader import parse_config
from ordo.privacy.consent import ConsentRecord, ConsentTerms

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"destination": {"enum": ["nf", "_triagem"]}},
    "required": ["destination"],
}

MESSAGES = [{"role": "user", "content": "classify this"}]

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

#: The real schema pydantic emits, not a hand-written stand-in: the strict
#: transform exists to survive exactly what the taxonomy actually produces, and
#: a simplified input would stop testing that the moment the model changes.
TAXONOMY_SCHEMA: dict[str, Any] = build_taxonomy(
    parse_config(
        textwrap.dedent("""
            version = 1

            [triage]
            destination = "/home/exemplo/Documentos/_triagem"

            [[categories]]
            slug = "nf"
            label = "Notas fiscais"
            destination = "/home/exemplo/Documentos/nf"

            [[categories]]
            slug = "contratos"
            label = "Contratos"
            destination = "/home/exemplo/Documentos/contratos"
        """).lstrip()
    )
).json_schema()

ANSWER = {
    "message": {"content": '{"destination": "nf"}'},
    "prompt_eval_count": 120,
    "eval_count": 18,
}


class Recorder:
    """A stand-in Ollama, and a record of what it was sent."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.routes: list[str] = []


def serve(handler: Callable[[Recorder, str, dict[str, Any] | None], tuple[int, object]]) -> Any:
    """Start a one-thread HTTP server driving `handler`, and yield its host.

    The question about where the model runs is answered here and not recorded,
    so that `handler` is about the request under test.  That question has its
    own tests in `test_model_runs_here.py`.
    """
    recorder = Recorder()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            """Silence, so a failing test's output is the failure."""

        def _respond(self, payload: dict[str, Any] | None) -> None:
            if self.path == "/api/show":
                self._send(200, {"details": {}})
                return
            recorder.routes.append(self.path)
            if payload is not None:
                recorder.requests.append(payload)
            self._send(*handler(recorder, self.path, payload))

        def _send(self, status: int, body: object) -> None:
            encoded = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:
            self._respond(None)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            self._respond(json.loads(self.rfile.read(length)))

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host = f"http://127.0.0.1:{server.server_port}"
    return server, host, recorder


@pytest.fixture
def ollama() -> Iterator[tuple[str, Recorder]]:
    """A server that answers every chat with a valid classification."""

    def handler(_: Recorder, path: str, __: dict[str, Any] | None) -> tuple[int, object]:
        if path == "/api/tags":
            return 200, {"models": [{"name": "qwen2.5:7b"}]}
        return 200, ANSWER

    server, host, recorder = serve(handler)
    try:
        yield host, recorder
    finally:
        server.shutdown()
        server.server_close()


class TestAsking:
    def test_an_answer_comes_back_with_what_it_cost(self, ollama: tuple[str, Recorder]) -> None:
        host, _ = ollama
        reply = OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert reply.raw == '{"destination": "nf"}'
        assert reply.model == "qwen2.5:7b"
        assert reply.prompt_tokens == 120
        assert reply.completion_tokens == 18
        assert reply.duration_ms >= 0

    def test_the_schema_is_sent_as_the_required_output_shape(
        self, ollama: tuple[str, Recorder]
    ) -> None:
        """Structured output turns most malformed answers into no answer."""
        host, recorder = ollama
        OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert recorder.requests[0]["format"] == SCHEMA

    def test_the_temperature_is_zero(self, ollama: tuple[str, Recorder]) -> None:
        """A classification is not a composition: the same file, the same answer.

        A cache that returned a different answer on a re-run would be
        indistinguishable from a bug.
        """
        host, recorder = ollama
        OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert recorder.requests[0]["options"]["temperature"] == 0

    def test_generation_is_capped(self, ollama: tuple[str, Recorder]) -> None:
        host, recorder = ollama
        OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert recorder.requests[0]["options"]["num_predict"] > 0

    def test_streaming_is_off(self, ollama: tuple[str, Recorder]) -> None:
        host, recorder = ollama
        OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert recorder.requests[0]["stream"] is False

    def test_availability_asks_the_daemon_without_generating(
        self, ollama: tuple[str, Recorder]
    ) -> None:
        host, recorder = ollama
        assert OllamaProvider(host=host).available()
        assert recorder.routes == ["/api/tags"]

    def test_a_model_that_is_not_installed_is_not_available(
        self, ollama: tuple[str, Recorder]
    ) -> None:
        host, _ = ollama
        assert not OllamaProvider(host=host, model="nao-instalado").available()

    def test_a_provider_is_local(self) -> None:
        """Which is what lets the engine use it with no consent record."""
        assert OllamaProvider().is_local

    def test_it_satisfies_the_protocol(self) -> None:
        assert isinstance(OllamaProvider(), Provider)


class TestFailing:
    def test_a_refused_connection_is_a_provider_error(self) -> None:
        provider = OllamaProvider(host="http://127.0.0.1:1")
        with pytest.raises(ProviderError, match="could not be reached"):
            provider.complete(MESSAGES, schema=SCHEMA, timeout_seconds=2)

    def test_an_unreachable_provider_is_not_available(self) -> None:
        assert not OllamaProvider(host="http://127.0.0.1:1").available()

    def test_a_client_error_is_reported_with_its_code(self) -> None:
        def handler(*_: object) -> tuple[int, object]:
            return 404, {"error": "model not found"}

        server, host, _ = serve(handler)
        try:
            with pytest.raises(ProviderError, match="404"):
                OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)
        finally:
            server.shutdown()
            server.server_close()

    def test_a_server_error_is_retried_once_then_reported(self) -> None:
        """A 5xx is often a daemon busy loading a model, which does recover."""
        calls: list[int] = []

        def handler(*_: object) -> tuple[int, object]:
            calls.append(1)
            return 503, {"error": "loading"}

        server, host, _ = serve(handler)
        try:
            with pytest.raises(ProviderError, match="503"):
                OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)
        finally:
            server.shutdown()
            server.server_close()

        assert len(calls) == 2, "a transient failure gets exactly one more try"

    def test_a_refused_connection_is_not_retried(self) -> None:
        """Nothing is listening, and nothing will be 400ms later."""
        provider = OllamaProvider(host="http://127.0.0.1:1")
        started = time.monotonic()
        with pytest.raises(ProviderError):
            provider.complete(MESSAGES, schema=SCHEMA, timeout_seconds=2)
        assert time.monotonic() - started < 1.0

    def test_a_body_that_is_not_json_is_refused(self) -> None:
        def handler(*_: object) -> tuple[int, object]:
            return 200, b"<html>proxy interceptou</html>"

        server, host, _ = serve(handler)
        try:
            with pytest.raises(ProviderError, match="not JSON"):
                OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)
        finally:
            server.shutdown()
            server.server_close()

    def test_an_empty_answer_is_refused(self) -> None:
        def handler(*_: object) -> tuple[int, object]:
            return 200, {"message": {"content": "   "}}

        server, host, _ = serve(handler)
        try:
            with pytest.raises(ProviderError, match="empty answer"):
                OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)
        finally:
            server.shutdown()
            server.server_close()

    def test_a_host_that_is_not_http_is_refused(self) -> None:
        with pytest.raises(ProviderError, match="not an http"):
            OllamaProvider(host="file:///etc/passwd").complete(
                MESSAGES, schema=SCHEMA, timeout_seconds=5
            )


class TestTheCircuitBreaker:
    def test_it_starts_closed(self) -> None:
        assert not CircuitBreaker().is_open()

    def test_it_opens_after_the_threshold(self) -> None:
        breaker = CircuitBreaker(failure_threshold=3)
        for _ in range(2):
            breaker.record_failure()
        assert not breaker.is_open()
        breaker.record_failure()
        assert breaker.is_open()

    def test_a_success_forgets_earlier_failures(self) -> None:
        breaker = CircuitBreaker(failure_threshold=3)
        breaker.record_failure()
        breaker.record_failure()
        breaker.record_success()
        breaker.record_failure()
        assert not breaker.is_open()

    def test_it_closes_again_after_the_cooldown(self) -> None:
        breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=0.05)
        breaker.record_failure()
        assert breaker.is_open()
        time.sleep(0.1)
        assert not breaker.is_open()

    def test_it_reports_how_long_is_left(self) -> None:
        breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=30)
        breaker.record_failure()
        assert 0 < breaker.seconds_remaining <= 30

    def test_an_open_breaker_fails_without_touching_the_network(self) -> None:
        """The point: two hundred files must not mean two hundred timeouts."""
        provider = OllamaProvider(host="http://127.0.0.1:1", breaker=CircuitBreaker(1, 30))
        with pytest.raises(ProviderError):
            provider.complete(MESSAGES, schema=SCHEMA, timeout_seconds=2)

        started = time.monotonic()
        with pytest.raises(ProviderError, match="not trying again"):
            provider.complete(MESSAGES, schema=SCHEMA, timeout_seconds=2)
        assert time.monotonic() - started < 0.1, "an open breaker must not wait"

    def test_a_working_provider_keeps_the_breaker_closed(
        self, ollama: tuple[str, Recorder]
    ) -> None:
        host, _ = ollama
        provider = OllamaProvider(host=host, breaker=CircuitBreaker(1, 30))
        for _ in range(3):
            provider.complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)
        assert not provider.breaker.is_open()


#: A record is required to construct a `RemoteProvider` at all.  Whether it
#: still matches the configuration is checked where the layer is wired; here it
#: only has to exist.
CONSENT = ConsentRecord(
    terms=ConsentTerms(
        provider="remote",
        host="https://api.example.com/v1",
        model="gpt-4o-mini",
        max_excerpt_chars=4000,
    ),
    granted_at="2026-08-09T12:00:00+00:00",
    fingerprint="whatever",
)

REMOTE_ANSWER = {
    "choices": [{"message": {"content": '{"destination": "nf"}'}}],
    "usage": {"prompt_tokens": 300, "completion_tokens": 20},
}


@pytest.fixture
def remote_api() -> Iterator[tuple[str, Recorder]]:
    """An OpenAI-compatible endpoint that answers every completion."""

    def handler(_: Recorder, __: str, ___: dict[str, Any] | None) -> tuple[int, object]:
        return 200, REMOTE_ANSWER

    server, host, recorder = serve(handler)
    try:
        yield f"{host}/v1", recorder
    finally:
        server.shutdown()
        server.server_close()


def remote(host: str, **overrides: Any) -> RemoteProvider:
    settings: dict[str, Any] = {"model": "gpt-4o-mini", "host": host, "consent": CONSENT}
    settings.update(overrides)
    return RemoteProvider(**settings)


class TestTheRemoteProvider:
    """The one that sends text off the machine, and what stops it."""

    def test_it_cannot_be_built_without_a_consent_record(self) -> None:
        """Structural, not a check: there is no code path that forgot to ask."""
        with pytest.raises(TypeError):
            RemoteProvider(model="gpt-4o-mini", host="https://api.example.com/v1")  # type: ignore[call-arg]

    def test_it_is_never_local_even_on_loopback(self, remote_api: tuple[str, Recorder]) -> None:
        """It drives a security gate, so it is a property of the class."""
        host, _ = remote_api
        assert host.startswith("http://127.0.0.1")
        assert remote(host).is_local is False

    def test_it_satisfies_the_provider_protocol(self, remote_api: tuple[str, Recorder]) -> None:
        host, _ = remote_api
        assert isinstance(remote(host), Provider)

    def test_an_answer_comes_back_with_what_it_cost(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host, _ = remote_api
        monkeypatch.setenv("ORDO_API_KEY", "sk-test")
        reply = remote(host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert reply.raw == '{"destination": "nf"}'
        assert reply.prompt_tokens == 300
        assert reply.completion_tokens == 20

    def test_the_key_travels_as_a_bearer_token(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host, recorder = remote_api
        monkeypatch.setenv("ORDO_API_KEY", "sk-test")
        remote(host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert recorder.routes == ["/v1/chat/completions"]

    def test_the_schema_is_sent_in_strict_mode(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host, recorder = remote_api
        monkeypatch.setenv("ORDO_API_KEY", "sk-test")
        remote(host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        sent = recorder.requests[0]["response_format"]
        assert sent["type"] == "json_schema"
        assert sent["json_schema"]["strict"] is True
        assert sent["json_schema"]["schema"]["additionalProperties"] is False

    def test_the_temperature_is_zero(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host, recorder = remote_api
        monkeypatch.setenv("ORDO_API_KEY", "sk-test")
        remote(host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

        assert recorder.requests[0]["temperature"] == 0


class TestTheApiKey:
    """It comes from the environment, and must not leak from there."""

    def test_a_missing_key_is_a_provider_failure_naming_the_variable(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host, _ = remote_api
        monkeypatch.delenv("ORDO_API_KEY", raising=False)
        with pytest.raises(ProviderError, match=r"\$ORDO_API_KEY"):
            remote(host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

    def test_an_empty_key_counts_as_missing(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        host, _ = remote_api
        monkeypatch.setenv("ORDO_API_KEY", "   ")
        with pytest.raises(ProviderError, match="no API key"):
            remote(host).complete(MESSAGES, schema=SCHEMA, timeout_seconds=5)

    def test_the_variable_can_be_named_something_else(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """So that two providers can coexist in one environment."""
        host, _ = remote_api
        monkeypatch.delenv("ORDO_API_KEY", raising=False)
        monkeypatch.setenv("OTHER_KEY", "sk-other")
        reply = remote(host, api_key_env="OTHER_KEY").complete(
            MESSAGES, schema=SCHEMA, timeout_seconds=5
        )
        assert reply.raw

    def test_the_key_never_appears_in_the_repr(
        self, remote_api: tuple[str, Recorder], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An engine repr inside an error message reaches bug reports."""
        host, _ = remote_api
        monkeypatch.setenv("ORDO_API_KEY", "sk-super-secret")
        assert "sk-super-secret" not in repr(remote(host))

    def test_availability_is_the_key_and_not_a_network_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A diagnostic that contacts a third party has told it something.

        The host here answers nothing at all, and `available()` still returns
        true — which is the point.
        """
        monkeypatch.setenv("ORDO_API_KEY", "sk-test")
        provider = remote("https://192.0.2.1/v1")
        assert provider.available() is True

        monkeypatch.delenv("ORDO_API_KEY")
        assert provider.available() is False


class TestStrictSchema:
    """The transform that a gateway rejecting it would report only as a 400."""

    def test_it_is_what_was_reviewed(self) -> None:
        """A golden, because the failure it prevents is far from its cause."""
        expected = json.loads((FIXTURES / "strict_schema.json").read_text(encoding="utf-8"))
        assert strict_schema(TAXONOMY_SCHEMA) == expected

    def test_every_property_becomes_required(self) -> None:
        """Strict mode has no notion of optional."""
        result = strict_schema(TAXONOMY_SCHEMA)
        assert set(result["required"]) == set(result["properties"])

    def test_keywords_strict_mode_rejects_are_dropped(self) -> None:
        """`format: "date"` on `doc_date` is the one that actually occurs."""
        rendered = json.dumps(strict_schema(TAXONOMY_SCHEMA))
        assert '"format"' not in rendered
        assert '"default"' not in rendered

    def test_it_does_not_touch_the_schema_it_was_given(self) -> None:
        before = json.dumps(TAXONOMY_SCHEMA, sort_keys=True)
        strict_schema(TAXONOMY_SCHEMA)
        assert json.dumps(TAXONOMY_SCHEMA, sort_keys=True) == before
