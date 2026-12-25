"""Asking, checking, and falling back to triage.

Every way this can go wrong ends in the same place, and that is the design
rather than a simplification.  A provider that is down, a model that answers
with prose, an answer that names a category which does not exist, a confidence
below the threshold, an excerpt that could not be produced at all: each of them
returns a triage decision carrying the reason.  Nothing here improvises, and
nothing here raises for an ordinary failure — `classify` always returns a
`Decision`, for the same reason `route` does, so that "when in doubt, triage"
cannot be defeated by a call site forgetting to handle a case.

The one exception is `SafetyError`, which is neither caught nor mentioned
below.  A symlink where a document was expected is not a classification
problem, and `errors.py` says a safety violation is never swallowed by a
fallback path — so it travels up through here untouched.

The retry is worth explaining because it is the only place a failure is *not*
immediately final.  A model that returns something the schema refuses is often
one nudge away from a valid answer, and the nudge costs one more call: the
rejection message names the field and what was expected, and goes back in.  A
second rejection is the end of it.  There is no third attempt, because at that
point the evidence is that the model cannot answer this question, and spending
a third inference to confirm that is time the user is waiting for.

The confidence threshold is applied here rather than by the caller, and applies
in every mode.  An answer below it is not a weak decision to be recorded and
reviewed; it is the model saying it does not know, which is the same thing as
no answer at all.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from ordo.classify.neighbours import NeighbourLayer
from ordo.classify.prompt import (
    PROMPT_VERSION,
    build_messages,
    render_system_prompt,
    render_user_prompt,
)
from ordo.classify.providers import Provider, ProviderError
from ordo.classify.schema import Classification, Taxonomy
from ordo.config.models import TRIAGE_SLUG, Config
from ordo.errors import ClassificationError, ConsentError
from ordo.extract.base import ExtractLimits
from ordo.extract.registry import Registry
from ordo.extract.runner import ExtractionOutcome, extract_text
from ordo.extract.text import normalize_text
from ordo.pipeline.decision import Decision
from ordo.privacy.redaction import Redaction, Redactor

__all__ = ["ClassificationOutcome", "Engine", "Outbound"]

#: How many times a provider is asked about one file: the attempt, and one
#: retry carrying the reason the first answer was refused.
_MAX_ATTEMPTS = 2


@dataclass(frozen=True, slots=True)
class ClassificationOutcome:
    """A decision, and everything worth recording about how it was reached.

    Kept separate from `Decision` because these are facts about the *process* —
    what it cost, what the model was, what the excerpt hashed to — and
    `Decision` is about the file.  The journal and `ordo stats` want both; the
    planner wants only the first.
    """

    decision: Decision
    #: `None` when nothing was asked, which is the case for every failure that
    #: happened before the provider was reached.
    model: str | None = None
    prompt_version: str = PROMPT_VERSION
    #: Of the excerpt, not the file.  Part of what a later cache is keyed on.
    excerpt_hash: str | None = None
    duration_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: int = 0
    extraction: ExtractionOutcome | None = None
    #: The excerpt's embedding, when the resemblance layer computed one.
    #: Carried out rather than stored here because the caller owns the journal
    #: — and it is carried out even when resemblance had no answer, since a
    #: document nobody could place today is exactly the example that places the
    #: next one, and embedding it twice would be paying twice.
    vector: list[float] | None = None


@dataclass(frozen=True, slots=True)
class Outbound:
    """Exactly what a provider is shown about one file.

    A value rather than three loose arguments, because "what left the machine"
    is a thing a person asks about afterwards, and having it in one object is
    what lets the answer be assembled once and then reported.
    """

    name: str
    excerpt: str
    metadata: tuple[tuple[str, str], ...]
    redacted: bool
    counts: tuple[tuple[str, int], ...] = ()

    @property
    def note(self) -> str:
        """A parenthetical for `decision_detail`, or nothing.

        The count rides in a string that already exists rather than in a new
        journal column: `ordo explain` prints `decision_detail` already, and the
        cache does not store it, so there is nothing to migrate and nothing to
        interfere with.
        """
        total = sum(count for _, count in self.counts)
        if not total:
            return ""
        listed = ", ".join(f"{count} {kind}" for kind, count in self.counts)
        return f" ({total} redacted: {listed})"


@dataclass(frozen=True, slots=True)
class Engine:
    """One provider, one taxonomy, and the rules for using them."""

    provider: Provider
    taxonomy: Taxonomy
    config: Config
    registry: Registry
    limits: ExtractLimits
    confidence_threshold: float
    timeout_seconds: float
    #: What is stripped before anything is sent.  `None` means "send as read",
    #: which is only ever legal for a provider that is on this machine — see
    #: `__post_init__`.  Last, with a default, so that every existing positional
    #: construction keeps working.
    redactor: Redactor | None = None
    #: The resemblance layer, or `None` when it is off.  Asked before the
    #: provider, because it costs one small embedding where the provider costs
    #: a full generation.  Last, with a default, for the same reason `redactor`
    #: is: every existing construction keeps working.
    neighbours: NeighbourLayer | None = None

    def __post_init__(self) -> None:
        """Refuse, at construction, an engine that would send text in clear.

        The configuration is checked too, where the layer is wired, and this is
        not redundant with it: anyone assembling an `Engine` by hand — a test, a
        future daemon, a third party embedding ordo — gets the invariant as
        well.  Raising here rather than at the call means it cannot be caught by
        the per-file path and turned into a triage decision, because by the time
        there is a file the object already exists.
        """
        if not self.provider.is_local and self.redactor is None:
            msg = (
                f"the {self.provider.name} provider sends text off this machine, "
                "and redaction is not in force; this combination is refused"
            )
            raise ConsentError(msg)

    def classify(self, path: Path, *, content_hash: str | None = None) -> ClassificationOutcome:
        """Decide where `path` belongs, or say why it goes to triage.

        Never raises for an ordinary failure.  `SafetyError` from below is the
        one exception, and it is not caught here either — a symlink where a
        document was expected is not a classification problem.
        """
        started = time.monotonic()

        extraction = extract_text(path, registry=self.registry, limits=self.limits)
        if extraction.text is None:
            reason = extraction.failure or "nothing could be read from the file"
            return self._triage(reason, extraction=extraction, started=started)

        outbound = self._outbound(path, extraction)

        # Resemblance first, and the excerpt is built before either is tried so
        # that both see exactly the same text — including the redaction, if it
        # is on.  A layer allowed to read more than the model reads would be a
        # second, quieter answer to the question the consent panel enumerates.
        if self.neighbours is not None:
            verdict, vector = self.neighbours.decide(
                outbound.excerpt,
                allowed=self.taxonomy.slugs,
                skip=content_hash,
            )
            if verdict is not None:
                return ClassificationOutcome(
                    decision=verdict.as_decision(model=self.neighbours.embedder.model),
                    extraction=extraction,
                    duration_ms=_elapsed(started),
                    vector=vector,
                )
            return replace(self._ask(extraction, outbound=outbound, started=started), vector=vector)

        return self._ask(extraction, outbound=outbound, started=started)

    def _ask(
        self,
        extraction: ExtractionOutcome,
        *,
        outbound: Outbound,
        started: float,
    ) -> ClassificationOutcome:
        """Put the question, once, then once more with the complaint."""
        assert extraction.text is not None
        system = render_system_prompt(self.taxonomy, self.config, redacted=outbound.redacted)
        user = render_user_prompt(
            name=outbound.name,
            media_type=extraction.probe.media_type,
            size_bytes=extraction.probe.size_bytes,
            excerpt=outbound.excerpt,
            extras=outbound.metadata,
        )
        schema = self.taxonomy.json_schema()

        rejected: str | None = None
        prompt_tokens = 0
        completion_tokens = 0

        for attempt in range(1, _MAX_ATTEMPTS + 1):
            messages = build_messages(system=system, user=user, rejected=rejected)
            try:
                reply = self.provider.complete(
                    messages,
                    schema=schema,
                    timeout_seconds=self.timeout_seconds,
                )
            except ProviderError as exc:
                # The provider is the thing that is broken, and asking it again
                # with a better-worded question will not fix that.
                return self._triage(
                    str(exc),
                    extraction=extraction,
                    started=started,
                    attempts=attempt,
                )

            prompt_tokens += reply.prompt_tokens
            completion_tokens += reply.completion_tokens

            try:
                answer = self._parse(reply.raw)
            except ClassificationError as exc:
                rejected = str(exc)
                if attempt == _MAX_ATTEMPTS:
                    return self._triage(
                        f"the model's answer was refused twice: {rejected}",
                        extraction=extraction,
                        started=started,
                        model=reply.model,
                        attempts=attempt,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                    )
                continue

            return self._accept(
                answer,
                extraction=extraction,
                outbound=outbound,
                started=started,
                model=reply.model,
                attempts=attempt,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

        raise AssertionError  # pragma: no cover — the loop always returns

    def _outbound(self, path: Path, extraction: ExtractionOutcome) -> Outbound:
        """What the provider will be shown, redacted or not.

        All three channels go through it, not just the excerpt.  A filename
        carries a person's name and a document number often enough
        (`cpf-52998224725-2024.pdf`), and the metadata carries a PDF's author
        and a photograph's EXIF — redacting the body and forwarding those would
        be a control that looks complete and is not.

        The runner cleaned the excerpt already.  The other two are cleaned here,
        before any detector looks: an invisible character inside a number hides
        it from a pattern and from nobody else.
        """
        assert extraction.text is not None
        text = extraction.text
        if self.redactor is None:
            return Outbound(
                name=path.name,
                excerpt=text.text,
                metadata=text.metadata,
                redacted=False,
            )

        name = self.redactor.redact(_one_clean_line(path.name))
        excerpt = self.redactor.redact(text.text)
        metadata, metadata_counts = self.redactor.redact_pairs(
            [(key, _one_clean_line(value)) for key, value in text.metadata]
        )
        combined = Redaction(text="", counts=name.merge_counts(excerpt)).merge_counts(
            Redaction(text="", counts=metadata_counts)
        )
        return Outbound(
            name=name.text,
            excerpt=excerpt.text,
            metadata=metadata,
            redacted=True,
            counts=combined,
        )

    def _parse(self, raw: str) -> Classification:
        """Read the model's text as JSON, then hold it to the schema.

        A provider enforcing structured output makes the JSON step almost
        always succeed; almost is why it is checked.
        """
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            msg = "the answer was not JSON; reply with a single JSON object and nothing else"
            raise ClassificationError(msg) from exc
        return self.taxonomy.validate(payload)

    def _accept(
        self,
        answer: Classification,
        *,
        extraction: ExtractionOutcome,
        outbound: Outbound,
        started: float,
        model: str,
        attempts: int,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> ClassificationOutcome:
        """Take the answer, unless the model said it was unsure.

        A confidence below the threshold is not a weak decision worth recording
        and reviewing later — it is the model reporting that it does not know,
        which is the same thing as no answer.  The check applies in every mode,
        including `auto`, because that is the mode where getting it wrong costs
        the most.
        """
        assert extraction.text is not None
        if answer.confidence < self.confidence_threshold:
            return self._triage(
                f"the model was only {answer.confidence:.0%} sure, "
                f"below the {self.confidence_threshold:.0%} threshold",
                extraction=extraction,
                started=started,
                model=model,
                attempts=attempts,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

        # Against the text as it was read, not as it was sent.  The question
        # is whether the *document* mentions the year, and the redacted variant
        # is a derived artifact that exists only to bound what leaves.  A
        # placeholder can swallow a digit run beside a year, so corroborating
        # against it would drop more true dates for no privacy gain — a
        # strictly worse direction to fail in.
        doc_date = _corroborated_date(answer.doc_date, extraction.text.text)
        decision = Decision(
            category=answer.destination,
            decided_by="llm_local" if self.provider.is_local else "llm_remote",
            detail=f"{model} classified the extracted text{outbound.note}",
            title_slug=answer.title_slug,
            doc_date=doc_date,
            confidence=answer.confidence,
            reasoning=answer.reasoning,
        )
        return ClassificationOutcome(
            decision=decision,
            model=model,
            excerpt_hash=extraction.excerpt_hash,
            duration_ms=_elapsed(started),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            attempts=attempts,
            extraction=extraction,
        )

    def _triage(
        self,
        reason: str,
        *,
        extraction: ExtractionOutcome | None,
        started: float,
        model: str | None = None,
        attempts: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> ClassificationOutcome:
        """The one destination every failure shares."""
        return ClassificationOutcome(
            decision=Decision(
                category=TRIAGE_SLUG,
                decided_by="fallback",
                detail=reason,
                confidence=0.0,
            ),
            model=model,
            excerpt_hash=extraction.excerpt_hash if extraction is not None else None,
            duration_ms=_elapsed(started),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            attempts=attempts,
            extraction=extraction,
        )


def _corroborated_date(proposed: date | None, excerpt: str) -> date | None:
    """Keep the model's date only if the excerpt actually mentions its year.

    Models invent dates.  Observed on the very first end-to-end run: an invoice
    excerpt containing no date at all came back with a confident
    `doc_date`, which the naming template would have written into a filename as
    though it were a fact about the document.

    The rest of this package works by making a wrong answer unrepresentable
    rather than by asking for a right one, and this is the same move applied to
    the one field where the enum cannot help.  Requiring the year to appear
    literally in the text is a cheap, deterministic corroboration: ordo has the
    excerpt in front of it and can simply look.

    It is deliberately loose — the year, not the whole date — because a
    document may write "11 de março de 2024" and still be talking about
    2024-03-11.  And the cost of being wrong is asymmetric: dropping a real
    date falls back to the file's modification time, which is what every
    pre-classification version of ordo used anyway, while keeping an invented
    one puts a false fact in a filename and in the journal for good.
    """
    if proposed is None:
        return None
    return proposed if str(proposed.year) in excerpt else None


def _one_clean_line(value: str) -> str:
    """`value` as the excerpt would be cleaned, on the one line a prompt gives it."""
    return normalize_text(value).replace("\n", " ")


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
