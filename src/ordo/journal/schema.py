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

_V2 = """
-- Answers a model has already given, so the same content is never paid for
-- twice.  Keyed on what the answer actually depended on: the bytes, the set of
-- destinations that were offered, and the wording of the question.  Change any
-- of the three and the old answer is an answer to a different question, so it
-- misses rather than misleads.
--
-- Separate from `operations` on purpose.  An operation is something that
-- happened to a file; a classification is something known about content, and
-- the same content can be classified once and moved many times — or moved
-- never, in shadow mode, and still be worth not asking about again.
CREATE TABLE classifications (
    content_hash         TEXT    NOT NULL,
    taxonomy_fingerprint TEXT    NOT NULL,
    prompt_version       TEXT    NOT NULL,

    category             TEXT    NOT NULL,
    title_slug           TEXT,
    doc_date             TEXT,
    confidence           REAL    NOT NULL,
    reasoning            TEXT    NOT NULL DEFAULT '',

    -- Who answered, and what it cost.  `ordo stats` reads these; they are also
    -- what makes a cached decision explainable a month later.
    decided_by           TEXT    NOT NULL,
    model                TEXT,
    duration_ms          INTEGER NOT NULL DEFAULT 0,
    prompt_tokens        INTEGER NOT NULL DEFAULT 0,
    completion_tokens    INTEGER NOT NULL DEFAULT 0,

    created_at           TEXT    NOT NULL,
    used_at              TEXT,
    hits                 INTEGER NOT NULL DEFAULT 0,

    PRIMARY KEY (content_hash, taxonomy_fingerprint, prompt_version)
);

CREATE INDEX classifications_created_at_idx ON classifications (created_at);
"""

_V3 = """
-- Looking a file up by where it came from is what stops a re-scan from
-- recording a second identical row for it, so it happens once per candidate
-- and needs to not be a table scan.
CREATE INDEX operations_source_path_idx ON operations (source_path);
"""

_V4 = """
-- When a rejection happened.  `applied_at` and `undone_at` already exist, and
-- without this one a rejected row can only report when it was *proposed* --
-- so "when did I decline this?" is unanswerable, including in `ordo export`,
-- where a stored timestamp left out is an incomplete answer to a data request.
ALTER TABLE operations ADD COLUMN rejected_at TEXT;
"""

_V5 = """
-- One vector per piece of content, for the layer that answers by resemblance.
--
-- Deliberately no category column.  The label comes from joining to
-- `operations` on the content hash and taking the ones that ended `applied`,
-- so what teaches this layer is exactly what the user let stand: undo a move
-- or reject it in `ordo review` and it stops being an example, without
-- anything here having to be told.
--
-- Keyed on content and model together, because a vector from one embedding
-- model cannot be compared with a vector from another and the two must never
-- meet in the same neighbourhood.
CREATE TABLE embeddings (
    content_hash TEXT NOT NULL,
    model        TEXT NOT NULL,
    dimensions   INTEGER NOT NULL,
    vector       BLOB NOT NULL,
    redacted     INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    PRIMARY KEY (content_hash, model)
);

CREATE INDEX embeddings_created_at_idx ON embeddings (created_at);
"""

_V6 = """
-- Which file ordo put at `applied_path`, noted just before it did.  Whoever
-- finds that name taken after an interruption can then tell ordo's file from
-- one that somebody else saved there since.
--
-- The inode number alone, without the device: device numbers can change when
-- the machine restarts, which is exactly when this is read.  Text, because an
-- inode number is unsigned and may not fit in SQLite's integers.
ALTER TABLE operations ADD COLUMN placed_inode TEXT;
"""

#: Ordered list of migration scripts.  Index + 1 is the schema version each
#: one produces.
MIGRATIONS: tuple[str, ...] = (_V1, _V2, _V3, _V4, _V5, _V6)

SCHEMA_VERSION = len(MIGRATIONS)
