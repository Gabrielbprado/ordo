"""Redaction, consent and retention: the terms under which text may leave.

The package answers three separate questions, and keeping them separate is the
point.  `validators` says whether a run of digits is really an identifier.
`redaction` says what of a document may be shown to a model.  `consent` says
whether a model that is not on this machine may be shown anything at all.  A
failure in any one of them is a failure to keep a promise made to the user, so
none of them is allowed to fail quietly.

`outbound` puts the second answer to use: it assembles what a model is shown
about one file, for the engine that sends it and for the command that shows it.

`ordo.privacy` does not import `ordo.classify`: all of this must be usable by
`ordo extract --redact`, which exists precisely so a user can see what would
leave the machine without a model being involved at all.
"""

from __future__ import annotations

__all__: list[str] = []
