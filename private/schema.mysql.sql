-- MySQL / MariaDB schema of the PAQ rating study.
-- Same tables and columns as schema.sqlite.sql. Timestamps are ISO 8601 strings (UTC).
-- Rating values: 1 = strongly disagree ... 5 = strongly agree (higher = more of the attribute).

CREATE TABLE IF NOT EXISTS clips (
    clip_id       INT NOT NULL PRIMARY KEY,
    filename      VARCHAR(255) NOT NULL UNIQUE,
    label         VARCHAR(200) NULL           -- never sent to the browser
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- which module offers which clip (a clip without a row is not offered by any module)
CREATE TABLE IF NOT EXISTS clip_use (
    clip_id       INT NOT NULL,
    module_id     VARCHAR(40) NOT NULL,
    PRIMARY KEY (clip_id, module_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS participants (
    participant_id     VARCHAR(32) NOT NULL PRIMARY KEY,
    invited_mode       VARCHAR(20) NULL,           -- 'online' | 'in_person' (from ?invited= in the link)
    language           VARCHAR(10) NOT NULL,
    started_at         VARCHAR(40) NOT NULL,
    finished_at        VARCHAR(40) NULL,
    stop_reason        VARCHAR(30) NULL,           -- completed
    headphones_model   VARCHAR(200) NULL,          -- model of the headphones or loudspeakers
    listening_device   VARCHAR(20) NULL,           -- headphones | speakers
    listening_environment VARCHAR(20) NULL,        -- quiet | some_noise | noisy
    age_group          VARCHAR(10) NULL,           -- 18-24 | 25-34 | 35-44 | 45-54 | 55-64 | 65+ | na
    gender             VARCHAR(10) NULL,           -- female | male | diverse | na
    first_language     VARCHAR(10) NULL,           -- de | en | other | na
    first_language_other VARCHAR(100) NULL,
    sound_expertise    VARCHAR(15) NULL,           -- none | hobby | professional | na
    residence          VARCHAR(10) NULL,           -- city | town | rural | na
    hearing_problems   VARCHAR(200) NULL,
    config_version     VARCHAR(50) NOT NULL,
    config_snapshot    MEDIUMTEXT NOT NULL,
    user_agent         VARCHAR(500) NULL,
    access_code        VARCHAR(50) NULL,           -- group code from the invitation link
    person_id          VARCHAR(32) NULL,  -- the same for the PAQ and the RGT session of one person (= participant_id of the first session)
    external_id        VARCHAR(40) NULL,  -- identifier typed or passed by the participant (only if interface.participant_id is not "off")
    excluded           TINYINT NOT NULL DEFAULT 0,
    exclusion_reason   VARCHAR(500) NULL,
    environment_source VARCHAR(10) NOT NULL DEFAULT 'recorded',    -- ISO/TS 12913-2 A.3: real | recorded | virtual
    environment_indoor TINYINT NULL,                                -- 1 indoor, 0 outdoor, NULL unspecified
    study_type         VARCHAR(12) NOT NULL DEFAULT 'laboratory',  -- ISO/TS 12913-2 A.3: field | laboratory
    site_relation      VARCHAR(10) NULL,                           -- ISO/TS 12913-2 A.2: resident | visitor | na
    participant_type   VARCHAR(10) NULL                            -- ISO/TS 12913-2 A.2: lay | expert | na
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- One row per recording a participant is asked to rate (including repeats for the attention check)
CREATE TABLE IF NOT EXISTS presentations (
    presentation_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    participant_id  VARCHAR(32) NOT NULL,
    order_index     INT NOT NULL,                  -- 1, 2, 3 ...
    clip_id         INT NOT NULL,
    is_repeat       TINYINT NOT NULL DEFAULT 0,
    repeat_of       INT NULL,                      -- presentation_id of the first presentation of this clip
    item_order      VARCHAR(200) NOT NULL,         -- JSON list: order in which the eight items are shown
    presented_at    VARCHAR(40) NULL,
    UNIQUE KEY uq_presentation_order (participant_id, order_index),
    FOREIGN KEY (participant_id) REFERENCES participants(participant_id),
    FOREIGN KEY (clip_id) REFERENCES clips(clip_id),
    FOREIGN KEY (repeat_of) REFERENCES presentations(presentation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ratings (
    rating_id       INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    presentation_id INT NOT NULL UNIQUE,
    pleasant        TINYINT NULL,
    vibrant         TINYINT NULL,
    eventful        TINYINT NULL,
    chaotic         TINYINT NULL,
    annoying        TINYINT NULL,
    monotonous      TINYINT NULL,
    uneventful      TINYINT NULL,
    calm            TINYINT NULL,
    response_format VARCHAR(16) NOT NULL DEFAULT 'items',   -- items | circumplex
    iso_pleasant    DOUBLE NULL,                              -- direct circumplex x (-1..1), NULL for items rows
    iso_eventful    DOUBLE NULL,                              -- direct circumplex y (-1..1), NULL for items rows
    rt_ms           INT NULL,                      -- from the end of the recording (rating table unlocked) to saving the answer
    language        VARCHAR(10) NULL,              -- interface language when the answer was given
    submitted_at    VARCHAR(40) NOT NULL,
    latitude        DOUBLE NULL,
    longitude       DOUBLE NULL,
    accuracy_m      FLOAT NULL,
    gps_timestamp   VARCHAR(40) NULL,
    FOREIGN KEY (presentation_id) REFERENCES presentations(presentation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS play_events (
    event_id        INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    presentation_id INT NOT NULL,
    clip_id         INT NOT NULL,
    event           VARCHAR(10) NOT NULL,          -- play | pause | ended
    at_ms           INT NULL,
    logged_at       VARCHAR(40) NOT NULL,
    KEY idx_play_events_presentation (presentation_id),
    FOREIGN KEY (presentation_id) REFERENCES presentations(presentation_id),
    FOREIGN KEY (clip_id) REFERENCES clips(clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Interview step on the page of a clip: when it was shown and when the participant clicked "done"
CREATE TABLE IF NOT EXISTS interview_steps (
    step_id         INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    presentation_id INT NOT NULL,
    event           VARCHAR(10) NOT NULL,          -- shown | done
    logged_at       VARCHAR(40) NOT NULL,
    KEY idx_interview_steps_presentation (presentation_id),
    FOREIGN KEY (presentation_id) REFERENCES presentations(presentation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Answers of rating scales on the clip page (PRSS-SF, ...): one row per item
CREATE TABLE IF NOT EXISTS scale_answers (
    answer_id       INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    presentation_id INT NOT NULL,
    module_id       VARCHAR(30) NOT NULL,
    item_key        VARCHAR(30) NOT NULL,
    value           TINYINT NOT NULL,
    submitted_at    VARCHAR(40) NOT NULL,
    UNIQUE KEY uq_scale_answer (presentation_id, module_id, item_key),
    FOREIGN KEY (presentation_id) REFERENCES presentations(presentation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Per-sound/per-station answers of clip_step questionnaire modules (e.g. fixed ISO/TS 12913-2 context).
-- Legacy standalone survey_* tables are preserved untouched for historical sessions and answers.
CREATE TABLE IF NOT EXISTS questionnaire_answers (
    answer_id       INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    presentation_id INT NOT NULL,
    module_id       VARCHAR(30) NOT NULL,
    question_id     VARCHAR(60) NOT NULL,
    answer_text     TEXT NULL,
    submitted_at    VARCHAR(40) NOT NULL,
    UNIQUE KEY uq_question_answer (presentation_id, module_id, question_id),
    FOREIGN KEY (presentation_id) REFERENCES presentations(presentation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Rate limit for new sessions: salted IP hashes, kept for one hour only
CREATE TABLE IF NOT EXISTS session_starts (
    ip_hash      CHAR(64) NOT NULL,
    started_unix INT NOT NULL,
    KEY idx_session_starts (ip_hash, started_unix)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Settings changed in the admin area (override config.ini); value is JSON
CREATE TABLE IF NOT EXISTS settings (
    skey        VARCHAR(100) NOT NULL PRIMARY KEY,
    svalue      TEXT NOT NULL,
    updated_at  VARCHAR(40) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Interface texts changed in the admin area (override static/texts.json)
CREATE TABLE IF NOT EXISTS text_overrides (
    lang        VARCHAR(10) NOT NULL,
    tkey        VARCHAR(100) NOT NULL,
    tvalue      TEXT NOT NULL,
    PRIMARY KEY (lang, tkey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Wording of the eight PAQ items per language (seeded from data/paq_terms.csv, then edited in the admin area)
CREATE TABLE IF NOT EXISTS paq_terms (
    item_key    VARCHAR(30) NOT NULL,
    lang        VARCHAR(10) NOT NULL,
    term        VARCHAR(100) NOT NULL,
    verified    TINYINT NOT NULL DEFAULT 0,
    source      VARCHAR(200) NULL,
    PRIMARY KEY (item_key, lang)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- settings, texts and clips that differ per group (gcode = normalised access code)
CREATE TABLE IF NOT EXISTS group_settings (
    gcode         VARCHAR(16) NOT NULL,
    skey          VARCHAR(100) NOT NULL,
    svalue        TEXT NOT NULL,
    updated_at    VARCHAR(40) NOT NULL,
    PRIMARY KEY (gcode, skey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS group_texts (
    gcode         VARCHAR(16) NOT NULL,
    lang          VARCHAR(8) NOT NULL,
    tkey          VARCHAR(100) NOT NULL,
    tvalue        TEXT NOT NULL,
    PRIMARY KEY (gcode, lang, tkey)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS group_clips (
    gcode         VARCHAR(16) NOT NULL,
    module_id     VARCHAR(40) NOT NULL,
    clip_id       INT NOT NULL,
    PRIMARY KEY (gcode, module_id, clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Comment responses: one row per participant, containing the comment text (if any).
CREATE TABLE IF NOT EXISTS comments (
    comment_id      INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    participant_id  VARCHAR(32) NOT NULL,
    comment_text    MEDIUMTEXT NULL,
    logged_at       VARCHAR(40) NOT NULL,
    FOREIGN KEY (participant_id) REFERENCES participants(participant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Repertory grid module (RGT): triadic elicitation of constructs. The recordings are the platform's clips.

CREATE TABLE IF NOT EXISTS rgt_participants (
    participant_id     VARCHAR(32) NOT NULL PRIMARY KEY,
    mode               VARCHAR(12) NOT NULL,       -- 'online' | 'interviewer'
    invited_mode       VARCHAR(20) NULL,
    language           VARCHAR(10) NOT NULL,
    started_at         VARCHAR(40) NOT NULL,
    triads_started_at  VARCHAR(40) NULL,
    finished_at        VARCHAR(40) NULL,
    stop_reason        VARCHAR(30) NULL,           -- saturation | max_triads | time_limit
    headphones_model   VARCHAR(200) NULL,
    listening_device   VARCHAR(20) NULL,
    listening_environment VARCHAR(20) NULL,
    age_group          VARCHAR(10) NULL,
    gender             VARCHAR(10) NULL,
    first_language     VARCHAR(10) NULL,
    first_language_other VARCHAR(100) NULL,
    sound_expertise    VARCHAR(15) NULL,
    residence          VARCHAR(10) NULL,
    hearing_problems   VARCHAR(200) NULL,
    config_version     VARCHAR(50) NOT NULL,
    config_snapshot    MEDIUMTEXT NOT NULL,
    clip_mapping       TEXT NOT NULL,              -- JSON: set number -> clip_id
    user_agent         VARCHAR(500) NULL,
    access_code        VARCHAR(50) NULL,
    person_id          VARCHAR(32) NULL,  -- the same for the PAQ and the RGT session of one person (= participant_id of the first session)
    external_id        VARCHAR(40) NULL,  -- identifier typed or passed by the participant (only if interface.participant_id is not "off")
    excluded           TINYINT NOT NULL DEFAULT 0,
    exclusion_reason   VARCHAR(500) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rgt_triads (
    triad_id       INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    participant_id VARCHAR(32) NOT NULL,
    order_index    INT NOT NULL,
    set_number     INT NULL,
    pos_a          INT NOT NULL,
    pos_b          INT NOT NULL,
    pos_c          INT NOT NULL,
    presented_at   VARCHAR(40) NULL,
    UNIQUE KEY uq_rgt_triad_order (participant_id, order_index),
    FOREIGN KEY (participant_id) REFERENCES rgt_participants(participant_id),
    FOREIGN KEY (pos_a) REFERENCES clips(clip_id),
    FOREIGN KEY (pos_b) REFERENCES clips(clip_id),
    FOREIGN KEY (pos_c) REFERENCES clips(clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rgt_constructs (
    construct_id       INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    participant_id     VARCHAR(32) NOT NULL,
    triad_id           INT NOT NULL,
    similarity_pole    VARCHAR(300) NOT NULL,
    contrast_pole      VARCHAR(300) NOT NULL,
    auto_is_new        TINYINT NULL,
    nearest_construct  INT NULL,
    similarity_score   DOUBLE NULL,
    similarity_backend VARCHAR(20) NULL,
    emb_similarity     MEDIUMTEXT NULL,
    emb_contrast       MEDIUMTEXT NULL,
    created_at         VARCHAR(40) NOT NULL,
    FOREIGN KEY (participant_id) REFERENCES rgt_participants(participant_id),
    FOREIGN KEY (triad_id) REFERENCES rgt_triads(triad_id),
    FOREIGN KEY (nearest_construct) REFERENCES rgt_constructs(construct_id),
    KEY idx_rgt_constructs_participant (participant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rgt_responses (
    response_id    INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    triad_id       INT NOT NULL UNIQUE,
    pair_a         INT NULL,
    pair_b         INT NULL,
    odd_one        INT NULL,
    no_difference  TINYINT NOT NULL DEFAULT 0,
    construct_id   INT NULL,
    rt_ms          INT NULL,
    language       VARCHAR(10) NULL,
    hints_shown    VARCHAR(500) NULL,
    submitted_at   VARCHAR(40) NOT NULL,
    FOREIGN KEY (triad_id) REFERENCES rgt_triads(triad_id),
    FOREIGN KEY (construct_id) REFERENCES rgt_constructs(construct_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rgt_judgements (
    construct_id            INT NOT NULL PRIMARY KEY,
    judged_new              TINYINT NOT NULL,
    same_as                 INT NULL,
    revised_similarity_pole VARCHAR(300) NULL,
    revised_contrast_pole   VARCHAR(300) NULL,
    note                    TEXT NULL,
    judged_at               VARCHAR(40) NOT NULL,
    FOREIGN KEY (construct_id) REFERENCES rgt_constructs(construct_id),
    FOREIGN KEY (same_as) REFERENCES rgt_constructs(construct_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rgt_play_events (
    event_id    INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    triad_id    INT NOT NULL,
    clip_id     INT NOT NULL,
    event       VARCHAR(10) NOT NULL,
    at_ms       INT NULL,
    logged_at   VARCHAR(40) NOT NULL,
    KEY idx_rgt_play_events_triad (triad_id),
    FOREIGN KEY (triad_id) REFERENCES rgt_triads(triad_id),
    FOREIGN KEY (clip_id) REFERENCES clips(clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ---------------------------------------------------------------------------
-- Generic JSON questionnaire modules (kind = 'survey'): one session per module run, one row per question answered.

CREATE TABLE IF NOT EXISTS survey_sessions (
    participant_id        VARCHAR(32) NOT NULL PRIMARY KEY,
    module_id             VARCHAR(40) NOT NULL,
    person_id             VARCHAR(32) NULL,
    external_id           VARCHAR(40) NULL,
    access_code           VARCHAR(32) NULL,
    invited_mode          VARCHAR(20) NULL,
    language              VARCHAR(10) NOT NULL,
    started_at            VARCHAR(40) NOT NULL,
    finished_at           VARCHAR(40) NULL,
    stop_reason           VARCHAR(30) NULL,
    headphones_model      VARCHAR(200) NULL,
    hearing_problems      VARCHAR(200) NULL,
    listening_device      VARCHAR(30) NULL,
    listening_environment VARCHAR(30) NULL,
    age_group             VARCHAR(20) NULL,
    gender                VARCHAR(20) NULL,
    first_language        VARCHAR(20) NULL,
    first_language_other  VARCHAR(100) NULL,
    sound_expertise       VARCHAR(30) NULL,
    residence             VARCHAR(30) NULL,
    site_relation         VARCHAR(10) NULL,
    participant_type      VARCHAR(10) NULL,
    environment_source    VARCHAR(10) NOT NULL DEFAULT 'recorded',
    environment_indoor    TINYINT NULL,
    study_type            VARCHAR(12) NOT NULL DEFAULT 'laboratory',
    config_version        VARCHAR(40) NULL,
    user_agent            VARCHAR(500) NULL,
    excluded              TINYINT NOT NULL DEFAULT 0,
    exclusion_reason      VARCHAR(500) NULL,
    latitude              DOUBLE NULL,
    longitude             DOUBLE NULL,
    accuracy_m            FLOAT NULL,
    gps_timestamp         VARCHAR(40) NULL,
    KEY idx_survey_sessions_module (module_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS survey_presentations (
    presentation_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    participant_id  VARCHAR(32) NOT NULL,
    module_id       VARCHAR(40) NOT NULL,
    order_index     INT NOT NULL,
    clip_id         INT NOT NULL,
    presented_at    VARCHAR(40) NULL,
    UNIQUE KEY uq_survey_pres_order (participant_id, order_index),
    FOREIGN KEY (participant_id) REFERENCES survey_sessions(participant_id),
    FOREIGN KEY (clip_id) REFERENCES clips(clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS survey_play_events (
    event_id        INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    presentation_id INT NOT NULL,
    clip_id         INT NOT NULL,
    event           VARCHAR(10) NOT NULL,
    at_ms           INT NULL,
    logged_at       VARCHAR(40) NOT NULL,
    KEY idx_survey_play_events_pres (presentation_id),
    FOREIGN KEY (presentation_id) REFERENCES survey_presentations(presentation_id),
    FOREIGN KEY (clip_id) REFERENCES clips(clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS survey_answers (
    answer_id        INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    participant_id   VARCHAR(32) NOT NULL,
    module_id        VARCHAR(40) NOT NULL,
    presentation_id  INT NULL,
    clip_id          INT NULL,
    question_id      VARCHAR(40) NOT NULL,
    answer_text      MEDIUMTEXT NULL,
    submitted_at     VARCHAR(40) NOT NULL,
    UNIQUE KEY uq_survey_pres_answer (participant_id, presentation_id, question_id),
    KEY idx_survey_answers_module (module_id),
    FOREIGN KEY (participant_id) REFERENCES survey_sessions(participant_id),
    FOREIGN KEY (presentation_id) REFERENCES survey_presentations(presentation_id),
    FOREIGN KEY (clip_id) REFERENCES clips(clip_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
