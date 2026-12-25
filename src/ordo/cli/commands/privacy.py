"""`ordo consent`, `ordo purge` and `ordo export`.

Three commands about the same thing from three directions: what may leave, what
is kept, and what you are owed a copy of.

**Consent is typed, not confirmed.**  Every other yes/no in ordo is a
`Confirm.ask`, and a reflexive `y` is fine for "create this folder?".  It is not
fine for "send excerpts of your documents to a company".  There is also no
`--yes`: consent a script can grant on your behalf is not consent, and the cost
of that decision is that automated setup has one manual step.

**Purge with no scope erases nothing.**  It follows `ordo scan`'s `--apply`
rather than `ordo run`'s `--dry-run`, because it is the one command in ordo that
destroys information for good: there is no trash for a database row and no undo.
Bare `ordo purge` reports what exists and what you would type.

**Purge always says what it did not touch.**  The list comes from
`retention.UNTOUCHED` rather than being written here, so the command and
`PRIVACY.md` cannot come to disagree.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import typer
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.text import Text

from ordo import __version__
from ordo.classify.layer import consent_terms
from ordo.cli.context import AppContext
from ordo.cli.render import console, error, stdout_is_utf8, styled, warn
from ordo.config.models import is_loopback, printable_host
from ordo.journal.cache import ClassificationCache
from ordo.journal.store import Journal, OperationRecord
from ordo.privacy.consent import (
    POLICY_VERSION,
    RELAY_NOTE,
    ConsentRecord,
    ConsentTerms,
    consent_path,
    describe_mismatch,
    load_consent,
    revoke_consent,
    store_consent,
)
from ordo.privacy.redaction import Redactor, placeholder_for
from ordo.privacy.retention import (
    UNTOUCHED,
    PurgeRefusedError,
    PurgeReport,
    purge_everything,
    purge_older_than,
)
from ordo.visible import one_line, visible_json

__all__ = ["consent_command", "export_command", "purge_command"]

#: The word that records consent.  Exact, lowercase, and not a default.
_AGREEMENT = "agree"

#: How many times a mistyped word is treated as a typo rather than a refusal.
_ATTEMPTS = 3


def consent_command(
    context: AppContext,
    *,
    show: bool = False,
    revoke: bool = False,
) -> None:
    """Show what a remote provider would be sent, and record agreement to it."""
    state_dir = context.state_dir

    if revoke:
        removed = revoke_consent(state_dir)
        message = (
            "Consent withdrawn. A remote provider will now refuse to run."
            if removed
            else "There was no consent record to withdraw."
        )
        console.print(message)
        return

    config = context.config
    if show:
        _show_consent(context)
        return

    if config.classify.provider != "remote":
        # Consenting in the abstract is not consenting to anything: the panel
        # would have to invent a host and a model to describe.
        error(
            "your configuration does not use a remote provider "
            f"(classify.provider is {config.classify.provider!r}), so there is "
            "nothing to consent to. Set it, and its host, first."
        )
        raise typer.Exit(code=1)

    terms = consent_terms(config)
    console.print(_consent_panel(terms, config.classify.api_key_env))

    if not _typed_agreement():
        console.print("Nothing was recorded.")
        raise typer.Exit(code=1)

    record = store_consent(state_dir, terms)
    console.print(f"Recorded at {record.granted_at}, in {one_line(str(consent_path(state_dir)))}.")
    console.print(styled(("Withdraw it at any time with `ordo consent --revoke`.", "dim")))


def purge_command(
    context: AppContext,
    *,
    everything: bool = False,
    older_than: int | None = None,
    yes: bool = False,
) -> None:
    """Erase what ordo has recorded about your documents."""
    if older_than is not None and older_than < 1:
        error(
            f"--older-than needs a number of days, 1 or more, not {older_than}. "
            "Nothing was erased. To erase everything, run `ordo purge --all`."
        )
        raise typer.Exit(code=1)

    journal = context.journal
    erase: Callable[[], PurgeReport]
    if everything:
        scope = "everything ordo has recorded"
        erase = partial(purge_everything, journal)
    elif older_than is not None:
        scope = f"anything older than {older_than} days"
        erase = partial(purge_older_than, journal, older_than)
    else:
        _describe_what_exists(context)
        return

    if not yes and not Confirm.ask(
        f"Erase {scope}? This cannot be undone", default=False, console=console
    ):
        console.print("Nothing was erased.")
        return

    try:
        report = erase()
    except PurgeRefusedError as exc:
        error(str(exc))
        raise typer.Exit(code=1) from exc
    except OverflowError as exc:
        error("the period is too long. Nothing was erased.")
        raise typer.Exit(code=1) from exc

    console.print(
        f"Removed {report.operations} operation(s) and "
        f"{report.classifications} remembered classification(s)."
    )
    console.print(_untouched_table())


def export_command(
    context: AppContext,
    *,
    output: Path | None = None,
    redact: bool = False,
    force: bool = False,
) -> None:
    """Write out everything ordo has recorded, as one JSON document."""
    document = _export_document(context, redact=redact)
    escape = output is None and not stdout_is_utf8()
    rendered = json.dumps(document, indent=2, ensure_ascii=escape) + "\n"

    if output is None:
        # Plain `print`, as `ordo extract --json` does: this output is for
        # another program, so it must be the bytes and nothing else.  What a
        # terminal would obey is escaped, which JSON reads back the same.
        print(visible_json(rendered), end="")
        return

    try:
        output = output.expanduser()
    except RuntimeError as exc:
        error(f"Could not write {output}: {exc}")
        raise typer.Exit(code=1) from exc

    try:
        if not force and output.exists() and not output.is_dir():
            error(f"{output} already exists. Pass --force to replace it.")
            raise typer.Exit(code=1)

        mode = _write_export_file(output, rendered)
    except OSError as exc:
        error(f"Could not write {output}: {exc.strerror or exc}")
        raise typer.Exit(code=1) from exc

    private = mode is not None and not mode & (stat.S_IRWXG | stat.S_IRWXO)
    promise = ", readable only by you" if private else ""
    console.print(f"Wrote {one_line(str(output))} ({len(rendered)} bytes{promise}).")
    if mode is not None and not private:
        warn(
            "this disk did not keep the file private, so other people who use this "
            "computer may be able to read it."
        )
    if not redact:
        warn("this file is not redacted. Use --redact before attaching it to a bug report.")


def _write_export_file(output: Path, rendered: str) -> int | None:
    """Write the export atomically with mode 0600, preserving symlinks and special files.

    Returns the mode the file really has, or `None` for a special file.  FAT and
    others accept `fchmod` without an error and without doing it.
    """
    # Check output.stat() first so the kernel resolves magic links like /dev/stdout
    # (which can point to /proc/PID/fd/pipe:[...] that Path.resolve() breaks).
    try:
        output_stat = output.stat()
    except FileNotFoundError:
        output_stat = None

    if output_stat is not None and stat.S_ISDIR(output_stat.st_mode):
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), str(output))

    # Special files such as /dev/stdout or FIFOs cannot be atomically replaced via rename.
    if output_stat is not None and not stat.S_ISREG(output_stat.st_mode):
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(rendered)
        return None

    # Follow an existing symlink to a regular (or not-yet-created) file so we replace
    # the target rather than replacing the symlink itself.
    target = output.resolve(strict=False) if output.is_symlink() else output

    # 0600 before any content, because this file holds every filename ordo has
    # ever organized — the most revealing thing it can produce.
    fd, tmp_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=".ordo-export-",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        mode = os.fstat(fd).st_mode
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(target)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise
    return mode


def _show_consent(context: AppContext) -> None:
    """Report the record and whether it still covers the configuration."""
    record = load_consent(context.state_dir)
    if record is None:
        console.print("No consent record. A remote provider would refuse to run.")
        return

    console.print(
        f"Agreed at {one_line(record.granted_at)}, under policy {one_line(record.policy_version)}."
    )
    console.print(f"  host  {one_line(printable_host(record.terms.host))}")
    console.print(f"  model {one_line(record.terms.model)}")
    console.print(f"  up to {record.terms.max_excerpt_chars} characters per file, redacted")

    if context.config.classify.provider != "remote":
        console.print(
            styled(("Your configuration does not currently use a remote provider.", "dim"))
        )
        return

    mismatch = describe_mismatch(record, consent_terms(context.config))
    if mismatch is None:
        console.print(styled(("It matches your configuration.", "green")))
    else:
        warn(f"it no longer covers your configuration: {mismatch}")


def _consent_panel(terms: ConsentTerms, api_key_env: str) -> Panel:
    """Exactly what would be sent, in a border, because it must not be skimmed.

    A real `Panel` where the rest of ordo uses borderless tables.  This is the
    one screen where a person is agreeing to something on the strength of
    having read it, and the border is what marks it as different.
    """
    lines = [
        "ordo would send, for each file no rule matched:",
        "",
    ]
    lines.extend(f"  • {field}" for field in terms.fields)
    lines.extend(
        [
            "",
            f"  to      {one_line(terms.host)}",
            f"  model   {one_line(terms.model)}",
            f"  at most {terms.max_excerpt_chars} characters of text per file",
            "",
            *([RELAY_NOTE, ""] if is_loopback(terms.host) else []),
            "Personal data is removed first, and that cannot be switched off: CPF,",
            "CNPJ, cards, phones, e-mail, PIX keys and API tokens become typed",
            "placeholders like [CPF]. Names are NOT removed — catching those needs a",
            "lexicon, and one with a gap in it would fail silently.",
            "",
            "The file itself never leaves. Only text, and never more than the ceiling",
            "above. Run `ordo extract --redact <file>` to see it for yourself first.",
            "",
            "What happens to it after that is that provider's policy, not ordo's.",
            f"Your API key is read from ${one_line(api_key_env)}, never from the config file.",
        ]
    )
    return Panel(
        Text("\n".join(lines)),
        title="What would leave this machine",
        subtitle=f"policy {POLICY_VERSION}",
        border_style="yellow",
    )


def _typed_agreement() -> bool:
    """Require the word, not a keystroke.  See the module docstring."""
    console.print()
    for _ in range(_ATTEMPTS):
        typed = Prompt.ask(
            f"Type [bold]{_AGREEMENT}[/bold] to record this, or anything else to cancel",
            console=console,
        )
        if typed.strip().lower() == _AGREEMENT:
            return True
        if typed.strip():
            return False
    return False


def _describe_what_exists(context: AppContext) -> None:
    """The no-scope form: report, and say what you would type."""
    journal = context.journal
    operations = sum(journal.count_by_state().values())
    remembered, _ = ClassificationCache(journal).totals()
    retention = context.config.journal.retention_days

    console.print(
        f"{operations} recorded operation(s) and {remembered} remembered "
        f"classification(s), kept for {retention} days."
    )
    declined = journal.count_by_state().get("rejected", 0)
    if declined:
        # Erasing a rejection is not only forgetting: it un-decides something.
        # Purge already says what it does not touch; this is the other half —
        # what erasing actually costs.
        console.print(
            Text(
                f"{declined} of them are moves you rejected in `ordo review`. Erasing "
                "those forgets the rejection too, so ordo will ask about those files "
                "again.",
                style="dim",
            )
        )
    console.print()
    console.print("This command erases for good — there is no trash for a database row.")
    hints = (
        (f"ordo purge --older-than {retention}", "apply your retention now"),
        ("ordo purge --all", "erase all of it"),
    )
    width = max(len(command) for command, _ in hints)
    for command, what in hints:
        console.print(styled("  ", (f"{command:<{width}}", "bold"), f"   {what}"))
    console.print(_untouched_table())


def _untouched_table() -> Table:
    """What a purge leaves behind, from the one place that list is written."""
    table = Table(show_header=False, box=None, padding=(0, 2, 0, 0))
    table.add_column(style="bold")
    table.add_column()
    table.add_row("", "")
    table.add_row("not touched", "")
    for what, why in UNTOUCHED:
        table.add_row(f"  {what}", Text(why))
    return table


def _export_document(context: AppContext, *, redact: bool) -> dict[str, Any]:
    """Everything on record, as one self-describing object."""
    journal = context.journal
    redactor = Redactor() if redact else None
    record = load_consent(context.state_dir)

    return {
        "ordo_version": __version__,
        "policy_version": POLICY_VERSION,
        "redacted": redact,
        "consent": None if record is None else _consent_json(record, redact=redact),
        "operations": [_operation_json(row, redactor) for row in journal.iter_all()],
        "classifications": _classifications_json(journal, redactor),
    }


def _consent_json(record: ConsentRecord, *, redact: bool) -> dict[str, Any]:
    """The consent record, without any secret an old one has in its host.

    The configuration refuses such a host now, but a record written before it
    did is still on disk.  The rest of the record is what the person chose, and
    says nothing about a document.
    """
    document = record.as_json()
    host = printable_host(record.terms.host)
    if redact and host != record.terms.host:
        hidden = placeholder_for("TOKEN")
        document["host"] = (
            host.replace("://", f"://{hidden}@", 1)
            if "@" in record.terms.host
            else f"{host}?{hidden}"
        )
    return document


def _operation_json(record: OperationRecord, redactor: Redactor | None) -> dict[str, Any]:
    """One journal row, with its free text optionally redacted."""

    def clean(value: str | None) -> str | None:
        return value if value is None or redactor is None else _shareable(value, redactor)

    return {
        "id": record.id,
        "uuid": record.uuid,
        "state": record.state,
        "mode": record.mode,
        "source_path": clean(str(record.source_path)),
        "planned_path": clean(str(record.planned_path)),
        "applied_path": None if record.applied_path is None else clean(str(record.applied_path)),
        "category": record.category,
        "decided_by": record.decided_by,
        "decision_detail": clean(record.decision_detail),
        "confidence": record.confidence,
        "reasoning": clean(record.reasoning),
        "content_hash": record.content_hash,
        "hash_algorithm": record.hash_algorithm,
        "size_bytes": record.size_bytes,
        "error": clean(record.error),
        "created_at": record.created_at,
        "applied_at": record.applied_at,
        "undone_at": record.undone_at,
        "rejected_at": record.rejected_at,
    }


def _shareable(value: str, redactor: Redactor) -> str:
    """Free text for a copy that somebody else will read.

    Cleaned before any detector looks, as a file's name is before it is sent.
    That may close up a run of spaces in a path, which is fine here: this copy
    is for reading, and nothing is ever restored from it.
    """
    return redactor.redact_line(value).text


def _classifications_json(journal: Journal, redactor: Redactor | None) -> list[dict[str, Any]]:
    """The remembered answers, read without disturbing their hit counts.

    Deliberately not through `ClassificationCache.get`, which bumps `hits` and
    stamps `used_at`: an export is a read, and a read that writes would make
    exporting change the thing being exported.
    """
    with journal.transaction() as cursor:
        cursor.execute(
            """
            SELECT content_hash, prompt_version, category, title_slug, doc_date,
                   confidence, reasoning, decided_by, model, created_at, hits
              FROM classifications ORDER BY created_at
            """
        )
        rows = cursor.fetchall()

    return [
        {
            key: (
                _shareable(row[key], redactor)
                if redactor is not None and key in {"reasoning", "title_slug"} and row[key]
                else row[key]
            )
            for key in row.keys()  # noqa: SIM118 — sqlite3.Row has no __iter__ over keys
        }
        for row in rows
    ]
