"""The journal's SQL schema and its migration ladder.

Migrations are forward-only and each one is a plain SQL script.  The journal
is the source of truth for undo, so a schema change that loses a column would
lose the ability to reverse operations recorded before it — every migration
adds, never removes.
"""

from __future__ import annotations

__all__ = ["MIGRATIONS", "SCHEMA_VERSION"]

_V1 = """
CREATE TABLE operations (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid              TEXT    NOT NULL UNIQUE,
    state             TEXT    NOT NULL,
    mode              TEXT    NOT NULL,

    -- Where the file came from and where it was meant to go.
    source_path       TEXT    NOT NULL,
    source_name       TEXT    NOT NULL,
    planned_path      TEXT    NOT NULL,
    applied_path      TEXT,

    -- Identity of the content, so undo can refuse to act on a changed file.
    content_hash      TEXT    NOT NULL,
    hash_algorithm    TEXT    NOT NULL,
    size_bytes        INTEGER NOT NULL,
    mtime_ns          INTEGER NOT NULL,

    -- Why this destination was chosen.
    category          TEXT    NOT NULL,
    decided_by        TEXT    NOT NULL,
    decision_detail   TEXT    NOT NULL DEFAULT '',
    confidence        REAL,
    reasoning         TEXT    NOT NULL DEFAULT '',

    -- What actually happened.
    deduplicated      INTEGER NOT NULL DEFAULT 0,
    cross_filesystem  INTEGER NOT NULL DEFAULT 0,
    trash_path        TEXT,
    error             TEXT,

    created_at        TEXT    NOT NULL,
    applied_at        TEXT,
    undone_at         TEXT
);

CREATE INDEX operations_state_idx       ON operations (state);
CREATE INDEX operations_created_at_idx  ON operations (created_at);
CREATE INDEX operations_hash_idx        ON operations (content_hash);
CREATE INDEX operations_applied_idx     ON operations (applied_path);
"""

#: Ordered list of migration scripts.  Index + 1 is the schema version each
#: one produces.
MIGRATIONS: tuple[str, ...] = (_V1,)

SCHEMA_VERSION = len(MIGRATIONS)
