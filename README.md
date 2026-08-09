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

Early development. Phase 1 (the safe deterministic core, no AI) is being built.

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
- **Local-first.** Nothing leaves your machine unless you explicitly configure
  a remote provider and consent to it.

## Quickstart

```bash
uv tool install ordo
ordo init      # interactive wizard: detects your folders, writes a commented config
ordo doctor    # checks dependencies, permissions and configuration
```

## Documentation

| Document | Contents |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Pipeline, data model and design decisions |
| [`CONFIG.md`](CONFIG.md) | Every configuration key |
| [`PRIVACY.md`](PRIVACY.md) / [`PRIVACIDADE.md`](PRIVACIDADE.md) | What data is processed, why, and how to erase it |
| [`SECURITY.md`](SECURITY.md) | Vulnerability disclosure policy |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | How to contribute |

## License

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
