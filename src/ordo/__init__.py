"""ordo — safe, auditable, reversible automatic file organization for Linux."""

from __future__ import annotations

__all__ = ["SOURCE", "__version__"]

__version__ = "0.1.0.dev7"

#: Where `pipx` and `uv` install ordo from.  Every instruction to install it has
#: to say so, because the name `ordo-files` is not on PyPI yet.
SOURCE = "git+https://github.com/Gabrielbprado/ordo"
