"""The extractors that ship with ordo.

Each module here handles one family of formats and nothing else, and each is
registered by `ordo.extract.registry` rather than by importing anything from
it — the dependency runs one way, so an extractor can be read, tested and
reasoned about without the selection logic in view.

None of them enforces a limit.  They receive an `ExtractLimits` and are
expected to use it to avoid doing pointless work, but the ceiling that matters
is applied by the runner after they return.  See `ordo.extract.base` for why
the responsibility sits there.
"""

from __future__ import annotations

__all__: list[str] = []
