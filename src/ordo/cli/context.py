"""Shared state for CLI commands.

Loading the configuration and opening the journal are deferred until a command
actually needs them, so `ordo --help` and `ordo init` work on a machine that
has neither yet.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from ordo.config.defaults import default_config_path, default_state_dir
from ordo.config.loader import load_config
from ordo.config.models import Config
from ordo.journal.store import Journal

__all__ = ["AppContext", "resolve_state_dir"]


def resolve_state_dir(explicit: Path | None = None) -> Path:
    """Where the journal lives: the flag, then `$ORDO_STATE_DIR`, then XDG."""
    if explicit is not None:
        return explicit
    from_env = os.environ.get("ORDO_STATE_DIR")
    if from_env:
        return Path(from_env)
    return default_state_dir()


@dataclass(slots=True)
class AppContext:
    """What every command needs, opened on demand."""

    config_path: Path = field(default_factory=default_config_path)
    state_dir: Path = field(default_factory=resolve_state_dir)
    _config: Config | None = None
    _journal: Journal | None = None

    @property
    def config(self) -> Config:
        if self._config is None:
            self._config = load_config(self.config_path)
        return self._config

    @property
    def journal_path(self) -> Path:
        return self.state_dir / "journal.sqlite3"

    @property
    def journal(self) -> Journal:
        if self._journal is None:
            self._journal = Journal(self.journal_path)
        return self._journal

    def close(self) -> None:
        if self._journal is not None:
            self._journal.close()
            self._journal = None
