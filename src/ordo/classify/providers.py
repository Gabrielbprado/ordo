"""Talking to a model, and giving up well when that does not work.

There is no client library here, and that is a decision rather than an
omission.  ordo's runtime dependencies are three pure-Python packages, and it
wants to stay something a distribution can package without argument.  The
Ollama chat API is one JSON POST; reaching it through `urllib` costs about a
hundred lines and no transitive closure at all, where the usual client pulls in
an HTTP stack, a tokenizer and a vendor SDK to make the same request.

The `Provider` protocol is deliberately wider than the one implementation.  A
remote provider belongs to a later phase — the engine must refuse to send an
excerpt off the machine until consent and redaction exist — but the shape it
will need is settled now so that adding one is writing a class rather than
rearranging this module.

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

import json
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ordo.errors import ClassificationError

__all__ = [
    "CircuitBreaker",
    "OllamaProvider",
    "Provider",
    "ProviderError",
    "ProviderReply",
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


class ProviderError(ClassificationError):
    """A provider could not be reached, or did not answer usefully.

    A subclass of `ClassificationError` because that is what it is from the
    engine's point of view: one more reason a file ends up in triage.
    """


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

    Mutable on purpose, and the only mutable state in this package: it is a
    record of what just happened, which is inherently not a value.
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
class OllamaProvider:
    """A local model, reached over Ollama's HTTP API.

    Local in the sense that matters: the excerpt goes to a socket on this
    machine and no further.  That is what lets the engine use it without the
    consent record a remote provider will require.
    """

    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
    breaker: CircuitBreaker = field(default_factory=CircuitBreaker)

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
            body = self._request("/api/tags", payload=None, timeout_seconds=2.0)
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
            body = self._attempt("/api/chat", payload, timeout_seconds)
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

    def _attempt(
        self,
        route: str,
        payload: dict[str, Any],
        timeout_seconds: float,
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
                return self._request(route, payload, timeout_seconds)
            except _TransientProviderError as exc:
                last = exc
                if attempt + 1 < _TRANSIENT_ATTEMPTS:
                    time.sleep(_BACKOFF_SECONDS)
        assert last is not None
        raise last

    def _request(
        self,
        route: str,
        payload: dict[str, Any] | None,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        """One HTTP round trip, with every failure turned into `ProviderError`."""
        url = f"{self.host.rstrip('/')}{route}"
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(  # noqa: S310 — the scheme is checked below
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="GET" if payload is None else "POST",
        )
        if request.type not in ("http", "https"):
            msg = f"{self.host} is not an http(s) address"
            raise ProviderError(msg)

        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
                body = response.read()
        except urllib.error.HTTPError as exc:
            msg = f"{self.name} answered {exc.code} for {route}"
            # A 5xx is a daemon that is up but busy — often loading a model —
            # which is exactly the case a second attempt fixes.
            if exc.code >= _SERVER_ERROR:
                raise _TransientProviderError(msg) from exc
            raise ProviderError(msg) from exc
        except TimeoutError as exc:
            msg = f"{self.name} did not answer within {timeout_seconds:.0f}s"
            raise _TransientProviderError(msg) from exc
        except urllib.error.URLError as exc:
            msg = f"{self.name} at {self.host} could not be reached: {exc.reason}"
            raise ProviderError(msg) from exc
        except OSError as exc:  # pragma: no cover — socket errors below URLError
            msg = f"{self.name} at {self.host} could not be reached: {exc}"
            raise ProviderError(msg) from exc

        try:
            parsed = json.loads(body)
        except ValueError as exc:
            msg = f"{self.name} answered with something that is not JSON"
            raise ProviderError(msg) from exc
        if not isinstance(parsed, dict):
            msg = f"{self.name} answered with {type(parsed).__name__} rather than an object"
            raise ProviderError(msg)
        return parsed
