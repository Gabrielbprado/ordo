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
- `CONFIG.md`, and bilingual `README.md` / `README.pt-BR.md`.
