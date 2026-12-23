"""Every template in the corpus, found rather than registered.

A writer adds a module to this package that defines a module-level `TEMPLATES` list, and
that is the whole of registration.  There is no list to edit here, which is what lets
several people add templates at once without ever touching the same file.

A module whose name starts with an underscore is not part of the corpus.  `_example.py` is
the worked example writers start from; a writer's own private helpers can hide the same way.
"""

from __future__ import annotations

import importlib
import pkgutil

from bench.corpus.api import Template

__all__ = ["load_templates", "module_names", "templates_in"]


def module_names(*, private: bool = False) -> list[str]:
    """The template modules, sorted.  `private` adds the underscore-prefixed ones."""
    names = sorted(info.name for info in pkgutil.iter_modules(__path__))
    return [name for name in names if private or not name.startswith("_")]


def templates_in(name: str) -> list[Template]:
    """Import one module of this package and return its `TEMPLATES`.

    Raises rather than returning nothing when the list is missing or holds something else:
    a module that silently contributes no documents is a hole in the corpus nobody sees.
    """
    module = importlib.import_module(f"{__name__}.{name}")
    found = getattr(module, "TEMPLATES", None)
    if not isinstance(found, list) or not all(isinstance(one, Template) for one in found):
        msg = f"{module.__name__} must define TEMPLATES, a list of Template"
        raise TypeError(msg)
    return found


def load_templates() -> list[Template]:
    """The whole corpus: every template of every public module, in a stable order."""
    return [template for name in module_names() for template in templates_in(name)]
