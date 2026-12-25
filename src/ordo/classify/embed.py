"""Turning an excerpt into a vector, locally.

One route, one model, no fallback to anything off this machine.  The embedding
model is reached through the same Ollama host the classifier uses, and the
provider question that `providers.py` has to answer — local or remote, consent
or none — does not arise here: **there is no remote embedder**, deliberately.

The reason is that an embedding is a lossy picture of a document rather than a
summary of it, which makes it easy to treat as harmless and wrong to. It is
derived from the same text the classifier sees and is stored on disk for as
long as retention allows, so sending one somewhere would need exactly the
consent machinery a classification needs. Rather than build a second copy of
that, this stays on the machine, and the layer that uses it is simply off when
Ollama is not there.

What is embedded is the *outbound* excerpt — the redacted one, when redaction
is on — for the same reason the prompt gets it: whatever this reads is what
ends up in the journal.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from ordo.classify.providers import LocalModelCheck
from ordo.classify.transport import RedirectedError, open_request
from ordo.errors import ClassificationError

__all__ = ["DEFAULT_EMBEDDING_MODEL", "Embedder"]

DEFAULT_EMBEDDING_MODEL = "bge-m3"

_ROUTE = "/api/embed"

#: Long enough for a cold model load, short enough that a wedged daemon does
#: not hold up a scan.  An embedding of a few thousand characters is otherwise
#: tens of milliseconds.
_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class Embedder:
    """Embed text through Ollama, on this machine only."""

    model: str = DEFAULT_EMBEDDING_MODEL
    host: str = "http://127.0.0.1:11434"
    timeout_seconds: float = _TIMEOUT_SECONDS
    #: Shared with the classifier where the layer is wired, so that one model
    #: used for both is asked about once.
    locality: LocalModelCheck = field(default_factory=LocalModelCheck, compare=False, repr=False)

    def embed(self, text: str) -> list[float]:
        """Return the vector for `text`, or raise `ClassificationError`.

        Raising rather than returning `None` keeps the failure legible at the
        one call site that has to decide what to do about it, which treats a
        missing embedding as a missing optimization and carries on.  The one
        it does not carry on from is `CloudModelError`.
        """
        self.locality.require(host=self.host, model=self.model)

        url = f"{self.host.rstrip('/')}{_ROUTE}"
        payload = json.dumps({"model": self.model, "input": text}).encode()
        request = urllib.request.Request(  # noqa: S310 — scheme checked below
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        if request.type not in ("http", "https"):
            msg = f"{self.host} is not an http(s) address"
            raise ClassificationError(msg)

        try:
            with open_request(request, host=self.host, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read())
        except RedirectedError as exc:
            msg = f"the embedding model at {self.host} did not answer: {exc}"
            raise ClassificationError(msg) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            msg = f"the embedding model at {self.host} could not be reached: {exc}"
            raise ClassificationError(msg) from exc
        except json.JSONDecodeError as exc:
            msg = f"the embedding model at {self.host} did not answer with JSON"
            raise ClassificationError(msg) from exc
        except http.client.HTTPException as exc:
            msg = f"the embedding model at {self.host} did not answer with HTTP"
            raise ClassificationError(msg) from exc

        return _first_vector(body, model=self.model)


def _first_vector(body: object, *, model: str) -> list[float]:
    """Pull the vector out of Ollama's reply, or say what was wrong with it."""
    if not isinstance(body, dict):
        msg = f"{model} answered with something that is not an object"
        raise ClassificationError(msg)

    vectors = body.get("embeddings")
    if not isinstance(vectors, list) or not vectors:
        msg = f"{model} returned no embedding; is it an embedding model?"
        raise ClassificationError(msg)

    first = vectors[0]
    if not isinstance(first, list) or not first:
        msg = f"{model} returned an empty embedding"
        raise ClassificationError(msg)

    return [float(value) for value in first]
