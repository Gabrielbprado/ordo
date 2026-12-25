"""Which server a request reaches: the one configured, and no other.

Every server here is real and on a loopback port, and so is the proxy, because
the question is who receives the excerpt rather than which function was called.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from ordo.classify.embed import Embedder
from ordo.classify.providers import OllamaProvider, ProviderError, RemoteProvider
from ordo.errors import ClassificationError
from ordo.privacy.consent import ConsentRecord, ConsentTerms

EXCERPT = "Contrato de Ana Exemplo"
API_KEY = "sk-made-up-key"
LOCATION_SECRET = "made-up-token"

MESSAGES = [{"role": "user", "content": EXCERPT}]
SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}

#: One body that satisfies every route, so that a request reaching the wrong
#: server succeeds there and the test fails on who received it.
ANSWER = {
    "message": {"content": "{}"},
    "choices": [{"message": {"content": "{}"}}],
    "embeddings": [[1.0, 2.0]],
    "models": [{"name": "qwen2.5:7b"}],
    "details": {},
}

#: Asked before the first text: where the model runs.
SHOW = "/api/show"

PROXY_VARIABLES = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


class Server:
    """A loopback server that keeps the request line of everything it is sent.

    `status` and `location` are for the routes in `on`, or for all of them.
    """

    def __init__(
        self, *, status: int = 200, location: str | None = None, on: str | None = None
    ) -> None:
        self.received: list[str] = []
        received = self.received

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                """Silence, so a failing test's output is the failure."""

            def _answer(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                received.append(f"{self.command} {self.path}")
                body = json.dumps(ANSWER).encode()
                applies = on is None or self.path == on
                self.send_response(status if applies else 200)
                if location is not None and applies:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._answer()

            def do_POST(self) -> None:
                self._answer()

            def do_CONNECT(self) -> None:
                received.append(f"{self.command} {self.path}")
                self.send_error(502)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self.host = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


StartServer = Callable[..., Server]


@pytest.fixture
def start() -> Iterator[StartServer]:
    with ExitStack() as stack:

        def start_one(**options: Any) -> Server:
            server = Server(**options)
            stack.callback(server.close)
            return server

        yield start_one


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No proxy settings from outside, and none remembered from another test.

    `urllib.request.urlopen` keeps its first opener, with the proxies of that
    moment, for the life of the process.  Forgetting it is what lets these
    tests notice a return to `urlopen`.
    """
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    # Set by a CGI server, it makes `urllib` ignore HTTP_PROXY.
    monkeypatch.delenv("REQUEST_METHOD", raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setenv("ORDO_API_KEY", API_KEY)


def remote(host: str) -> RemoteProvider:
    terms = ConsentTerms(provider="remote", host=host, model="made-up", max_excerpt_chars=4000)
    return RemoteProvider(
        model="made-up",
        host=host,
        consent=ConsentRecord(
            terms=terms, granted_at="2026-08-09T12:00:00+00:00", fingerprint="whatever"
        ),
        api_key_env="ORDO_API_KEY",
    )


def chat(host: str) -> None:
    OllamaProvider(host=host).complete(MESSAGES, schema=SCHEMA)


def remote_chat(host: str) -> None:
    remote(host).complete(MESSAGES, schema=SCHEMA)


def embed(host: str) -> None:
    Embedder(host=host).embed(EXCERPT)


CALLS = [
    pytest.param(chat, [SHOW, "/api/chat"], id="chat"),
    pytest.param(embed, [SHOW, "/api/embed"], id="embed"),
    pytest.param(remote_chat, ["/chat/completions"], id="remote"),
]

Call = Callable[[str], None]


@pytest.mark.parametrize("no_proxy", [None, "localhost", "127.0.0.0/8"])
@pytest.mark.parametrize("variable", ["http_proxy", "HTTP_PROXY"])
@pytest.mark.parametrize(("call", "routes"), CALLS)
def test_a_model_on_this_machine_is_never_reached_through_a_proxy(
    *,
    call: Call,
    routes: list[str],
    variable: str,
    no_proxy: str | None,
    start: StartServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, proxy = start(), start()
    monkeypatch.setenv(variable, proxy.host)
    if no_proxy is not None:
        monkeypatch.setenv("no_proxy", no_proxy)

    call(model.host)

    assert proxy.received == []
    assert model.received == [f"POST {route}" for route in routes]


@pytest.mark.parametrize(("call", "routes"), CALLS)
def test_this_machine_by_name_is_this_machine_too(
    call: Call, routes: list[str], start: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, proxy = start(), start()
    monkeypatch.setenv("http_proxy", proxy.host)

    call(f"http://localhost:{model.port}")

    assert proxy.received == []
    assert model.received == [f"POST {route}" for route in routes]


def test_asking_whether_the_model_is_there_skips_the_proxy(
    start: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, proxy = start(), start()
    monkeypatch.setenv("http_proxy", proxy.host)

    assert OllamaProvider(host=model.host).available()

    assert proxy.received == []
    assert model.received == ["GET /api/tags"]


@pytest.mark.parametrize("variable", ["http_proxy", "HTTP_PROXY"])
def test_a_remote_provider_elsewhere_still_uses_the_proxy(
    variable: str, start: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    proxy = start()
    monkeypatch.setenv(variable, proxy.host)

    remote_chat("http://model.invalid/v1")

    assert proxy.received == ["POST http://model.invalid/v1/chat/completions"]


@pytest.mark.parametrize("variable", ["https_proxy", "HTTPS_PROXY"])
def test_a_remote_provider_over_https_asks_the_proxy_for_a_tunnel(
    variable: str, start: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    proxy = start()
    monkeypatch.setenv(variable, proxy.host)

    with pytest.raises(ProviderError):
        remote_chat("https://model.invalid/v1")

    assert proxy.received == ["CONNECT model.invalid:443"]


def test_a_proxy_set_after_the_first_request_is_used(
    start: StartServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proxies of the first call are not the proxies of the process."""
    model, proxy = start(), start()
    remote_chat(model.host)
    monkeypatch.setenv("http_proxy", proxy.host)

    remote_chat("http://model.invalid/v1")

    assert proxy.received == ["POST http://model.invalid/v1/chat/completions"]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(("call", "routes"), CALLS)
def test_a_redirect_is_reported_and_not_followed(
    call: Call, routes: list[str], status: int, start: StartServer
) -> None:
    second = start()
    first = start(
        status=status, location=f"{second.host}/login?token={LOCATION_SECRET}", on=routes[-1]
    )

    with pytest.raises(ClassificationError) as failure:
        call(first.host)

    assert second.received == []
    expected = [f"POST {route}" for route in routes]
    assert first.received == expected, "a redirect is not worth a second attempt"
    message = str(failure.value)
    assert str(status) in message
    assert "redirect" in message
    assert "`host`" in message
    assert API_KEY not in message
    assert LOCATION_SECRET not in message
    assert str(second.port) not in message


@pytest.mark.parametrize(("call", "routes"), CALLS)
def test_a_redirect_that_is_not_a_web_address_is_not_quoted(
    call: Call, routes: list[str], start: StartServer
) -> None:
    server = start(status=302, location=f"file:///{LOCATION_SECRET}", on=routes[-1])

    with pytest.raises(ClassificationError) as failure:
        call(server.host)

    assert server.received == [f"POST {route}" for route in routes]
    assert "redirect" in str(failure.value)
    assert LOCATION_SECRET not in str(failure.value)


@pytest.mark.parametrize("call", [chat, embed])
def test_a_redirected_question_about_the_model_sends_no_text(
    call: Call, start: StartServer
) -> None:
    second = start()
    first = start(status=302, location=f"{second.host}{SHOW}", on=SHOW)

    with pytest.raises(ClassificationError, match="redirect"):
        call(first.host)

    assert second.received == []
    assert first.received == [f"POST {SHOW}"]


def test_a_redirected_availability_check_is_a_no(start: StartServer) -> None:
    second = start()
    first = start(status=302, location=f"{second.host}/api/tags")

    assert not OllamaProvider(host=first.host).available()

    assert second.received == []
