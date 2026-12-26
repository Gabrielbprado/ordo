"""`ordo init` and `ordo doctor`."""

from __future__ import annotations

import os
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import typer
from rich.prompt import Confirm, InvalidResponse, Prompt
from rich.table import Table
from rich.text import Text

from ordo.classify.layer import consent_terms
from ordo.classify.providers import (
    CloudModelError,
    LocalModelCheck,
    OllamaProvider,
    ProviderError,
)
from ordo.cli.context import AppContext
from ordo.cli.render import console, error, shorten, styled
from ordo.cli.template import render_config
from ordo.config.defaults import SUGGESTED_CATEGORIES, SUGGESTED_RULES
from ordo.config.loader import parse_config
from ordo.config.models import Config, is_loopback
from ordo.errors import ConfigError, ConfigExistsError, ConsentError, JournalError, OrdoError
from ordo.extract.builtins.ocr import OCR_NAME, OCR_TOOL, TESSERACT_HINT
from ordo.extract.builtins.pdf import PDF_TOOL, POPPLER_HINT
from ordo.extract.registry import Registry, build_registry
from ordo.extract.sandbox import tool_available
from ordo.journal.embeddings import EmbeddingStore
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal
from ordo.pipeline.approval import stale_reason
from ordo.privacy.consent import RELAY_NOTE, describe_mismatch, load_consent
from ordo.privacy.retention import enforce_retention
from ordo.safety.forbidden import forbidden_reason
from ordo.safety.fsops import ensure_directory
from ordo.safety.naming import CANNOT_LINK
from ordo.trash import trash_root_for
from ordo.visible import one_line

__all__ = [
    "build_config",
    "create_destinations",
    "doctor_command",
    "init_command",
    "suggested_categories",
    "suggested_folders",
    "write_config",
]

_USER_DIRS = Path(".config/user-dirs.dirs")


class _FolderPrompt(Prompt):
    """A question whose default is a path.  What it returns is the path as it is.

    An answer is asked again unless it is a whole path: `Downloads` could mean
    the one in the home folder or the one in the current folder, and ordo does
    not guess.  Accepting the default is not an answer, so it never loops.
    """

    example = ""

    def render_default(self, default: object) -> Text:
        return Text(f"({one_line(str(default))})", "prompt.default")

    def process_response(self, value: str) -> str:
        answer = super().process_response(value)
        try:
            whole = Path(answer).expanduser().is_absolute()
        except RuntimeError:  # `~somebody`, and there is nobody with that name
            whole = False
        if not whole:
            raise InvalidResponse(
                Text(
                    f"Please type the whole path, starting with / or ~/, such as {self.example}",
                    "prompt.invalid",
                )
            )
        return answer


def _ask_folder(question: str, default: Path, *, home: Path) -> Path:
    prompt = _FolderPrompt(question, console=console)
    prompt.example = shorten(default, home=home)
    return Path(prompt(default=str(default))).expanduser()


def xdg_user_dir(name: str, fallback: str, *, home: Path | None = None) -> Path:
    """Read a directory from `user-dirs.dirs`, honouring localized names.

    On a Brazilian Portuguese desktop the documents folder is `Documentos`,
    not `Documents`; guessing the English name would quietly create a second,
    empty folder next to the one the user actually uses.
    """
    home = home or Path.home()
    definitions = home / _USER_DIRS
    key = f"XDG_{name}_DIR"
    if definitions.is_file():
        for line in definitions.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped.startswith(key):
                continue
            _, _, value = stripped.partition("=")
            value = value.strip().strip('"')
            if value.startswith("$HOME/"):
                return home / value[len("$HOME/") :]
            if value:
                return Path(value)
    return home / fallback


def suggested_folders(home: Path) -> tuple[Path, Path]:
    """The folder to look at, and the one for organized files, as the desktop names them."""
    return (
        xdg_user_dir("DOWNLOAD", "Downloads", home=home),
        xdg_user_dir("DOCUMENTS", "Documents", home=home),
    )


def suggested_categories(documents: Path) -> list[tuple[str, str, Path, str]]:
    return [
        (slug, label, documents / relative, description)
        for slug, label, relative, description in SUGGESTED_CATEGORIES
    ]


def build_config(
    *,
    home: Path,
    watch: Path,
    documents: Path,
    categories: list[tuple[str, str, Path, str]],
) -> tuple[Config, bytes]:
    """The configuration for these folders, and the file that says so.

    It touches nothing.  Raises `ConfigError` if ordo could not load that file
    afterwards, so that what is there stays until there is something to put in
    its place.
    """
    slugs = {slug for slug, _, _, _ in categories}
    body = render_config(
        home=home,
        watch_paths=[watch],
        triage=documents / "_triagem",
        categories=categories,
        rules=[rule for rule in SUGGESTED_RULES if rule[1] in slugs],
    )
    try:
        return parse_config(body), body.encode()
    except UnicodeEncodeError as exc:
        raise ConfigError(str(exc)) from exc


def init_command(
    context: AppContext,
    *,
    force: bool = False,
    accept_defaults: bool = False,
) -> None:
    """Write a commented configuration, asking before assuming anything."""
    home = Path.home()

    if context.config_path.exists() and not force:
        raise _already_there(context.config_path)

    console.print(styled(("ordo setup", "bold"), "\n"))
    console.print(
        styled(
            "ordo starts in ",
            ("shadow mode", "bold"),
            ": it records what it would do and "
            "moves nothing. You decide when to give it autonomy.\n",
        )
    )

    downloads, documents = suggested_folders(home)
    if not accept_defaults:
        downloads = _ask_folder("Folder to watch", downloads, home=home)
        documents = _ask_folder("Where organized files should go", documents, home=home)

    chosen = suggested_categories(documents)
    if not accept_defaults:
        chosen = _choose_categories(chosen)

    try:
        config, content = build_config(
            home=home, watch=downloads, documents=documents, categories=chosen
        )
    except ConfigError as exc:
        error(
            f"No configuration was written, because ordo could not load it afterwards.\n\n{exc}",
            multiline=True,
        )
        raise typer.Exit(code=1) from exc

    try:
        write_config(context.config_path, content, replace=force)
    except ConfigExistsError as exc:
        raise _already_there(context.config_path) from exc
    console.print(
        styled(
            "\n", ("✓", "green"), f" configuration written to {one_line(str(context.config_path))}"
        )
    )

    created = create_destinations(config.allowed_roots)
    console.print(styled(("✓", "green"), f" {created} destination folder(s) ready"))

    _report_classifier_availability()

    console.print(
        styled(
            "\nNext steps:\n  ",
            ("ordo doctor", "bold"),
            "           check the environment\n  ",
            (f"ordo scan {shorten(downloads, home=home)}", "bold"),
            "  see what it would do with what is already there\n  ",
            ("ordo history", "bold"),
            "          list the decisions it recorded",
        )
    )


def _already_there(path: Path) -> typer.Exit:
    error(f"{path} already exists. Use --force to overwrite it.")
    return typer.Exit(code=1)


def write_config(path: Path, content: bytes, *, replace: bool) -> None:
    """Put `content` at `path` whole, or leave what was there.

    Without `replace`, what was there stays even if it got there a moment ago,
    and `ConfigExistsError` is raised.
    """
    path = path.resolve()  # a link, as people who keep their settings in git have, stays one
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        with temporary.open("xb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        if not replace:
            _put_where_nothing_is(path, temporary)
            return
        if path.exists():
            shutil.copymode(path, temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _put_where_nothing_is(path: Path, temporary: Path) -> None:
    """Give the content of `temporary` the name `path`, unless something has it.

    The system decides, so that nobody can take the name between a look and this.
    """
    try:
        try:
            path.hardlink_to(temporary)
        except OSError as exc:
            if exc.errno not in CANNOT_LINK:
                raise
            with path.open("xb") as file:  # takes the name, where files have only one
                taken = os.fstat(file.fileno())
            try:
                temporary.replace(path)
            except BaseException:
                _give_back(path, taken)
                raise
    except FileExistsError as exc:
        msg = f"{path} already exists, and it was left as it is"
        raise ConfigExistsError(msg) from exc


def _give_back(path: Path, taken: os.stat_result) -> None:
    """Delete the empty file that took the name `path`, if it is still that one, and empty."""
    with suppress(OSError):  # what went wrong before this is what matters
        now = path.lstat()
        if (
            os.path.samestat(now, taken)
            and now.st_size == 0
            and now.st_mtime_ns == taken.st_mtime_ns  # a new file can get the same number
        ):
            path.unlink()


def _choose_categories(
    suggested: list[tuple[str, str, Path, str]],
) -> list[tuple[str, str, Path, str]]:
    console.print(
        styled("\n", ("Suggested categories", "bold"), " (the closed set of destinations):")
    )
    return [
        category
        for category in suggested
        if Confirm.ask(
            Text(one_line(f"  {category[1]} → {category[2]}")), default=True, console=console
        )
    ]


def create_destinations(roots: tuple[Path, ...]) -> int:
    for root in roots:
        ensure_directory(root, allowed_roots=roots)
    return len(roots)


def _report_classifier_availability() -> None:
    """Say plainly whether a local model is available, without installing anything."""
    if shutil.which("ollama"):
        console.print(
            styled(
                ("✓", "green"),
                " Ollama found — content classification is off by default; set ",
                ("enabled = true", "bold"),
                " under ",
                ("[classify]", "bold"),
                " to run a local model with nothing leaving this machine.",
            )
        )
    else:
        console.print(
            styled(
                ("•", "yellow"),
                " Ollama not found, and not needed: ordo files by your rules and by the words "
                "in common documents, and what they do not settle goes to triage. "
                "Install Ollama and set ",
                ("enabled = true", "bold"),
                " under ",
                ("[classify]", "bold"),
                " to have a local model read those files instead.",
            )
        )


@dataclass(frozen=True, slots=True)
class Check:
    """One diagnostic and its outcome."""

    name: str
    ok: bool
    detail: str
    fatal: bool = True
    #: Whether `detail` is laid out in lines, rather than one that may quote a name.
    multiline: bool = False


def doctor_command(context: AppContext) -> None:
    """Check the environment and say exactly what to fix."""
    checks = list(_run_checks(context))

    table = Table(show_header=False, box=None)
    table.add_column(no_wrap=True)
    table.add_column(no_wrap=True)
    table.add_column(overflow="fold")

    for check in checks:
        if check.ok:
            mark, style = "✓", "green"
        elif check.fatal:
            mark, style = "✗", "red"
        else:
            mark, style = "•", "yellow"
        detail = check.detail if check.multiline else one_line(check.detail)
        table.add_row(Text(mark, style=style), one_line(check.name), detail)

    console.print(table)

    problems = [c for c in checks if not c.ok and c.fatal]
    if problems:
        console.print(styled("\n", (f"{len(problems)} problem(s) to fix.", "bold red")))
        raise typer.Exit(code=1)
    console.print(styled("\n", ("All good.", "bold green")))


def _run_checks(context: AppContext) -> list[Check]:
    checks = [_check_not_root()]

    try:
        config = context.config
    except ConfigError as exc:
        checks.append(Check("configuration", ok=False, detail=str(exc), multiline=True))
        return checks

    checks.append(Check("configuration", ok=True, detail=f"{context.config_path} — valid"))
    checks.append(
        Check(
            "mode",
            ok=True,
            detail=f"{config.mode}"
            + (" — nothing will be moved" if config.mode == "shadow" else ""),
            fatal=False,
        )
    )
    checks.extend(_check_watch_folders(config.watch))
    checks.extend(_check_destinations(config.allowed_roots))
    checks.append(_check_procfs())
    checks.extend(_check_extraction(config))
    checks.extend(_check_classification(config))
    checks.extend(_check_privacy(context, config))
    checks.append(_check_trash())
    checks.extend(_check_neighbours(context, config))
    checks.extend(_check_journal(context, config))
    _sweep_expired(context, config)
    return checks


def _check_procfs() -> Check:
    """`/proc/self/fd` has to exist, and ordo has assumed so since phase one.

    Every file ordo reads or moves is referred to through a descriptor path
    rather than a name, which is what makes a swap between checking a file and
    acting on it impossible.  Without procfs that mechanism does not work at
    all, so this is fatal rather than a warning — and stating it as a check is
    better than having it fail obscurely somewhere else.
    """
    present = Path("/proc/self/fd").is_dir()
    return Check(
        "procfs",
        ok=present,
        detail=(
            "/proc/self/fd is available"
            if present
            else "/proc is not mounted; ordo refers to files by descriptor, "
            "and none of its guarantees hold without it"
        ),
    )


def _check_extraction(config: Config) -> list[Check]:
    """Report the extractors, the tools they need, and any plugins."""
    if not config.extract.enabled:
        return [
            Check(
                "extraction",
                ok=True,
                detail="disabled in [extract]; files will be routed by name and size only",
                fatal=False,
            )
        ]

    registry = build_registry(
        allow_plugins=config.extract.allow_plugins,
        disabled=config.extract.disabled_extractors,
    )
    checks = [
        Check(
            "extractors",
            ok=True,
            detail=f"{len(registry.extractors)} available: {', '.join(registry.names())}",
            fatal=False,
        )
    ]

    # A missing pdftotext degrades rather than breaks: PDFs keep being routed
    # by their name.  So the check is not fatal, and it names the package for
    # both major distribution families rather than saying "install poppler".
    found = tool_available(PDF_TOOL)
    checks.append(
        Check(
            PDF_TOOL,
            ok=found is not None,
            detail=(
                found
                if found is not None
                else f"not installed; PDFs cannot be read by content. To fix: {POPPLER_HINT}."
            ),
            fatal=False,
        )
    )

    if OCR_NAME in registry.names():
        checks.append(_check_ocr())

    checks.extend(_check_plugins(config, registry))

    # A name here that matches nothing is almost always a typo, and a typo in
    # a disable list silently leaves an extractor enabled.
    unknown = set(config.extract.disabled_extractors) - set(registry.names())
    if unknown:
        checks.append(
            Check(
                "disabled_extractors",
                ok=False,
                detail=f"names nothing that exists: {', '.join(sorted(unknown))}",
                fatal=False,
            )
        )
    return checks


def _check_ocr() -> Check:
    """Whether scanned PDFs can be read.  Without it they wait in triage."""
    found = tool_available(OCR_TOOL)
    return Check(
        OCR_TOOL,
        ok=found is not None,
        detail=(
            found
            if found is not None
            else f"not installed; scanned PDFs cannot be read. To fix: {TESSERACT_HINT}."
        ),
        fatal=False,
    )


#: Where files go while the model that was turned on cannot be asked.
_WITHOUT_THE_MODEL = "what neither a rule nor the words in a file settle goes to triage"


def _check_classification(config: Config) -> list[Check]:
    """Report whether a model is configured, and whether it can be reached.

    Never fatal.  With it off, ordo files by rule and by the words in the
    document; with it on and the daemon down, what those leave goes to triage
    with a reason recorded.  Neither is a broken installation, and `doctor`
    should not say a thing is wrong when the rest of the cascade does the work.
    """
    section = config.classify
    if not section.enabled:
        return [
            Check(
                "classification",
                ok=True,
                detail=(
                    "off; files are routed by rule, then by the words in the document, "
                    "then triage. Set enabled = true under [classify] to have a local "
                    "model read the rest."
                    if config.extract.enabled
                    else "off, and so is reading documents: files are routed by rule, then triage"
                ),
                fatal=False,
            )
        ]

    if not config.asks_a_model:
        return [
            Check(
                "classification",
                ok=False,
                detail=(
                    "on, but the model is not used: enabled = false under [extract] keeps "
                    "ordo from looking inside files. They are routed by rule, then triage. "
                    "Set enabled = true under [extract] to use the model."
                ),
                fatal=False,
            )
        ]

    if section.provider == "remote":
        return [
            Check(
                "classification",
                ok=True,
                detail=(
                    f"remote — {section.model} at {section.host}. "
                    "Excerpts leave this machine, redacted, once you have consented. "
                    f"{RELAY_NOTE + ' ' if is_loopback(section.host) else ''}"
                    "Reachability is not tested here: a diagnostic that contacts a "
                    "third party has told the third party something."
                ),
                fatal=False,
            )
        ]

    provider = OllamaProvider(model=section.model, host=section.host)
    reachable = provider.available()
    refusal = _why_nothing_is_sent(section.host, section.model) if reachable else None
    return [
        Check(
            "classification",
            ok=True,
            detail=f"{section.provider} — {section.model} at {section.host}",
            fatal=False,
        ),
        Check(
            "model",
            ok=reachable and refusal is None,
            detail=(
                f"{refusal}. As it stands, {_WITHOUT_THE_MODEL}."
                if refusal is not None
                else "reachable, and the model is pulled"
                if reachable
                else (
                    f"{section.host} did not answer, or does not have {section.model}. "
                    f"Start Ollama and run: ollama pull {section.model}. "
                    f"Until then, {_WITHOUT_THE_MODEL}."
                )
            ),
            fatal=False,
        ),
    ]


def _why_nothing_is_sent(host: str, model: str) -> ProviderError | None:
    """Why a scan would send no text to `model`, or `None` when it would."""
    try:
        LocalModelCheck().require(host=host, model=model, timeout_seconds=2.0)
    except ProviderError as exc:
        return exc
    return None


def _check_privacy(context: AppContext, config: Config) -> list[Check]:
    """Consent, the API key, and how much history is due to be removed.

    Consent and the key are **fatal** when a remote provider is configured, and
    that is the difference between them and a model that is not running: a down
    Ollama sends files to triage, while this is a configuration asking for
    something ordo will refuse to do at all.  `doctor` should say so before the
    user finds out from a scan that stops.
    """
    checks: list[Check] = []

    if config.asks_a_model and config.classify.provider == "remote":
        checks.extend(_check_consent(context, config))
        checks.append(_check_api_key(config))

    redacting = "the local model too" if config.privacy.redact_local else "anything that leaves"
    checks.append(
        Check(
            "redaction",
            ok=True,
            detail=(
                f"personal data is removed from {redacting}."
                # The command refuses to read anything while [extract] is off.
                + (
                    " Run `ordo extract --redact <file>` to see it for yourself."
                    if config.extract.enabled
                    else ""
                )
            ),
            fatal=False,
        )
    )
    checks.append(_check_retention(context, config))
    return checks


def _check_consent(context: AppContext, config: Config) -> list[Check]:
    """Whether a record exists and still describes what would happen."""
    try:
        record = load_consent(context.state_dir)
    except ConsentError as exc:
        return [Check("consent", ok=False, detail=str(exc))]

    mismatch = describe_mismatch(record, consent_terms(config))
    if mismatch is None:
        assert record is not None
        return [
            Check(
                "consent",
                ok=True,
                detail=f"agreed at {record.granted_at}, and it still matches this configuration",
                fatal=False,
            )
        ]
    return [
        Check(
            "consent",
            ok=False,
            detail=f"{mismatch}. Run `ordo consent`; until then a scan will refuse to run.",
        )
    ]


def _check_api_key(config: Config) -> Check:
    """The key comes from the environment, so its absence is checkable here."""
    variable = config.classify.api_key_env
    present = bool(os.environ.get(variable, "").strip())
    return Check(
        "api key",
        ok=present,
        detail=(
            f"${variable} is set"
            if present
            else (
                f"${variable} is unset. ordo reads the key from the environment and "
                "never from the config file, so set it in your shell or systemd unit."
            )
        ),
    )


def _check_retention(context: AppContext, config: Config) -> Check:
    """How much is on record, and how much the next run will remove."""
    section = config.journal
    if not section.enforce_retention:
        return Check(
            "retention",
            ok=True,
            detail=(
                f"kept for {section.retention_days} days, but enforce_retention is false: "
                "nothing is removed until you run `ordo purge`."
            ),
            fatal=False,
        )

    try:
        due = context.journal.count_older_than(section.retention_days)
    except JournalError as exc:  # pragma: no cover — reported by the journal check
        return Check("retention", ok=True, detail=str(exc), fatal=False)

    return Check(
        "retention",
        ok=True,
        detail=(
            f"kept for {section.retention_days} days"
            + (f"; {due} expired operation(s) will be removed on the next run" if due else "")
        ),
        fatal=False,
    )


def _check_plugins(config: Config, registry: Registry) -> list[Check]:
    """Say what is installed, and whether any of it was allowed to run."""
    available = registry.available
    failures = registry.failures

    if not available:
        detail = "none installed"
    elif not config.extract.allow_plugins:
        detail = (
            f"{len(available)} installed but not loaded: {', '.join(available)}. "
            "Loading one runs its code inside ordo; set allow_plugins = true in "
            "[extract] if you trust it."
        )
    else:
        detail = f"{len(available)} installed and loaded: {', '.join(available)}"

    checks = [Check("extractor plugins", ok=True, detail=detail, fatal=False)]
    checks.extend(
        Check(
            f"plugin {failure.entry_point}",
            ok=False,
            detail=f"could not be loaded: {failure.reason}",
            fatal=False,
        )
        for failure in failures
    )
    return checks


def _check_not_root() -> Check:
    if os.getuid() == 0:
        return Check(
            "privileges",
            ok=False,
            detail=(
                "ordo is running as root. It moves files on its own and must not "
                "have permission to touch anything outside your account. Run it "
                "as a normal user, via `systemd --user`."
            ),
        )
    return Check("privileges", ok=True, detail=f"unprivileged user (uid {os.getuid()})")


def _check_watch_folders(folders: tuple[object, ...]) -> list[Check]:
    checks: list[Check] = []
    for folder in folders:
        path: Path = folder.path  # type: ignore[attr-defined]
        if not path.is_dir():
            checks.append(
                Check(f"watching {shorten(path)}", ok=False, detail="the folder does not exist")
            )
        elif not os.access(path, os.R_OK):
            checks.append(Check(f"watching {shorten(path)}", ok=False, detail="not readable"))
        else:
            checks.append(Check(f"watching {shorten(path)}", ok=True, detail="readable"))
    if not folders:
        checks.append(
            Check("watched folders", ok=False, detail="none declared; add a [[watch]] section")
        )
    return checks


def _check_destinations(roots: tuple[Path, ...]) -> list[Check]:
    checks: list[Check] = []
    for root in roots:
        reason = forbidden_reason(root.resolve())
        if reason is not None:  # pragma: no cover — config validation catches this first
            checks.append(Check(f"destination {shorten(root)}", ok=False, detail=reason))
            continue
        try:
            ensure_directory(root, allowed_roots=roots)
        except OrdoError as exc:
            checks.append(Check(f"destination {shorten(root)}", ok=False, detail=str(exc)))
            continue
        writable = os.access(root, os.W_OK)
        checks.append(
            Check(
                f"destination {shorten(root)}",
                ok=writable,
                detail="ready" if writable else "not writable",
            )
        )
    return checks


def _check_trash() -> Check:
    try:
        root = trash_root_for(Path.home())
    except OrdoError as exc:  # pragma: no cover — only on a broken home
        return Check("trash", ok=False, detail=str(exc))
    return Check(
        "trash",
        ok=True,
        detail=f"{shorten(root)} — `ordo undo` can bring back what ordo sends here",
    )


def _check_neighbours(context: AppContext, config: Config) -> list[Check]:
    """Whether the resemblance layer is on, and whether it has anything yet."""
    if not config.classify.neighbours or not config.extract.enabled:
        return []
    model = config.classify.embedding_model
    try:
        _, usable = EmbeddingStore(context.journal).totals(model=model)
    except OrdoError as exc:  # pragma: no cover — the journal check reports it
        return [Check("resemblance", ok=False, detail=str(exc))]

    # With `enabled = false` nothing is embedded, so nothing is asked either.
    if config.classify.enabled:
        refusal = _why_nothing_is_sent(config.classify.host, model)
        if refusal is not None:
            detail = str(refusal)
            # After any other failure the classifier is still asked.
            if isinstance(refusal, CloudModelError):
                detail += f". As it stands, {_WITHOUT_THE_MODEL}."
            return [Check("resemblance", ok=False, detail=detail, fatal=False)]

    detail = f"{model} on this machine — {usable} filed document(s) to compare against"
    if usable == 0:
        detail += ". It answers nothing until moves are applied; the model is still asked."
    return [Check("resemblance", ok=True, detail=detail, fatal=False)]


def _check_journal(context: AppContext, config: Config) -> list[Check]:
    try:
        journal: Journal = context.journal
    except OrdoError as exc:
        return [Check("history", ok=False, detail=str(exc))]

    counts = journal.count_by_state()
    total = sum(counts.values())
    where = shorten(context.journal_path)
    checks = [Check("history", ok=True, detail=f"{where} — {total} operation(s)")]

    waiting = journal.awaiting_approval()
    if waiting:
        # Never fatal: a backlog is a to-do, not a fault.  The staleness check
        # skips the content hash, because `doctor` is a diagnostic and must not
        # quietly re-read gigabytes; the wording claims only what it checked.
        blocked = sum(
            stale_reason(record, config=config, verify_content=False) is not None
            for record in waiting
        )
        detail = f"{len(waiting)} operation(s) waiting for you"
        if blocked:
            detail += f", {blocked} of which cannot be approved as they stand"
        checks.append(Check("approval queue", ok=True, detail=f"{detail}. Run `ordo review`."))

    report = reconcile(journal, duplicate_disposal=config.safety.duplicate_disposal)
    if report.running:
        detail = f"{len(report.running)} operation(s) another ordo is carrying out now, left alone"
        checks.append(Check("in progress", ok=True, detail=detail))
    if report.total:
        left = [shorten(result.left_at) for result in report.completed if result.left_at]
        trashed = [
            shorten(result.trashed_to)
            for result in report.completed
            if result.trashed_to and config.safety.duplicate_disposal == "unlink"
        ]
        originals = [
            shorten(result.original_at) for result in report.completed if result.original_at
        ]
        checks.append(
            Check(
                "reconciliation",
                ok=len(report.unresolved) == 0,
                detail=(
                    f"{report.total} interrupted operation(s): "
                    f"{len(report.completed)} completed, "
                    f"{len(report.rolled_back)} rolled back, "
                    f"{len(report.unresolved)} unresolved"
                    + (
                        f". Changed since, or maybe still in use, so left alone: {', '.join(left)}"
                        if left
                        else ""
                    )
                    + (
                        ". On another device than the file that was kept, so sent to the trash "
                        f"instead of being deleted: {', '.join(trashed)}"
                        if trashed
                        else ""
                    )
                    + (
                        ". Something else has the old name now, and the original is in the trash: "
                        f"{', '.join(originals)}"
                        if originals
                        else ""
                    )
                    + "".join(
                        f". Not moved: {result.detail}"
                        for result in report.rolled_back
                        if result.noteworthy
                    )
                    + "".join(f". Not settled: {result.detail}" for result in report.unresolved)
                ),
            )
        )
    if report.only_copies:
        kept = ", ".join(shorten(path) for path in report.only_copies)
        detail = (
            f"An interrupted move left the only copy ordo can find in {kept}. "
            "Rename it to keep it, or delete it"
        )
        checks.append(Check("leftover copy", ok=False, detail=detail))
    if report.unknown_files:
        # Not fatal: nothing says that anything is missing.
        kept = ", ".join(shorten(path) for path in report.unknown_files)
        detail = (
            f"Not in the history, so left alone: {kept}. Each may be part of a file, "
            "or the only copy of one. Look inside before you delete it"
        )
        checks.append(Check("leftover files", ok=False, detail=detail, fatal=False))
    return checks


def _sweep_expired(context: AppContext, config: Config) -> None:
    """Apply retention while we are here, since `doctor` already reported it.

    `doctor` is one of the three commands that opens the journal to write, and
    it is the one people run when something looks wrong — which makes it the
    place a backlog of expired rows is most likely to be noticed and cleared.
    """
    try:
        enforce_retention(context.journal, config)
    except OrdoError:  # pragma: no cover — the journal check already reported it
        return
