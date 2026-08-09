"""Asking a model where a file belongs, without letting it decide.

The distinction this package exists to enforce is the project's whole premise:
a language model is a **constrained classifier**, never an agent with authority
over the filesystem.  It picks one value out of a closed set that the
configuration declares, and fills in a handful of structured fields.  It never
names a path, never composes a filename, and never causes a write.

Three mechanisms hold that line, and they are worth naming because none of them
is a prompt instruction — a model that ignores its instructions has to fail
closed, not succeed differently:

* **The destination is an enum built from the config at runtime.**  A schema
  that only admits the declared slugs means a hallucinated destination is a
  validation error, not a file in the wrong place.
* **The filename comes from `naming.py`, never from the answer.**  The model
  contributes a slug and a date, both sanitized, into a template the user
  controls.
* **Everything uncertain converges on triage.**  An invalid response, a
  confidence below the threshold, a provider that is down, a timeout, an
  extraction that produced nothing: all of them are the same outcome, and none
  of them is an improvisation.

Nothing in this package writes to disk, and nothing in it may import from
`ordo.safety`'s callers.  It produces a `Decision`; what happens to a file is
still decided by the deterministic code that has decided it since phase one.
"""

from __future__ import annotations

__all__: list[str] = []
