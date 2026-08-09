"""Filesystem safety layer.

Nothing in this package may import from `ordo.classify`, `ordo.extract` or any
other pipeline stage.  The safety layer does not know that an LLM exists; it
only knows about paths, allow-lists and syscalls.  Keeping that direction of
dependency one-way is what makes the guarantees auditable in isolation.
"""

from __future__ import annotations
