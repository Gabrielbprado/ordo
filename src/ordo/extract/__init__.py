"""Turning a file into a bounded excerpt of clean text.

This package exists because the layer above it — classification — must never
be handed a file.  It gets at most a few thousand characters that came out of
one, normalized and stripped of anything that renders differently from how it
reads.  That is the whole privacy promise in one sentence: ordo does not send
your documents anywhere, it sends an excerpt, and this is where the excerpt is
produced and bounded.

Two rules organize everything here:

* **Every input is hostile.**  A PDF is a program for a C parser, a zip member
  declares its own size, an archive entry name is attacker-chosen text that
  ends up in a terminal and in a prompt.  External tools run confined; the
  formats we parse in-process are parsed without a parser wherever that is
  possible at all.
* **The runner owns every limit, not the extractor.**  Extractors are allowed
  to return dirty text and too much of it.  Normalization, the character
  ceiling and the wall clock are applied afterwards, so a buggy or third-party
  extractor cannot widen them.

Failure here is never fatal.  `ExtractionError` is not a `SafetyError`: a file
we cannot read is a file that goes to triage, which is what "when in doubt,
`_triagem`" means at this layer.  `SafetyError` raised from below — a symlink,
something that is not a regular file — is not caught and never will be.
"""

from __future__ import annotations

from ordo.extract.base import (
    DEFAULT_MAX_CHARS,
    ExtractedText,
    ExtractLimits,
    Extractor,
    FileProbe,
)
from ordo.extract.probe import probe_file, sniff_media_type

__all__ = [
    "DEFAULT_MAX_CHARS",
    "ExtractLimits",
    "ExtractedText",
    "Extractor",
    "FileProbe",
    "probe_file",
    "sniff_media_type",
]
