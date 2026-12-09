-- 阶段一知识底座：最小 schema
-- SQLite；字段与 v3.0 §4.2 对齐，后续可平移到 PostgreSQL。

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    type            TEXT NOT NULL CHECK (type IN ('institution','organization','practitioner','research','secondary')),
    tier            TEXT NOT NULL CHECK (tier IN ('T1','T2','T3')),
    url             TEXT NOT NULL UNIQUE,
    interval_days   INTEGER NOT NULL DEFAULT 30,
    fulltext        INTEGER NOT NULL DEFAULT 1,
    note            TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS knowledge_cards (
    id              TEXT PRIMARY KEY,
    claim_id        TEXT NOT NULL UNIQUE,
    card_type       TEXT NOT NULL CHECK (card_type IN ('事实卡','共识卡','约定卡','趋势卡')),
    granularity     TEXT NOT NULL CHECK (granularity IN ('L0','L1','L2','L3')),
    claim           TEXT NOT NULL,
    evidence_level  TEXT NOT NULL CHECK (evidence_level IN ('E1','E2','E3','E4','E5')),
    confidence      TEXT NOT NULL CHECK (confidence IN ('high','medium','low')),
    valid_from      TEXT NOT NULL,
    half_life_days  INTEGER NOT NULL,
    scope           TEXT NOT NULL,
    boundary        TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('active','needs_review','expired')),
    review_reason   TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS card_sources (
    card_id         TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    source_id       TEXT NOT NULL REFERENCES sources(id),
    quote           TEXT NOT NULL DEFAULT '',
    url             TEXT NOT NULL,
    tier            TEXT NOT NULL,
    PRIMARY KEY (card_id, source_id)
);

CREATE TABLE IF NOT EXISTS card_conflicts (
    id              TEXT PRIMARY KEY,
    card_id         TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    rival_card_id   TEXT NOT NULL,
    conflict_note   TEXT NOT NULL,
    verification    TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS card_revisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id         TEXT NOT NULL REFERENCES knowledge_cards(id) ON DELETE CASCADE,
    revision        INTEGER NOT NULL,
    changed_at      TEXT NOT NULL,
    changed_by      TEXT NOT NULL,
    change_note     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    url             TEXT NOT NULL UNIQUE,
    fetched_at      TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    body            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fetch_receipts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    url             TEXT NOT NULL,
    fetched_at      TEXT NOT NULL,
    cost_cents      INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'ok',
    note            TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_cards_type_gran ON knowledge_cards(card_type, granularity);
CREATE INDEX IF NOT EXISTS idx_cards_status ON knowledge_cards(status);
CREATE INDEX IF NOT EXISTS idx_cards_claim ON knowledge_cards(claim);
CREATE INDEX IF NOT EXISTS idx_receipts_url ON fetch_receipts(url);