"""The content layer, as the cascade sees it.

This is the small piece that joins two things which otherwise do not know about
each other: the router, which knows the shape of a cascade and nothing about
models, and the engine, which knows how to ask a model and nothing about where
it sits.  Keeping the join in its own module is what lets `ordo.pipeline` stay
free of any import from `ordo.classify`.

Two layers live here.  `KeywordLayer` reads the document and files it when its
words settle the matter.  It needs nothing installed, so it is there from the
first run.  `ContentClassifier` asks a model, and is there only once somebody
turned `[classify]` on; it gets what the words could not settle.

Inside the second, the order is the interesting thing.  The cache is consulted
before the model, because a remembered answer costs a hash and a row lookup
where a fresh one costs a second of inference and cannot differ — the provider
runs at temperature zero, so asking again about identical bytes under an
unchanged taxonomy and an unchanged prompt is paying for a result we already
have.

The file is hashed once, here, and before it is read.  The digest travels back
out in the `RouteOutcome`: the planner does not read the whole file again, and a
file that changed in the meantime is not filed by what it used to say.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from ordo.classify.embed import Embedder
from ordo.classify.engine import Engine
from ordo.classify.keywords import declared_slugs, read_words
from ordo.classify.neighbours import NeighbourLayer
from ordo.classify.prompt import effective_prompt_version
from ordo.classify.providers import (
    CircuitBreaker,
    LocalModelCheck,
    OllamaProvider,
    Provider,
    RemoteProvider,
)
from ordo.classify.schema import build_taxonomy
from ordo.config.models import Config
from ordo.errors import ConsentError
from ordo.extract.builtins.ocr import OCR_NAME
from ordo.extract.registry import Registry, build_registry
from ordo.extract.runner import ExtractionOutcome, extract_text, limits_from_config
from ordo.journal.cache import ClassificationCache
from ordo.journal.embeddings import EmbeddingStore
from ordo.journal.store import Journal
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.router import RouteOutcome
from ordo.privacy.consent import (
    ConsentRecord,
    ConsentTerms,
    describe_mismatch,
    load_consent,
)
from ordo.privacy.redaction import Redactor
from ordo.safety.fsops import hash_file

__all__ = ["ContentClassifier", "KeywordLayer", "build_content_layer", "consent_terms"]


@dataclass(frozen=True, slots=True)
class ContentClassifier:
    """Look inside a file, remembering what was decided about its content."""

    engine: Engine
    #: `None` disables remembering entirely.  Correct either way — the cache is
    #: an optimization, never a source of truth.
    cache: ClassificationCache | None = None
    #: Where the resemblance layer's vectors are kept.  `None` when that layer
    #: is off, and then nothing is embedded and nothing is stored.
    embeddings: EmbeddingStore | None = None
    #: Whether the model's prose about the document may be stored.  A cache
    #: entry is still worth keeping without it: the destination, the slug and
    #: the confidence are what save the next inference.
    keep_reasoning: bool = True

    @property
    def prompt_version(self) -> str:
        """What answers are remembered under.

        An answer produced from an excerpt full of `[CPF]` is an answer to a
        different question, so it must not come back to somebody who has since
        turned redaction off.
        """
        return effective_prompt_version(redacted=self.engine.redactor is not None)

    def decide(
        self,
        candidate: FileCandidate,
        *,
        extraction: ExtractionOutcome | None = None,
        content_hash: str | None = None,
    ) -> RouteOutcome | None:
        """Classify `candidate`, or `None` if this layer has nothing to offer.

        `extraction` is what an earlier layer already read out of the file, so
        that a scanned page does not go through OCR twice, and `content_hash` the
        digest it took before it did.

        Never returns `None` in practice today: the engine always produces a
        decision, falling back to triage with a reason.  The option exists
        because the protocol has it, and because a future layer that genuinely
        abstains — one that only handles PDFs, say — should be able to say so
        without pretending to be uncertain.
        """
        digest = _digest(candidate.path) if content_hash is None else content_hash

        remembered = self._remembered(digest)
        if remembered is not None:
            return RouteOutcome(decision=remembered, content_hash=digest)

        outcome = self.engine.classify(candidate.path, content_hash=digest, extraction=extraction)

        # Stored whatever the answer was, and stored even when resemblance had
        # none: a document nothing could place today is exactly the example
        # that places the next one.  It only becomes an example once its move
        # is `applied`, which the join in `EmbeddingStore.nearest` enforces.
        if self.embeddings is not None and outcome.vector is not None:
            self.embeddings.put(
                content_hash=digest,
                model=self.engine.neighbours.embedder.model,  # type: ignore[union-attr]
                vector=outcome.vector,
                redacted=self.engine.redactor is not None,
            )

        if self.cache is not None:
            self.cache.put(
                content_hash=digest,
                taxonomy_fingerprint=self.engine.taxonomy.fingerprint,
                prompt_version=self.prompt_version,
                decision=(
                    outcome.decision
                    if self.keep_reasoning
                    else replace(outcome.decision, reasoning="")
                ),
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
            prompt_version=self.prompt_version,
        )
        return None if hit is None else hit.as_decision()


def _digest(path: Path) -> str:
    return hash_file(path)[0]


#: Extractors whose text describes a file rather than being what it says: the
#: names inside an archive, the camera that took a photo.  No document is
#: written there, so there are no words to file it by.
_NOT_A_DOCUMENT = frozenset({"archive", "image"})


@dataclass(frozen=True, slots=True)
class KeywordLayer:
    """Files a document by the words in it, and passes on what they do not settle."""

    #: Each category the configuration has, with the slug it goes by there.
    slugs: Mapping[str, str]
    read: Callable[[Path], ExtractionOutcome]
    #: What to ask next.  `None` while `[classify]` is off, and then what the
    #: words do not settle goes to triage.
    model: ContentClassifier | None = None
    digest: Callable[[Path], str] = _digest

    def decide(self, candidate: FileCandidate) -> RouteOutcome | None:
        # Before the text is read, so that the digest is never of a later version.
        content_hash = self.digest(candidate.path)
        extraction = self.read(candidate.path)
        text = extraction.text
        if text is not None and text.extractor not in _NOT_A_DOCUMENT:
            verdict = read_words(text.text)
            # A category this configuration does not have has no folder.  The
            # model may still know a better one among those it does have.
            if verdict is not None and verdict.category in self.slugs:
                return RouteOutcome(
                    decision=Decision(
                        category=self.slugs[verdict.category],
                        decided_by="keywords",
                        detail=verdict.detail,
                    ),
                    content_hash=content_hash,
                )
        if self.model is None:
            return None
        return self.model.decide(candidate, extraction=extraction, content_hash=content_hash)


def consent_terms(config: Config) -> ConsentTerms:
    """What a remote classification under this configuration would send.

    Built from the configuration rather than stored, so that it always
    describes what ordo would do *now*; the record on disk is checked against
    it.  Shared by the wiring below and by `ordo consent`, so that the panel a
    person reads and the terms that are enforced cannot drift apart.
    """
    return ConsentTerms(
        provider=config.classify.provider,
        host=config.classify.host,
        model=config.classify.model,
        max_excerpt_chars=config.extract.max_chars,
        redacted=True,
    )


def build_content_layer(
    config: Config,
    journal: Journal,
    *,
    state_dir: Path | None = None,
    on_scan: Callable[[], None] | None = None,
) -> KeywordLayer | None:
    """Assemble what looks inside files, or `None` when nothing may.

    The words come first and the model, if there is one, gets the rest.

    `on_scan` is called before a scanned document is read, which takes seconds.

    Returning `None` rather than a disabled object is deliberate: the cascade's
    "is there a content layer" question then has one answer rather than two,
    and a reader of `route` can see that nothing looks inside files without
    following a flag into another module.  `[extract] enabled = false` turns the
    whole layer off, whatever `[classify]` says: no file is read for its words,
    not even a file's name is sent, and no answer remembered from its content is
    used.

    **This is where a remote provider is refused for want of consent**, and the
    refusal is a raise rather than a decision.  Wiring happens once, before any
    file is opened, so a `ConsentError` here stops the command with a message
    naming what to do — where the same check inside the per-file loop would
    become two hundred triage decisions and a folder that looks organized.
    """
    if not config.extract.enabled:
        return None
    registry = _registry_for(config)
    limits = limits_from_config(config)

    def tell(extractor: str) -> None:
        if on_scan is not None and extractor == OCR_NAME:
            on_scan()

    return KeywordLayer(
        slugs=declared_slugs(config),
        read=lambda path: extract_text(path, registry=registry, limits=limits, on_try=tell),
        model=_model_layer(config, journal, state_dir) if config.asks_a_model else None,
    )


def _registry_for(config: Config) -> Registry:
    return build_registry(
        allow_plugins=config.extract.allow_plugins,
        disabled=config.extract.disabled_extractors,
    )


def _model_layer(config: Config, journal: Journal, state_dir: Path | None) -> ContentClassifier:
    """The layer that asks a model, for a configuration that turned it on."""
    breaker = CircuitBreaker(
        failure_threshold=config.classify.failure_threshold,
        cooldown_seconds=config.classify.cooldown_seconds,
    )
    locality = LocalModelCheck()
    provider: Provider
    if config.classify.provider == "remote":
        provider = RemoteProvider(
            model=config.classify.model,
            host=config.classify.host,
            consent=_agreed_consent(config, state_dir),
            api_key_env=config.classify.api_key_env,
            breaker=breaker,
        )
    else:
        provider = OllamaProvider(
            model=config.classify.model,
            host=config.classify.host,
            breaker=breaker,
            locality=locality,
        )

    neighbours = _neighbour_layer(config, journal, locality)
    engine = Engine(
        provider=provider,
        taxonomy=build_taxonomy(config),
        config=config,
        registry=_registry_for(config),
        limits=limits_from_config(config),
        confidence_threshold=config.classify.confidence_threshold,
        timeout_seconds=config.classify.timeout_seconds,
        redactor=_redactor_for(provider, config),
        neighbours=neighbours,
    )
    cache = ClassificationCache(journal) if config.classify.cache else None
    return ContentClassifier(
        engine=engine,
        cache=cache,
        embeddings=EmbeddingStore(journal) if neighbours is not None else None,
        keep_reasoning=config.privacy.keep_reasoning,
    )


def _neighbour_layer(
    config: Config, journal: Journal, locality: LocalModelCheck
) -> NeighbourLayer | None:
    """Assemble the resemblance layer, or `None` when it is off.

    Always pointed at `classify.host`, which the configuration only accepts as
    this machine while this layer is on, and never at `classify.provider`:
    there is no remote embedder to point it at, on purpose.  An embedding is
    a lossy picture of a document, so sending one would need the consent
    machinery a classification needs, and building a second copy of that to
    save a second of inference is not a trade worth making.
    """
    if not config.classify.neighbours:
        return None
    return NeighbourLayer(
        embedder=Embedder(
            model=config.classify.embedding_model,
            host=config.classify.host,
            locality=locality,
        ),
        store=EmbeddingStore(journal),
        count=config.classify.neighbour_count,
        threshold=config.classify.neighbour_threshold,
        agreement=config.classify.neighbour_agreement,
    )


def _redactor_for(provider: Provider, config: Config) -> Redactor | None:
    """Redaction is mandatory off-machine, and optional on it.

    The condition is written as `not provider.is_local or ...` rather than
    consulting the configuration first, so that no value of any key can produce
    a remote provider without a redactor.  `redact_local` can only ever add.
    """
    if not provider.is_local or config.privacy.redact_local:
        return Redactor()
    return None


def _agreed_consent(config: Config, state_dir: Path | None) -> ConsentRecord:
    """The record covering this configuration, or a refusal explaining itself."""
    if state_dir is None:
        msg = (
            "a remote provider needs a recorded consent, and no state directory "
            "was given to look for one in"
        )
        raise ConsentError(msg)

    terms = consent_terms(config)
    record = load_consent(state_dir)
    mismatch = describe_mismatch(record, terms)
    if mismatch is not None or record is None:
        msg = (
            f"ordo will not send an excerpt to {config.classify.host}: {mismatch}. "
            "Run `ordo consent` to see exactly what would be sent and agree to it."
        )
        raise ConsentError(msg)
    return record
