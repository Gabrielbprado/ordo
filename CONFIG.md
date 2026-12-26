# Configuration reference

ordo reads `~/.config/ordo/config.toml` (or `$XDG_CONFIG_HOME/ordo/config.toml`).
Run `ordo init` to generate a commented one, and `ordo doctor` to validate it.
Without one, `ordo gui` offers to create the same file.

Unknown keys are **errors**, not warnings. A misspelled `ignore_globs` that
quietly stopped ignoring `.part` files would be the kind of bug that eats a
half-finished download, so ordo refuses to start rather than guess.

Every validation error names the line and says what to write instead.

## Top level

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | `1` | `1` | Configuration format version. |
| `mode` | `"shadow"` \| `"assisted"` \| `"auto"` | `"shadow"` | How much autonomy ordo has. See below. |

### Modes

| Mode | What happens |
|---|---|
| `shadow` | Every decision is recorded and nothing is moved. Inspect with `ordo history`. |
| `assisted` | Moves are queued as `awaiting_approval`. Work through them with `ordo review`. |
| `auto` | Moves are carried out, including files you rejected earlier in `assisted` mode; anything ordo is unsure about goes to triage. |

The mode is about what ordo does without asking. In the window of `ordo gui` you
answer about each move yourself, so a move you approve there is carried out in
every mode, and a move you reject is recorded in every mode.

Start in `shadow`. Change it once the decisions ordo recorded for a few days
are the ones you would have made, and try `assisted` before `auto`.

Three things about `assisted` that the table cannot say:

- **A move you reject is remembered in `assisted` mode.** The same file, with
  the same content, going to the same place is not proposed again — so a queue
  you have worked through stays worked through. Switching to `auto` ignores
  earlier rejections and moves those files anyway (`ordo undo` still puts them
  back). Edit the file, or change your configuration so it would go somewhere
  else, and ordo asks again, because that is a different question.
  `ordo review --requeue <id>` puts one back by hand.
- **Approval re-reads the file.** A queued move may be approved a week later,
  so `ordo review` checks that the file is still there, still hashes to what was
  queued, and still has a destination your configuration declares. If any of
  that has changed it refuses and leaves the operation in the queue rather than
  filing a document it has not read.
- **`ordo scan --apply` queues rather than moves** in this mode, the same way it
  records rather than moves in `shadow`. `--apply` follows your configured mode;
  it never overrides it.

## `[triage]`

Where everything ordo is not confident about goes. Required — there is no
configuration in which ordo has nowhere safe to put an uncertain file.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `destination` | path | — | Directory for uncertain files. |
| `label` | string | `"Triagem"` | Human-readable name. |

## `[[watch]]`

A directory ordo watches. Declare as many as you like; each has its own limits.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `path` | path | — | Directory to watch. |
| `enabled` | bool | `true` | Turn one entry off without deleting it. **Not yet in effect** — see below. |
| `recursive` | bool | `false` | Descend into subdirectories. **Not yet in effect** — see below. |
| `stable_seconds` | float | `5.0` | `ordo scan` leaves out a file that changed less than this many seconds ago, up to 600. `0` turns the check off. See below. |
| `max_file_size_mb` | int | `2048` | Files larger than this are left alone. |
| `ignore_globs` | list of strings | see below | Names that are never touched. |

> **Two of these keys do nothing yet.** `enabled` and `recursive` describe a
> daemon that watches folders continuously, and the daemon arrives in phase 5.
> They are accepted and validated today so that a configuration written now stays
> valid, but nothing reads them: `ordo scan` walks one directory, non-recursively,
> whenever you run it.

### Files that are not finished yet

`ordo scan` leaves a file where it is when:

- its name matches `ignore_globs`, as `*.part` and `*.crdownload` do. That covers
  every browser and most download managers;
- it changed less than `stable_seconds` ago. This is for a tool that writes
  straight to the final name, such as `curl -o relatorio.pdf` or `scp`. A date in
  the future does not count;
- it is empty and Firefox is still downloading to a `.part` file next to it.
  Firefox reserves the final name this way. The age of the file does not matter,
  and neither does `stable_seconds = 0`. A download that starts during the scan
  is noticed too. If the kernel cannot tell ordo what changes in the folder, all
  empty files stay.

For the last two, the output says how many files were left and names up to five.
ordo does not wait for them: run the command again later. `ordo run` checks only
the first of the three, because you named the file yourself.

**What `stable_seconds` does not notice** is a download that is paused, or
stalled, for longer than that. ordo treats the file as finished:

- **On the same disk** the file is moved. A program that still has it open keeps
  writing into the same file under its new name, and nothing is lost. A program
  that closed it and opens the old name again may write the rest to a new file,
  which leaves the download split in two.
- **When the destination is on another disk**, or on a USB stick or memory card
  in FAT or exFAT, ordo leaves the file where it is for as long as a program has
  it open for writing, or if ordo cannot tell, as on some network folders or for a
  file that belongs to another user. Without `--apply`, `ordo scan` already shows
  such a file as `in_use`, except when the stick or card holds both folders: then
  it shows `planned`, and `--apply` says why the file stayed. In `assisted` mode,
  `--apply` shows where the file would go and that the move waits for approval.
  ordo cannot recognise a download that was paused and closed its file. A program
  that opens the file in the instant ordo removes it is not noticed either.
- **On a folder mounted with `sshfs`** ordo cannot see a program that is writing
  on the other computer. So `ordo run` and `ordo scan --apply` never move a file
  from there to another disk, not even a finished one, and never remove it as a
  duplicate. The output says why, the exit code is 1, and `ordo scan` shows
  `in_use`. Copy such a file yourself once you know that it is complete. Moves
  inside the mounted folder, and moves into it from this computer, work as usual.
  `ordo undo` of a move into it brings the file back and leaves a copy in the
  mounted folder, and says so. On other network folders, such as NFS, SMB or the
  ones a file manager connects to, ordo may not notice a program on another
  computer: do not organize a folder there while one may be writing to it.

Do not run `ordo scan --apply` over a folder while any of these applies.

Default `ignore_globs`:

```
*.part  *.crdownload  *.download  *.opdownload  *.tmp  *.temp
*.partial  *.aria2  *.!ut  *.!qb  .*  ~$*
desktop.ini  thumbs.db  ehthumbs.db
```

Most are the suffixes browsers and torrent clients use for files still being
written. The last three are files Windows keeps about the folder they are in.
Uppercase and lowercase are the same here, so `*.!qb` also covers `.!qB`, and
`thumbs.db` covers `Thumbs.db`. Overriding this list replaces it entirely —
include the ones you still want ignored.

## `[[categories]]`

The **closed set of destinations**. The classifier chooses one of these and
nothing else; it cannot name a path. Adding a category is the only way to widen
where ordo is allowed to write.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `slug` | string | — | Identifier: lowercase letters, digits and hyphens, 2–32 characters. |
| `label` | string | — | Human-readable name. |
| `destination` | path | — | Directory for this category. |
| `description` | string | `""` | What belongs here. This is what the classifier is shown when it has to choose, so write it for a reader who has never seen your files. |

```toml
[[categories]]
slug = "nf"
label = "Notas fiscais"
destination = "~/Documentos/financeiro/notas-fiscais"
description = "Proof of something already paid or delivered: invoice, receipt, till slip"

[[categories]]
slug = "boletos"
label = "Boletos e faturas"
destination = "~/Documentos/financeiro/boletos"
description = "A charge still to be paid, with a due date: bank slip, bill, instalment book"
```

**Where two categories could take the same document, say what separates them.**
The descriptions are almost everything the classifier has to go on, and listing
examples on each side settles nothing when the examples look alike — a receipt
and a bank slip are both a page with an amount and a company on it. Naming the
axis does settle it, which is why the pair above leads with *already paid* and
*still owed* rather than with the nouns.

### Which categories work without a model

When no rule matches, ordo reads the document and files it if its words settle what
it is. It does that in Portuguese and English, on this machine, with nothing to
download or configure, and it goes by the slug. Either name works:

| Slug | Or | Filed there |
|---|---|---|
| `boletos` | `bills` | A charge still to be paid |
| `extratos` | `statements` | Bank and card statements |
| `contratos` | `contracts` | Contracts, terms and signed proposals |
| `documentos` | `identity` | Identity documents and certificates |
| `manuais` | `manuals` | Manuals, guides and product documentation |
| `leitura` | `reading` | Books, articles, papers, reports and magazines |

`nf`, or `receipts`, is left out on purpose. A document that reads like a receipt waits
in triage, or for the model if you turned one on, and a rule of yours can still file it.

A category under any other slug is filled by your rules, or by a model. A document
whose words point two ways, or not clearly enough, goes to triage, or to the model if
you turned one on. A heading of one everyday word, such as "Invoice" or "Contrato",
counts for little: the rest of the page has to say the same.

It goes in two steps. First ordo looks for phrases it knows, such as "Total a pagar" or
"Tax invoice". When they settle nothing, it weighs the whole page: every word, and how
the page is laid out. That step learned from invented documents, needs nothing but the
installed package, and files only when it is quite sure and the page has what its kind
should have: a manual tells you to do something, and an identity document tells of a
person. It can also overrule the phrases, and leave in triage what only looks like a
bill, an identity document or a manual. A page with fewer than 20 words is never
filed this way, because a short note says too little. `ordo explain <id>` names the
words that decided or that counted most.

A configuration written by an earlier version has no `leitura`. To file books and
articles, add that category and run `ordo doctor`, which creates its folder.

The words are looked for in the first `[extract] max_chars` characters. A scanned PDF
has none until it goes through OCR, which can take up to `[extract] timeout_seconds`
for a file. To file by rules alone, set `[extract] enabled = false`.

Rejected destinations:

- anything inside a forbidden zone (see below);
- anything inside a watched folder, since ordo would re-process its own output
  forever;
- relative paths.

Directories are created by `ordo init` and `ordo doctor` — never at runtime, and
never from a classifier's answer.

### Which disks work

A destination can be on another disk than the watched folder, including a USB
stick or a memory card. What matters is how it is formatted:

| Format | As a destination |
|---|---|
| ext4, btrfs, xfs, or any other with hard links | Works. |
| FAT (`vfat`) and exFAT, as most USB sticks and memory cards are | Works. Needs Linux 4.9 or later for FAT, 5.7 or later for exFAT. |
| Neither hard links nor a rename that refuses to replace a file | Refused. The file stays where it is, and ordo says why. |

The last row is about the promise that nothing is overwritten. On a disk like
that, ordo could not keep it if another program saved a file under the same name
at the last moment.

FAT and exFAT number their files anew each time the disk is plugged in. If ordo
was interrupted after it had copied a file there and before it removed the
original, run `ordo doctor` before you take the disk out. Afterwards it can no
longer tell that the copy is its own, so it keeps both.

## `[[rules]]`

Deterministic rules: the cheapest layer of the cascade, evaluated in declaration
order. The first match wins, so put specific rules above general ones. Whatever
a rule settles, ordo never has to open the file for. When none matches, [the words
in the document](#which-categories-work-without-a-model) come next.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | — | Identifier shown in `ordo explain`. |
| `category` | string | — | A declared category slug, or `_triagem`. |
| `extensions` | list of strings | `[]` | Matched case-insensitively; a leading dot is optional. |
| `name_pattern` | regex | — | Python regex searched against the filename. |
| `min_size_bytes` | int | — | Lower size bound. |
| `max_size_bytes` | int | — | Upper size bound. |

**Every declared condition must hold.** A rule with both `extensions` and
`name_pattern` matches only files satisfying both. A rule that declares no
condition at all is rejected, because it would swallow every file.

```toml
[[rules]]
name = "notas fiscais"
category = "nf"
extensions = ["pdf", "xml"]
name_pattern = "(?i)nota|nfe|danfe"
```

## `[naming]`

The classifier never writes a filename. It fills fields in; this template
assembles them, so the same fields always produce the same name.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `rename` | bool | `true` | With `false`, files keep their original (sanitized) name. |
| `template` | string | `"{date}__{category}__{slug}{ext}"` | How the name is composed. |
| `date_format` | strftime | `"%Y-%m-%d"` | Format for `{date}`. |

Available fields:

| Field | Value |
|---|---|
| `{date}` | The date found inside the document, falling back to the file's own timestamp. |
| `{category}` | The category slug. |
| `{slug}` | The title the classifier produced, falling back to the original name. |
| `{ext}` | The extension, dot included. `.tar.gz` stays intact. |
| `{original}` | The original name without its extension. |

`{ext}` is mandatory: without it, files would lose their extension and the
desktop would no longer know how to open them. Unknown fields are rejected, with
the valid ones listed in the error.

Each field is sanitized on its own before substitution, and the composed name is
sanitized again. A classifier that answers `../../etc/passwd` produces an
ordinary filename, not a path.

## `[extract]`

What ordo may read out of a file in order to classify it, and the ceilings it
reads under.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `true` | Whether ordo reads what a file says. With `false`, files are routed by name and size only, and no model is asked, even with `[classify]` on. |
| `max_input_size_mb` | int | `64` | Files larger than this are never opened for extraction. |
| `timeout_seconds` | float | `10` | Wall-clock budget for reading one file, shared across every attempt. |
| `max_chars` | int | `4000` | The excerpt ceiling. |
| `max_output_size_mb` | int | `8` | How much an external tool may write before it is stopped. |
| `max_memory_mb` | int | `512` | Address space an external tool may map. |
| `max_cpu_seconds` | int | `10` | CPU time an external tool may burn. |
| `max_archive_entries` | int | `200` | How many members of an archive are listed, and how many parts a document may declare. |
| `max_member_size_mb` | int | `4` | How much of one archive member is read. |
| `pdf_max_pages` | int | `2` | How many pages of a PDF are read. |
| `image_include_gps` | bool | `false` | Whether GPS coordinates from a photo appear in the excerpt. |
| `allow_plugins` | bool | `false` | Whether third-party extractors are loaded. |
| `disabled_extractors` | list of str | `[]` | Extractors to leave out by name. |

With `enabled = false`, ordo still computes a hash of the bytes of each file, on
this machine, to recognize duplicates and to move and undo safely.

The limits are not performance knobs. Each one bounds what a malformed or hostile
file is able to cost.

**`max_chars` is the one that matters.** ordo never sends a file anywhere, only
up to this many characters of text pulled out of one. Raising it raises how
much of your document a classifier would be able to see. Run `ordo extract` on
a file to read the exact excerpt it would produce.

**GPS is left out by default.** Coordinates are the most identifying thing a
photograph carries, and the excerpt is exactly what would go to a remote
provider if you ever configure one. With `image_include_gps = true` they are
still rounded to about a kilometre.

**PDFs need `pdftotext`**, from `poppler-utils` on Debian and Ubuntu or
`poppler` on Fedora and Arch. It is an ordinary system package, not a Python
dependency, and without it PDFs are simply routed by name — nothing breaks.
`ordo doctor` says whether it is present.

### Extending ordo

An extractor from another package is discovered through the `ordo.extractors`
entry point:

```toml
[project.entry-points."ordo.extractors"]
ocr = "ordo_ocr:OcrExtractor"
```

The object it names must satisfy `ordo.extract.base.Extractor` — or be a class
or factory that produces one. `ordo doctor` lists what is installed.

**Loading one is off by default, and that is deliberate.** Importing a plugin
runs its code inside the ordo process, with your permissions, outside every
sandbox ordo builds for the parsers it runs itself. ordo's whole posture is
that it must earn authority — shadow mode is the default for the same reason —
and running third-party code is a larger grant than moving one file. Set
`allow_plugins = true` once you have decided you trust what is installed.

## `[classify]`

Asking a model where a file belongs, when neither a rule nor [the words in the
document](#which-categories-work-without-a-model) settled it.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `false` | Whether a model is asked. It also needs `enabled = true` under `[extract]`. |
| `provider` | `"local"` \| `"remote"` | `"local"` | Ollama on this machine, or an OpenAI-compatible API. See below. |
| `model` | str | `"qwen2.5:7b"` | The model to ask. With `local`, one that runs on this machine. |
| `host` | str | `"http://127.0.0.1:11434"` | Where it is listening. The address alone: one with a user name, a password, a `?` or a `#` in it is refused, and so is one whose server name or port is not valid. |
| `api_key_env` | str | `"ORDO_API_KEY"` | The **name** of the variable holding the API key. Never the key. |
| `timeout_seconds` | float | `120` | Budget for one classification. |
| `confidence_threshold` | float | `0.6` | Below this, the answer is treated as "I do not know". |
| `cache` | bool | `true` | Remember answers, so the same content is never paid for twice. |
| `failure_threshold` | int | `3` | Consecutive failures before ordo stops asking for a while. |
| `cooldown_seconds` | float | `60` | How long it stops for. |
| `neighbours` | bool | `false` | Answer by resemblance to what you already filed, before asking the model. |
| `embedding_model` | str | `"bge-m3"` | The local embedding model. Always local; there is no remote embedder. |
| `neighbour_count` | int | `5` | How many filed documents vote. |
| `neighbour_threshold` | float | `0.75` | How close the nearest has to be before any of it counts. |
| `neighbour_agreement` | float | `0.6` | What share of the weighted vote the winner needs. |

**Off by default, on purpose.** Handing the text of your documents to another
program should be switched on deliberately rather than inherited from an
installer, the same reason shadow mode is the default. With it off, ordo goes by
your rules, then by the words in the document, then to triage. The words never file
a receipt: an unpaid bill filed as a receipt is a forgotten bill, so receipts wait in
triage unless a rule of yours says where they go.

**The model never names a destination.** It picks one value from an enum
generated from your `[[categories]]`, so a folder you did not declare is a
validation error rather than a file in the wrong place. It never composes a
filename either: it contributes a slug and a date, both sanitized, into the
`[naming]` template you control.

**Below `confidence_threshold`, the file goes to triage.** A low confidence is
the model reporting that it does not know, which is the same as no answer. This
applies in every mode, including `auto` — the mode where being wrong costs
most.

**A date the document does not mention is discarded.** Models invent dates, and
a filename is not the place to find that out. If the year does not appear in
the extracted text, ordo falls back to the file's modification time.

**Everything that goes wrong goes to triage, with the reason recorded.** A
daemon that is not running, a model that answers with prose, a file nothing
could be read from — `ordo explain <id>` will say which it was.

### Answering by resemblance

With `neighbours = true`, ordo embeds the excerpt with a local embedding model
and looks at the documents most like it before asking the classifier. If those
agree and are close enough, it answers from them; otherwise it stays quiet and
the model is asked exactly as before. The eleventh duty roster of the year is
not a new question, and this is what stops it being priced like one.

**It learns from what you let stand.** The examples are moves that reached
`applied` — so a move you undo, or reject in `ordo review`, stops teaching
anything the moment you correct it. That is why this belongs after a few
rounds of assisted mode rather than on a fresh install: with nothing filed it
answers nothing, and `ordo doctor` says so rather than implying otherwise.

**It abstains readily.** The nearest neighbour must clear
`neighbour_threshold`, the winner must take `neighbour_agreement` of the
similarity-weighted vote, and the winning category must still be declared in
this file — the same closed-set rule the model's answer is held to. Failing any
of those costs a few milliseconds and falls through to the classifier.

**Always local.** An embedding is a lossy picture of your document, not a
summary of it, so sending one would need the same consent a classification
needs. Rather than build a second copy of that machinery, there is deliberately
no remote embedder. The embedding model is reached at the same `host` as the
classifier, so `neighbours = true` with a `host` on another machine is a
configuration error. The vectors are stored in the journal, expire with
`retention_days` like everything else, and `ordo purge` erases them.

### `local` and `remote`

`local` reaches Ollama over a socket on this machine, and nothing goes
anywhere. `remote` reaches an OpenAI-compatible API, and comes with two things
you cannot switch off: a consent record that matches these settings, and
redaction of the excerpt. Without either, a run stops rather than sending
anything — see [`PRIVACY.md`](PRIVACY.md).

The two names are held to different standards, on purpose.

**`local` is a promise, so it is enforced strictly.** A `local` provider
pointed at another machine is a configuration error rather than a clever trick:
excerpts would cross the network under a name that says they do not, and no
consent would ever be asked for.

The model has to run here too. Ollama also offers models that run on its own
servers, and their names end in `:cloud` or `-cloud`: with `local`, or as the
`embedding_model`, one of those is a configuration error. A copied model can
have any name, so ordo also asks Ollama about the model once per run, before the
first excerpt, and sends nothing if it runs elsewhere or if Ollama does not say.
`ordo doctor` shows the same answer. To have Ollama refuse them as well, start
it with `OLLAMA_NO_CLOUD=1`.

**`remote` is a warning, so it is allowed to be over-cautious.** A loopback
host is permitted, because running vLLM or llama.cpp behind an
OpenAI-compatible API is a real deployment and a privacy-positive one. Calling
it remote costs it a consent record and forced redaction — stricter than the
truth, never looser. ordo sees that first server only: if it passes the text on
to another computer, as Ollama does with a cloud model, ordo cannot tell, and
`ordo consent` and `ordo doctor` say so. What `remote` refuses is plaintext `http://` to anywhere
that is not this machine, since the API key travels with the excerpt.

### The API key

`api_key_env` holds the **name** of an environment variable, and ordo reads the
key from there at the moment of the call. The key is never in this file, for
three reasons: `ordo init` writes it with your ordinary umask, it is the file
people paste whole into bug reports, and ordo refuses `~/.ssh` as a destination
— putting a credential in its own configuration would contradict all three.

An external parser never sees it. Every tool ordo runs gets a fixed five-key
environment, so `pdftotext` cannot read `$ORDO_API_KEY` even in principle.

```bash
export ORDO_API_KEY="sk-..."       # or a systemd LoadCredential=, or `pass`
ordo consent                       # shows exactly what would be sent
ordo doctor                        # says whether the key and the record are there
```

### Turning it on

```bash
ollama serve &            # if it is not already running
ollama pull qwen2.5:7b
ordo doctor               # says whether the model is reachable
```

Then set `enabled = true` under `[classify]`. The first classification after a
boot loads several gigabytes of weights and takes most of a minute; later ones
are well under a second, and repeats of content already seen are instant.

`ordo stats` shows which layer has been deciding. If the model is doing all the
work, some rules are missing — each one you write turns a second of inference
into a regular expression.

## `[privacy]`

What is stripped before a model sees anything, and what ordo keeps.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `redact_local` | bool | `false` | Whether the local model's excerpt is redacted too. |
| `keep_reasoning` | bool | `true` | Whether the model's sentence about the document is stored. |

**A remote provider always redacts, and no key here changes that.** CPF, CNPJ,
card numbers, Brazilian phones, e-mail addresses, CEPs, PIX keys and API tokens
become typed placeholders — `[CPF]`, `[EMAIL]` — in the excerpt, in the
filename and in the document metadata. There is deliberately no way to disable
a single detector: it would empty the only promise this section makes.

**The local model is not redacted by default.** It runs on your machine and
sends nothing anywhere, and placeholders cost the classifier real signal —
`[CPF]` says less than the number did. Set `redact_local = true` if you would
rather the rule be the same in both directions.

**An identifier is only removed if its checksum agrees.** A pattern proposes and
arithmetic decides, so an eleven-digit invoice number stays an invoice number
and a sixteen-digit reference that fails Luhn stays a reference. Run `ordo
extract --redact <file>` against your most sensitive document to see it.

**Names are not removed.** Catching them needs a lexicon, and a lexicon with a
gap in it fails silently — the worst property a privacy control can have. The
boundary is stated rather than implied; see [`PRIVACY.md`](PRIVACY.md).

**`keep_reasoning = false` drops the model's prose.** It is the most revealing
free text ordo stores, and the only thing that reads it is `ordo explain`. The
decision, the category and the confidence are all kept either way.

## `[safety]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `duplicate_disposal` | `"trash"` \| `"unlink"` | `"trash"` | What happens to the source when the destination already holds byte-identical content. `"unlink"` deletes it only if both files are on the same device. |
| `cross_fs_source_disposal` | `"trash"` \| `"unlink"` | `"unlink"` | What happens to the source after a verified copy across devices. |

The two defaults differ on purpose. A duplicate goes to the trash because
nothing has verified that its content is wanted elsewhere. The source of a
cross-device copy is unlinked because its bytes are provably preserved at the
destination — a hash check ran before anything was removed — and keeping a
second copy would fill the trash for no safety gain.

Setting `duplicate_disposal = "unlink"` means `ordo undo` cannot restore a
de-duplicated source that was deleted: there is nothing left to restore. The
window of `ordo gui` then says so for each move, and moves nothing if this
setting changed to `"unlink"` after the plan was made. `ordo review` says so
before it asks, if the same file is already at the destination by then.

Even with `"unlink"`, a duplicate on another device than the file it repeats goes
to the trash, and ordo says so. An overlay or an `sshfs` mount can show one file
as two, on two devices, and deleting one of those would delete both. The same
holds for the source that an interrupted move left behind. ordo goes by the
device number the system reports, so another disk, another partition and another
btrfs subvolume all count as another device. If the file cannot go to the trash
it stays where it is, and ordo says why.

With both settings, a file on another device than its duplicate is first checked
for being that same file, seen through another mount. To find out, ordo puts an
empty hidden file in the folder of the source, looks for it in the destination,
and removes it. If it shows up there, or if ordo cannot tell, the source stays
where it is. After sending a duplicate to the trash, ordo reads the copy it kept
again, and brings the file back if that copy is gone.

## `[journal]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `retention_days` | int | `180` | How long an operation is kept after it finished, and a plan after it was recorded. |
| `enforce_retention` | bool | `true` | Whether that happens on its own. |

The days count from when the operation finished: when the file was moved, when
you undid the move, or when you rejected it. A file that waited in the queue and
was approved today can be undone for the whole period. An operation without such
a date, such as one that failed, counts from when it was recorded. `ordo purge
--older-than` and `ordo doctor` go by the same date. `--older-than` takes 1 day
or more; to erase everything, use `ordo purge --all`.

**A plan expires too**, counted from when it was recorded. `ordo scan` without
`--apply` moves nothing, but it records each move it shows, with the file's name
and path. The next scan after that records the plan again.

Only finished operations and plans are purged. One still in flight describes a file whose
fate is unresolved, and dropping it would strand that file with nothing to
reconcile against. **An operation waiting for your approval is never purged
either** — a question nobody answered is not stale, it is unanswered, and a
queue that emptied itself on a timer would silently drop decisions you still
had to make.

**A rejection does expire**, because it is a finished operation like any other.
After `retention_days`, a move you declined long ago is forgotten and ordo will
propose it again the next time it sees the file. Raise `retention_days`, or
move the file, if you would rather it did not.

**Remembered classifications expire after `retention_days` too**, counted from
when the model answered. A cached `reasoning` is
a sentence the model wrote about one of your documents, which is the same
category of data as the operation row that references it.

**There is no daemon yet, so the sweep rides along.** With `enforce_retention =
true`, `ordo run`, `ordo scan` and `ordo doctor` apply it once per invocation —
never `history`, `explain`, `stats` or `export`, because a command that reads
should not delete. `ordo gui` applies it each time it works out a plan with a
model on, because answers may then be remembered, and not otherwise. On a machine where ordo never runs again, nothing expires;
`ordo purge` is the answer when that matters.

## Forbidden zones

These are hard-coded and not configurable. A destination inside one is a
configuration error, not a warning.

```
/  /boot  /etc  /usr  /var  /proc  /sys  /dev  /bin  /sbin  /lib  /lib64
/home  /root  /mnt  /media  /run/media          (the directories themselves)
~/.ssh  ~/.gnupg  ~/.config  ~/.local/share/keyrings
~/.pki  ~/.aws  ~/.kube  ~/.docker  ~/.password-store
any path containing .git, .ssh, .gnupg or .password-store
```

A home directory that lives under `/var` — Fedora Silverblue and other
image-based systems put it at `/var/home/you` — is still your own space, and the
`/var` rule does not apply to it. The credential rules still do.

## Environment variables

| Variable | Effect |
|---|---|
| `XDG_CONFIG_HOME` | Where `ordo/config.toml` is looked for. |
| `XDG_DATA_HOME` | Where the trash and, by default, the journal live. |
| `ORDO_STATE_DIR` | Overrides where the journal and the consent record live. Also settable with `--state-dir`. |
| `ORDO_API_KEY` | The API key for a remote provider. The name is configurable with `classify.api_key_env`. |
