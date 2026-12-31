# Security

ordo moves files you did not choose one by one, reads documents that arrived
from the internet, and — if you configure it to — hands text to a program on
another machine. Each of those is a place where a bug costs more than a wrong
answer. This document says how to report one and what the project already
promises.

## Reporting a vulnerability

**Do not open a public issue for a security problem.**

Report privately through
[GitHub Security Advisories](https://github.com/Gabrielbprado/ordo/security/advisories/new),
which lets us discuss a fix before there is a public description of how to
exploit it.

What helps, in order: the version (`ordo version`), what an attacker would need
to control, what they get, and — if you have it — a file or configuration that
reproduces the problem. A rough report of something real is worth much more
than a polished report of something theoretical; send it before you have all
of that if you would rather.

**What to expect.** ordo is an early-stage project maintained in people's spare
time, so a hard SLA would be a promise it cannot keep. What it will do is
acknowledge your report and tell you honestly whether it is being worked on,
rather than leave you guessing. If a report goes unanswered for two weeks,
please escalate by opening a public issue that says only that you sent a
security report and got no reply — with no details.

You are welcome to be credited in the advisory and the changelog, or not, as
you prefer.

## What is in scope

ordo's threat model assumes **the files it reads are hostile**. They arrived
from a browser, an e-mail attachment or a USB stick, and nothing about them has
been vouched for.

In scope, and worth reporting:

- **Writing outside the allow-list.** Any path — via a crafted filename, a
  symlink, a race, a Unicode trick, a category `destination` — that lands bytes
  somewhere `resolve_safe_destination` should have refused.
- **Losing or overwriting data.** ordo promises that nothing is overwritten and
  nothing is deleted without the content being verified somewhere else first. A
  sequence that breaks either is a vulnerability, not just a bug.
- **Escaping the extraction sandbox.** Command injection, argument injection,
  or anything that gets an external parser to read or write a file ordo did not
  hand it. `pdftotext` and friends run with no shell, a fixed tool path, a
  stripped environment, rlimits and their own session — a way around any of
  that is in scope.
- **Sending data that should not have left.** Text reaching a remote provider
  without a matching consent record, redaction that fails to remove an
  identifier it claims to handle, or a code path that forwards raw bytes rather
  than a bounded excerpt.
- **Privilege problems.** ordo refuses to run as root. Anything that gets it
  running with privileges anyway, or that uses it to act on another user's
  files, is in scope.
- **Journal integrity.** Anything that makes `ordo undo` restore the wrong
  content, or makes reconciliation dispose of a source whose content is not
  actually safe at the destination.

## What is out of scope

- **A local model's judgement.** A classifier putting an invoice under `fotos`
  is a wrong answer, not a vulnerability. The design assumes the model can be
  wrong or adversarially steered. It chooses a declared category or triage and
  may suggest a short title and a document date. ordo validates these fields
  and builds the filename from the configured template when renaming is enabled.
  The model never writes a path or an extension and never moves a file.
  Report a wrong classification as a normal issue.
- **Prompt injection that only changes the category.** Choosing the wrong
  declared category is still a classification error. An injection that bypasses
  validation or filesystem protections *is* in scope.
- **Attacks needing an already-compromised account.** Someone who can already
  run code as you can move your files without ordo's help.
- **Third-party extractors** installed through the `ordo.extractors` entry
  point. Loading one runs its code outside every sandbox here, which is why
  `allow_plugins` defaults to off and `ordo doctor` lists what is installed.
  Report those to their own maintainers.
- **Denial of service against yourself** by configuring absurd limits.

## What the design already commits to

These are guarantees, so a way around any of them is a bug worth reporting:

- Every write passes through one funnel — an allow-list derived from your
  declared destinations, plus a hard-coded list of forbidden zones.
- Names are claimed with `link()`, `O_EXCL` or a rename that refuses to replace,
  so the kernel rejects a collision with no check-then-act window. Sources are
  opened `O_NOFOLLOW` and referred to through `/proc/self/fd` afterwards.
- A duplicate goes to the XDG trash. With `duplicate_disposal = "unlink"` it is
  deleted, but only if both files are on the same device. A cross-device move
  removes the source only after the destination's hash has been verified.
- Office documents are read without an XML parser at all, and image metadata
  without an image decoder, so whole classes of parser attack are inapplicable
  rather than mitigated. Archive members are listed, never decompressed.
- At most 4000 characters of text ever leave a file. A binary is never
  forwarded to anything.
- Nothing leaves the machine without a consent record that names the host, the
  model and every field. Redaction cannot be switched off for a remote provider.

[`PRIVACY.md`](PRIVACY.md) documents what is stored and how to erase it.

## Supported versions

ordo is pre-1.0 and moves fast. Fixes land on `main` and in the next release;
there are no backports to earlier `0.x` versions. Run the latest release.
