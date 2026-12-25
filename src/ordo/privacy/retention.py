"""How long ordo keeps what it knows, and how to make it stop.

The mechanics of deleting live in `ordo.journal`; the *policy* lives here —
which rows are eligible, when the sweep runs, and what a purge must refuse to
do.  Splitting them that way keeps the store a store: it knows how to delete
rows atomically and has no opinion about whether now is a good time.

**A purge refuses to run while anything is pending.**  Strictly, only `--all`
needs that: `purge_older_than` already filters to terminal states, because an
operation still in flight describes a file whose fate is unresolved and
dropping its row would strand the file with nothing to reconcile against.  The
refusal is uniform anyway, because it turns the guarantee into one sentence a
person can hold — *purge never runs while a file's fate is open* — and the fix
is one command away.

**A purge says what it did not touch.**  It is the only ordo command that
destroys information for good; there is no trash for a database row and no
undo.  A command like that owes the user an accurate account of what remains,
and the list below is that account.  It is data rather than prose so that the
command and `PRIVACY.md` cannot drift apart.

Without a daemon there is no background sweep, so retention is applied by the
commands that already open the journal to write.  Never by one that only reads:
silently deleting rows somebody is about to read is a bad surprise, and an
export that erased part of what it was exporting would be indefensible.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ordo.config.models import Config
from ordo.errors import OrdoError
from ordo.journal.cache import ClassificationCache
from ordo.journal.embeddings import EmbeddingStore
from ordo.journal.store import Journal

__all__ = [
    "UNTOUCHED",
    "PurgeRefusedError",
    "PurgeReport",
    "enforce_retention",
    "pending_blocking_purge",
    "purge_everything",
    "purge_older_than",
]


@dataclass(frozen=True, slots=True)
class PurgeReport:
    """What a purge removed, and how it was scoped."""

    operations: int
    classifications: int
    scope: str

    @property
    def total(self) -> int:
        return self.operations + self.classifications

    def __bool__(self) -> bool:
        return self.total > 0


class PurgeRefusedError(OrdoError):
    """A purge was asked for while an operation was still in flight.

    An `OrdoError` so that a caller which forgets to handle it still produces
    the message rather than a traceback — `main()` renders any of them — while
    `ordo purge` catches it specifically to suggest the fix.  The same shape
    `ProviderError` has, and for the same reason.
    """


#: What a purge deliberately leaves behind, in the words the command prints.
#:
#: Data, not prose, because both `ordo purge` and `PRIVACY.md` say it and a
#: privacy promise that is written twice is a privacy promise that will one day
#: be true in one place only.
UNTOUCHED: tuple[tuple[str, str], ...] = (
    (
        "the trash",
        "the .trashinfo files beside your deleted files hold their original "
        "absolute paths. Erasing them would break your file manager's restore.",
    ),
    (
        "the organized files",
        "their names were composed from the classifier's slug, so a filename "
        "may describe what a document is.",
    ),
    (
        "the consent record",
        "purge erases what ordo knows about your documents; withdrawing "
        "permission is `ordo consent --revoke`.",
    ),
    (
        "your configuration",
        "config.toml holds your categories and destinations, which you wrote.",
    ),
)


def pending_blocking_purge(journal: Journal) -> int:
    """How many in-flight operations stand in the way of a purge."""
    return len(journal.pending())


def purge_older_than(
    journal: Journal,
    days: int,
    *,
    now: datetime | None = None,
) -> PurgeReport:
    """Remove finished operations, plans and remembered answers older than `days`."""
    _refuse_if_pending(journal)
    operations = journal.purge_older_than(days, now=now)
    classifications = ClassificationCache(journal).purge_older_than(days, now=now)
    # On the same clock, and for the same reason: a vector is derived from the
    # same text the cached answer is about, so outliving it would make
    # `retention_days` mean less than it says.
    classifications += EmbeddingStore(journal).purge_older_than(days, now=now)
    return PurgeReport(
        operations=operations,
        classifications=classifications,
        scope=f"older than {days} days",
    )


def purge_everything(journal: Journal) -> PurgeReport:
    """Remove every operation and every remembered answer."""
    _refuse_if_pending(journal)
    operations, classifications = journal.purge_everything()
    return PurgeReport(
        operations=operations,
        classifications=classifications,
        scope="everything",
    )


def enforce_retention(
    journal: Journal,
    config: Config,
    *,
    now: datetime | None = None,
) -> PurgeReport | None:
    """Apply `retention_days`, or `None` if it is switched off or blocked.

    Called by the commands that already write.  It returns `None` rather than
    raising when something is pending, because a person running `ordo scan` has
    asked to organize files and not to have the run abandoned over
    housekeeping — the same reconciliation that clears the way is one `ordo
    doctor` off, and `doctor` reports the backlog.
    """
    if not config.journal.enforce_retention:
        return None
    try:
        report = purge_older_than(journal, config.journal.retention_days, now=now)
    except PurgeRefusedError:
        # A separate pending check could go stale before the purge starts.
        return None
    return report if report else None


def _refuse_if_pending(journal: Journal) -> None:
    waiting = pending_blocking_purge(journal)
    if waiting:
        msg = (
            f"{waiting} operation(s) are still in flight, and purging now would "
            "leave those files with nothing to reconcile against. "
            "Run `ordo doctor` to resolve them, then try again."
        )
        raise PurgeRefusedError(msg)
