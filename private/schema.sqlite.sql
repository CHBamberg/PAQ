-- SQLite schema of the PAQ rating study (local testing).
-- Same tables and columns as schema.mysql.sql. Timestamps are ISO 8601 strings (UTC).
-- Rating values: 1 = strongly disagree ... 5 = strongly agree (higher = more of the attribute).

CREATE TABLE IF NOT EXISTS clips (
    clip_id       INTEGER NOT NULL PRIMARY KEY,
    filename      TEXT NOT NULL UNIQUE,
    label         TEXT
);

CREATE TABLE IF NOT EXISTS participants (
    participant_id     TEXT NOT NULL PRIMARY KEY,
    invited_mode       TEXT,
    language           TEXT NOT NULL,
    started_at         TEXT NOT NULL,
    finished_at        TEXT,
    stop_reason        TEXT,
    headphone_sequence TEXT,
    headphone_answers  TEXT,
    headphone_score    INTEGER,
    headphone_passed   INTEGER,
    headphones_model   TEXT,
    listening_device   TEXT,
    listening_environment TEXT,
    age_group          TEXT,
    gender             TEXT,
    first_language     TEXT,
    first_language_other TEXT,
    sound_expertise    TEXT,
    residence          TEXT,
    hearing_problems   TEXT,
    config_version     TEXT NOT NULL,
    config_snapshot    TEXT NOT NULL,
    user_agent         TEXT,
    access_code        TEXT,
    excluded           INTEGER NOT NULL DEFAULT 0,
    exclusion_reason   TEXT
);

CREATE TABLE IF NOT EXISTS presentations (
    presentation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id  TEXT NOT NULL REFERENCES participants(participant_id),
    order_index     INTEGER NOT NULL,
    clip_id         INTEGER NOT NULL REFERENCES clips(clip_id),
    is_repeat       INTEGER NOT NULL DEFAULT 0,
    repeat_of       INTEGER REFERENCES presentations(presentation_id),
    item_order      TEXT NOT NULL,
    presented_at    TEXT,
    UNIQUE (participant_id, order_index)
);

CREATE TABLE IF NOT EXISTS ratings (
    rating_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    presentation_id INTEGER NOT NULL UNIQUE REFERENCES presentations(presentation_id),
    pleasant        INTEGER NOT NULL,
    vibrant         INTEGER NOT NULL,
    eventful        INTEGER NOT NULL,
    chaotic         INTEGER NOT NULL,
    annoying        INTEGER NOT NULL,
    monotonous      INTEGER NOT NULL,
    uneventful      INTEGER NOT NULL,
    calm            INTEGER NOT NULL,
    rt_ms           INTEGER,
    language        TEXT,
    submitted_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS play_events (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    presentation_id INTEGER NOT NULL REFERENCES presentations(presentation_id),
    clip_id         INTEGER NOT NULL REFERENCES clips(clip_id),
    event           TEXT NOT NULL,
    at_ms           INTEGER,
    logged_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_play_events_presentation ON play_events (presentation_id);

CREATE TABLE IF NOT EXISTS session_starts (
    ip_hash      TEXT NOT NULL,
    started_unix INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_starts ON session_starts (ip_hash, started_unix);
