"""Talking to a model, and giving up well when that does not work.

There is no client library here, and that is a decision rather than an
omission.  ordo's runtime dependencies are three pure-Python packages, and it
wants to stay something a distribution can package without argument.  The
Ollama chat API is one JSON POST; reaching it through `urllib` costs about a
hundred lines and no transitive closure at all, where the usual client pulls in
an HTTP stack, a tokenizer and a vendor SDK to make the same request.

There are two providers now, and they share their transport and nothing else.
`OllamaProvider` and `RemoteProvider` differ in route, authentication, the
field that carries the schema, the shape of the reply and the names of the
token counts — that is, in everything except one JSON POST — so the POST is a
free function and each class builds its own request.

They are not related by inheritance, and that is a security decision rather
than a stylistic one.  `is_local` is what the consent gate reads, and a
subclass that inherits the wrong one is a silent egress.  Keeping it a constant
on each class makes that mistake impossible to make.

Two behaviours are worth reading before the code.

**A provider that is down must stop being asked.**  Without that, organizing a
folder of two hundred files means two hundred connection timeouts, and a run
that should fail in seconds takes an hour.  The circuit breaker below opens
after a few consecutive failures and stays open for a cool-off, during which
every call fails immediately.  Failing fast is the feature.

**Every failure is the same failure.**  A refused connection, a timeout, a
model that is not installed, a malformed body: all of them raise
`ProviderError`, because the engine's response to each is identical — record
why, and send the file to triage.  Distinguishing them would be information
with nowhere to go.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ordo.classify.transport import RedirectedError, open_request
from ordo.config.models import is_cloud_model
from ordo.errors import ClassificationError
from ordo.privacy.consent import ConsentRecord

__all__ = [
    "CircuitBreaker",
    "CloudModelError",
    "LocalModelCheck",
    "OllamaProvider",
    "Provider",
    "ProviderError",
    "ProviderReply",
    "RemoteProvider",
    "strict_schema",
]

#: Long enough for a cold model load, which is the first call after a boot and
#: takes the better part of a minute for a several-gigabyte model.  A tighter
#: default would fail exactly once per session, on the call the user is most
#: likely to be watching, and look like a broken feature rather than a slow one.
DEFAULT_TIMEOUT_SECONDS = 120.0

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:7b"

#: Consecutive failures before the breaker opens.  Two is too eager — a single
#: slow model load followed by one timeout would trip it — and ten is long
#: enough to be indistinguishable from no breaker at all on a small folder.
DEFAULT_FAILURE_THRESHOLD = 3

#: How long the breaker stays open.  Long enough that a scan of a large folder
#: does not keep retrying a provider that is plainly not there, short enough
#: that the next command a person types gets a fresh attempt.
DEFAULT_COOLDOWN_SECONDS = 60.0

#: Retries *within* one classification, for the errors worth retrying at all.
#: A refused connection is not one of them: nothing changes in 400ms.
_TRANSIENT_ATTEMPTS = 2
_BACKOFF_SECONDS = 0.4
_SERVER_ERROR = 500

#: A model asked to fill a small JSON object needs very few tokens, and a cap
#: is what stops a confused model from generating until the timeout.
DEFAULT_MAX_TOKENS = 512

#: Asking Ollama about a model reads a few small files and loads no weights, so
#: this can be much shorter than the budget for an answer.
_CHECK_TIMEOUT_SECONDS = 10.0

#: The environment variable a remote provider reads its key from, unless the
#: configuration names another.  The key is never in the configuration itself.
DEFAULT_API_KEY_ENV = "ORDO_API_KEY"

#: Schema keywords OpenAI's strict mode rejects but pydantic emits anyway.
#: `format: "date"` on `doc_date` is the one that actually occurs.
_STRICT_DROPS = frozenset({"format", "default"})


class ProviderError(ClassificationError):
    """A provider could not be reached, or did not answer usefully.

    A subclass of `ClassificationError` because that is what it is from the
    engine's point of view: one more reason a file ends up in triage.
    """


class CloudModelError(ProviderError):
    """The model runs on Ollama's servers, so nothing may be sent to it.

    Separate from the other failures because it is not an outage: the breaker
    does not count it, and the resemblance layer does not step over it.
    """

    def __init__(self, model: str) -> None:
        super().__init__(
            f"{model} runs on Ollama's servers, not on this machine, so nothing was "
            "sent; choose a model that runs here"
        )


class _TransientProviderError(ProviderError):
    """A failure that trying again could plausibly fix.

    A subclass rather than a flag on the message, so that the retry decision is
    made where the failure is understood — at the `except` that raised it —
    rather than by inspecting an attribute somewhere else.  Callers outside
    this module never see the difference, and should not: by the time the error
    escapes, retrying is over.
    """


@dataclass(frozen=True, slots=True)
class ProviderReply:
    """One answer, and what it cost.

    `raw` is the model's text before any parsing.  It is kept because the
    engine has to be able to say *what* was rejected when a retry also fails,
    and a rejection message with no sight of the answer is not diagnosable.
    """

    raw: str
    model: str
    duration_ms: int
    #: Reported by the provider when it knows.  Zero rather than `None` when it
    #: does not, since the only consumer is a running total.
    prompt_tokens: int = 0
    completion_tokens: int = 0


@runtime_checkable
class Provider(Protocol):
    """Something that can be asked to fill in a JSON schema."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    #: Whether an excerpt handed to this provider leaves the machine.  The
    #: engine will refuse a remote provider until consent and redaction exist,
    #: and this is the flag that distinction is made on.
    @property
    def is_local(self) -> bool: ...

    def available(self) -> bool: ...

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        schema: dict[str, Any],
        timeout_seconds: float,
    ) -> ProviderReply: ...


@dataclass(slots=True)
class CircuitBreaker:
    """Stop asking a provider that has stopped answering.

    Mutable on purpose, like `LocalModelCheck` and nothing else in this package:
    it is a record of what just happened, which is inherently not a value.
    """

    failure_threshold: int = DEFAULT_FAILURE_THRESHOLD
    cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS
    _failures: int = field(default=0, init=False)
    _opened_at: float | None = field(default=None, init=False)

    def is_open(self) -> bool:
        """Whether calls should fail immediately rather than be attempted."""
        if self._opened_at is None:
            return False
        if time.monotonic() - self._opened_at >= self.cooldown_seconds:
            # The cool-off elapsed.  Reset rather than half-open: the next call
            # is a real attempt, and if it fails the breaker simply opens
            # again.  A half-open state would be more state for no gain here,
            # since a single classification is cheap to lose.
            self._failures = 0
            self._opened_at = None
            return False
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._opened_at = time.monotonic()

    @property
    def seconds_remaining(self) -> float:
        if self._opened_at is None:
            return 0.0
        return max(0.0, self.cooldown_seconds - (time.monotonic() - self._opened_at))


@dataclass(slots=True)
class LocalModelCheck:
    """Ask Ollama whether a model runs here, before any text is sent to it.

    A loopback address is not enough.  Ollama also lists models that run on its
    own servers, answers for them on the same socket and passes the text on.
    The name often says so, but a copied model can have any name, and then only
    Ollama knows.  The question holds the name of the model and nothing else.

    Each answer is kept for as long as this object lives, which is one command,
    so a folder of two hundred files costs one question for each model.  A
    question that failed is not an answer: nothing is sent, and the next file
    asks again.
    """

    #: By host and model: whether the model runs on this machine.
    _runs_here: dict[tuple[str, str], bool] = field(default_factory=dict, init=False)

    def require(
        self, *, host: str, model: str, timeout_seconds: float = _CHECK_TIMEOUT_SECONDS
    ) -> None:
        """Return only when Ollama has said that `model` runs on this machine.

        Raises `CloudModelError` when it does not, and `ProviderError` when
        Ollama did not say.  The caller sends nothing in either case.
        """
        key = (host, model)
        if key not in self._runs_here:
            self._runs_here[key] = not is_cloud_model(model) and self._ask(
                host=host, model=model, timeout_seconds=timeout_seconds
            )
        if not self._runs_here[key]:
            raise CloudModelError(model)

    @staticmethod
    def _ask(*, host: str, model: str, timeout_seconds: float) -> bool:
        body = _attempt_json(
            name="ollama",
            host=host,
            route="/api/show",
            payload={"model": model},
            timeout_seconds=timeout_seconds,
        )
        # Every description of a model has this object.  Without it the reply is
        # something else, and the missing remote fields prove nothing.
        if not isinstance(body.get("details"), dict):
            msg = f"ollama did not say where {model} runs, so nothing was sent"
            raise ProviderError(msg)
        return all(body.get(key) in (None, "") for key in ("remote_host", "remote_model"))


@dataclass(slots=True)
class OllamaProvider:
    """A local model, reached over Ollama's HTTP API.

    Local in the sense that matters: the excerpt goes to a socket on this
    machine and no further.  That is what lets the engine use it without the
    consent record a remote provider will require, and `locality` is what holds
    Ollama to the second half of it.
    """

    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    locality: LocalModelCheck = field(default_factory=LocalModelCheck)

    @property
    def name(self) -> str:
        return "ollama"

    @property
    def is_local(self) -> bool:
        return True

    def available(self) -> bool:
        """Whether the daemon is up and has the model, without generating.

        Used by `ordo doctor` and by the engine's first call.  A short timeout
        on purpose: this question is "is anything listening", and waiting two
        minutes to be told "no" helps nobody.
        """
        try:
            body = _request_json(
                name=self.name,
                host=self.host,
                route="/api/tags",
                payload=None,
                timeout_seconds=2.0,
            )
        except ProviderError:
            return False
        names = {entry.get("name", "") for entry in body.get("models", [])}
        return self.model in names or any(n.split(":")[0] == self.model for n in names)

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        schema: dict[str, Any],
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> ProviderReply:
        """Ask for one answer shaped like `schema`.

        `format` is Ollama's structured-output mode: the schema is enforced
        during generation, which turns most malformed answers into no answer at
        all.  The engine validates again on the way back regardless — a
        provider whose enforcement has a gap must still fail closed.
        """
        if self.breaker.is_open():
            msg = (
                f"{self.name} is not responding; not trying again for "
                f"{self.breaker.seconds_remaining:.0f}s"
            )
            raise ProviderError(msg)

        payload = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
            "format": schema,
            "options": {
                # Zero temperature because this is a classification, not a
                # composition: the same document should get the same answer,
                # and a cache that returns a different one on a re-run would be
                # indistinguishable from a bug.
                "temperature": 0,
                "num_predict": DEFAULT_MAX_TOKENS,
            },
        }

        started = time.monotonic()
        try:
            self.locality.require(
                host=self.host,
                model=self.model,
                timeout_seconds=min(timeout_seconds, _CHECK_TIMEOUT_SECONDS),
            )
            body = _attempt_json(
                name=self.name,
                host=self.host,
                route="/api/chat",
                payload=payload,
                timeout_seconds=timeout_seconds,
            )
        except CloudModelError:
            raise
        except ProviderError:
            self.breaker.record_failure()
            raise
        self.breaker.record_success()

        content = body.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            msg = f"{self.model} returned an empty answer"
            raise ProviderError(msg)

        return ProviderReply(
            raw=content,
            model=self.model,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=int(body.get("prompt_eval_count", 0) or 0),
            completion_tokens=int(body.get("eval_count", 0) or 0),
        )


@dataclass(slots=True)
class RemoteProvider:
    """A model somewhere else, reached over an OpenAI-compatible API.

    **It cannot be constructed without a consent record.**  `consent` has no
    default, so there is no way to reach this code path having forgotten to ask
    — the same technique the closed destination enum uses, where an invented
    folder is a validation error rather than a misplaced file.  Whether the
    record still *matches* the current configuration is checked where the layer
    is wired; that this object exists at all means somebody once agreed.

    It holds the *name* of the environment variable, never the key.  A field
    containing the secret would appear in `repr()`, and an engine repr inside an
    error message is a realistic way for a credential to reach a bug report.
    One `os.environ` lookup per call removes the possibility rather than
    managing it.
    """

    model: str
    host: str
    consent: ConsentRecord
    api_key_env: str = DEFAULT_API_KEY_ENV
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)

    @property
    def name(self) -> str:
        return "remote"

    @property
    def is_local(self) -> bool:
        """Always false, even on a loopback host.

        This drives a security gate, so it is a property of the class rather
        than of the configuration.  Somebody serving an OpenAI-compatible API
        from localhost gets consent and forced redaction they did not strictly
        need; the alternative is a code path where the gate depends on parsing
        a URL correctly.
        """
        return False

    def available(self) -> bool:
        """Whether a key is present.  Deliberately not a network call.

        The caller is `ordo doctor`, and a diagnostic that contacts a third
        party to tell you it is working has told the third party something.
        Reachability is left to the first real classification, which fails to
        triage with the reason recorded like any other provider failure.
        """
        return bool(os.environ.get(self.api_key_env, "").strip())

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        schema: dict[str, Any],
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> ProviderReply:
        """Ask for one answer shaped like `schema`, in strict JSON-schema mode."""
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            msg = (
                f"no API key: ${self.api_key_env} is unset or empty. "
                "ordo reads the key from the environment and never from the config file."
            )
            raise ProviderError(msg)

        if self.breaker.is_open():
            msg = (
                f"{self.name} is not responding; not trying again for "
                f"{self.breaker.seconds_remaining:.0f}s"
            )
            raise ProviderError(msg)

        payload = {
            "model": self.model,
            "messages": list(messages),
            # Same reasoning as the local provider: this is a classification,
            # not a composition, and the cache would make variation look like a
            # bug rather than like creativity.
            "temperature": 0,
            "max_tokens": DEFAULT_MAX_TOKENS,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "ordo_classification",
                    "strict": True,
                    "schema": strict_schema(schema),
                },
            },
        }

        started = time.monotonic()
        try:
            body = _attempt_json(
                name=self.name,
                host=self.host,
                route="/chat/completions",
                payload=payload,
                timeout_seconds=timeout_seconds,
                headers={"Authorization": f"Bearer {key}"},
            )
        except ProviderError:
            self.breaker.record_failure()
            raise
        self.breaker.record_success()

        return ProviderReply(
            raw=_content_of(body, self.model),
            model=self.model,
            duration_ms=int((time.monotonic() - started) * 1000),
            prompt_tokens=int(body.get("usage", {}).get("prompt_tokens", 0) or 0),
            completion_tokens=int(body.get("usage", {}).get("completion_tokens", 0) or 0),
        )


def strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """A JSON schema in the subset OpenAI's strict mode accepts.

    Three narrow changes, each because strict mode rejects what pydantic
    happily emits.  Every property becomes required, since strict has no notion
    of optional — harmless here because `doc_date` is already `[date, null]`,
    so "required" still permits "absent" in the only place it matters.
    `format` and `default` are dropped recursively, being outside the accepted
    keyword set.  And `additionalProperties: false` is asserted at every object,
    which `extra="forbid"` already implies but strict requires to be written.

    Pinned by a golden fixture, because a gateway that dislikes the result
    answers 400 and the file goes to triage with a message about HTTP — which
    is a long way from the schema that caused it.
    """
    transformed: dict[str, Any] = {}
    for key, value in schema.items():
        if key in _STRICT_DROPS:
            continue
        if isinstance(value, dict):
            transformed[key] = strict_schema(value)
        elif isinstance(value, list):
            transformed[key] = [
                strict_schema(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            transformed[key] = value

    if transformed.get("type") == "object" and "properties" in transformed:
        transformed["required"] = list(transformed["properties"])
        transformed["additionalProperties"] = False
    return transformed


def _content_of(body: dict[str, Any], model: str) -> str:
    """The one message an OpenAI-compatible reply carries, or a failure."""
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        msg = f"{model} returned no choices"
        raise ProviderError(msg)
    content = choices[0].get("message", {}).get("content")
    if not isinstance(content, str) or not content.strip():
        msg = f"{model} returned an empty answer"
        raise ProviderError(msg)
    return content


def _attempt_json(
    *,
    name: str,
    host: str,
    route: str,
    payload: dict[str, Any] | None,
    timeout_seconds: float,
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Send the request, retrying only what a retry could fix.

    A refused connection means nothing is listening, and nothing will be
    listening 400ms later; retrying it just multiplies the wait.  A read
    timeout or a 5xx is different — a busy daemon loading a model does
    recover — so those get one more try.
    """
    last: _TransientProviderError | None = None
    for attempt in range(_TRANSIENT_ATTEMPTS):
        try:
            return _request_json(
                name=name,
                host=host,
                route=route,
                payload=payload,
                timeout_seconds=timeout_seconds,
                headers=headers,
            )
        except _TransientProviderError as exc:
            last = exc
            if attempt + 1 < _TRANSIENT_ATTEMPTS:
                time.sleep(_BACKOFF_SECONDS)
    assert last is not None
    raise last


def _request_json(
    *,
    name: str,
    host: str,
    route: str,
    payload: dict[str, Any] | None,
    timeout_seconds: float,
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """One HTTP round trip, with every failure turned into `ProviderError`.

    Shared by both providers because it is the only thing they have in common.
    Note what is *not* in the error messages: the headers, which is where the
    API key is.
    """
    url = f"{host.rstrip('/')}{route}"
    data = None if payload is None else json.dumps(payload).encode()
    sent = {"Content-Type": "application/json", **(headers or {})}
    request = urllib.request.Request(  # noqa: S310 — the scheme is checked below
        url,
        data=data,
        headers=sent,
        method="GET" if payload is None else "POST",
    )
    if request.type not in ("http", "https"):
        msg = f"{host} is not an http(s) address"
        raise ProviderError(msg)

    try:
        with open_request(request, host=host, timeout=timeout_seconds) as response:
            body = response.read()
    except RedirectedError as exc:
        msg = f"{name} did not answer {route}: {exc}"
        raise ProviderError(msg) from exc
    except urllib.error.HTTPError as exc:
        msg = f"{name} answered {exc.code} for {route}"
        # A 5xx is a service that is up but busy — often loading a model —
        # which is exactly the case a second attempt fixes.
        if exc.code >= _SERVER_ERROR:
            raise _TransientProviderError(msg) from exc
        raise ProviderError(msg) from exc
    except TimeoutError as exc:
        msg = f"{name} did not answer within {timeout_seconds:.0f}s"
        raise _TransientProviderError(msg) from exc
    except urllib.error.URLError as exc:
        msg = f"{name} at {host} could not be reached: {exc.reason}"
        raise ProviderError(msg) from exc
    except OSError as exc:  # pragma: no cover — socket errors below URLError
        msg = f"{name} at {host} could not be reached: {exc}"
        raise ProviderError(msg) from exc
    except http.client.HTTPException as exc:
        msg = f"{name} answered {route} with something that is not HTTP"
        raise ProviderError(msg) from exc

    try:
        parsed = json.loads(body)
    except ValueError as exc:
        msg = f"{name} answered with something that is not JSON"
        raise ProviderError(msg) from exc
    if not isinstance(parsed, dict):
        msg = f"{name} answered with {type(parsed).__name__} rather than an object"
        raise ProviderError(msg)
    return parsed
