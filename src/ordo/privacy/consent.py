"""Permission for text to leave the machine, and what withdraws it.

The record is a file — `consent.json` in the state directory, mode `0600` —
and not a row in the journal.  The deciding argument is `ordo purge`.  If
consent lived in the journal, erasing your history would either revoke your
consent as a side effect, which is a surprise, or need a carve-out from "purge
erases the journal", which is an exception that rots.  A file sits outside that
question entirely and lets purge do the honest thing: erase the journal, and
say plainly that it left the consent record alone.

There is a second reason.  A consent record is a policy artifact, and a person
who wants to know what they agreed to should be able to read it with `cat` and
withdraw it with `rm`.  A row in SQLite is neither.

**What invalidates it is a fingerprint of what determines what gets sent**: the
provider, the host it goes to, the model that reads it, whether redaction was
in force, the list of fields, and the version of these terms.  Change any of
them and the record no longer describes what would happen, so it stops
counting.

`max_excerpt_chars` is deliberately *not* in the fingerprint, because the
comparison it needs is not equality.  Raising `[extract] max_chars` from four
thousand to thirty-two thousand sends eight times as much of every document
under a panel that said four thousand, and must invalidate.  Lowering it sends
less than was agreed to, and there is nothing to ask again about.  So it is
compared with `<=` alongside the fingerprint rather than folded into it.

Writing is atomic — a temporary file in the same directory, its mode set before
anything is written into it, then `os.replace`.  Deliberately not through
`ordo.safety.fsops`: that module is the allow-list funnel for the *user's*
files, the state directory is not one of its permitted roots, and widening it
so that ordo can write its own bookkeeping would be a real loss.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ordo.config.models import printable_host
from ordo.errors import ConsentError
from ordo.state import prepare_state_dir

__all__ = [
    "CONSENT_FIELDS",
    "POLICY_VERSION",
    "RECORD_VERSION",
    "RELAY_NOTE",
    "ConsentRecord",
    "ConsentTerms",
    "consent_path",
    "describe_mismatch",
    "load_consent",
    "revoke_consent",
    "store_consent",
]

#: The version of the terms themselves.  Bump it when what ordo sends changes,
#: or when what the panel promises changes — every existing record stops
#: counting and every user is asked again.  That is the intended cost.
POLICY_VERSION = "1"

#: Said wherever a `remote` provider has an address of this machine.  Ordo sees
#: the first server only, so it cannot promise that the text stops there.
RELAY_NOTE = (
    "This server is on your computer, but it can pass the text on to another "
    "one, as Ollama does with a cloud model."
)

#: The shape of the file on disk.  A record written by a newer ordo is refused
#: rather than read optimistically, matching how the journal treats a schema
#: from the future.
RECORD_VERSION = 1

#: Every field of the request, in the words the consent panel uses.  This is
#: part of the fingerprint, so adding one to the prompt invalidates every
#: record — which is exactly right: it is a new thing being sent.
CONSENT_FIELDS: tuple[str, ...] = (
    "the file's name",
    "its media type and its size in bytes",
    "an excerpt of the text inside it",
    "metadata the extractor read (a document's title and author, a photo's camera)",
)

_FILENAME = "consent.json"
_FINGERPRINT_LENGTH = 16


@dataclass(frozen=True, slots=True)
class ConsentTerms:
    """What a remote classification would send, and to whom.

    The thing a person agrees to.  Built from the configuration rather than
    stored, so that it always describes what ordo would do *now* — the record
    on disk is then checked against it.
    """

    provider: str
    host: str
    model: str
    max_excerpt_chars: int
    redacted: bool = True
    fields: tuple[str, ...] = CONSENT_FIELDS

    @property
    def fingerprint(self) -> str:
        """A digest of everything that must match exactly.

        `max_excerpt_chars` is absent on purpose; see the module docstring.
        """
        canonical = json.dumps(
            {
                "policy_version": POLICY_VERSION,
                "provider": self.provider,
                "host": self.host,
                "model": self.model,
                "redacted": self.redacted,
                "fields": list(self.fields),
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical.encode()).hexdigest()[:_FINGERPRINT_LENGTH]


@dataclass(frozen=True, slots=True)
class ConsentRecord:
    """A `ConsentTerms` that somebody agreed to, and when."""

    terms: ConsentTerms
    granted_at: str
    fingerprint: str
    policy_version: str = POLICY_VERSION
    record_version: int = RECORD_VERSION

    def as_json(self) -> dict[str, Any]:
        """The document written to disk, and the one `ordo export` includes."""
        return {
            "record_version": self.record_version,
            "policy_version": self.policy_version,
            "granted_at": self.granted_at,
            "fingerprint": self.fingerprint,
            "provider": self.terms.provider,
            "host": self.terms.host,
            "model": self.terms.model,
            "max_excerpt_chars": self.terms.max_excerpt_chars,
            "redacted": self.terms.redacted,
            "fields": list(self.terms.fields),
        }


def consent_path(state_dir: Path) -> Path:
    """Where the record lives.  One per state directory, so one per profile."""
    return state_dir / _FILENAME


def load_consent(state_dir: Path) -> ConsentRecord | None:
    """The record on disk, or `None` if there is not one.

    Raises `ConsentError` if a file is there but cannot be believed — damaged,
    or written by a version of ordo that knew something this one does not.
    Refusing is the only safe reading: the alternative is to treat an
    unparseable record as permission.
    """
    path = consent_path(state_dir)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        msg = f"cannot read the consent record at {path}: {exc}"
        raise ConsentError(msg) from exc

    try:
        payload = json.loads(raw)
    except ValueError as exc:
        msg = (
            f"the consent record at {path} is not readable JSON. "
            "Delete it and run `ordo consent` again."
        )
        raise ConsentError(msg) from exc

    if not isinstance(payload, dict):
        msg = f"the consent record at {path} is not an object"
        raise ConsentError(msg)

    version = payload.get("record_version")
    if not isinstance(version, int) or version > RECORD_VERSION:
        msg = (
            f"the consent record at {path} was written by a newer ordo "
            f"(format {version!r}, this build understands {RECORD_VERSION}). "
            "Refusing to read it rather than guess what was agreed to."
        )
        raise ConsentError(msg)

    try:
        return _record_from(payload)
    except (KeyError, TypeError, ValueError) as exc:
        msg = (
            f"the consent record at {path} is missing or malformed. "
            "Delete it and run `ordo consent` again."
        )
        raise ConsentError(msg) from exc


def store_consent(
    state_dir: Path,
    terms: ConsentTerms,
    *,
    now: datetime | None = None,
) -> ConsentRecord:
    """Write the record, atomically and readable only by its owner."""
    record = ConsentRecord(
        terms=terms,
        granted_at=(now or datetime.now(UTC)).astimezone(UTC).isoformat(),
        fingerprint=terms.fingerprint,
    )

    prepare_state_dir(state_dir)
    document = json.dumps(record.as_json(), indent=2, ensure_ascii=False) + "\n"
    path = consent_path(state_dir)

    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 — replaced, not closed by `with`
        mode="w",
        encoding="utf-8",
        dir=state_dir,
        prefix=".consent-",
        suffix=".tmp",
        delete=False,
    )
    temporary = Path(handle.name)
    try:
        with handle:
            # Before the content, not after: a window in which the terms are
            # world-readable is a window, however short.
            os.fchmod(handle.fileno(), 0o600)
            handle.write(document)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        msg = f"cannot write the consent record at {path}: {exc}"
        raise ConsentError(msg) from exc

    return record


def revoke_consent(state_dir: Path) -> bool:
    """Remove the record.  `False` if there was nothing to remove."""
    path = consent_path(state_dir)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        msg = f"cannot remove the consent record at {path}: {exc}"
        raise ConsentError(msg) from exc
    return True


def describe_mismatch(record: ConsentRecord | None, terms: ConsentTerms) -> str | None:
    """Why `record` does not cover `terms`, or `None` if it does.

    The message names what changed rather than saying the record is invalid,
    because "you consented to a different model" is actionable and "consent
    invalid" is not.
    """
    if record is None:
        return "there is no consent record"

    agreed = record.terms
    # A table rather than a chain of returns, so that the order the user is
    # told about a difference is visible in one place.  The most specific
    # difference comes first: "you agreed to a different model" is actionable,
    # "the terms no longer match" is not.
    differences = (
        (
            record.policy_version != POLICY_VERSION,
            f"the terms changed since you agreed to them "
            f"(policy {record.policy_version} → {POLICY_VERSION})",
        ),
        (
            agreed.provider != terms.provider,
            f"you agreed to the provider {agreed.provider!r}, not {terms.provider!r}",
        ),
        (
            agreed.host != terms.host,
            _different_host(agreed.host, terms.host),
        ),
        (
            agreed.model != terms.model,
            f"you agreed to the model {agreed.model!r}, not {terms.model!r}",
        ),
        (
            agreed.redacted != terms.redacted,
            "you agreed to send redacted text and this would not be redacted",
        ),
        (
            agreed.fields != terms.fields,
            "ordo now sends different fields than the ones you agreed to",
        ),
        (
            terms.max_excerpt_chars > agreed.max_excerpt_chars,
            f"you agreed to excerpts of at most {agreed.max_excerpt_chars} characters "
            f"and this would send up to {terms.max_excerpt_chars}",
        ),
        (
            record.fingerprint != terms.fingerprint,
            "the terms no longer match what you agreed to",
        ),
    )
    return next((message for differs, message in differences if differs), None)


def _different_host(agreed: str, configured: str) -> str:
    """Which two addresses differ, without the secret one of them may hold."""
    before, now = printable_host(agreed), printable_host(configured)
    if before == now:
        return (
            f"the address you agreed to, {before}, also had a user name, a password "
            "or a value after a '?' in it, which is not shown"
        )
    return f"you agreed to send this to {before}, not {now}"


def _record_from(payload: dict[str, Any]) -> ConsentRecord:
    """Rebuild a record from its document, refusing anything mistyped."""
    terms = ConsentTerms(
        provider=_string(payload, "provider"),
        host=_string(payload, "host"),
        model=_string(payload, "model"),
        max_excerpt_chars=_positive_int(payload, "max_excerpt_chars"),
        redacted=_boolean(payload, "redacted"),
        fields=tuple(str(field) for field in payload["fields"]),
    )
    return ConsentRecord(
        terms=terms,
        granted_at=_string(payload, "granted_at"),
        fingerprint=_string(payload, "fingerprint"),
        policy_version=_string(payload, "policy_version"),
        record_version=_positive_int(payload, "record_version"),
    )


def _string(payload: dict[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str):
        msg = f"{key} must be a string"
        raise TypeError(msg)
    return value


def _positive_int(payload: dict[str, Any], key: str) -> int:
    value = payload[key]
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        msg = f"{key} must be a positive integer"
        raise TypeError(msg)
    return value


def _boolean(payload: dict[str, Any], key: str) -> bool:
    value = payload[key]
    if not isinstance(value, bool):
        msg = f"{key} must be a boolean"
        raise TypeError(msg)
    return value
