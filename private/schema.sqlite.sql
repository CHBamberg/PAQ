-- SQLite schema of the PAQ rating study (local testing).
-- Same tables and columns as schema.mysql.sql. Timestamps are ISO 8601 strings (UTC).
-- Rating values: 1 = strongly disagree ... 5 = strongly agree (higher = more of the attribute).

CREATE TABLE IF NOT EXISTS clips (
    clip_id       INTEGER NOT NULL PRIMARY KEY,
    filename      TEXT NOT NULL UNIQUE,
    label         TEXT
);

-- which module offers which clip (a clip without a row is not offered by any module)
CREATE TABLE IF NOT EXISTS clip_use (
    clip_id       INTEGER NOT NULL,
    module_id     TEXT NOT NULL,
    PRIMARY KEY (clip_id, module_id)
);

CREATE TABLE IF NOT EXISTS participants (
    participant_id     TEXT NOT NULL PRIMARY KEY,
    invited_mode       TEXT,
    language           TEXT NOT NULL,
    started_at         TEXT NOT NULL,
    finished_at        TEXT,
    stop_reason        TEXT,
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
    person_id          TEXT,  -- the same for the PAQ and the RGT session of one person (= participant_id of the first session)
    external_id        TEXT,  -- identifier typed or passed by the participant (only if interface.participant_id is not "off")
    excluded           INTEGER NOT NULL DEFAULT 0,
    exclusion_reason   TEXT,
    environment_source TEXT NOT NULL DEFAULT 'recorded',   -- ISO/TS 12913-2 A.3: real | recorded | virtual
    environment_indoor INTEGER,                             -- 1 indoor, 0 outdoor, NULL unspecified
    study_type         TEXT NOT NULL DEFAULT 'laboratory', -- ISO/TS 12913-2 A.3: field | laboratory
    site_relation     TEXT,                                -- ISO/TS 12913-2 A.2: resident | visitor | na (NULL = not answered)
    participant_type  TEXT                                 -- ISO/TS 12913-2 A.2: lay | expert | na (NULL = not answered)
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
    pleasant        INTEGER,
    vibrant         INTEGER,
    eventful        INTEGER,
    chaotic         INTEGER,
    annoying        INTEGER,
    monotonous      INTEGER,
    uneventful      INTEGER,
    calm            INTEGER,
    response_format TEXT NOT NULL DEFAULT 'items',
    iso_pleasant    REAL,
    iso_eventful    REAL,
    rt_ms           INTEGER,
    language        TEXT,
    submitted_at    TEXT NOT NULL,
    latitude        REAL NULL,
    longitude       REAL NULL,
    accuracy_m      REAL NULL,
    gps_timestamp   TEXT NULL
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

CREATE TABLE IF NOT EXISTS interview_steps (
    step_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    presentation_id INTEGER NOT NULL REFERENCES presentations(presentation_id),
    event           TEXT NOT NULL,               -- shown | done
    logged_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_interview_steps_presentation ON interview_steps (presentation_id);

CREATE TABLE IF NOT EXISTS scale_answers (
    answer_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    presentation_id INTEGER NOT NULL REFERENCES presentations(presentation_id),
    module_id       TEXT NOT NULL,
    item_key        TEXT NOT NULL,
    value           INTEGER NOT NULL,
    submitted_at    TEXT NOT NULL,
    UNIQUE (presentation_id, module_id, item_key)
);

-- Per-sound/per-station answers of clip_step questionnaire modules (e.g. fixed ISO/TS 12913-2 context).
-- Legacy standalone survey_* tables are preserved untouched for historical sessions and answers.
CREATE TABLE IF NOT EXISTS questionnaire_answers (
    answer_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    presentation_id INTEGER NOT NULL REFERENCES presentations(presentation_id),
    module_id       TEXT NOT NULL,
    question_id     TEXT NOT NULL,
    answer_text     TEXT,
    submitted_at    TEXT NOT NULL,
    UNIQUE (presentation_id, module_id, question_id)
);

CREATE TABLE IF NOT EXISTS session_starts (
    ip_hash      TEXT NOT NULL,
    started_unix INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_starts ON session_starts (ip_hash, started_unix);

-- Settings changed in the admin area (override config.ini); value is JSON
CREATE TABLE IF NOT EXISTS settings (
    skey        TEXT NOT NULL PRIMARY KEY,
    svalue      TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- Interface texts changed in the admin area (override static/texts.json)
CREATE TABLE IF NOT EXISTS text_overrides (
    lang        TEXT NOT NULL,
    tkey        TEXT NOT NULL,
    tvalue      TEXT NOT NULL,
    PRIMARY KEY (lang, tkey)
);

-- Wording of the eight PAQ items per language (seeded from data/paq_terms.csv, then edited in the admin area)
CREATE TABLE IF NOT EXISTS paq_terms (
    item_key    TEXT NOT NULL,
    lang        TEXT NOT NULL,
    term        TEXT NOT NULL,
    verified    INTEGER NOT NULL DEFAULT 0,
    source      TEXT,
    PRIMARY KEY (item_key, lang)
);

-- settings, texts and clips that differ per group (gcode = normalised access code)
CREATE TABLE IF NOT EXISTS group_settings (
    gcode         TEXT NOT NULL,
    skey          TEXT NOT NULL,
    svalue        TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (gcode, skey)
);

CREATE TABLE IF NOT EXISTS group_texts (
    gcode         TEXT NOT NULL,
    lang          TEXT NOT NULL,
    tkey          TEXT NOT NULL,
    tvalue        TEXT NOT NULL,
    PRIMARY KEY (gcode, lang, tkey)
);

CREATE TABLE IF NOT EXISTS group_clips (
    gcode         TEXT NOT NULL,
    module_id     TEXT NOT NULL,
    clip_id       INTEGER NOT NULL,
    PRIMARY KEY (gcode, module_id, clip_id)
);

-- Comment responses: one row per participant, containing the comment text (if any).
CREATE TABLE IF NOT EXISTS comments (
    comment_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id  TEXT NOT NULL REFERENCES participants(participant_id),
    comment_text    TEXT,
    logged_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_comments_participant ON comments (participant_id);

-- ---------------------------------------------------------------------------
-- Repertory grid module (RGT): triadic elicitation of constructs. The recordings are the platform's clips.

CREATE TABLE IF NOT EXISTS rgt_participants (
    participant_id     TEXT PRIMARY KEY,
    mode               TEXT NOT NULL,      -- 'online' | 'interviewer'
    invited_mode       TEXT,               -- from the invitation link (?invited=in_person|online)
    language           TEXT NOT NULL,      -- language at the start; see rgt_responses.language for later switches
    started_at         TEXT NOT NULL,
    triads_started_at  TEXT,               -- first triad shown; the time limit counts from here
    finished_at        TEXT,
    stop_reason        TEXT,               -- saturation | max_triads | time_limit | NULL = not finished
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
    clip_mapping       TEXT NOT NULL,      -- JSON: set number -> clip_id
    user_agent         TEXT,
    access_code        TEXT,
    person_id          TEXT,  -- the same for the PAQ and the RGT session of one person (= participant_id of the first session)
    external_id        TEXT,  -- identifier typed or passed by the participant (only if interface.participant_id is not "off")
    excluded           INTEGER NOT NULL DEFAULT 0,
    exclusion_reason   TEXT
);

CREATE TABLE IF NOT EXISTS rgt_triads (
    triad_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id TEXT NOT NULL REFERENCES rgt_participants(participant_id),
    order_index    INTEGER NOT NULL,      -- 1..max_triads
    set_number     INTEGER,
    pos_a          INTEGER NOT NULL REFERENCES clips(clip_id),
    pos_b          INTEGER NOT NULL REFERENCES clips(clip_id),
    pos_c          INTEGER NOT NULL REFERENCES clips(clip_id),
    presented_at   TEXT,
    UNIQUE (participant_id, order_index)
);

CREATE TABLE IF NOT EXISTS rgt_constructs (
    construct_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id     TEXT NOT NULL REFERENCES rgt_participants(participant_id),
    triad_id           INTEGER NOT NULL REFERENCES rgt_triads(triad_id),
    similarity_pole    TEXT NOT NULL,
    contrast_pole      TEXT NOT NULL,
    auto_is_new        INTEGER,            -- 1 new, 0 repetition, NULL for the first construct
    nearest_construct  INTEGER REFERENCES rgt_constructs(construct_id),
    similarity_score   REAL,
    similarity_backend TEXT,               -- 'embedding' | 'text' | 'identical_text' | NULL
    emb_similarity     TEXT,
    emb_contrast       TEXT,
    created_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rgt_responses (
    response_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    triad_id       INTEGER NOT NULL UNIQUE REFERENCES rgt_triads(triad_id),
    pair_a         INTEGER REFERENCES clips(clip_id),
    pair_b         INTEGER REFERENCES clips(clip_id),
    odd_one        INTEGER REFERENCES clips(clip_id),
    no_difference  INTEGER NOT NULL DEFAULT 0,
    construct_id   INTEGER REFERENCES rgt_constructs(construct_id),
    rt_ms          INTEGER,
    language       TEXT,
    hints_shown    TEXT,
    submitted_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rgt_judgements (
    construct_id            INTEGER PRIMARY KEY REFERENCES rgt_constructs(construct_id),
    judged_new              INTEGER NOT NULL,
    same_as                 INTEGER REFERENCES rgt_constructs(construct_id),
    revised_similarity_pole TEXT,
    revised_contrast_pole   TEXT,
    note                    TEXT,
    judged_at               TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rgt_play_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    triad_id    INTEGER NOT NULL REFERENCES rgt_triads(triad_id),
    clip_id     INTEGER NOT NULL REFERENCES clips(clip_id),
    event       TEXT NOT NULL,     -- 'play' | 'pause' | 'ended'
    at_ms       INTEGER,
    logged_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rgt_play_events_triad ON rgt_play_events (triad_id);
CREATE INDEX IF NOT EXISTS idx_rgt_constructs_participant ON rgt_constructs (participant_id);

-- ---------------------------------------------------------------------------
-- Generic JSON questionnaire modules (kind = 'survey'): one session per module run, one row per question answered.

CREATE TABLE IF NOT EXISTS survey_sessions (
    participant_id       TEXT PRIMARY KEY,
    module_id            TEXT NOT NULL,
    person_id            TEXT,
    external_id          TEXT,
    access_code          TEXT,
    invited_mode         TEXT,
    language             TEXT NOT NULL,
    started_at           TEXT NOT NULL,
    finished_at          TEXT,
    stop_reason          TEXT,
    headphones_model     TEXT,
    hearing_problems     TEXT,
    listening_device     TEXT,
    listening_environment TEXT,
    age_group            TEXT,
    gender               TEXT,
    first_language       TEXT,
    first_language_other TEXT,
    sound_expertise      TEXT,
    residence            TEXT,
    site_relation        TEXT,
    participant_type     TEXT,
    environment_source   TEXT NOT NULL DEFAULT 'recorded',
    environment_indoor   INTEGER,
    study_type           TEXT NOT NULL DEFAULT 'laboratory',
    config_version       TEXT,
    user_agent           TEXT,
    excluded             INTEGER NOT NULL DEFAULT 0,
    exclusion_reason     TEXT,
    latitude             REAL NULL,
    longitude            REAL NULL,
    accuracy_m           REAL NULL,
    gps_timestamp        TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_survey_sessions_module ON survey_sessions (module_id);

CREATE TABLE IF NOT EXISTS survey_presentations (
    presentation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id  TEXT NOT NULL REFERENCES survey_sessions(participant_id),
    module_id       TEXT NOT NULL,
    order_index     INTEGER NOT NULL,
    clip_id         INTEGER NOT NULL REFERENCES clips(clip_id),
    presented_at    TEXT,
    UNIQUE (participant_id, order_index)
);

CREATE TABLE IF NOT EXISTS survey_play_events (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    presentation_id INTEGER NOT NULL REFERENCES survey_presentations(presentation_id),
    clip_id         INTEGER NOT NULL REFERENCES clips(clip_id),
    event           TEXT NOT NULL,
    at_ms           INTEGER,
    logged_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_survey_play_events_pres ON survey_play_events (presentation_id);

CREATE TABLE IF NOT EXISTS survey_answers (
    answer_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id   TEXT NOT NULL REFERENCES survey_sessions(participant_id),
    module_id        TEXT NOT NULL,
    presentation_id  INTEGER REFERENCES survey_presentations(presentation_id),
    clip_id          INTEGER REFERENCES clips(clip_id),
    question_id      TEXT NOT NULL,
    answer_text      TEXT,
    submitted_at     TEXT NOT NULL,
    UNIQUE (participant_id, presentation_id, question_id)
);
CREATE INDEX IF NOT EXISTS idx_survey_answers_module ON survey_answers (module_id);
