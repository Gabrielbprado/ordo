# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Approve or reject several moves at once in the window.** Select rows with the
  mouse or the keyboard, `Ctrl+A` included, and the buttons say how many moves
  they answer. A move with a warning is never approved as part of a group: the
  window names it and you answer it by itself. Each file has its own line in the
  history and its own undo. One that changed or failed stays where it is and does
  not stop the others, and **Stop** finishes the current file and leaves the rest.
  ([#117](https://github.com/Gabrielbprado/ordo/issues/117))
- **Less to do in the window.** **Select all** selects every move that can be
  approved together, and says how many it left out and why. With one folder in the
  configuration the window opens with its plan, and with several **Configured
  folders** lists them; opening moves nothing. **History** can undo several moves
  at once, the last one that moved first: one that cannot go back stays where it
  is, with its reason, and **Stop** leaves the rest as they are.
  ([#128](https://github.com/Gabrielbprado/ordo/issues/128))
- **A warning when a program is named like a document.** `ordo scan` and
  `ordo run --dry-run` point out names such as `nota.pdf.exe`, `foto.jpg.sh` or
  `boleto.pdf.desktop`. What ordo plans for the file does not change.
  ([#85](https://github.com/Gabrielbprado/ordo/issues/85))

### Fixed

- A file in a folder that does not let it go, a read-only one for example, was
  put at its destination and stayed in the folder too, and the history called
  that a failed move that could not be undone. Nothing is put at the destination
  now, and one sentence names the folder and the reason. The same move works once
  the permission is back.
  ([#126](https://github.com/Gabrielbprado/ordo/issues/126))
- With a read-only history, `ordo undo` put the file back, ended in a traceback
  and left the history as it was. It now says what is wrong in one sentence,
  before it touches any file.
  ([#122](https://github.com/Gabrielbprado/ordo/issues/122))
- In the window, **Undo** no longer looks available while an approval is
  finishing, and a history that is damaged or read-only is explained in plain
  words. With a read-only history, **Undo** put the file back and then could not
  record it; now the file stays where it is.
- On a disk without hard links, an empty `config.toml` no longer stays behind when
  the configuration could not be written.

## [0.1.0.dev7] - 2026-12-26

### Added

- **Open the window from the applications menu.** `ordo gui --add-to-menu` creates
  the shortcut, and only then; `--remove-from-menu` takes it out. A file with the
  same name that ordo did not create is left alone. Opened from the menu, a window
  says what is wrong with the configuration, as the terminal does.
- **Set up ordo in the window.** Without a configuration, `ordo gui` asks which
  folder to look at and where organized files go, and creates the file that
  `ordo init --yes` writes for those folders. Nothing is created before you press
  Create, and no file is moved.
  ([#116](https://github.com/Gabrielbprado/ordo/issues/116))

### Fixed

- `ordo init` without `--force` no longer replaces a configuration that another
  program created while it was asking its questions.
- Pressing Ctrl+C, closing the terminal or killing ordo while a document was
  being read left `pdftotext`, `pdftoppm` or `tesseract` running by itself
  until it was done. The program ordo started now goes away with it.
  ([#113](https://github.com/Gabrielbprado/ordo/issues/113))
- If ordo was killed, or its terminal was closed, while it read a scanned PDF, the
  image of the page could stay in the temporary folder, readable only by the owner
  of the account. This no longer happens. Old folders called `ordo-ocr-*` in the
  temporary folder can be deleted.

## [0.1.0.dev6] - 2026-12-26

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
- **`ordo extract --redact`**, which shows a file's name, metadata and excerpt
  exactly as they would leave the machine, with a count by kind and never a
  value.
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
  test suite run on every push and pull request, across the Python versions
  the project claims to support rather than only the pinned one, and across
  both hash backends — `HASH_ALGORITHM` is chosen at import, so testing only
  the machine that happens to have `blake3` would leave the default install's
  `sha256` path unexercised.
- **`SECURITY.md`** — the threat model, what is in and out of scope, and how to
  report a vulnerability privately. It is not deferred with the rest of the
  documentation: ordo runs external parsers over hostile input and can send
  text to a third party, and a disclosure channel should not wait on features.
- **`CODE_OF_CONDUCT.md`** (Contributor Covenant 2.1).
- `ordo run --force`, for organizing a file the guards would otherwise skip.
- Journal schema 3: an index on `source_path`, which is what makes looking a
  candidate up by where it came from cheap enough to do once per file.

- **Assisted mode, end to end.** `mode = "assisted"` has queued moves as
  `awaiting_approval` since phase one, and nothing has ever read that queue. A
  mode that records a decision and offers no way to act on it is half a
  feature; this is the other half.
- **`ordo review`** walks the queue oldest first, one file at a time, showing
  the same table `ordo explain` prints — so the panel you approve from and the
  panel you audit from cannot come to say different things. `--list` shows the
  queue and changes nothing; `--approve`, `--reject` and `--requeue` settle one
  by id. Skip is the default on a bare Enter, because the safe answer to a
  prompt about moving somebody's file is to leave it alone. There is no
  `--approve-all`: approving a backlog without looking is the auto mode you
  chose not to configure.
- **Approval re-verifies before it moves.** In `auto` the record is
  microseconds old; an approval may arrive a week later, and `safe_move`
  re-hashes the source only against the destination for de-duplication, never
  against what was journaled. So the file must still be there, still be a
  regular file, still hash to what was queued, and still have a category and a
  destination the configuration declares. A category whose `destination` was
  edited in the meantime is refused rather than filed where you stopped wanting
  it.
- **A refusal writes nothing and leaves the operation queued.** `ordo review
  --list` and `ordo doctor` both evaluate staleness, so an evaluation that
  changed state would mean that looking at the queue drains it.
- **A rejection is remembered.** The same source, the same content and the same
  destination is not proposed again, so a queue you have worked through stays
  worked through. Change any of the three and ordo asks, because that is a
  different question — and `auto` ignores a standing rejection outright, since
  switching to it is a deliberate grant of authority.
- **CLI**: `ordo review`. `ordo scan` reports the state the journal holds
  instead of always saying `planned`, and says what it queued rather than
  moving nothing in silence; `ordo run` says `declined` for a move you already
  rejected instead of claiming it was queued; `ordo doctor` reports the
  approval backlog and how much of it can no longer be approved; `ordo purge`
  says that erasing a rejection un-decides it.
- **Spreadsheets and presentations are read now.** `office.py` said they were
  absent on purpose and named the reason: a workbook keeps its text in a
  shared-string table referenced by cell. So it reads that table — every
  distinct string, and no layout. That is vocabulary rather than a grid, which
  is exactly what "what is this document about" needs. A workbook whose
  producer writes strings inline instead, as Google Sheets does, falls back to
  the sheet parts; formulas are dropped there, because a rota carries one
  `IF(D2="sv",1,D2+1)` per cell and four hundred of them would fill the excerpt
  before reaching a heading. A presentation is read slide by slide, in slide
  order, under one shared budget. `.doc` and `.xls` stay out: they are OLE2
  binaries, and nothing in that module applies to them.
- **A layer that answers by resemblance to what you already filed.** With
  `classify.neighbours = true`, the excerpt is embedded locally and compared
  against documents already filed; if the nearest agree and are close enough,
  that is the answer, and the classifier is never asked. It sits after the
  cache and before the model, because it costs one small embedding where the
  model costs a full generation.
- **What teaches it is what you let stand.** The examples come from a join to
  operations in state `applied`, so a move you undo — or reject in `ordo
  review` — stops being an example the moment you correct it, with nothing
  needing to be told. That is also why it is worth nothing on a fresh install
  and gets better every time the queue is worked.
- **It abstains rather than guesses.** The nearest neighbour has to clear a
  similarity floor, the winner has to take a majority of the weighted vote, and
  the winning slug has to still be declared — the same closed-set rule the
  model's answer is held to. Any of those failing costs milliseconds and falls
  through to the classifier.
- **No remote embedder, on purpose.** A vector is a lossy picture of a
  document, so sending one would need the consent machinery a classification
  needs; building a second copy of that to save a second of inference is not a
  trade worth making. Vectors expire with `retention_days` and `ordo purge`
  erases them, for the same reason the cached `reasoning` does.
- Journal schema 5: an `embeddings` table, keyed on content *and* model, since
  vectors from two models cannot be compared and must never meet in the same
  neighbourhood.
- `ordo stats` reports how many filed documents resemblance can answer from,
  and `ordo doctor` says when that number is zero and why.
- **Scanned PDFs are read by OCR.** `pdf.py` has said since phase two that a
  PDF with no text layer "is probably a scan", and called that the hook a
  future OCR extractor would plug into. This is that extractor: `pdftoppm`
  rasterizes a page and `tesseract` recognises it, each caged by the same
  `run_tool` as poppler. It runs *after* the text-layer reader and never
  before, because a real text layer is exact and costs milliseconds where OCR
  is a guess that costs seconds. The excerpt carries a note saying so, since
  everything downstream is then reasoning about a guess at the document rather
  than the document. Needs `tesseract` and a language pack, and says which
  packages when they are missing.
- Cell and slide boundaries end a line, so "ESCALA DE" and "SERVIÇO" in
  adjacent cells stop arriving as one word nobody wrote.
- Journal schema 4: `rejected_at`, so a declined row can say when rather than
  only when it was proposed — including in `ordo export`.
- **Python 3.14.** Nothing had to change for it: the suite, `ruff` and
  `mypy --strict` pass under 3.14 as they stand, so the classifier now says so.
- **A benchmark for sorting documents by content.** 300 templates write invented
  documents in Portuguese and English, and `python -m bench.score` prints how many a
  classifier files correctly, files in the wrong folder and leaves in triage, each on its
  own. All but 40 of them are held out, so a classifier is not tuned on what it is scored
  on. Synthetic scores are not real-world accuracy. Development tooling: it is not part
  of the installed package. ([#3](https://github.com/Gabrielbprado/ordo/issues/3))
- **Common documents are filed by the words in them, with no model.** Bills,
  statements, contracts, identity documents, manuals, and books and articles, in
  Portuguese and English, right after `ordo init`. Your rules still come first, and
  what the words do not settle goes to triage, or to the model if you turned one on.
  ordo looks for phrases it knows, and when they settle nothing it weighs every word on
  the page, with weights that come in the package, unless the page has fewer than 20
  words. The same weights can leave in triage what only looks like a bill, an identity
  document or a manual. Receipts are not filed by their words: they wait in triage,
  because an unpaid bill filed as a receipt is a forgotten bill. A rule of yours or
  the model can still file them.
  `ordo explain` names the words that decided. `ordo init` now suggests a category for
  books and articles, `leitura`; an earlier configuration needs it added by hand, see
  [CONFIG.md](CONFIG.md#which-categories-work-without-a-model). In `auto` mode, files
  that used to wait in triage now go to their category folder. ordo now also reads documents while
  `[classify] enabled = false`, on this machine only, and a scanned PDF goes
  through OCR, which can take up to `[extract] timeout_seconds`. Set
  `[extract] enabled = false` to go by rules alone. At a terminal, `ordo scan`
  shows which file it is reading and says when it is a scanned one; `ordo run`
  and the window say so too, `ordo run` with the name of the file. `ordo doctor`
  tells you when `tesseract` is missing.
  ([#4](https://github.com/Gabrielbprado/ordo/issues/4))
- **`ordo gui` shows the plan in a window.** Pick a folder and see what `ordo
  scan` would do with each file: its new name, where it would go and why. It
  needs Qt, which comes only with the optional `gui` extra; without it, the
  command says how to install it. A missing screen or system library is named in
  the terminal, where Qt alone would end the process with an abort.
- **Approve or reject each move in the window.** Nothing moves without that
  click, which counts in every mode and changes no setting. The file is checked
  again first, as in `ordo review`: one that changed, is gone or is still being
  written stays, and the window says why. Moves appear in `ordo history`, and a
  rejection is remembered. With
  `duplicate_disposal = "unlink"`, every move says first that the file is deleted
  for good if the same file is already there, on the same device, on a line of
  its own that is never cut off.
- **See the history and undo a move in the window.** "History" lists the newest
  2,000 operations, from the window and from the terminal. "Undo" puts the file
  of the selected one back with the same checks as `ordo undo`: a file that
  changed or is gone is left alone, and a name that was taken meanwhile is not
  overwritten. A line with nothing to undo says why.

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
- **The `nf` and `boletos` descriptions `ordo init` writes now say what
  separates them.** "Notas fiscais, recibos e cupons" against "Boletos, faturas
  e cobranças" lists examples on both sides and names no boundary, so a receipt
  — a page with an amount and a CNPJ on it, like a bank slip — landed in
  `boletos` about as often as not. Both now lead with the axis instead: already
  paid, or still owed. `CONFIG.md` generalizes it for anyone writing their own
  categories.
- `Journal.purge_all` becomes `purge_everything` and takes the classification
  table with it. Emptying `operations` while leaving the model's prose about
  those same documents behind was a purge that lied about what it did.
- The system prompt gains a paragraph when — and only when — the excerpt was
  redacted, so a model does not reason about `[CPF]` as literal text or copy a
  placeholder into `title_slug`. `PROMPT_VERSION` stays `v1` and the unredacted
  prompt is byte-identical, so nobody's cache was discarded for a feature they
  do not use; the redacted variant is keyed separately instead.
- **The distribution is called `ordo-files`.** `ordo` on PyPI belongs to an
  unrelated project, so the `uv tool install ordo` in the README named
  somebody else's package. Only the name an index knows changes: the command
  is still `ordo`, the import is still `ordo`, and extractors still register
  under `ordo.extractors`. Nothing is published yet, so both READMEs now give
  the command that works today, which installs from the repository.
- **The README says how to let ordo move files.** It starts by only taking notes, so
  `--apply` moved nothing for somebody following the README. It also says
  when a file is removed for good, and what `ordo undo` cannot bring back.

### Fixed

- **`ordo doctor` says where the original is if another file took its name.** If
  ordo was stopped right after it sent a duplicate to the trash, and a different
  file was then saved under the old name, `doctor` said that nothing had been
  moved. Now the de-duplication is recorded, and `doctor` and `ordo explain` show
  the place in the trash. If the copy ordo had kept is gone too, they say that the
  only copy ordo knows of is in the trash. `ordo undo` does not overwrite the new
  file. `doctor` also looks for leftover `.ordo-tmp-*` files in the folder that an
  interrupted move started from, and deletes only an empty one or the beginning of
  a file that is still there.
  ([#102](https://github.com/Gabrielbprado/ordo/issues/102))
- **`ordo review` says when approving deletes a file for good.** With
  `duplicate_disposal = "unlink"`, a duplicate on the same device was deleted
  without a word before the question, and the last line said that everything
  could be undone. Now ordo says it before it asks, says it again once the file
  is deleted, and promises `ordo undo` only for the rest. So does the advice that
  `ordo scan --apply` gives in `shadow` mode. With `"trash"`, what both print is
  the same as before.
  ([#94](https://github.com/Gabrielbprado/ordo/issues/94))
- `ordo doctor` no longer suggests `ordo extract --redact` while
  `[extract] enabled = false`, where that command refuses to run, and it names the
  right package for `pdftotext` on Fedora: `poppler-utils`.
- **The only copy of a file no longer goes to the trash as a duplicate of itself.**
  If the destination was the folder of the file itself, seen through an overlay
  or an `sshfs` mount, ordo said `moved` or `de-duplicated` and the trash held
  the only copy. Now the file stays where it is and ordo says why. Once a
  duplicate is in the trash, ordo also reads the copy it kept once more. If
  that one is gone, the file comes back from the trash, or, if it cannot, ordo
  says where in the trash it is. `ordo doctor` does the same after a crash.
  Tried with overlays and with `sshfs`; other network disks were not tried.
  ([#100](https://github.com/Gabrielbprado/ordo/issues/100))
- **`duplicate_disposal = "unlink"` no longer deletes the only copy of a file.**
  If the destination was the folder of the file itself, seen through an overlay
  or an `sshfs` mount, ordo took the file for its own duplicate and deleted it,
  and `ordo undo` could not help. Now `"unlink"` deletes a duplicate only if both
  files are on the same device. On two devices it goes to the trash, ordo says
  so, and `ordo undo` brings it back. That includes the source that an
  interrupted move between two disks left behind. If the trash cannot take the
  file, it stays where it is and ordo says why. Tried with an overlay and with
  `sshfs`; other network disks were not tried.
  ([#96](https://github.com/Gabrielbprado/ordo/issues/96))
- **A trash that cannot be used no longer ends a scan with a traceback.** The file
  stays where it is, the reason is shown, and the scan goes on.
- **Installing or removing `fast-hash` no longer breaks `ordo undo`.** Every hash
  in the history was compared with one made by the algorithm of the current
  installation, so undo refused every earlier move and said that the file had
  changed. Now the algorithm recorded with each hash is used. If that is `blake3`
  and it is not installed, ordo changes nothing, says that it could not compare,
  and that installing
  `ordo-files[fast-hash] @ git+https://github.com/Gabrielbprado/ordo` makes it
  possible. The same goes for a file in the trash, for the recovery of an
  interrupted move and for `ordo review --approve`. A plan or a rejection
  recorded with `sha256` is found again after installing the extra.
- **`ordo undo` no longer brings back another file from the trash.** If the trash
  had been emptied and another file with the same name was in it, undo restored
  that one. Now it compares the content with what was recorded, and if they
  differ it changes nothing and says where that file is.
- Commands no longer fail when a legacy output encoding cannot represent a
  character. JSON preserves the original data; `extract --raw` warns on stderr
  if characters were replaced. Non-strict output handlers chosen with
  `PYTHONIOENCODING`, such as `backslashreplace`, are left unchanged.
- **`ordo init` no longer leaves a configuration that ordo cannot load.** An
  answer such as `Downloads`, which is not a whole path, is asked again with an
  example. The new configuration is checked before it is written, so if anything
  is wrong with it no file is left, and with `--force` the old one stays as it
  was.
- **A scan can continue when another scan starts moving a file.** Automatic
  retention waits for the next run if a move starts just before cleanup.
  An explicit `ordo purge` still refuses while a move is pending.
- **More invisible characters are removed from what a model is shown.** The list
  now covers every character Unicode marks as ignorable, such as variation
  selectors and the blank Hangul letters. File names on disk are not touched.
  Data that had such a character right before or after it is found too, whatever
  letter or digit is on the other side.
- **An excerpt no longer ends in the middle of a card number or another
  identifier.** The cut moves back to where the identifier starts, and the text
  that is sent stays within `max_chars` after redaction too.
  The same goes for a document property, a name inside an archive, a text field
  of an image, and a file of which only the first part is read.
- **Files can be organized into, and inside, a USB stick or memory card.** Those
  formatted as FAT or exFAT have no hard links, and moving a file there failed. Now
  ordo renames instead, in a way that makes the kernel refuse a name that is
  taken, so a file that is already there is still never overwritten. A disk that
  cannot promise that is refused, and `ordo undo` no longer restores a file from
  the trash to one either. `CONFIG.md` says which disks work.
  ([#33](https://github.com/Gabrielbprado/ordo/issues/33))
- **A file sent to a trash on another disk is no longer at risk in a power cut.**
  That takes a copy, and the original was removed before the copy was written to
  the disk. Now ordo waits for the copy, and if that fails the original stays.
  ([#48](https://github.com/Gabrielbprado/ordo/issues/48))
- **`ordo extract --redact` shows everything that would leave, not only the
  excerpt.** The metadata is masked too, the name is shown as it would be sent
  (`name sent` in the table, `redacted.name` in `--json`), and the count covers
  all three. The path you asked about is still shown as it is.
- **`ordo export --redact` also finds personal data split by an invisible
  character**, in paths, reasons and errors. A run of spaces in those fields may
  come out as one. The short title a model gave a document is covered as well.
  Without `--redact` the export is unchanged.
- **A `host` with a user name or password in it is refused, and so is one with a
  `?` or a `#`.** The message says where the key goes instead (`api_key_env`) and
  does not repeat the value. If a consent record from before has one, no command
  prints it and `ordo export --redact` leaves it out.
- **A `remote` provider on this computer comes with one more sentence.** `ordo
  consent` and `ordo doctor` say that such a server can pass the text on to
  another computer, as Ollama does with a cloud model.
- **A server name in letters a request cannot carry, such as `例え.example`, is a
  configuration error.** The message gives the form to write instead (`xn--…`).
- **The user name and password in a web address are redacted** when the server
  name has no dot in it too, as in `https://key@intranet`.
- **An invisible character no longer hides personal data in a file name or in
  document metadata.** When redaction is on, both are cleaned the way the
  excerpt already was, before anything is looked for. The file on disk keeps its
  name.
- **An e-mail address with accents is redacted whole.** `joão@exemplo.com.br`
  and `maria@açúcar.com.br` now become `[EMAIL]`, in the excerpt, the file name
  and the document metadata. So do addresses in Greek or Cyrillic letters, with
  an apostrophe in the name, or right after a long dotted line.
- **A model on this machine is always reached directly.** ordo used to follow
  `http_proxy` for the local model too, unless `no_proxy` listed the exact
  address in `host`. Behind a proxy that meant classification failed, or that
  the request took a detour through the network. A `remote` provider on another
  machine still uses the proxy you have set.
- **A redirect from the model's server is reported instead of followed.** The
  message says to set `host` to the final address. Following it never worked:
  the request arrived there without its content.
- **`neighbours = true` needs a model on this machine, and the configuration now
  says so.** Together with a `remote` provider on another machine it is a
  configuration error, because the embedding model is asked at the same `host`.
  Set `neighbours = false` to keep using that provider.
- **A `host` that is not a usable address is a configuration error.** A doubled
  `http://`, a port that is not a number or a `%` in the server name is now
  reported when the configuration is read. An IPv6 address now needs its
  brackets: write `http://[::1]:11434` instead of `http://::1:11434`.
  `http://[::1]` without a port and `http://LOCALHOST` are now recognized as
  this machine.
- **`provider = "local"` now asks for a model that runs on this machine.** The
  models Ollama runs on its own servers, such as `name:cloud`, are a
  configuration error there and as the `embedding_model`. ordo also asks Ollama
  about the model once per run, before the first excerpt. If it runs elsewhere,
  or Ollama does not say, nothing is sent to it: the file goes to triage with
  the reason, and `ordo doctor` shows it. A server that imitates Ollama has to
  answer `/api/show` as well.
- **An invisible character no longer keeps an accent apart from its letter.**
  Text read from a document has its invisible characters removed, and `a` and
  `´` with one between them stayed two characters instead of becoming `á`. The
  word did not compare equal to the same word written normally.
  ([#39](https://github.com/Gabrielbprado/ordo/issues/39))
- **`ordo doctor` leaves a move that is still running alone.** With `ordo scan`
  or `ordo review` working in another terminal, `ordo doctor` could take the
  move in progress for one that had been interrupted, and stop it. The file
  stayed where it was. Now `doctor` says that another ordo is at it and touches
  nothing. That includes the temporary copy of a move to another disk, which
  could be taken for an old leftover. A move whose process really ended is
  still settled as before.
  ([#30](https://github.com/Gabrielbprado/ordo/issues/30))
- **`ordo doctor` keeps naming a file that an interrupted move left under a
  temporary name.** When that `.ordo-tmp-*` is the only copy, `doctor` said so
  once, and the next run reported no problem while the file was still there. Now
  every run names it and exits with 1, until you rename, move or delete it, or
  its operation is no longer in the history. Cleaning up after an interrupted
  move no longer deletes a temporary file that ordo does not recognize, such as
  one the history has forgotten. It names the file instead, and that alone does
  not make `doctor` fail. ([#49](https://github.com/Gabrielbprado/ordo/issues/49))
- **`ordo scan --apply` exits with 1 when a file failed.** It used to exit with
  0, so a script could not tell. The other files are still processed. A name
  that is not valid UTF-8 counts as a failure too.
  ([#30](https://github.com/Gabrielbprado/ordo/issues/30))
- **A file name that is not valid UTF-8 no longer stops a scan.** Archives made
  on other systems can leave names like that behind. `ordo scan` now lists the
  file as an error, with the odd bytes written as `\xe9`, leaves it where it is
  and carries on with the rest. `ordo run` says the same instead of ending in a
  traceback, and `ordo extract` can read the file. Rename it to have it
  organized. ([#9](https://github.com/Gabrielbprado/ordo/issues/9))
- **Several ordo processes can start at once on a new journal, or right after an
  upgrade.** Some of them used to stop with `database is locked`, `table
  operations already exists` or `duplicate column name`. A journal that really
  cannot be opened is now reported in a sentence that names it.
  ([#17](https://github.com/Gabrielbprado/ordo/issues/17))
- **A file another program is still writing stays where it is.** When the
  destination or the trash is on another disk, or an identical file is already
  there, organizing removed the original even while a download was still writing
  to it, and the rest of the download was lost. ordo now asks the system first,
  and leaves the file in place if a program has it open for writing or if ordo
  cannot tell, as on some network folders or for a file that belongs to another
  user. Such a file could be moved to another disk before, and now stays where
  it is. `ordo undo` still brings a file back in that case, and says where the
  other copy is. `ordo scan` now prints why a file was not moved.
- **A file on an `sshfs` folder is not moved to another disk.** A program on the
  other computer could still be writing to it, which the system here does not
  know, and the rest of the file was lost without a warning. ordo now leaves such
  a file where it is and says why, even if it is finished. Moves inside the
  mounted folder and into it work as before. `ordo undo` of a move into it leaves
  a copy there, and its warning now names the one reason instead of three.
  ([#87](https://github.com/Gabrielbprado/ordo/issues/87))
- **`ordo scan` leaves a file that is still changing where it is.** The setting
  `stable_seconds` had no effect, so a file from `curl -o` or `scp` could be
  organized before it was complete. A file that changed less than `stable_seconds`
  ago (5 by default) now stays, and so does the empty file with which Firefox
  reserves the name of a running download. The output says how many were left, and
  to run the command again. `0` turns the time check off.
  ([#44](https://github.com/Gabrielbprado/ordo/issues/44))
- **A folder with many empty files is scanned faster.** To recognise the name of
  a running Firefox download, `ordo scan` listed the folder once for each empty
  file. It now lists it once, and the kernel reports the downloads that start
  after that. If the kernel cannot, empty files are left where they are.
- **A file in use that waits for approval shows where it would go.** In `assisted`
  mode, `ordo scan --apply` said `awaiting_approval` next to "it was left in
  place", without the destination.
- **The preview shows a file that cannot be moved yet.** `ordo scan` said `planned`
  for a file that another program had open for writing and that belongs on another
  disk, and `--apply` then left it in place. It now says `in_use`, and why.
  ([#44](https://github.com/Gabrielbprado/ordo/issues/44))
- **`ignore_globs` match whatever the case.** Unfinished qBittorrent downloads
  end in `.!qB`, and the default list has `*.!qb`, so they were organized like
  finished files.
- **Files Windows keeps about a folder stay in it.** `desktop.ini`, `Thumbs.db`
  and `ehthumbs.db` are now in the default `ignore_globs`. A list of your own
  still replaces the default one, so add them there if you want the same.
- **A file that changes while it is being moved is kept.** ordo looks at the
  original again right before removing it. If another program has changed or
  replaced it in the meantime, what is there now stays there and the output
  says so. The version that was moved is at the destination as usual. The same
  goes for `ordo undo`, `ordo review` and `ordo doctor`.
- **Undo says where a duplicate is when it cannot come back.** A duplicate that
  went to the trash is put back only under a free name. If the name is in use,
  the file there stays as it is and the output shows where in the trash the
  duplicate still is.
- **`ordo undo` exits with 1 when something was not undone.** It used to exit
  with 0, so check any script that relies on that. It still tries every
  operation you asked for, and now ends with how many were left as they are and
  why. With everything undone, or nothing to undo, it exits with 0.
  ([#8](https://github.com/Gabrielbprado/ordo/issues/8))
- **`ordo undo --since` undoes everything moved in that time.** It stopped after
  1000 operations without saying so. It also counted from when a file was
  scanned, so one that waited in the queue and was approved with `ordo review`
  a moment ago could be left out. The last move is undone first.
  `ordo undo --last` goes by when files were moved too. It used to take the
  highest number, which can be another file when you approve out of order.
  ([#8](https://github.com/Gabrielbprado/ordo/issues/8))
- **`ordo undo` says which folder it has no permission to use.** It stopped with
  a Python error when it could not open the folder a file came from, or the
  trash. If it could not change the folder the file is in now, the file ended up
  in both places. Now ordo checks these folders first and changes nothing if one
  of them is closed. The other files are still restored, and the same command
  works once the permission is fixed.
  ([#28](https://github.com/Gabrielbprado/ordo/issues/28))
- **A file approved long after it was scanned can be undone.** `retention_days`
  counted from when an operation was recorded, so a file that waited in the
  queue for longer than that lost its record soon after you approved it. The
  days now count from when the file was moved, or the move undone or rejected.
  This also means some records are kept for longer than before. `ordo purge
  --older-than` and `ordo doctor` go by the same date.
  ([#60](https://github.com/Gabrielbprado/ordo/issues/60))
- **Names with square brackets are shown as they are.** `ordo run` showed
  `relatorio[final].txt` as `relatorio.txt`, and a path such as
  `pasta[/a].png` ended several commands in a traceback; `ordo scan --apply`
  did that after moving the files. Brackets, and names such as `:smile:`, are
  no longer read as formatting anywhere: not in a file name, an error message
  or what a model wrote.
  ([#58](https://github.com/Gabrielbprado/ordo/issues/58))
- **Plans expire like the rest of the history.** `ordo scan` without `--apply`
  records each move it shows, with the file's name and path, and only `ordo
  purge --all` removed those records. They now expire after `retention_days`,
  counted from when they were recorded, and `ordo purge --older-than` removes
  them too. The first `ordo run`, `ordo scan` or `ordo doctor` after the
  upgrade removes the ones already past that. Operations waiting for your
  approval are still kept.
  ([#63](https://github.com/Gabrielbprado/ordo/issues/63))
- **`ordo purge --older-than` refuses a number below 1.** 0 was taken as
  `retention_days`, and a negative number erased every finished operation, even
  one from a moment ago. Both now erase nothing and point to `ordo purge --all`.
  ([#64](https://github.com/Gabrielbprado/ordo/issues/64))
- **Two scans at once no longer give one file two names.** With two `ordo scan
  --apply` on the same folder, some files ended up as `same.jpg` and also
  `same-2.jpg`, and undo left one of them behind. A name that is taken at the
  last moment is now looked at again before the next one is tried. The scan that
  comes second leaves such a file alone, and says how many another run already
  took care of instead of counting them as failed. `ordo run` does the same.
  ([#70](https://github.com/Gabrielbprado/ordo/issues/70))
- **`ordo undo` does not say it undid a move whose file still has the other
  name.** If the file is already back where it came from and also still at the
  destination, under a second name, undo now says where that one is, counts the
  operation as not undone and exits with 1. That is what the scans above left in
  older histories. It does not remove the second name itself; once you have
  removed one of the two, the same command finishes the undo.
  ([#70](https://github.com/Gabrielbprado/ordo/issues/70))
- **Unusual characters in names are shown.** Control characters and the ones
  that reverse the order of text used to be printed as they are, so a name with
  one of them did not look like what it is. Every command now spells them out,
  as `\x1b` or `\u202e`, in names, paths, messages, metadata, document text and
  what a model wrote. A line break, a carriage return or a tab in a name is
  spelled out too, so a name stays in its line. Only what is shown changes:
  files, destinations and the history keep the names they have, and accents,
  emoji, Arabic and Hebrew are shown as before. On the screen, `ordo extract
  --json` and `ordo export` write these characters as JSON escapes, which read
  back as the same text.
- **`[extract] enabled = false` also covers the model.** With it, files are
  routed by name and size only and no model is asked, even with `[classify]` on.
  `ordo doctor` says so when one is on and the other is off.
- **`ordo doctor` tells its own file from an identical one.** If a move is
  interrupted and the same document is then saved under the destination's name
  by you or another program, `ordo doctor` leaves both files where they are,
  and undo does not touch the one ordo did not put there. Existing histories
  are upgraded the next time ordo opens them.
- **`ordo scan` previews the final destination.** The plan now shows the
  numbered name a taken destination would get, marks identical content as a
  duplicate, reports a file already at its destination as `in_place`, and
  accounts for earlier rows in the same scan. Execution still claims the name
  atomically.
- **Undo after an interrupted run leaves your own files where they were.** The
  journal now records whether ordo placed a file or found an identical one
  already there, so a file that was in the destination before the run stays
  there, and the one that was organized comes back from the trash. When the
  journal cannot tell, as with a run interrupted under an earlier version, ordo
  moves nothing and says where the file is. `ordo doctor` also follows
  `safety.duplicate_disposal` when it finishes an interrupted move.
- **Organizing a folder that is already a destination leaves its files alone.**
  A file that is already where ordo would put it is reported as `in_place` and
  nothing about it is moved, removed or sent to the trash, whichever
  `duplicate_disposal` is configured. The same holds when the file is reached
  through a symlinked folder. If the two names are hard links to one file, both
  names are kept. Real duplicates, which are separate files with identical
  content, are handled as before.
- **An I/O error during a move is reported rather than crashing.** `ENOSPC` on
  a cross-filesystem copy, and `EIO` while hashing, escaped as a bare `OSError`
  — which is neither a `SafetyError` nor an `OrdoError`, so it sailed past
  every handler between the move and `main()` and reached the user as a
  traceback, leaving the journal row stuck in `pending`. Both are
  `FileSystemError` now, which is what `errors.py` named them for all along.
  A partial copy is removed on the way out, so a failed move leaves nothing
  behind but the untouched source.
- **A CNPJ with letters is removed like any other.** The Receita Federal now
  issues company registrations with letters in the first twelve positions.
  Before text or a file name goes to a remote model, they become `[CNPJ]` too,
  with or without the punctuation, after the same check digit test. Registrations
  with digits only are recognised exactly as before.
- **`ordo run` applies the same guards as `ordo scan`.** It checked only that
  the path was a file, so `ignore_globs` and `max_file_size_mb` were never
  consulted and a half-written `filme.mkv.part` was hashed and moved. This
  mattered more in `run` than it would have in `scan`, because `run`'s default
  is to act while `scan`'s default is to plan. `--force` overrides.
- **`ordo run` no longer follows a symlink to its target.** The path was fully
  resolved before any check, so naming a link moved the file it pointed at and
  left the link dangling. Only the directory is resolved now; `scan` has always
  refused symlinks, and naming one is not consent to move something else.
- **`ordo scan --apply` says why it moved nothing in shadow mode.** `--apply`
  means "use the configured mode" rather than "move regardless" — a flag able
  to override shadow would defeat the point of shadow. But the message printed
  without `--apply` sends people to run it, so arriving and finding nothing
  moved and nothing said was a dead end, and it is the first thing a new user
  does. It now names shadow as the reason and says where to change it.
- **Your history is readable only by you.** ordo creates its state directory as
  `0700` and its database files as `0600`, whatever the umask, and adjusts an
  existing installation the next time it opens the history. A directory of your
  own that you chose for `--state-dir` or `ORDO_STATE_DIR` keeps its permissions.
- **Re-scanning a folder no longer records the same plan again.** Shadow mode
  exists to be run repeatedly, and each pass wrote a fresh row: four files
  scanned three times was twelve rows and four facts, which buried the history
  `ordo history` is for. An unchanged plan — same source, same content, same
  destination — reuses its row. Edit the file or change where it would go and
  the next scan records that, because it is genuinely different news. An
  `applied` row is never reused: a file back at a path ordo already emptied is
  a new file that happens to share a name.
- **A file vanishing mid-scan skips that file instead of ending the scan.** The
  second `stat` sat outside the per-file guard, so a browser cleaning up after
  itself aborted the rest of the directory. Reported in the skip summary as
  `vanished`.
- `ordo run` reports a planning failure itself rather than letting
  `FileSystemError` escape to the top-level handler.
- Retention no longer runs for a file `ordo run` skipped. The sweep rides along
  with the commands that open the journal to write, and a skipped file is a
  command that wrote nothing — so it now sits below the guard rather than above
  it. `ordo doctor` is still the reliable way to clear a backlog.
- Retention's terminal-state list lives in one place. `ordo doctor` counted
  what was due from its own copy of it, which would have drifted from what
  `purge_older_than` deletes the first time a state was added.
- `pytest` no longer sets `-q` in `addopts`. A caller adding their own — which
  is what every habit and every CI snippet does — landed on `-qq`, and `-qq`
  suppresses the summary line, so a red suite looked green.
- **`mypy` passed only on machines without the optional `blake3`.** The hasher
  protocol demanded `update` return `None`, which `hashlib` does and `blake3`
  does not — it returns itself for chaining — and the `ImportError` fallback
  assigned `None` to a name mypy had already bound to the imported class. Both
  are only visible with the extra installed, which is precisely the axis CI
  added, so the `fast-hash` job would have failed on its first run. The
  protocol now says `object`, which is what this code actually requires of a
  return value it never looks at.
- **A presentation with images is no longer refused for having too many parts.**
  `max_archive_entries` is tuned for the archive extractor, which lists every
  member for a person to read; a forty-slide deck with eight images a slide is
  three hundred parts and entirely ordinary. Document containers get their own,
  much higher ceiling, and what bounds the work stays what it always was — the
  byte budget shared across the parts actually read.
- **Filenames and model prose are printed literally, not as markup.** Rich
  reads `[...]` as a style tag, and `[bold red]fatura.pdf` is a legal name on
  Linux — so `history`, `explain` and `scan` were passing attacker-chosen
  strings into a renderer that interprets them. The sharpest case is
  `reasoning`, a model's sentence about somebody else's document, rendering
  inside the very panel a person reads to decide whether to approve a move.
  `extraction_panel` has made this argument since phase two; it now applies
  everywhere it should have.
- `CONFIG.md` no longer documents `enabled`, `recursive` and `stable_seconds`
  as working. Nothing reads them; they describe the daemon and arrive with it.
  Until then an unfinished download is recognised by its name, and the
  documentation now says so instead of implying a settling window that does not
  exist.
- **The sandbox tests no longer depend on which shell `sh` is.** Five of them
  ran `sh -c "<command>"` inside the cage, where `RLIMIT_NPROC` forbids `fork`
  on purpose. Bash runs the last command of a `-c` string in place of itself,
  so on Fedora they passed; dash forks first, so on Ubuntu — which is what CI
  runs — they were told `Cannot fork` and failed, in both runs the workflow has
  ever had. They now run the tool directly, or stay within builtins and `exec`.
  The process-group test passed here only because bash kept retrying a `fork`
  that could never succeed until the wall clock fired: it now asks the kernel
  which group the child is really in, and the kill of an actual grandchild is
  tested against `_terminate` itself, on a tree that nothing confined.
- **Scanned PDFs are read on Ubuntu.** OCR arrived working on Fedora and failed
  on every page on Ubuntu, and nothing said so: CI had no tesseract, so every
  test that would have noticed was skipped. `RLIMIT_NPROC` counts threads as
  well as processes. Ubuntu's tesseract is built with OpenMP and asks for a
  team of threads before recognising anything; the cage refuses, and libgomp
  treats the refusal as fatal — `Thread creation failed`, exit 1. Fedora's
  build has no OpenMP, which is the only reason it worked there. The cage now
  sets `OMP_THREAD_LIMIT=1` for every tool it runs: one thread is all the limit
  allowed anyway, and the runtime has to be told before it asks.
  `OMP_NUM_THREADS` does not do it, because tesseract asks for its threads by
  number.
- **A timeout kills what the child left behind, not only the child.** The
  group was sent `SIGTERM`, and `SIGKILL` only if the child itself was still
  there two seconds later. A helper that ignores `SIGTERM` therefore outlived a
  parent that died of it, still holding the pipe and a descriptor to the
  user's file — the leak the function's own docstring says a timeout must not
  leave. `SIGKILL` now follows either way. Nothing could reach this through
  ordo as it stands: the cage forbids `fork`, so there is never a helper. It is
  fixed because the group kill is the layer meant to hold on the day that one
  does not.
- **Documents with many unclosed tags are read in reasonable time.** So are
  those with very long runs of blanks, control characters or accents.
- **Redaction looks at what stands next to an identifier more carefully.**
  `PRIVACY.md` says which forms it recognises.
- **The project's links lead to the repository.** Eight of them named a GitHub
  organisation that was never created: the
  package metadata, `NOTICE`, the issue tracker in `PRIVACY.md` and
  `PRIVACIDADE.md`, the pointer to `CONFIG.md` that `ordo init` writes at the
  top of a new configuration, and the private reporting form in `SECURITY.md`
  — the one place a dead link costs a report. All now name
  `github.com/Gabrielbprado/ordo`.
- **A failed `ordo export --force` keeps the export you had.** The new one is
  written next to it and takes its place only when complete. Before, a write that
  stopped halfway, as on a full disk, left a cut file. `--force` now also replaces
  a file marked read-only, and needs permission to create files in that folder.
  ([#84](https://github.com/Gabrielbprado/ordo/issues/84))
- **`ordo export --output` says in one line why it could not write**, for example
  because the folder does not exist, instead of ending in a traceback. The same
  goes for a home folder that does not exist, as in `~nobody-here/a.json`.
  ([#69](https://github.com/Gabrielbprado/ordo/issues/69),
  [#84](https://github.com/Gabrielbprado/ordo/issues/84))
- **`ordo export --output` says "readable only by you" only when it is true.** Some
  disks, such as a USB stick in FAT or exFAT, accept the request for a private file
  and do not keep it. The export is still written in full, and a warning now says
  that other people who use the computer may be able to read it.
- **A period that is too long is reported in a sentence.** `undo --since`,
  `history --since` and `purge --older-than` ended in a traceback for a very large
  number. Nothing is undone or erased in that case.
  ([#61](https://github.com/Gabrielbprado/ordo/issues/61))
