# Privacy

> 🇧🇷 [Leia em português](PRIVACIDADE.md)

ordo reads your documents. This document says exactly what it keeps, what it
sends, and how to make it stop.

Everything here is checkable. Where a claim can be verified with a command, the
command is given.

## What leaves this machine

**By default: nothing.** ordo reads a document on this machine to file it by the
words in it. No model is asked until you turn `[classify]` on, and with it off ordo
never opens a socket.

To keep ordo from reading your documents at all, set `enabled = false` under
`[extract]`. Files are then sorted by your rules alone, by name, type and size, and
everything else waits in triage. ordo still computes the SHA-256 of a file it plans to
move, and keeps nothing of what the file says.

| Configuration | What leaves |
|---|---|
| `[classify] enabled = false` (default) | Nothing. |
| `[extract] enabled = false` | Nothing, even with `[classify]` on: ordo does not read what your files say, and no model is asked, here or elsewhere. |
| `provider = "local"` | Nothing leaves the machine. Ollama listens on loopback, and a `local` provider pointed anywhere else is a configuration error. So is a model that Ollama runs on its own servers. |
| `provider = "remote"` | The four fields below, redacted, to the host you named — and only after you have run `ordo consent`. |

Ollama can also answer for models that run on its own servers, and then it
passes the text on. With `local`, ordo refuses those: by name when it reads the
configuration (`something:cloud`, `something:20b-cloud`), and by asking Ollama
about the model before the first excerpt of each run, because a copied model can
have any name. That question holds the model's name and nothing else. If Ollama
does not give a clear answer, nothing is sent and the file goes to triage with
the reason. The model behind `neighbours = true` is held to the same rule,
except that without a clear answer the resemblance step is skipped. For a second
barrier on Ollama's side, start it with `OLLAMA_NO_CLOUD=1`.

`remote` may also name a server on this computer. That server can pass the text
on to another one, and ordo cannot tell: it sees the first server only. `ordo
consent` and `ordo doctor` say so when the address is on this computer.

For a remote provider, one request per file that neither a rule nor the words
in it settled:

| Sent | Not sent |
|---|---|
| The file's name | The file itself, ever |
| Its media type and size in bytes | Its full path |
| An excerpt of its text, capped at `[extract] max_chars` (4000) | Anything past that cap |
| Metadata the extractor read — a document's title and author, a photo's camera | Your configuration, your history, your other files |

**A binary is never forwarded to anything.** External parsers run on your
machine, confined; only the text they produce can travel, and only after
redaction.

See it for yourself, before agreeing to anything:

```bash
ordo extract --redact ~/Documents/your-most-sensitive.pdf
```

## Consent

A remote provider will not run without a record of your agreement.

`ordo consent` shows a panel naming the host, the model, the field list and the
character cap, then asks you to type `agree`. There is no `--yes`: consent a
script can grant on your behalf is not consent.

The record lives in `consent.json` in your state directory, mode `0600`. You can
read it with `cat` and revoke it with `rm`, or:

```bash
ordo consent --show      # what you agreed to, and whether it still applies
ordo consent --revoke    # withdraw it; a remote provider then refuses to run
```

**It stops counting when it stops being accurate.** Changing the provider, the
host, the model, the field list or the version of these terms invalidates it,
and ordo says which one changed. Raising `[extract] max_chars` invalidates it
too — sending eight times as much of every document under a panel that promised
4000 characters would not be the thing you agreed to. Lowering it does not:
that is less than was agreed.

## What redaction removes

Before any excerpt reaches a remote provider — and the local one too, if you set
`[privacy] redact_local = true` — these become typed placeholders, in the
excerpt, in the filename and in the metadata.

| Placeholder | What it was | How it is recognised |
|---|---|---|
| `[CPF]` | Brazilian taxpayer number | Two mod-11 check digits |
| `[CNPJ]` | Company registration, all digits or with letters | Two mod-11 check digits |
| `[CARD]` | Payment card | Luhn |
| `[IBAN]` | Bank account | Mod 97, ISO 13616 |
| `[PHONE]` | Brazilian phone | Area code that exists, 10 or 11 digits |
| `[EMAIL]` | E-mail address, with or without accents | Shape, in Latin, Greek or Cyrillic letters |
| `[CEP]` | Postcode | Shape, hyphenated form only |
| `[PIX]` | Random PIX key | UUID with `pix` nearby |
| `[TOKEN]` | API key, JWT, secret | Issued prefix, JWT shape, high entropy, or the part before the `@` in a web address, unless a `/`, `?` or `#` is written in it as such |

The placeholder is typed on purpose. `[CNPJ]` tells the classifier the document
cites a company registration — which is the signal that separates an invoice
from a payslip — without disclosing which company. There is no numbering, so
two occurrences of the same value are not linkable.

Characters nobody can see, such as a zero-width space, are deleted before
anything is looked for, so one inside a number or right next to it does not hide
it. The file on disk keeps its name. Where `max_chars`, or another limit on how
much is read, would cut a text in the middle of one of these values, the text
ends before that value instead.

### What it does not remove

**Names.** ordo has no detector for "Ana Paula Ribeiro". Catching names needs a
lexicon, and a lexicon with a gap in it fails silently, which is the worst
property a privacy control can have. It is better to tell you this than to
imply a protection that is not there.

**Anything whose checksum does not agree.** An eleven-digit invoice number is
indistinguishable from a CPF by shape and distinguishable by arithmetic, so a
pattern only proposes and the checksum decides. That is what keeps redaction
from eating the meaning out of a receipt — and it means an identifier written in
a form ordo does not recognise will survive.

**A card or an IBAN in an unusual form.** A card is found with single spaces or
hyphens between its groups, or with nothing between them; not with a line break,
a tab, dots or two spaces there. An IBAN is not found with hyphens, or with a
capital letter right before it or a capital or a digit right after it. Next to
another number, a card is only found if its groups are the ones printed on cards
(4-4-4-4, 4-4-4-4-3, 4-6-5 or 4-6-4), if it starts as cards do today, and if it
is not inside a long row of groups of four digits, so three or more cards on one
line, each followed by four digits, usually leave one or more in sight. Next to
a word in capitals or another number, an IBAN is only found if its country is in
the ISO 13616 register.

**Some numbers that are not cards do go.** One in ten numbers of the right
length agrees with Luhn by chance, so a table of four-digit numbers with one
space between them, or the access key of an invoice, may lose some to `[CARD]`.

**Dates, amounts and addresses.** They are usually what makes a document
classifiable at all.

## What ordo stores, and where

Two SQLite tables in your state directory (`~/.local/share/ordo/journal.sqlite3`
by default), and nothing else. **There is no logging anywhere in ordo**: no log
file, no syslog, no telemetry. Nothing is sent to us, because there is no "us"
to send it to.

Only your user account can read them: the directory is `0700` and the database
and the two files SQLite keeps beside it are `0600`, whatever your umask. If you
point ordo at a directory that already exists, its permissions are yours to set
and ordo leaves them alone; the files are `0600` there too.

**`operations`** — one row per decision, and the source of truth for `ordo undo`.

| Personal data it holds | |
|---|---|
| `source_path`, `source_name`, `planned_path`, `applied_path`, `trash_path` | Full paths and filenames |
| `reasoning` | The model's sentence about the document. Off with `[privacy] keep_reasoning = false` |
| `decision_detail`, `error` | Why a layer decided, with the words it knew in the document ("Passport", "Total due"). They come from lists that ship with ordo, made without names of people, and failure messages, which can embed paths |
| `content_hash`, `size_bytes`, `mtime_ns` | Fingerprints of the content |

**`classifications`** — remembered answers, so the same content is never paid
for twice. Holds `reasoning`, `title_slug` and `doc_date`. **No path, no
filename, and never the excerpt** — the excerpt is not stored anywhere, at any
point.

Outside the database, ordo writes `.trashinfo` files for anything it trashes, as
the freedesktop spec requires. They contain the file's original absolute path,
and they are what lets your file manager restore it.

## Erasing it

```bash
ordo purge                       # reports what exists; erases nothing
ordo purge --older-than 180      # apply your retention window now; 1 day or more
ordo purge --all                 # erase every operation and every remembered answer
```

Purge takes both tables in one transaction: erasing your history while keeping
the model's prose about those same documents would be a purge that lied.

**It refuses while an operation is in flight.** That row is the only thing
standing between a half-finished move and a lost file. Run `ordo doctor` to
reconcile, then purge.

**What purge deliberately leaves behind**, and says so every time it runs:

| Not touched | Why |
|---|---|
| The trash | `.trashinfo` holds original paths, and erasing them would break your file manager's restore — trading a real safety net for a privacy gain the files themselves do not deliver |
| The organized files | Their names came from the classifier's slug, so a filename may describe what a document is |
| The consent record | Purge erases what ordo knows about your documents; withdrawing permission is `ordo consent --revoke` |
| `config.toml` | Your categories and destinations, which you wrote |

Retention runs on its own: operations that finished more than `[journal]
retention_days` (180) days ago are removed by `ordo run`, `ordo scan` and `ordo
doctor`. Never by a command that only reads. `ordo gui` records the moves you
approve or reject, but not the plan it shows, and removes old operations only
when a model is on, because its answers may then be remembered. The days count from when the file
was moved, or from when you undid or rejected the move. Without such a date,
they count from when the operation was recorded. That includes the plans `ordo
scan` records without moving anything. An operation waiting for your approval
is never removed this way.

## Taking a copy

```bash
ordo export                              # one JSON document, to stdout
ordo export --output ~/ordo-export.json  # written with mode 0600
ordo export --redact                     # safe to attach to a bug report
```

The export is everything on record — every operation, every remembered answer,
and your consent record — oldest first. It is not redacted by default, because
an export of your own data should be complete. `--redact` is for when you are
about to hand it to somebody else.

## Legal basis

ordo runs on your computer, under your control, on your own files. There is no
service, no account and no operator. For the LGPD and the GDPR, you are the
controller of your own data and ordo is a tool you run — the same relationship
you have with a text editor.

If you configure a remote provider, that provider becomes a separate controller
of what you send it, under its own terms. ordo shows you exactly what would be
sent and asks you to agree first; what happens to it afterwards is that
provider's policy, and ordo can make no promise about it.

## Reporting a problem

If ordo leaks something this document says it does not, that is a security bug.
Open an issue at <https://github.com/Gabrielbprado/ordo/issues> — and if the report
would include an export, run `ordo export --redact` first.
