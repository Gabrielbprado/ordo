# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Filesystem safety core.** `resolve_safe_destination` is the single funnel
  every write passes through: an allow-list derived from declared destinations,
  a hard-coded list of forbidden zones, and a validate/transform split so a
  hostile path component is rejected rather than repaired.
- **Atomic, non-destructive moves.** Names are claimed with `link()`/`O_EXCL`,
  so the kernel rejects collisions with no check-then-act window. Sources are
  opened `O_NOFOLLOW` and referred to through `/proc/self/fd` thereafter.
  Cross-device moves copy, `fsync`, link into place, verify the hash, and only
  then remove the source.
- **XDG trash.** Every removal is recoverable from the file manager. Home trash
  and per-mount trash, with `.trashinfo` written per the freedesktop spec.
- **Operation journal.** SQLite with WAL and `synchronous=FULL`, a two-phase
  write-ahead protocol, and boot reconciliation that restores one invariant:
  the content exists in exactly one live place.
- **Deterministic routing.** Extension, filename-regex and size rules, with
  triage as the floor for anything no layer is confident about.
- **Undo.** Verifies the file's hash before reversing, and refuses rather than
  guessing when the file has changed since the move.
- **Three operating modes**: `shadow` (record only), `assisted` (queue for
  approval) and `auto`, with `shadow` as the default.
- **CLI**: `init`, `doctor`, `run`, `scan`, `history`, `explain`, `undo`,
  `version`. Refuses to run as root.
- **Content extraction.** A bounded, sandboxed reader that turns a file into at
  most 4000 characters of clean text. Content sniffing decides what a file
  actually is and reports when its extension disagrees; built-in extractors
  cover plain text, PDF, Word and OpenDocument, archives (names only) and image
  metadata; and the runner enforces the input size, wall clock, memory and
  character ceilings itself rather than trusting each extractor to.
- **External tools run confined.** No shell, a fixed tool path that ignores the
  user's own, a stripped environment, `RLIMIT_AS`/`RLIMIT_CPU`/`RLIMIT_NPROC`,
  their own session so a timeout kills the whole process group, and the input
  handed over as an already-open descriptor rather than a name — so what the
  tool parses is provably what ordo opened and checked.
- **Office documents are read without an XML parser at all**, which makes XXE,
  billion-laughs and entity-expansion attacks inapplicable rather than
  mitigated. Archive members are listed, never decompressed.
- **Image metadata without an image decoder.** EXIF is read by a bounded
  hand-written parser, so none of the C image-decoding surface is added to a
  process that is deliberately fed hostile files. GPS coordinates stay out of
  the excerpt unless asked for, and are rounded when they are.
- **Third-party extractors** are discovered through the `ordo.extractors` entry
  point, listed by `ordo doctor`, and never loaded unless `allow_plugins` says
  so — loading one runs its code outside every sandbox here.
- **CLI**: `ordo extract`, which shows exactly the text ordo would ever hand a
  classifier, and writes nothing. `ordo doctor` now reports the extractors,
  `pdftotext` and any installed plugins.
- **Content classification.** A local model, asked where a file belongs when no
  rule matched, and constrained so that it cannot answer wrongly in the ways
  that would matter: `destination` is an enum generated from your declared
  categories, so a folder that does not exist is a validation error rather than
  a misplaced file, and the filename still comes from your `[naming]` template
  rather than from the answer.
- **Everything uncertain converges on triage.** A provider that is down, an
  answer the schema refuses twice, a confidence below the threshold, a file
  nothing could be read from — all of them are the same outcome, with the
  reason recorded for `ordo explain`.
- **A document date the excerpt does not corroborate is discarded.** Models
  invent dates; ordo checks that the year appears in the text before writing
  one into a filename, and falls back to the modification time otherwise.
- **Answers are remembered**, keyed on the file's content, the set of
  destinations that were offered and the version of the prompt — so changing
  your categories or the question invalidates them rather than returning an
  answer to something nobody asked.
- **No new dependencies.** Ollama is reached over its HTTP API with the
  standard library; the runtime closure is still `pydantic`, `typer` and
  `rich`. External inference runs under a circuit breaker, so a daemon that is
  down costs one failure rather than one per file.
- **CLI**: `ordo stats`, showing which layer of the cascade has been doing the
  work. `ordo doctor` reports whether a model is configured and reachable.
- `CONFIG.md`, and bilingual `README.md` / `README.pt-BR.md`.

- **Personal data is removed before anything leaves the machine.** CPF and CNPJ
  by mod 11, cards by Luhn, IBAN by mod 97, Brazilian phones against the area
  codes that actually exist, plus e-mail, CEP, PIX keys and API tokens. A
  pattern only proposes a span and a checksum accepts it, so an eleven-digit
  invoice number stays an invoice number — the false positive that would
  otherwise take the meaning out of a receipt.
- **Overlapping detections merge rather than compete.** Dropping a losing span
  could leave the tail of an overlapping one in clear; merging cannot. A
  property test states it as coverage: every character any detector claimed is
  covered by the result.
- **Redaction happens where the excerpt becomes a prompt**, and covers all three
  channels — the excerpt, the filename and the document metadata. It is
  mandatory for a provider that is not on this machine, and structurally so: an
  `Engine` with a non-local provider and no redactor cannot be constructed.
- **What redaction does not do is names**, and that is stated in the code, in
  `PRIVACY.md` and in the consent panel rather than left to be discovered.
  Catching them needs a lexicon, and a lexicon with a gap fails silently.
- **A remote provider, gated on recorded consent.** OpenAI-compatible, over the
  standard library, with the API key read from the environment and never from
  the config file. `RemoteProvider` has a `consent` field with no default, so
  the path cannot be reached having forgotten to ask.
- **`ordo consent`** shows a panel naming the host, the model, every field sent
  and the character cap, then requires the word `agree` to be typed. There is no
  `--yes`: consent a script can grant is not consent. The record is a `0600`
  file you can read with `cat` and revoke with `rm`.
- **The record stops counting when it stops being accurate.** A changed
  provider, host, model, field list or policy version invalidates it, and ordo
  names which. Raising the excerpt ceiling invalidates it too; lowering it does
  not, because that is less than was agreed.
- **`ordo purge`**, which erases operations and remembered classifications in
  one transaction, refuses while an operation is in flight, and always prints
  what it deliberately left alone — starting with the `.trashinfo` files, whose
  removal would break your file manager's restore.
- **`ordo export`**, one JSON document with everything on record and your
  consent record, written `0600`, with `--redact` for bug reports.
- **`ordo extract --redact`**, which shows an excerpt exactly as it would leave
  the machine, with a count by kind and never a value.
- **Retention finally has a caller.** `retention_days` is applied by `run`,
  `scan` and `doctor` — the commands that already open the journal to write —
  and never by one that only reads.
- **`[privacy]`**, with `redact_local` and `keep_reasoning`. Deliberately no
  per-detector switch and no way to disable redaction for a remote provider.
- `PRIVACY.md` / `PRIVACIDADE.md`.
- `ordo doctor` reports consent, the API key and the retention backlog, and
  says outright that it does not test whether a remote provider is reachable —
  a diagnostic that contacts a third party has told it something.
- **Continuous integration.** `ruff`, `ruff format`, `mypy --strict` and the
  test suite run on every push and pull request, across the three Python
  versions the project claims to support rather than only the pinned one, and
  across both hash backends — `HASH_ALGORITHM` is chosen at import, so testing
  only the machine that happens to have `blake3` would leave the default
  install's `sha256` path unexercised.
- **`SECURITY.md`** — the threat model, what is in and out of scope, and how to
  report a vulnerability privately. It is not deferred with the rest of the
  documentation: ordo runs external parsers over hostile input and can send
  text to a third party, and a disclosure channel should not wait on features.
- **`CODE_OF_CONDUCT.md`** (Contributor Covenant 2.1).

### Changed

- `open_regular_file`, `fd_path`, `hash_fd` and `hash_bytes` are public in
  `ordo.safety.fsops`: extraction opens the user's file with the same
  guarantees moving it does, rather than a second copy of them.
- `ordo doctor` no longer loses bracketed text in a check's detail. Rich reads
  `[word]` as a style tag, so a message mentioning a configuration section
  printed without it.
- `route` returns a `RouteOutcome` rather than a bare `Decision`, carrying the
  content hash a layer already computed so the planner does not read the whole
  file a second time.
- `Journal.transaction` is public, so the classification cache can share one
  connection with the journal instead of opening a second.
- `classify.provider` accepts `"remote"`, and the validator `models.py` promised
  now exists. The two names are held to different standards on purpose: `local`
  is a promise and a non-loopback host is refused, while `remote` is a warning
  and a loopback host is permitted — labelling a local vLLM as remote costs it
  consent and forced redaction, which is stricter than the truth rather than
  looser.
- `Journal.purge_all` becomes `purge_everything` and takes the classification
  table with it. Emptying `operations` while leaving the model's prose about
  those same documents behind was a purge that lied about what it did.
- The system prompt gains a paragraph when — and only when — the excerpt was
  redacted, so a model does not reason about `[CPF]` as literal text or copy a
  placeholder into `title_slug`. `PROMPT_VERSION` stays `v1` and the unredacted
  prompt is byte-identical, so nobody's cache was discarded for a feature they
  do not use; the redacted variant is keyed separately instead.
