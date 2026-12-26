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

Early development. **Phases 1 to 4 are done, and so is half of phase 5.** ordo
organizes files by rules you write, records every decision, and reverses any of
them; it files common documents, in Portuguese and English, by the words in them,
with no model to download, and leaves receipts in triage, because an unpaid bill
filed as a receipt is a forgotten bill; it reads a bounded, sanitized excerpt out
of a PDF, a document, an archive or a photo's metadata; it can ask a model where
a file belongs when neither a rule nor those words settled it; it strips
personal data out of anything that leaves the machine, which it will not do at
all without your recorded consent; and it can queue every move for your approval
and let you work through the queue one file at a time. The daemon that watches folders continuously is what remains of phase 5.

## Design guarantees

- **Nothing is ever overwritten.** Name collisions get an incremental suffix;
  identical content is de-duplicated instead of copied.
- **Nothing is removed before its content is found at the destination.** A
  duplicate goes to the XDG trash, so your file manager can restore it. When a
  file moves to another disk, the original is removed only after the copy is
  verified. If you set `duplicate_disposal = "unlink"`, a duplicate on the same
  device as the other file is deleted for good and `ordo undo` cannot bring it
  back. On another device it still goes to the trash.
- **Every write goes through one allow-list.** Paths outside the configured
  roots, and a hard-coded list of forbidden zones, are rejected before any
  syscall touches them.
- **Every operation is journaled and reversible**, except a duplicate deleted with
  `"unlink"`. `ordo undo` verifies the file's hash before reverting.
- **Shadow mode by default.** On first run ordo only records what it *would*
  do. It has to earn autonomy.
- **It can ask before it moves.** Assisted mode queues every move; `ordo review`
  shows what it decided and why, one file at a time. A file is re-read and
  re-verified at the moment you approve it, not at the moment it was queued —
  and a *no* is remembered, so the same move is not proposed again.
- **Only text ever leaves a file.** Extraction is capped at 4000 characters,
  external parsers run with memory, CPU and wall-clock limits in their own
  session, and a binary is never forwarded to anything.
- **The model chooses from a closed list.** It picks one of the categories you
  declared, or triage. It cannot name a path, cannot compose a filename, and
  cannot cause a write — a folder that does not exist is a validation error,
  not a misplaced file.
- **Personal data is stripped before anything leaves.** CPF, CNPJ, cards,
  phones, e-mail, PIX keys and API tokens become typed placeholders — and only
  when a checksum agrees, so an invoice number stays an invoice number. It
  cannot be switched off for a remote provider.
- **Local-first, and a remote provider has to ask.** Nothing leaves your
  machine unless you configure one and type your agreement into a panel that
  names the host, the model and every field. Withdraw it with one command.
- **You can take it all, or erase it all.** `ordo export` writes everything on
  record; `ordo purge` erases it, and says what it deliberately did not touch.

## Quickstart

To install, ordo needs `git` and either `pipx` or `uv`. On Ubuntu 24.04:

```bash
sudo apt update && sudo apt install git pipx
pipx ensurepath
pipx install git+https://github.com/Gabrielbprado/ordo
```

Then open a new terminal, where `ordo` is found.

If you already have `uv`, use this instead of `pipx`:
`uv tool install git+https://github.com/Gabrielbprado/ordo`.

**`ordo: command not found`?** Open another terminal. If that is not enough, log
out of your session and back in.

This project is not on PyPI yet: its name there will be `ordo-files`, because
the `ordo` you would find today is an unrelated project.

```bash
ordo init                 # wizard: detects your folders, writes a commented config
ordo doctor               # checks dependencies, permissions and configuration
ordo scan ~/Downloads     # shows the whole plan; moves nothing without --apply
ordo extract ~/Downloads/nota.pdf   # exactly what a classifier would ever see
```

To read PDFs, ordo uses two programs that your system may not have yet:
`pdftotext`, for the text of a PDF, and `tesseract`, for scanned pages. Without
`pdftotext`, a PDF goes to triage unless one of your rules matches it. Without
`tesseract`, the same happens to scanned PDFs only. `ordo doctor` says which one
is missing.

```bash
sudo apt install poppler-utils tesseract-ocr tesseract-ocr-por     # Debian/Ubuntu
sudo dnf install poppler-utils tesseract tesseract-langpack-por    # Fedora
```

A scanned PDF can take up to 10 seconds, and `ordo scan` and `ordo run` show
which file they are reading. To leave scanned PDFs alone, put
`disabled_extractors = ["ocr"]` under `[extract]` in the configuration.

Then, once you trust it:

Change `mode = "shadow"` to `mode = "assisted"` in `~/.config/ordo/config.toml`.
ordo starts by only taking notes, and until you change this, even `--apply` moves
nothing. In assisted mode, `--apply` puts every move in a queue and `ordo review`
asks you about each one. With `"auto"`, ordo moves without asking.

```bash
ordo scan ~/Downloads --apply   # puts the moves in the queue
ordo review               # asks file by file: [a]pprove [r]eject [s]kip [q]uit
ordo history              # every decision, newest first
ordo explain 3            # which layer decided, on what input, and why
ordo undo --last          # puts back only the last file moved
ordo undo --since 1h      # puts back everything moved in the last hour
ordo stats                # which layer is doing the work
```

Prefer a window? `ordo gui` opens one where you pick a folder and see the same
plan as `ordo scan`: each file, its new name, where it would go and why. You
approve or reject the moves there, one at a time or several that you select, and
a file moves only when you approve its move, in any mode. With one folder in your
configuration, the window opens with its plan; with several, **Configured
folders** lists them. **Select all** selects every move that can be approved
together. A move with a warning is not one of them: you answer it by itself. If
you have not run `ordo init`, the window first asks which folder to look at and
where organized files go, and creates the configuration when you press **Create**.
**History** lists what ordo did, in the window or in the terminal, and **Undo**
puts the files of the lines you select back, the last one that moved first. One
that cannot go back stays where it is, and the window says why. The window is
optional and needs Qt, which a normal install does not bring: with `pipx` on
Ubuntu 24.04, ordo takes 29 MB on disk without the window and 276 MB with it.

```bash
# --force adds the window to the ordo you installed above; from scratch, leave it out
pipx install --force "ordo-files[gui] @ git+https://github.com/Gabrielbprado/ordo"
# or: uv tool install "ordo-files[gui] @ git+https://github.com/Gabrielbprado/ordo"
ordo gui
```

To open it from the applications menu, without a terminal, run
`ordo gui --add-to-menu`. `ordo gui --remove-from-menu` takes it out again; run
that before you uninstall ordo.

On X11 only, the window also needs `libxcb-cursor0`: `sudo apt install libxcb-cursor0`.

`ordo review` can also show the queue, or bring a file back to it:

```bash
ordo review --list        # what is waiting for you, and what is still current
ordo review --requeue 3   # put one you rejected back in the queue
```

And if you decide to use a model that is not on your machine:

```bash
ordo extract --redact ~/Documents/sensitive.pdf   # what would leave, exactly
ordo consent                                      # the panel, and a typed agreement
ordo purge                                        # what is on record, and how to erase it
```

## Documentation

| Document | Contents |
|---|---|
| [`CONFIG.md`](CONFIG.md) | Every configuration key |
| [`PRIVACY.md`](PRIVACY.md) · [`PRIVACIDADE.md`](PRIVACIDADE.md) | What is stored, what is sent, and how to erase it |
| [`SECURITY.md`](SECURITY.md) | The threat model, and how to report a vulnerability |
| [`ROADMAP.md`](ROADMAP.md) | What comes next, and what does not |

`ARCHITECTURE.md` and `CONTRIBUTING.md` land in later phases, alongside the
features they describe.

## Language

The command line speaks English, matching the messages the library layers
record in the journal. User-facing documentation is bilingual.

## License

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
