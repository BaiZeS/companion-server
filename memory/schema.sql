PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id          TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    content     TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT '',
    sensitivity TEXT NOT NULL CHECK (sensitivity IN ('low','high')) DEFAULT 'low'
);

CREATE TABLE IF NOT EXISTS memory_items (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    layer       TEXT NOT NULL CHECK (layer IN ('short','medium','long')),
    topic       TEXT NOT NULL,
    content     TEXT NOT NULL,
    confidence  TEXT NOT NULL CHECK (confidence IN ('low','medium','high')) DEFAULT 'medium',
    status      TEXT NOT NULL CHECK (status IN ('proposed','active','archived','deleted')) DEFAULT 'proposed',
    sensitivity TEXT NOT NULL CHECK (sensitivity IN ('low','high')) DEFAULT 'low',
    kind        TEXT NOT NULL DEFAULT 'fact',
    importance  INTEGER NOT NULL DEFAULT 2,
    occurred_at TEXT NOT NULL DEFAULT '',
    subject_key TEXT NOT NULL DEFAULT '',
    evidence_quote TEXT NOT NULL DEFAULT '',
    source_turn_id INTEGER,
    last_used_at TEXT NOT NULL DEFAULT '',
    use_count   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_evidence (
    memory_id   TEXT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
    event_id    TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    PRIMARY KEY (memory_id, event_id)
);

CREATE TABLE IF NOT EXISTS memory_revisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id   TEXT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
    revision    INTEGER NOT NULL,
    old_content TEXT NOT NULL,
    new_content TEXT NOT NULL,
    reason      TEXT NOT NULL,
    changed_at  TEXT NOT NULL,
    changed_by  TEXT NOT NULL DEFAULT 'user'
);

CREATE TABLE IF NOT EXISTS profile_dims (
    user_id       TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dimension     TEXT NOT NULL CHECK (dimension IN ('risk','time','efficacy','style','social','reversibility')),
    low           REAL NOT NULL,
    high          REAL NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '[]',
    counter_json  TEXT NOT NULL DEFAULT '[]',
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (user_id, dimension)
);

CREATE TABLE IF NOT EXISTS constraints (
    user_id          TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key              TEXT NOT NULL,
    value            TEXT NOT NULL,
    evidence_event_id TEXT REFERENCES events(id),
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS audit_deletions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    memory_id   TEXT NOT NULL,
    deleted_at  TEXT NOT NULL,
    reason      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memory_user_layer ON memory_items(user_id, layer, status);
CREATE INDEX IF NOT EXISTS idx_events_user ON events(user_id, occurred_at);


CREATE TABLE IF NOT EXISTS plans (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('active','done','paused')) DEFAULT 'active',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actions (
    id          TEXT PRIMARY KEY,
    plan_id     TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    due_at      TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('todo','done','skipped')) DEFAULT 'todo',
    evidence_event_id TEXT REFERENCES events(id),
    updated_at  TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS directions (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    fit         TEXT NOT NULL DEFAULT '',
    first_step  TEXT NOT NULL DEFAULT '',
    window      TEXT NOT NULL DEFAULT '',
    cost        TEXT NOT NULL DEFAULT '',
    reversible  TEXT NOT NULL DEFAULT '',
    exit_rule   TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    status      TEXT NOT NULL CHECK (status IN ('open','kept','dropped','adjusted')) DEFAULT 'open',
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_turns (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('user','mentor')),
    content     TEXT NOT NULL,
    meta_json   TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_directions_user ON directions(user_id, status);
CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_turns(user_id, id);


CREATE TABLE IF NOT EXISTS behavior_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    chars       INTEGER,
    ref         TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key         TEXT NOT NULL,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);

CREATE INDEX IF NOT EXISTS idx_behavior_user ON behavior_events(user_id, created_at);


CREATE TABLE IF NOT EXISTS daily_tasks (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day         TEXT NOT NULL,
    title       TEXT NOT NULL,
    why         TEXT NOT NULL DEFAULT '',
    cost        TEXT NOT NULL DEFAULT '',
    verify_by   TEXT NOT NULL DEFAULT '',
    done_def    TEXT NOT NULL DEFAULT '',
    due         TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT 'system',
    status      TEXT NOT NULL CHECK (status IN ('open','done','rest')) DEFAULT 'open',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_daily_user ON daily_tasks(user_id, day);


CREATE TABLE IF NOT EXISTS week_items (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    week_start  TEXT NOT NULL,
    day_target  TEXT NOT NULL,
    title       TEXT NOT NULL,
    why         TEXT NOT NULL DEFAULT '',
    cost        TEXT NOT NULL DEFAULT '',
    verify_by   TEXT NOT NULL DEFAULT '',
    done_def    TEXT NOT NULL DEFAULT '',
    due         TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT 'system',
    status      TEXT NOT NULL CHECK (status IN ('open','done','rest')) DEFAULT 'open',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_week_user ON week_items(user_id, week_start);


CREATE TABLE IF NOT EXISTS accounts (
    user_id     TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    token       TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL DEFAULT '',
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS conversation_summaries (
    user_id        TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    up_to_turn_id  INTEGER NOT NULL DEFAULT 0,
    content        TEXT NOT NULL DEFAULT '',
    topics_json    TEXT NOT NULL DEFAULT '[]',
    open_loops_json TEXT NOT NULL DEFAULT '[]',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_uses (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    turn_id         INTEGER,
    memory_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_uses_user ON memory_uses(user_id, turn_id);

CREATE TABLE IF NOT EXISTS constraint_revisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key         TEXT NOT NULL,
    old_value   TEXT NOT NULL DEFAULT '',
    new_value   TEXT NOT NULL DEFAULT '',
    changed_at  TEXT NOT NULL    
);
CREATE INDEX IF NOT EXISTS idx_constraint_rev_user ON constraint_revisions(user_id, key, changed_at);
