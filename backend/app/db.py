"""SQLite connection and schema. Repositories use connect(); nothing else touches SQL."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import settings


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    for folder in (settings.data_dir, settings.reference_dir, settings.output_dir):
        folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.db_path, timeout=15)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _columns(db, table):
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS only_one_admin ON users(role) WHERE role='admin';

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS briefs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    original_prompt TEXT NOT NULL,
    creative_direction TEXT NOT NULL,
    refined_prompt TEXT NOT NULL,
    refinement_model TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS briefs_user ON briefs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS briefs_created ON briefs(created_at DESC);

CREATE TABLE IF NOT EXISTS reference_images (
    id TEXT PRIMARY KEY,
    brief_id TEXT NOT NULL REFERENCES briefs(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    position INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    original_name TEXT,
    note TEXT NOT NULL DEFAULT '',
    field TEXT NOT NULL DEFAULT '',
    run_id TEXT                       -- set for images attached to an edit, NULL for brief references
);
CREATE INDEX IF NOT EXISTS refs_brief ON reference_images(brief_id, position);

CREATE TABLE IF NOT EXISTS generations (
    id TEXT PRIMARY KEY,
    brief_id TEXT NOT NULL REFERENCES briefs(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    model TEXT NOT NULL,
    aspect_ratio TEXT NOT NULL,
    prompt_used TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('success','failed')),
    duration_ms INTEGER NOT NULL,
    image_filename TEXT,
    error TEXT,
    reference_count INTEGER NOT NULL DEFAULT 0,
    run_id TEXT,
    review TEXT,
    parent_id TEXT,                   -- set when this image is an edit of another generation
    edit_instruction TEXT
);
CREATE INDEX IF NOT EXISTS generations_user ON generations(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS generations_brief ON generations(brief_id, created_at DESC);

-- v2: one row per agent pipeline run, one row per agent step
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    brief_id TEXT NOT NULL REFERENCES briefs(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','running','waiting','done','failed')),
    options TEXT NOT NULL,
    context TEXT NOT NULL,
    error TEXT
);
CREATE INDEX IF NOT EXISTS runs_brief ON agent_runs(brief_id, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES agent_runs(id),
    position INTEGER NOT NULL,
    agent TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('running','done','failed','skipped')),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER,
    summary TEXT NOT NULL DEFAULT '',
    output TEXT NOT NULL DEFAULT '{}',
    error TEXT
);
CREATE INDEX IF NOT EXISTS steps_run ON agent_steps(run_id, position);
"""


def init_db():
    with connect() as db:
        db.executescript(SCHEMA)
        # Upgrade databases copied over from v1.
        upgrades = {
            "users": [("last_login_at", "TEXT")],
            "reference_images": [("field", "TEXT NOT NULL DEFAULT ''"), ("run_id", "TEXT")],
            "generations": [("reference_count", "INTEGER NOT NULL DEFAULT 0"), ("run_id", "TEXT"), ("review", "TEXT"),
                            ("parent_id", "TEXT"), ("edit_instruction", "TEXT")],
        }
        for table, cols in upgrades.items():
            have = _columns(db, table)
            for name, decl in cols:
                if name not in have:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
        # Stuck runs (server stopped mid-run) are failed lazily in repositories/runs.py.
