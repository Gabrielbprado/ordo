"""The contract a model's answer has to satisfy.

The important property here is not that the schema validates, but *what it
makes unrepresentable*.  `destination` is an enum generated from the categories
the configuration declares, so a model naming a folder that does not exist
produces a validation error rather than a plausible-looking mistake.  The same
goes for the shape of everything else: a slug that is not a slug, a confidence
outside zero-to-one, a reasoning field long enough to be an essay — each is
rejected at the boundary rather than sanitized downstream and hoped about.

Two consequences follow from building the enum at runtime.

The set of valid answers changes when the user edits their categories, which is
exactly right and is also why the cache has to notice.  `taxonomy_fingerprint`
is the digest of that set: it goes into the cache key, so adding a category
invalidates every cached decision that was made without it rather than
returning answers from a taxonomy that no longer exists.

And triage is always in the enum.  A model that is unsure should be able to say
so in the same field it says everything else, instead of being forced to pick a
category it does not believe in.  Whether that answer is *taken* is the
engine's business; making it expressible is this module's.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from ordo.config.models import TRIAGE_SLUG, Config
from ordo.errors import ClassificationError
from ordo.safety.fsops import hash_bytes

__all__ = [
    "MAX_REASONING_CHARS",
    "TITLE_SLUG_PATTERN",
    "Classification",
    "Taxonomy",
    "build_taxonomy",
    "describe_validation_error",
]

#: The slug the model proposes for the filename.  Deliberately narrow: it is
#: interpolated into a name on disk, and `naming.py` sanitizes it again on the
#: way through.  Two independent narrowings of the same value is the point.
TITLE_SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
MIN_TITLE_SLUG_CHARS = 3
MAX_TITLE_SLUG_CHARS = 60

#: Long enough to say why, short enough that nobody is tempted to put the
#: document in it.  The reasoning is shown by `ordo explain` and stored in the
#: journal, so it is user-facing text rather than a scratchpad.
MAX_REASONING_CHARS = 300

TitleSlug = Annotated[
    str,
    Field(
        pattern=TITLE_SLUG_PATTERN,
        min_length=MIN_TITLE_SLUG_CHARS,
        max_length=MAX_TITLE_SLUG_CHARS,
    ),
]


class Classification(BaseModel):
    """What a model is allowed to say.

    This is the open, un-narrowed form, used for typing and for tests.  The
    engine never validates against it directly: it validates against the model
    `build_taxonomy` generates, whose `destination` is a closed enum rather
    than a plain string.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    destination: str
    title_slug: TitleSlug
    doc_date: date | None = None
    confidence: float = Field(ge=0, le=1)
    reasoning: str = Field(default="", max_length=MAX_REASONING_CHARS)


class Taxonomy:
    """The closed set of destinations, and the schema that enforces it.

    Built once per run from the configuration.  Holding the generated model and
    its JSON schema together matters because the two must not drift: the schema
    is what the provider is told to produce, and the model is what the answer is
    checked against.  Generating both from the same source is what makes
    "the model cannot name a folder that does not exist" a fact rather than a
    hope.
    """

    __slots__ = ("_model", "fingerprint", "labels", "slugs")

    def __init__(self, slugs: tuple[str, ...], labels: dict[str, str]) -> None:
        self.slugs = slugs
        self.labels = labels
        self.fingerprint = _fingerprint(slugs)
        self._model = _build_model(slugs)

    @property
    def model(self) -> type[BaseModel]:
        """The pydantic model an answer is validated against."""
        return self._model

    def json_schema(self) -> dict[str, Any]:
        """The JSON schema handed to the provider as the required output shape.

        Providers that support structured output enforce this on their side,
        which turns most malformed answers into no answer at all.  The
        validation on the way back is not redundant: a provider that ignores
        the schema, or one whose enforcement has a gap, must still fail closed.
        """
        return self._model.model_json_schema()

    def validate(self, payload: object) -> Classification:
        """Turn a provider's answer into a `Classification`, or refuse it.

        Raises `ClassificationError` with a message written for the model
        rather than for a developer: the engine feeds it back in a retry, so it
        has to describe what was wrong in terms the next attempt can act on.
        """
        try:
            validated = self._model.model_validate(payload)
        except ValidationError as exc:
            raise ClassificationError(describe_validation_error(exc)) from exc

        data = validated.model_dump()
        data["destination"] = str(data["destination"])
        return Classification.model_validate(data)


def build_taxonomy(config: Config) -> Taxonomy:
    """Derive the closed set of destinations from the configuration.

    Triage is always present and always last.  A category cannot collide with
    it — the leading underscore is outside the slug pattern the schema
    enforces — so its presence here cannot be shadowed by a user's category.
    """
    slugs = tuple(category.slug for category in config.categories)
    labels = {category.slug: category.label for category in config.categories}
    labels[TRIAGE_SLUG] = config.triage.label
    return Taxonomy(slugs=(*slugs, TRIAGE_SLUG), labels=labels)


def _fingerprint(slugs: tuple[str, ...]) -> str:
    """Digest the taxonomy, so a change to it invalidates cached answers.

    Sorted, because the cache should not miss merely because two categories
    were reordered in the file — that changes nothing about what answers are
    possible.
    """
    return hash_bytes(json.dumps(sorted(slugs), separators=(",", ":")).encode())[:16]


def _build_model(slugs: tuple[str, ...]) -> type[BaseModel]:
    """Generate a `Classification` whose `destination` is a closed enum.

    `Literal` rather than `enum.Enum`, matching the rest of the schema, and
    because it is what pydantic renders as a JSON-schema `enum` — which is the
    form a provider's structured-output mode understands.
    """
    destination = Literal[slugs]  # type: ignore[valid-type]
    model: type[BaseModel] = create_model(
        "TaxonomyClassification",
        __config__=ConfigDict(extra="forbid", frozen=True),
        destination=(destination, ...),
        title_slug=(TitleSlug, ...),
        doc_date=(date | None, None),
        confidence=(Annotated[float, Field(ge=0, le=1)], ...),
        reasoning=(Annotated[str, Field(max_length=MAX_REASONING_CHARS)], ""),
    )
    return model


def describe_validation_error(exc: ValidationError) -> str:
    """Say what was wrong in a sentence the next attempt can act on.

    Pydantic's own rendering names types and locations; a model needs to be
    told which field and what was expected of it.  One line per problem, at
    most a few, because this text is going back into a prompt.
    """
    problems: list[str] = []
    for error in exc.errors()[:4]:
        field = ".".join(str(part) for part in error["loc"]) or "the answer"
        message = error["msg"].removeprefix("Value error, ")
        problems.append(f"{field}: {message}")
    return "; ".join(problems) or "the answer did not match the required shape"
