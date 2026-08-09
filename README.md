# ordo

Safe, auditable, reversible automatic organization of downloaded files on Linux.

> 🇧🇷 [Leia em português](README.pt-BR.md)

`~/Downloads` turns into a graveyard. Extension rules solve part of it, but
`documento_final_v2(3).pdf` tells you nothing. An LLM that reads the content can
classify it correctly — and an LLM is non-deterministic, which makes it a
dangerous thing to put in charge of moving your files.

**ordo's premise: the LLM is a constrained classifier, never an agent with
authority over the filesystem.** It picks from a closed set of destinations and
fills in structured fields. Every decision about where bytes actually land on
disk is made by deterministic, auditable, reversible code.

## Status

Early development. **Phases 1 to 3 are done.** ordo organizes files by rules
you write, records every decision, and reverses any of them; it reads a
bounded, sanitized excerpt out of a PDF, a document, an archive or a photo's
metadata; and it can ask a local model where a file belongs when no rule
matched. Everything runs on your machine. Redaction of personal data and
consent for remote providers arrive in phase 4, which is why there is no remote
provider yet.

## Design guarantees

- **Nothing is ever overwritten.** Name collisions get an incremental suffix;
  identical content is de-duplicated instead of copied.
- **Nothing is ever really deleted.** Every removal goes to the XDG trash, so
  your file manager can restore it.
- **Every write goes through one allow-list.** Paths outside the configured
  roots, and a hard-coded list of forbidden zones, are rejected before any
  syscall touches them.
- **Every operation is journaled and reversible.** `ordo undo` verifies the
  file's hash before reverting.
- **Shadow mode by default.** On first run ordo only records what it *would*
  do. It has to earn autonomy.
- **Only text ever leaves a file.** Extraction is capped at 4000 characters,
  external parsers run with memory, CPU and wall-clock limits in their own
  session, and a binary is never forwarded to anything.
- **The model chooses from a closed list.** It picks one of the categories you
  declared, or triage. It cannot name a path, cannot compose a filename, and
  cannot cause a write — a folder that does not exist is a validation error,
  not a misplaced file.
- **Local-first.** Nothing leaves your machine unless you explicitly configure
  a remote provider and consent to it.

## Quickstart

```bash
uv tool install ordo
ordo init                 # wizard: detects your folders, writes a commented config
ordo doctor               # checks dependencies, permissions and configuration
ordo scan ~/Downloads     # shows the whole plan; moves nothing without --apply
ordo extract ~/Downloads/nota.pdf   # exactly what a classifier would ever see
```

Then, once you trust it:

```bash
ordo scan ~/Downloads --apply
ordo history              # every decision, newest first
ordo explain 3            # which layer decided, on what input, and why
ordo undo --last          # verifies the hash before reversing anything
ordo stats                # which layer is doing the work
```

## Documentation

| Document | Contents |
|---|---|
| [`CONFIG.md`](CONFIG.md) | Every configuration key |

`ARCHITECTURE.md`, `PRIVACY.md`/`PRIVACIDADE.md`, `SECURITY.md` and
`CONTRIBUTING.md` land in later phases, alongside the features they describe.

## Language

The command line speaks English, matching the messages the library layers
record in the journal. User-facing documentation is bilingual.

## License

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
