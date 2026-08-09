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
