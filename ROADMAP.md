# Roadmap

ordo should be easy to install, safe to trust and useful on an ordinary computer.
Anything that does not help with one of those three waits.

The order below is a plan, not a promise, and it carries no dates. What is being
worked on now has the
[`in progress`](https://github.com/Gabrielbprado/ordo/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22in%20progress%22)
label, and never more than three things at once.

## Done: installable, with green CI

ordo installs from this repository, and the tests pass on Python 3.11 to 3.14.

## Now: sorts documents without an LLM

A fresh install should file common PDFs by reading them, with no model download.
Today it sorts images and installers by their type, and common documents by the words
in them, with weights that come in the package.

- Measure first: a benchmark that scores any classifier
  ([#3](https://github.com/Gabrielbprado/ordo/issues/3))
- Built-in keywords in Portuguese and English
  ([#4](https://github.com/Gabrielbprado/ordo/issues/4)), then Brazilian bills and
  invoices by their check digits ([#5](https://github.com/Gabrielbprado/ordo/issues/5))
- A test anyone can run to see that a hostile model cannot lose a file
  ([#6](https://github.com/Gabrielbprado/ordo/issues/6))
- English categories by default ([#7](https://github.com/Gabrielbprado/ordo/issues/7))
- The rest of the
  [milestone](https://github.com/Gabrielbprado/ordo/milestone/1): bugs, exact
  documentation and good first issues

When unsure, ordo leaves a file in triage. A file in the wrong folder is worse than
an unsorted one.

## Next: `ordo watch` and v0.1 on Linux

- `ordo watch`, which files downloads as they finish. Target when idle: at most
  80 MB of RAM and close to 0% CPU
- An optional window, for anyone who prefers it to the terminal: see the plan, approve
  or reject each move, and undo ([#25](https://github.com/Gabrielbprado/ordo/issues/25)).
  Installing ordo for the terminal brings none of it
- Packages, documentation and a short demo
- The first release

v0.1 ships only when CI is green, a clean install has been tested on Ubuntu and
Fedora, the resource targets are measured and met, and no known bug can lose a file.

## Later: Windows, in v0.2

## Not planned

macOS, a cloud service, or an autonomous agent that moves files.

## What every change has to respect

- It runs on 2 cores and 4 GB of RAM, with no GPU and no internet after installation.
- The default uses no LLM and downloads no model. A model stays optional.
- A model may suggest. Only deterministic code moves files, and every move is recorded.

Bugs and ideas are welcome in the
[issues](https://github.com/Gabrielbprado/ordo/issues). Security problems go through
[`SECURITY.md`](SECURITY.md).
