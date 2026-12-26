"""The configuration schema.

Two properties of this schema do real safety work:

* `extra="forbid"` everywhere, so a typo in a key name is an error rather
  than a setting that silently does nothing.  A misspelled `ignore_globs`
  that quietly stops ignoring `.part` files would be the kind of bug that
  eats a half-downloaded file.

* `allowed_roots` is derived, never written by hand.  It is exactly the set
  of declared destinations, which is what `resolve_safe_destination` is
  checked against.  There is no way to widen the allow-list except by
  declaring a category that uses it.
"""

from __future__ import annotations

import os
import re
from ipaddress import IPv6Address
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ordo.safety.forbidden import forbidden_reason

__all__ = [
    "CATEGORY_SLUG_PATTERN",
    "TRIAGE_SLUG",
    "Category",
    "ClassifyConfig",
    "Config",
    "ExtractConfig",
    "JournalConfig",
    "NamingConfig",
    "OperationMode",
    "PrivacyConfig",
    "Rule",
    "SafetyConfig",
    "WatchFolder",
    "is_cloud_model",
    "is_loopback",
    "printable_host",
]

#: The destination every uncertain decision falls back to.  A user category
#: can never collide with it: the leading underscore is outside the slug
#: pattern below, which `test_triage_slug_cannot_be_claimed_by_a_category`
#: pins so the two definitions cannot drift apart.
TRIAGE_SLUG = "_triagem"

#: shadow  — record what would happen, touch nothing.
#: assisted — queue the move and wait for the user to approve it.
#: auto     — apply it, sending anything below the confidence threshold to triage.
OperationMode = Literal["shadow", "assisted", "auto"]

CATEGORY_SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]{1,31}$"
CategorySlug = Annotated[str, Field(pattern=CATEGORY_SLUG_PATTERN)]

#: Fields a filename template may reference.  Anything else is a typo.
TEMPLATE_FIELDS = frozenset({"date", "category", "slug", "ext", "original"})

_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")

#: Where Ollama listens when nobody has said otherwise.  Named because two
#: places need it: the default for `host`, and the check that refuses a remote
#: provider still pointed at it.
_DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"

#: Every spelling of "this machine".  A hostname outside this set means the
#: bytes reach a network interface, whatever the provider is called.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

#: The server part of an address: one name, or an IPv6 address in brackets,
#: then maybe a port.  Narrow on purpose.  `urlsplit` and the code that opens
#: the connection split anything stranger in different places, and `%` is undone
#: only by the second, so each could be looking at a different machine.
_SERVER = re.compile(r"(?:\[[0-9A-Fa-f:.]+\]|[^\s\[\]:%@\\]+)(?::[0-9]{1,5})?")

#: What cannot be sent in a request line.  `urlsplit` drops some of these
#: without a word, which would leave us judging a different address.
_UNSENDABLE = re.compile(r"[\x00-\x20\x7f]")

#: Suffixes that mean "this download is still in flight".  Acting on one of
#: these is how a file organizer corrupts a download.  The last three are files
#: Windows keeps about the folder they are in, of no use anywhere else.
DEFAULT_IGNORE_GLOBS: tuple[str, ...] = (
    "*.part",
    "*.crdownload",
    "*.download",
    "*.opdownload",
    "*.tmp",
    "*.temp",
    "*.partial",
    "*.aria2",
    "*.!ut",
    "*.!qb",
    ".*",
    "~$*",
    "desktop.ini",
    "thumbs.db",
    "ehthumbs.db",
)


def _expand(value: str | Path) -> Path:
    """Expand `~` and environment variables, then make the path absolute."""
    text = os.path.expandvars(str(value))
    return Path(text).expanduser()


def is_loopback(host: str) -> bool:
    """Whether `host` names this machine.

    Deliberately textual rather than a DNS lookup: resolving a name here would
    make the meaning of the configuration depend on what a resolver says at
    validation time, and would let a name that resolves to 127.0.0.1 today
    stand in for `local` tomorrow.

    An address that cannot be used is not this machine.
    """
    return _server_name(host) in _LOOPBACK_HOSTS


def printable_host(host: str) -> str:
    """`host` without user name, password, or anything after a `?` or a `#`.

    The configuration refuses such an address, but a consent record from before
    it did can still hold one, and every message that names it is shown.
    """
    scheme, separator, rest = host.partition("://")
    if not separator:
        scheme, rest = "", host
    credentials, _, address = rest.rpartition("@")
    if "?" in credentials or "#" in credentials:
        # A password with a `?` in it, or a value after the `?` with an `@`.
        # Nothing says which, so neither side is shown.
        address = "(not shown)"
    return f"{scheme}{separator}{re.split('[?#]', address)[0]}"


def is_cloud_model(name: str) -> bool:
    """Whether `name` is one Ollama gives to a model it runs on its own servers.

    Ollama says so in the tag, the part after the last colon: `cloud` alone, or
    a size followed by `-cloud`.  A slash there means the colon was not in front
    of a tag.  This reads the name only, and a copied model can have any name,
    so `LocalModelCheck` asks Ollama before the first text is sent.
    """
    _, colon, tag = name.rpartition(":")
    tag = tag.strip().lower()
    return bool(colon) and (tag == "cloud" or (tag.endswith("-cloud") and "/" not in tag))


def _server_name(host: str) -> str | None:
    """The machine `host` connects to, or `None` if it is not a usable address."""
    if _UNSENDABLE.search(host):
        return None
    try:
        parts = urlsplit(host)
        name, _ = parts.hostname, parts.port  # reading the port checks its range
        if name is None or not _SERVER.fullmatch(parts.netloc):
            return None
        # Both happen when the request is made: a name goes out in its ASCII
        # form, and the rest of the address has to be ASCII already.
        name.encode("idna")
        (parts.path + parts.query + parts.fragment).encode("ascii")
    except ValueError:
        return None
    return name


def _is_ipv6_without_brackets(host: str) -> bool:
    """Whether the server in `host` is a bare IPv6 address, with a port or not."""
    try:
        server = urlsplit(host).netloc
    except ValueError:
        return False
    for candidate in (server, server.rpartition(":")[0]):
        try:
            IPv6Address(candidate)
        except ValueError:
            continue
        return True
    return False


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Category(_Strict):
    """One destination the classifier is allowed to choose."""

    slug: CategorySlug
    label: str = Field(min_length=1, max_length=80)
    destination: Path
    description: str = Field(default="", max_length=300)

    @field_validator("destination", mode="before")
    @classmethod
    def _expand_destination(cls, value: str | Path) -> Path:
        return _expand(value)

    @field_validator("destination")
    @classmethod
    def _destination_must_be_safe(cls, value: Path) -> Path:
        if not value.is_absolute():
            msg = f"destination {value} must be an absolute path (use ~/... or /...)"
            raise ValueError(msg)
        reason = forbidden_reason(value.resolve())
        if reason is not None:
            msg = f"destination {value} cannot be used: {reason}"
            raise ValueError(msg)
        return value


class Triage(_Strict):
    """Where anything ordo is not sure about goes."""

    destination: Path
    label: str = "Triagem"

    @field_validator("destination", mode="before")
    @classmethod
    def _expand_destination(cls, value: str | Path) -> Path:
        return _expand(value)

    @field_validator("destination")
    @classmethod
    def _destination_must_be_safe(cls, value: Path) -> Path:
        return Category._destination_must_be_safe(value)


class Rule(_Strict):
    """A deterministic routing rule: the cheapest layer of the cascade."""

    name: str = Field(min_length=1, max_length=60)
    category: str
    extensions: tuple[str, ...] = ()
    name_pattern: str | None = None
    min_size_bytes: int | None = Field(default=None, ge=0)
    max_size_bytes: int | None = Field(default=None, ge=0)

    @field_validator("extensions")
    @classmethod
    def _normalize_extensions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(ext.lower().lstrip(".") for ext in value)

    @field_validator("name_pattern")
    @classmethod
    def _pattern_must_compile(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            re.compile(value)
        except re.error as exc:
            msg = f"name_pattern is not a valid regular expression: {exc}"
            raise ValueError(msg) from exc
        return value

    @model_validator(mode="after")
    def _must_match_something(self) -> Rule:
        if not self.extensions and self.name_pattern is None:
            msg = f"rule {self.name!r} matches nothing: set extensions, name_pattern, or both"
            raise ValueError(msg)
        if (
            self.min_size_bytes is not None
            and self.max_size_bytes is not None
            and self.min_size_bytes > self.max_size_bytes
        ):
            msg = f"rule {self.name!r} has min_size_bytes greater than max_size_bytes"
            raise ValueError(msg)
        return self


class WatchFolder(_Strict):
    """A directory ordo watches for new files."""

    path: Path
    enabled: bool = True
    recursive: bool = False
    stable_seconds: float = Field(default=5.0, ge=0, le=600)
    max_file_size_mb: int = Field(default=2048, gt=0)
    ignore_globs: tuple[str, ...] = DEFAULT_IGNORE_GLOBS

    @field_validator("path", mode="before")
    @classmethod
    def _expand_path(cls, value: str | Path) -> Path:
        return _expand(value)

    @field_validator("path")
    @classmethod
    def _path_must_be_absolute(cls, value: Path) -> Path:
        if not value.is_absolute():
            msg = f"watch path {value} must be absolute (use ~/... or /...)"
            raise ValueError(msg)
        return value

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024


class NamingConfig(_Strict):
    """How the final filename is composed.

    The classifier never writes a filename; it fills fields, and this template
    assembles them.  That is what keeps the name deterministic and reviewable.
    """

    rename: bool = True
    template: str = "{date}__{category}__{slug}{ext}"
    date_format: str = "%Y-%m-%d"

    @field_validator("template")
    @classmethod
    def _only_known_fields(cls, value: str) -> str:
        used = set(_PLACEHOLDER.findall(value))
        unknown = used - TEMPLATE_FIELDS
        if unknown:
            known = ", ".join(sorted(TEMPLATE_FIELDS))
            msg = f"template uses unknown field(s) {sorted(unknown)}; available fields: {known}"
            raise ValueError(msg)
        if not used:
            msg = "template has no placeholders, so every file would get the same name"
            raise ValueError(msg)
        if "ext" not in used:
            msg = "template must include {ext}, or files would lose their extension"
            raise ValueError(msg)
        return value


class ExtractConfig(_Strict):
    """The ceilings every extraction runs under.

    These are not tuning knobs for speed.  Each one bounds what a malformed or
    hostile file is able to cost: how many bytes ordo will read, how long a
    parser may run, how much memory it may map, and — the one that matters
    most — how much text can ever reach a classifier.  `max_chars` is the
    reason ordo can promise that a document is never sent anywhere, only an
    excerpt of it, so raising it raises how much of that document a model would
    see.

    Sizes are in mebibytes, matching `max_file_size_mb`, with the byte values
    derived rather than written by hand.

    One relationship between these is worth naming, because it is guaranteed by
    the bounds rather than checked: a tool's output must never be cut before
    `max_chars` can be filled, or the excerpt would be short for a reason
    nobody could see.  The smallest `max_output_size_mb` is one mebibyte and
    the largest `max_chars` is thirty-two thousand, which at four bytes per
    character needs an eighth of that — so the two cannot be set against each
    other.  A cross-field validator here would be unreachable code, which is
    worse than no validator at all, since it reads like a check that runs.
    """

    enabled: bool = True
    max_input_size_mb: int = Field(default=64, gt=0, le=4096)
    timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    max_chars: int = Field(default=4000, ge=200, le=32000)
    max_output_size_mb: int = Field(default=8, gt=0, le=128)
    max_memory_mb: int = Field(default=512, gt=0, le=8192)
    max_cpu_seconds: int = Field(default=10, gt=0, le=120)
    max_archive_entries: int = Field(default=200, gt=0, le=10000)
    max_member_size_mb: int = Field(default=4, gt=0, le=128)
    pdf_max_pages: int = Field(default=2, gt=0, le=20)
    image_include_gps: bool = False
    #: Off by default because loading a plugin runs third-party code inside
    #: ordo, with your permissions and outside every sandbox it builds.  See
    #: `ordo.extract.registry` for the full argument.
    allow_plugins: bool = False
    disabled_extractors: tuple[str, ...] = ()

    @property
    def max_input_bytes(self) -> int:
        return self.max_input_size_mb * 1024 * 1024

    @property
    def max_output_bytes(self) -> int:
        return self.max_output_size_mb * 1024 * 1024

    @property
    def max_memory_bytes(self) -> int:
        return self.max_memory_mb * 1024 * 1024

    @property
    def max_member_bytes(self) -> int:
        return self.max_member_size_mb * 1024 * 1024


class ClassifyConfig(_Strict):
    """Whether to ask a model where a file belongs, and under what terms.

    Off by default, and that is the same rule shadow mode follows: handing the
    text of your documents to another program should be switched on deliberately
    rather than inherited from an installer.  With `enabled = false` ordo goes by
    its rules, then by the words it finds in the document, then to triage.

    Two providers exist.  `local` reaches Ollama on this machine and sends
    nothing anywhere.  `remote` reaches an OpenAI-compatible API, and is only
    usable with a consent record that matches these settings and with redaction
    in force — neither of which is a key in this file, because neither is
    something a configuration file should be able to switch off.
    """

    enabled: bool = False
    provider: Literal["local", "remote"] = "local"
    model: str = Field(default="qwen2.5:7b", min_length=1, max_length=120)
    host: str = Field(default=_DEFAULT_OLLAMA_HOST, min_length=1)
    #: The *name* of the environment variable holding the API key, never the
    #: key.  `ordo init` writes this file with the ordinary umask, it is what
    #: people paste whole into bug reports, and ordo refuses `~/.ssh` as a
    #: destination — writing a credential into its own configuration would
    #: contradict all three.  Configurable so two providers can coexist.
    api_key_env: str = Field(default="ORDO_API_KEY", pattern=r"^[A-Z][A-Z0-9_]*$")
    #: Two minutes because the first call after a boot loads several gigabytes
    #: of weights and takes most of a minute; warm calls are well under one.
    #: A tighter value would fail once per session, on the call a user is most
    #: likely watching, and read as broken rather than slow.
    timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    #: Below this, the answer is treated as "I do not know" and the file goes
    #: to triage.  Applied in every mode, including `auto`.
    confidence_threshold: float = Field(default=0.6, ge=0, le=1)
    cache: bool = True
    #: Consecutive provider failures before ordo stops asking for a while.
    #: Without it, a folder of two hundred files means two hundred timeouts.
    failure_threshold: int = Field(default=3, ge=1, le=100)
    cooldown_seconds: float = Field(default=60.0, gt=0, le=3600)

    #: Answer by resemblance to what you already filed, before asking the
    #: model.  Off by default like everything that reads documents, and worth
    #: nothing at all until there are filed documents to resemble — which is
    #: why it belongs after a few rounds of `ordo review` rather than on a
    #: fresh install.
    neighbours: bool = False
    #: Always local: an embedding is a lossy picture of a document, so sending
    #: one would need the consent machinery a classification needs, and there
    #: is deliberately no remote embedder to point this at.
    embedding_model: str = Field(default="bge-m3", min_length=1, max_length=120)
    #: How many filed documents vote.  Small on purpose: a downloads folder
    #: holds a handful of examples per kind, and a wide window reaches past
    #: them into documents that merely share a vocabulary.
    neighbour_count: int = Field(default=5, ge=1, le=50)
    #: How close the nearest has to be before any of it means anything.  Below
    #: this the layer abstains and the model is asked, which costs a second and
    #: is always available — so the safe direction here is up.
    neighbour_threshold: float = Field(default=0.75, ge=0, le=1)
    #: What share of the similarity-weighted vote the winner needs.  Two
    #: categories at similar distance is precisely the case where guessing is
    #: worst, so a split neighbourhood declines rather than picking.
    neighbour_agreement: float = Field(default=0.6, ge=0, le=1)

    @field_validator("host")
    @classmethod
    def _host_must_be_an_address_and_nothing_else(cls, value: str) -> str:
        """Refuse credentials in the address, a bad scheme, then a bad server.

        The host is printed, and it is written into the consent record, so a
        password in it would be too.  Any `@` counts, not only one before the
        first slash: a password may hold a slash of its own, and `localhost:x@`
        in front of another machine's name reads as this one.  A key can also
        come after a `?`, where the path of the API would be glued to it.  These
        checks come first and do not repeat the value, because the next one does.
        """
        if "@" in value:
            msg = (
                "host must be the address alone, with no user name or password in it; "
                "put the key in an environment variable and name it in api_key_env "
                "(an '@' that belongs to the path is written %40)"
            )
            raise ValueError(msg)
        if "?" in value or "#" in value:
            msg = (
                "host must be the address alone, with nothing after a '?' or a '#', "
                "as in https://api.example.com/v1; put the key in an environment "
                "variable and name it in api_key_env"
            )
            raise ValueError(msg)
        if not value.startswith(("http://", "https://")):
            msg = f"host {value!r} must start with http:// or https://"
            raise ValueError(msg)
        server = _server_name(value)
        if server is None:
            msg = (
                "host is not a usable address; after http:// or https:// it needs one "
                "server name or IP address, then a port up to 65535 if there is one, "
                "with no spaces and no '%' in that part (accents in the path are "
                "written with '%')"
            )
            if _is_ipv6_without_brackets(value):
                msg += "; write IPv6 in brackets, as in http://[::1]:11434"
            raise ValueError(msg)
        try:
            # What `http.client` does with the name when it writes the request.
            server.encode("latin-1")
        except UnicodeEncodeError:
            msg = (
                "host has a server name in letters that cannot be sent; write that "
                f"name as {server.encode('idna').decode('ascii')}"
            )
            raise ValueError(msg) from None
        return value

    @model_validator(mode="after")
    def _the_provider_and_the_host_must_agree(self) -> ClassifyConfig:
        """A provider's name is a claim about where text goes.  Hold it to it.

        The two halves are deliberately asymmetric, because the two names mean
        different things to a reader.

        **`local` is a promise, so it is enforced strictly.**  Pointing it at
        another machine would send excerpts over the network under a name that
        says they do not, and no consent record would ever be asked for.

        **`remote` is a warning, so it is allowed to be over-cautious.**  A
        loopback host is permitted: somebody running vLLM or llama.cpp behind
        an OpenAI-compatible API is a real and privacy-positive deployment, and
        calling it remote costs them a consent record and forced redaction —
        stricter than the truth, never looser.  What is refused is plaintext to
        anywhere that is not this machine, since the API key travels with it.
        """
        loopback = is_loopback(self.host)
        if self.provider == "local" and not loopback:
            msg = (
                f"provider is 'local' but host {self.host} is not this machine; "
                "sending excerpts elsewhere needs provider = 'remote', which asks "
                "for your consent and redacts before anything leaves"
            )
            raise ValueError(msg)
        if self.provider == "remote":
            if not loopback and not self.host.startswith("https://"):
                msg = (
                    f"provider is 'remote' but host {self.host} is not https; "
                    "the excerpt and the API key would both cross the network in clear"
                )
                raise ValueError(msg)
            if self.host == _DEFAULT_OLLAMA_HOST:
                msg = (
                    "provider is 'remote' but host is still the local default "
                    f"{_DEFAULT_OLLAMA_HOST}; set the host of the API you mean to use"
                )
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _resemblance_needs_a_model_on_this_machine(self) -> ClassifyConfig:
        """Refuse `neighbours` when `host` is another machine.

        The embedding model is reached through the same `host` as the
        classifier, so with a `remote` provider elsewhere the excerpt would be
        sent there to be embedded, by a layer that is documented as local.  The
        route is Ollama's own, so nothing that worked is lost.  The message
        does not repeat the host: it adds nothing here.
        """
        if self.neighbours and not is_loopback(self.host):
            msg = (
                "neighbours is on but host is another machine; answering by "
                "resemblance needs an embedding model on this machine, so set "
                "neighbours = false to use this host"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _a_local_model_must_run_here(self) -> ClassifyConfig:
        """Refuse a model that is named as running on Ollama's servers.

        Ollama answers on this machine for those too, and passes the text on, so
        the address alone does not keep the promise that `local` makes.  The
        embedding model is held to it with either provider, because it is
        documented as local with either provider.
        """
        asked = []
        if self.provider == "local":
            asked.append(("model", self.model))
        if self.neighbours:
            asked.append(("embedding_model", self.embedding_model))
        for key, name in asked:
            if is_cloud_model(name):
                msg = (
                    f"{key} {name!r} runs on Ollama's servers, not on this machine; "
                    "choose a model that runs here"
                )
                raise ValueError(msg)
        return self


class SafetyConfig(_Strict):
    """Knobs that change how removals are handled.

    Both default to the more conservative choice for their situation: a
    duplicate goes to the trash because nothing verified its content is
    needed elsewhere, while the source of a verified cross-device copy is
    unlinked because its bytes are provably preserved at the destination.

    `duplicate_disposal = "unlink"` only deletes a duplicate that is on the same
    device as the file it repeats.  See `ordo.safety.fsops.may_delete_duplicate`.
    """

    duplicate_disposal: Literal["trash", "unlink"] = "trash"
    cross_fs_source_disposal: Literal["trash", "unlink"] = "unlink"


class PrivacyConfig(_Strict):
    """What ordo keeps about your documents, and what it strips before asking.

    The two keys here are the ones a person can reasonably differ on.  The
    things they cannot differ on are absent by design: there is no key that
    disables redaction for a remote provider, and no per-detector switch.  A
    way to turn off the CPF detector while sending excerpts to a third party
    would empty the only promise this section makes.
    """

    #: A remote provider is always redacted; this is about the local one, which
    #: sends nothing anywhere.  Off by default because redaction costs signal —
    #: `[CPF]` says less to a classifier than the number did — and paying that
    #: for a model running on your own machine buys nothing.  On for anybody
    #: who would rather the boundary be one rule instead of two.
    redact_local: bool = False

    #: The model's own prose about the document, kept in `operations.reasoning`
    #: and in the classification cache.  It is the most revealing free text
    #: ordo stores — "fatura do cartão de crédito de março" is a sentence about
    #: your finances — and `ordo explain` is the only thing that reads it.
    keep_reasoning: bool = True


class JournalConfig(_Strict):
    """Retention for the operation journal."""

    retention_days: int = Field(default=180, ge=1, le=36500)
    #: Whether `retention_days` is applied on its own.  There is no daemon yet,
    #: so it is applied by the commands that already open the journal to write
    #: — `run`, `scan` and `doctor` — and never by one that only reads.
    enforce_retention: bool = True


class Config(_Strict):
    """The whole configuration."""

    version: Literal[1] = 1
    mode: OperationMode = "shadow"
    watch: tuple[WatchFolder, ...] = ()
    categories: tuple[Category, ...] = ()
    triage: Triage
    rules: tuple[Rule, ...] = ()
    naming: NamingConfig = NamingConfig()
    extract: ExtractConfig = ExtractConfig()
    classify: ClassifyConfig = ClassifyConfig()
    privacy: PrivacyConfig = PrivacyConfig()
    safety: SafetyConfig = SafetyConfig()
    journal: JournalConfig = JournalConfig()

    @model_validator(mode="after")
    def _cross_field_checks(self) -> Config:
        self._check_unique_category_slugs()
        self._check_rules_reference_real_categories()
        self._check_destinations_are_not_inside_watched_folders()
        return self

    def _check_unique_category_slugs(self) -> None:
        seen: set[str] = set()
        for category in self.categories:
            if category.slug in seen:
                msg = f"category slug {category.slug!r} is declared more than once"
                raise ValueError(msg)
            seen.add(category.slug)

    def _check_rules_reference_real_categories(self) -> None:
        known = {c.slug for c in self.categories} | {TRIAGE_SLUG}
        for rule in self.rules:
            if rule.category not in known:
                available = ", ".join(sorted(known))
                msg = (
                    f"rule {rule.name!r} points at category {rule.category!r}, "
                    f"which is not declared; available: {available}"
                )
                raise ValueError(msg)

    def _check_destinations_are_not_inside_watched_folders(self) -> None:
        """A destination inside a watched folder would re-trigger forever."""
        for folder in self.watch:
            watched = folder.path.resolve()
            for destination, what in self._all_destinations():
                if destination.resolve().is_relative_to(watched):
                    msg = (
                        f"{what} destination {destination} is inside the watched folder "
                        f"{folder.path}; ordo would keep re-processing its own output"
                    )
                    raise ValueError(msg)

    def _all_destinations(self) -> list[tuple[Path, str]]:
        destinations = [(c.destination, f"category {c.slug!r}") for c in self.categories]
        destinations.append((self.triage.destination, "triage"))
        return destinations

    @property
    def allowed_roots(self) -> tuple[Path, ...]:
        """Every path ordo is permitted to write into.

        Derived from the declared destinations and nothing else, so widening
        it requires declaring a category — there is no free-form allow-list
        key a user could over-broaden by accident.
        """
        return tuple(dict.fromkeys(path for path, _ in self._all_destinations()))

    @property
    def asks_a_model(self) -> bool:
        """Whether any model may be asked about a file.

        Both switches have to be on: `extract.enabled = false` promises that
        files are routed by name and size only, whatever `[classify]` says.
        """
        return self.classify.enabled and self.extract.enabled

    def category_by_slug(self, slug: str) -> Category | None:
        for category in self.categories:
            if category.slug == slug:
                return category
        return None

    def destination_for(self, slug: str) -> Path:
        """Return the destination directory for a category slug or triage."""
        if slug == TRIAGE_SLUG:
            return self.triage.destination
        category = self.category_by_slug(slug)
        if category is None:
            msg = f"unknown category {slug!r}"
            raise ValueError(msg)
        return category.destination
