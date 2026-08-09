"""The content layer, as the cascade sees it.

This is the small piece that joins two things which otherwise do not know about
each other: the router, which knows the shape of a cascade and nothing about
models, and the engine, which knows how to ask a model and nothing about where
it sits.  Keeping the join in its own module is what lets `ordo.pipeline` stay
free of any import from `ordo.classify`.

The order inside is the only interesting thing here.  The cache is consulted
before the model, because a remembered answer costs a hash and a row lookup
where a fresh one costs a second of inference and cannot differ — the provider
runs at temperature zero, so asking again about identical bytes under an
unchanged taxonomy and an unchanged prompt is paying for a result we already
have.

The file is hashed once, here, and the digest travels back out in the
`RouteOutcome` so the planner does not read the whole file again.
"""

from __future__ import annotations

from dataclasses import dataclass

from ordo.classify.engine import Engine
from ordo.classify.prompt import PROMPT_VERSION
from ordo.classify.providers import CircuitBreaker, OllamaProvider
from ordo.classify.schema import build_taxonomy
from ordo.config.models import Config
from ordo.extract.registry import build_registry
from ordo.extract.runner import limits_from_config
from ordo.journal.cache import ClassificationCache
from ordo.journal.store import Journal
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.router import RouteOutcome
from ordo.safety.fsops import hash_file

__all__ = ["ContentClassifier", "build_content_layer"]


@dataclass(frozen=True, slots=True)
class ContentClassifier:
    """Look inside a file, remembering what was decided about its content."""

    engine: Engine
    #: `None` disables remembering entirely.  Correct either way — the cache is
    #: an optimization, never a source of truth.
    cache: ClassificationCache | None = None

    def decide(self, candidate: FileCandidate) -> RouteOutcome | None:
        """Classify `candidate`, or `None` if this layer has nothing to offer.

        Never returns `None` in practice today: the engine always produces a
        decision, falling back to triage with a reason.  The option exists
        because the protocol has it, and because a future layer that genuinely
        abstains — one that only handles PDFs, say — should be able to say so
        without pretending to be uncertain.
        """
        digest, _ = hash_file(candidate.path)

        remembered = self._remembered(digest)
        if remembered is not None:
            return RouteOutcome(decision=remembered, content_hash=digest)

        outcome = self.engine.classify(candidate.path)
        if self.cache is not None:
            self.cache.put(
                content_hash=digest,
                taxonomy_fingerprint=self.engine.taxonomy.fingerprint,
                prompt_version=PROMPT_VERSION,
                decision=outcome.decision,
                model=outcome.model,
                duration_ms=outcome.duration_ms,
                prompt_tokens=outcome.prompt_tokens,
                completion_tokens=outcome.completion_tokens,
            )
        return RouteOutcome(decision=outcome.decision, content_hash=digest)

    def _remembered(self, digest: str) -> Decision | None:
        if self.cache is None:
            return None
        hit = self.cache.get(
            content_hash=digest,
            taxonomy_fingerprint=self.engine.taxonomy.fingerprint,
            prompt_version=PROMPT_VERSION,
        )
        return None if hit is None else hit.as_decision()


def build_content_layer(config: Config, journal: Journal) -> ContentClassifier | None:
    """Assemble the content layer from configuration, or `None` if it is off.

    Returning `None` rather than a disabled object is deliberate: the cascade's
    "is there a content layer" question then has one answer rather than two,
    and a reader of `route` can see that nothing looks inside files without
    following a flag into another module.
    """
    if not config.classify.enabled:
        return None

    provider = OllamaProvider(
        model=config.classify.model,
        host=config.classify.host,
        breaker=CircuitBreaker(
            failure_threshold=config.classify.failure_threshold,
            cooldown_seconds=config.classify.cooldown_seconds,
        ),
    )
    engine = Engine(
        provider=provider,
        taxonomy=build_taxonomy(config),
        config=config,
        registry=build_registry(
            allow_plugins=config.extract.allow_plugins,
            disabled=config.extract.disabled_extractors,
        ),
        limits=limits_from_config(config),
        confidence_threshold=config.classify.confidence_threshold,
        timeout_seconds=config.classify.timeout_seconds,
    )
    cache = ClassificationCache(journal) if config.classify.cache else None
    return ContentClassifier(engine=engine, cache=cache)
