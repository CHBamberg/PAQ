# Feature Implementation Notes

This document tracks how each implemented feature works and which settings control it.
Updated after each feature is approved and merged.

---

## Task 1: Visual Progress Bar

**Status:** ✅ CLOSED - approved and merged to `orch/paq-features`
**Branch:** `task/1-progress`
**Commits:** `cd54629` (merge), `d04d566`, `1d0cd10`, `54bc935`, `c151b66`, `cd7c3fe`, `ffe940d`, `293f306`, `bc8e732`

### How it works

- A full-width progress bar appears **below the header** (`.progress-container` with `.progress-bar-full`)
- Shows completion **percentage as a number** (e.g., "33%") in the top-right progress text
- Progress advances **per CLIP (soundscape)**, not per individual rating step
  - With 3 clips: 0% → 33% → 66% → 100%
- Initialized from the actual API response (`item.n_total`) on first clip load
- Resume sessions show correct progress position immediately

### Settings

No new settings — uses existing `clips_per_participant` and clip count from API.

### Files changed

- `public/index.html` — added progress container below header
- `public/static/app.js` — progress calculation and updates in `loadNext()`, `finishClip()`, `setProgress()`
- `public/static/style.css` — `.progress-container`, `.progress-bar-full` styles
- `tests/test_browser.py` — `test_progress_bar_structure`, `test_progress_bar_advances_per_clip`

### Tests

```bash
python -m pytest tests/test_browser.py -v -k progress
```

---

## Task 2: Free-text Comment Module

**Status:** ✅ CLOSED - approved and merged to `orch/paq-features` (`d6e68c5`)
**Branch:** `task/2-comment`
**Commits:** `969335b` (initial), `82531cf` (API fixes), `7d5c5b0` (UI fixes)

### How it works

- A **comment textarea** appears after each soundscape rating (as a clip step)
- Textarea is **80% width** of the rating box, min-height 100px
- **Placeholder text** is greyed out and disappears on focus
- **Character counter** below shows "n / max" (plain text)
- Comments are saved via `POST /api.php?r=comment`
- Included in CSV export (formula-injection-safe)
- Can be configured per-clip or end-of-survey

### Settings (in `private/modules/comment/module.json` and config)

| Setting | Default | Description |
|---------|---------|-------------|
| `comment.max_length` | 500 | Maximum characters (100-5000) |
| `comment.optional` | true | If false, comment is required |
| `comment.per_clip` | true | If false, one comment at end only |

### Files changed

- `private/modules/comment/module.json` — module definition
- `private/schema.mysql.sql`, `private/schema.sqlite.sql` — `comments` table
- `private/setup.php` — migration for existing installations
- `public/api.php` — `POST comment` endpoint with validation
- `public/static/app.js` — comment UI in clip steps
- `public/static/texts.json` — de/en translations
- `private/lib/report.php` — CSV export includes comments
- `private/lib/config.php` — default settings
- `tests/test_comment.py` — 9 tests

### Tests

```bash
python -m pytest tests/test_comment.py -v
```

---

## Task 3: ISO source-of-judgment metadata

**Status:** ✅ CLOSED - approved and merged to `orch/paq-features` (`f74b424`)
**Branch:** `task/3-iso-source`

### How it works

- ISO/TS 12913-2:2018 (clause 5 b) and Annex A.3) asks a study to report what kind of environment was judged, whether it was indoor or outdoor, and whether the study was done in the field or in a laboratory.
- Three values are recorded **per session** (one row in `participants`), taken from the settings when the session is created (`POST session` in `public/api.php`):
  - `environment_source`: `real` | `recorded` | `virtual`
  - `environment_indoor`: `1` indoor, `0` outdoor, `NULL` unspecified
  - `study_type`: `field` | `laboratory`
- Values come from the effective settings of the participant's group (per-group overrides work as for other settings). Participants cannot set them: anything sent by the browser is ignored.
- An invalid value (for example one edited directly in the database) is replaced by its default. The session still starts. The reader is `paq_iso_metadata()` in `private/lib/config.php`.
- The values are exported as columns in `participants.csv` (indoor/outdoor is written as the word `indoor`, `outdoor` or `unspecified`) and counted as panels on the analysis page.
- Sessions created before this change get the defaults (`recorded`, unspecified, `laboratory`). The migration does not know their real values, so set them by hand in the database if they differ.

### Settings

These are in the `core` module (admin area > Settings, group "Study"). Per-group values can also be set in the admin area under Groups.

| Key | Default | Allowed values | Description |
|-----|---------|----------------|-------------|
| `study.environment_source` | `recorded` | `real`, `recorded`, `virtual` | Where the judged environment comes from: the place itself (`real`), a sound recording (`recorded`), or a simulated/synthesised environment (`virtual`). |
| `study.environment_indoor` | `unspecified` | `unspecified`, `indoor`, `outdoor` | Whether the judged environment is indoor or outdoor. Stored as 1, 0 or NULL. |
| `study.study_type` | `laboratory` | `field`, `laboratory` | `field`: the participant is in the environment or the recordings are played in situ. `laboratory`: run in a laboratory or online. |

Config keys `study.environment_source`, `study.environment_indoor` and `study.study_type` can also be set in `[study]` in `private/config.ini`, or per group in a `[group.NAME]` section (they are in the group whitelist `PAQ_GROUP_KEYS`).

### Files changed

- `private/modules/core/module.json` — three settings in the "Study" group
- `private/lib/config.php` — defaults (`ISO_META_DEFAULTS`), allowed values (`ISO_META_OPTIONS`), `paq_iso_metadata()`, `paq_indoor_db()`, `paq_indoor_label()`, per-group keys
- `private/schema.sqlite.sql`, `private/schema.mysql.sql` — the three columns on `participants`
- `private/setup.php` — idempotent migration: adds any missing column to an existing `participants` table
- `public/api.php` — `POST session` stores the three values
- `private/lib/report.php` — `participants.csv` columns; counts in the analysis page
- `private/report_template.html` — labels for the three counts
- `tests/test_iso_metadata.py` — 16 tests

### Tests

```bash
python -m pytest tests/test_iso_metadata.py -v
python -m pytest tests -x -q --ignore=tests/test_browser.py   # full suite
```

### Manual check

1. Run `php private/setup.php` (adds the columns to an existing database).
2. In the admin area, open **Settings**, set "Judged environment: source" to `virtual`, "Judged environment: indoor or outdoor" to `outdoor` and "Study type" to `field`, and save.
3. Start a new session through the survey link (or `?c=CODE` on a test group).
4. In the admin area, open **Report** and download `participants.csv`. The new session should show `virtual`, `outdoor`, `field`.
5. Optionally, open the analysis page: the three panels "Judged environment: source", "Judged environment: indoor / outdoor" and "Study type" count the included sessions per value.
6. Set the settings back before collecting real data, and keep a note of the values used for each period (they are stored per session anyway).

## Task 4: ISO Annex A.2 participant classification

**Status:** ✅ CLOSED - approved and merged to `orch/paq-features` (includes required-by-default and required-field markers)
**Branch:** `task/4-annex-a2`

### How it works

- ISO/TS 12913-2:2018 Annex A.2 asks a study to report how its participants are classified. Two items are added to the demographics page, after the existing questions:
  - **Resident or visitor** of the study site: `site_relation`
  - **Lay or expert** (acoustics, noise or soundscapes): `participant_type`
- Both are **required by default**, like the five other demographics questions: the page does not continue until each has an answer, and it shows the same "please answer every question" message. "Prefer not to say" (`na`) is a valid answer and counts as answered. A study can switch the two back to optional with the setting `interface.annex_a2_required` (below); then an unanswered question is stored as `NULL`.
- **Enforcement is frontend-only.** The check is in `showDemographics()` in `public/static/app.js`. The server (`POST session`) does not require the two answers: sessions without them are accepted and stored as `NULL`. This is deliberate: the API is also called directly (scripts, older clients, the test suite), and rejecting a session there would lose the whole session over an optional classification. The price is that a session can be created without the answers if the page is bypassed; the report then shows them as `(missing)`.
- The answers are sent with the other demographics in `POST session` and stored on the `participants` row of that session. Only the listed values are kept: anything else (including a value edited in the browser) is stored as `NULL`. The check is `annex_a2()` in `public/api.php`.
- The values are exported as the columns `site_relation` and `participant_type` in `participants.csv` (an unanswered item is an empty cell) and counted as panels on the analysis page (unanswered = `(missing)`).
- Scope: PAQ sessions only. The RGT module (`private/lib/rgt_api.php`, `rgt_participants`) does not record these two items yet. Sessions created before this change have `NULL` for both.

### Settings

One setting, in admin > Settings (group "Interface"). The file default is the line `annex_a2_required` in `[interface]` of `private/config.ini`; a value saved in the admin is stored in the database and wins:

| Key | Default | Allowed values | Effect |
|-----|---------|----------------|--------|
| `interface.annex_a2_required` | `true` | `true` / `false` | `true`: both questions must be answered on the demographics page before the participant continues. `false`: both are optional; an unanswered question is sent as `""` and stored as `NULL`. Either way, `na` is a valid answer. Only the browser checks this; see "Enforcement is frontend-only" above. The setting has no effect when the demographics page is off (`interface.demographics = false`). |

It is a global setting only: it is not in `PAQ_GROUP_KEYS`, so a `[group.NAME]` section cannot change it.

The values themselves are fixed in the code and in the questionnaire texts.

| Column | Allowed values | Question (English text; German in `texts.json`) |
|--------|----------------|--------------------------------------------------|
| `site_relation` | `resident`, `visitor`, `na`, or `NULL` (not answered) | "Do you live at the study site?": Yes, I live here (`resident`) / No, I am a visitor (`visitor`) / Prefer not to say (`na`) |
| `participant_type` | `lay`, `expert`, `na`, or `NULL` (not answered) | "Are you an expert in acoustics, noise or soundscapes?": No, I am a lay person (`lay`) / Yes, I am an expert (`expert`) / Prefer not to say (`na`) |

Page ids and field names: `input[name=site_relation]` and `input[name=participant_type]` (radios). Texts: `demo_site_relation_*` and `demo_participant_type_*` in `public/static/texts.json`. The "please answer" message is the existing `demo_missing`.

### Change history

- **cf4394c**: the two questions were added as optional (no check on the page; unanswered = `NULL`).
- **This change**: required by default, with `interface.annex_a2_required` to make them optional again (`false`). Default `true` means that sessions started after this change without an answer can only come from a bypassed page or a direct API call.

### Files changed

- `private/schema.sqlite.sql`, `private/schema.mysql.sql` — nullable `site_relation` and `participant_type` on `participants`
- `private/setup.php` — idempotent migration: adds the two columns to an existing `participants` table (same pattern as the ISO/TS 12913-2 migration)
- `public/api.php` — `annex_a2()` whitelist; `POST session` stores the two values
- `public/static/app.js` — `DEMO_OPTIONAL` (the two radio questions on the demographics page), the required check when `interface.annex_a2_required` is true, sent with the session
- `public/static/texts.json` — de/en texts for the two questions
- `private/lib/report.php` — `participants.csv` columns; counts on the analysis page
- `private/report_template.html` — labels for the two counts
- `private/modules/core/module.json` — the setting `interface.annex_a2_required` (admin > Settings, Interface)
- `private/lib/config.php` — default `true`; exposed to the browser as `interface.annex_a2_required` in `paq_public_config`
- `private/config.ini` — the line `annex_a2_required = true` in `[interface]`
- `tests/test_annex_a2.py` — schema, migration, valid and invalid values, CSV and report, default of the setting
- `tests/test_annex_a2_browser.py` — browser: answers are stored, texts are translated, required by default (blocks until both are answered, "na" counts), optional when the setting is `false`
- Browser tests that fill the demographics page now also answer the two questions (`site_relation=resident`, `participant_type=lay`): `tests/test_browser.py`, `tests/test_interview_browser.py`, `tests/test_sequence_browser.py`, `tests/test_rgt_browser.py`, `tests/test_live_survey.py`. (`tests/test_annex_a2_browser.py` answers them in its own helper.)

### Tests

```bash
python -m pytest tests/test_annex_a2.py -v
python -m pytest tests/test_annex_a2_browser.py -v        # needs playwright + chromium
python -m pytest tests -q                                 # full suite
```

### Manual check

1. Run `php private/setup.php` (adds the two columns to an existing database).
2. Open a survey link (`?c=CODE`), and on the demographics page check that the two new questions appear below the others. Leave one of them unanswered and press Next: the page must stay, with the message. Answer both (or "Prefer not to say") and continue.
2a. Optional mode: in admin > Settings set "ISO Annex A.2 questions required" to off, save, and repeat step 2 with both left unanswered: the page must continue. Set it back on afterwards.
3. In the admin area, open **Report** and download `participants.csv`. The session should show `resident`/`visitor`/`na` and `lay`/`expert`/`na` as answered, or empty cells if skipped.
4. On the analysis page, the panels "Resident or visitor (ISO A.2)" and "Lay or expert (ISO A.2)" count the included sessions per answer.

### Required-field markers

- **What is marked:** A `<span class="req" aria-hidden="true">*</span>` is shown after the question label of every input that the page validates as required:
  - Participant identifier (`showIdentifier()`, `#ext_id`) when shown.
  - Demographics (`showDemographics()`): the five standard `DEMO` questions (`age_group`, `gender`, `first_language`, `sound_expertise`, `residence`), plus the two Annex A.2 questions (`site_relation`, `participant_type`) when `interface.annex_a2_required` is `true` (default).
  - Listening situation (`showAbout()`): `device` and `env` only (headphone model `#hp` and `hear` are optional and unmarked).
  - Consent (`showConsent()`) is not marked.
- **Legend text:** `<p class="muted req-legend">${tx("required_legend")}</p>` at the top of each of those three pages, using `required_legend` in `public/static/texts.json` (`"* required"` in `en`, `"* Pflichtangabe"` in `de`).
- **CSS:** `.req` (colored with `var(--warn)`) and `.req-legend` in `public/static/style.css`.
- **Setting:** `interface.annex_a2_required` (`false` removes the `*` and `aria-required="true"` from `site_relation` and `participant_type`).

## Task 5: Direct circumplex (x/y) rating

**Status:** ✅ Approved & merged to `orch/paq-features` (`0e7a0cb`, GitHub issue #5)

### How it works

- Offers an alternative 2D circumplex response format (`circumplex`) alongside the standard eight-item table (`items`, default).
- When `paq.response_format` is `circumplex`, the PAQ rating step renders an accessible SVG square (`x` = `ISOPleasant` in `[-1, 1]`, `y` = `ISOEventful` in `[-1, 1]`) with axis pole labels (`unpleasant`/`pleasant`, `uneventful`/`eventful`) and quadrant labels (`vibrant`, `chaotic`, `monotonous`, `calm`) in German and English (`data-i18n` directly on SVG `<text>` elements so foreign-content HTML parsing does not break out of `<svg>`).
- Participants place one point by explicit click, tap, drag, or arrow keys (`ArrowLeft`/`Right`/`Up`/`Down`, `Shift` for larger steps, `Home` for `(0, 0)`); hovering without pressing does not place a point. The marker (`#circumplex-marker`) is revealed via `removeAttribute("hidden")` and stays visible on language switch. The submit button stays disabled until the recording is heard (when `stimuli.require_full_play` is on) **and** a point is placed, preventing progression to subsequent clip steps or modules until `POST response` succeeds.
- `POST response` validates `iso_pleasant` and `iso_eventful` as finite numbers in `[-1, 1]` (rejecting missing, non-numeric, or out-of-range values with HTTP `400`), stores `response_format = 'circumplex'` with `iso_pleasant` and `iso_eventful` in `ratings`, and leaves the eight item columns `NULL`. `items` mode is unchanged.
- In `private/lib/report.php` and `private/report_template.html`, `circumplex` rows use their stored `iso_pleasant`/`iso_eventful` directly, item summaries/distributions skip `NULL` rows, `ratings.csv` includes `response_format`, and the report circumplex plot renders item-projected points (diamonds) and direct circumplex points (circles) distinctly when both exist.

### Settings

| Key | Default | Allowed values | Per-group | Effect |
|-----|---------|----------------|-----------|--------|
| `paq.response_format` | `items` | `items`, `circumplex` | Yes (`PAQ_GROUP_KEYS`) | `items`: eight 5-point scales; `circumplex`: single 2D `(ISOPleasant, ISOEventful)` point. Invalid values fall back to `items`. |

### Data model

- `ratings.response_format`: `TEXT NOT NULL DEFAULT 'items'` (SQLite) / `VARCHAR(16) NOT NULL DEFAULT 'items'` (MySQL).
- `ratings.iso_pleasant`, `ratings.iso_eventful`: `REAL` (SQLite) / `DOUBLE NULL` (MySQL); populated for `circumplex` rows, `NULL` for `items` rows.
- `ratings.pleasant` .. `ratings.calm`: nullable (`INTEGER` / `TINYINT NULL`); `NULL` for `circumplex` rows.
- `private/setup.php`: idempotently adds the three columns and relaxes `NOT NULL` on the eight item columns (table rebuild in SQLite if needed; `MODIFY COLUMN` in MySQL).

### Files changed

- `private/modules/paq/module.json`, `private/lib/config.php` — `paq.response_format` setting, validation fallback, `paq_public_config`, `PAQ_GROUP_KEYS`
- `private/schema.sqlite.sql`, `private/schema.mysql.sql`, `private/setup.php` — schema & idempotent migration
- `public/static/app.js`, `public/static/style.css`, `public/static/texts.json` — circumplex SVG UI, pointer/touch/keyboard input, `de`/`en` texts
- `public/api.php` — `POST response` circumplex validation and storage
- `private/lib/report.php`, `private/report_template.html` — mixed-format report stats, `ratings.csv` `response_format` column, distinct plot markers
- `tests/test_circumplex.py`, `tests/test_circumplex_browser.py` — API, migration, export/report, and Playwright tests

### Tests & manual verification

```bash
python -m pytest tests/test_circumplex.py tests/test_circumplex_browser.py -v
python -m pytest tests -q
```

1. Run `php private/setup.php` (adds new columns and makes item columns nullable).
2. In admin > Settings (or per-group), set **Response format** to `circumplex`, save, and complete a short survey placing points on the SVG.
3. Open **Report** and download `ratings.csv`: circumplex rows show `response_format=circumplex`, empty item cells, and `iso_pleasant`/`iso_eventful` in `[-1, 1]`.

### Known limitations

- `paq_repeat_diff()` skips `circumplex` repeat pairs (since `max_mean_abs_diff` is calibrated on the 1..5 item scale).
- `items`-mode plausibility flags (`straightlining`, `identical_ratings`, `contradictory_pairs`) apply only to `items` rows.

## Task 6: File-based module texts (phase 1)

**Status:** ✅ Implemented on `task/6-module-texts` (GitHub issue #7)

### How it works

- Pilot modules `core` and `paq` store per-language interface texts in `private/modules/<id>/texts/<lang>.json` (`de` and `en`).
- `platform_module_texts()` in `private/lib/platform.php` loads `core` first and other modules in sorted order, validating module IDs, language codes, keys (`/^[a-z0-9_.-]+$/i`), and values (non-empty strings, `<= 4000` chars). Malformed JSON files or invalid entries are logged and skipped without breaking the site.
- **Precedence (lowest → highest):**
  1. `public/static/texts.json` (legacy baseline / non-migrated modules and languages)
  2. `private/modules/<id>/texts/<lang>.json` (`core` first, then module-specific files)
  3. `text_overrides` database table (study-wide admin edits)
  4. `group_texts` database table (per-group admin edits)
- `platform_default_texts()` overlays `platform_module_texts()` on top of `public/static/texts.json`, so the admin Texts and Group Texts tabs compare against the module text files as defaults. `GET texts` (`api.php?r=texts`) serves the validated module text files to the browser, while `GET config` (`texts`) continues to carry only DB overrides (`text_overrides` < `group_texts`). `loadTexts(S.cfg.texts)` in `public/static/app.js` merges `static/texts.json` → `api.php?r=texts` → `S.cfg.texts`. No private files or secrets are exposed.
- **Export / migration:** `scripts/export_module_texts.py` splits `public/static/texts.json` (and optionally SQLite `text_overrides` via `--db PATH`) into `private/modules/<id>/texts/<lang>.json`.

### Configuration & CLI

- No new `config.ini` or `module.json` settings; existing `study.languages`, `study.default_language`, and admin Texts / Group Texts tabs work unchanged.
- Export script:
  ```bash
  python3 scripts/export_module_texts.py                       # exports core + paq (de, en)
  python3 scripts/export_module_texts.py --db private/db/paq.sqlite  # merges SQLite text_overrides
  ```

### Files changed

- `private/modules/core/texts/de.json`, `private/modules/core/texts/en.json` — 101 `core` text keys per language
- `private/modules/paq/texts/de.json`, `private/modules/paq/texts/en.json` — 25 `paq` text keys per language
- `scripts/export_module_texts.py` — export script from `texts.json` + optional SQLite `text_overrides`
- `private/lib/platform.php` — `platform_merge_texts()`, `platform_module_texts()`, updated `platform_default_texts()` and `platform_apply_db()`
- `tests/test_module_texts.py`, `tests/test_module_texts_browser.py` — export, validation, fallback, precedence, and Playwright tests

### Tests

```bash
python -m pytest tests/test_module_texts.py tests/test_module_texts_browser.py -v
python -m pytest tests -q
```

### Known limitations (phase 1)

- Only `core` and `paq` (`de`, `en`) are exported to module files in phase 1; `rgt`, `interview`, `comment`, `prss`, and `ros` still read from `public/static/texts.json` as baseline.
- `scripts/export_module_texts.py --db` supports SQLite databases (MySQL `text_overrides` are not read by the Python export script).
- Admin edits still write to `text_overrides` / `group_texts` in the database rather than editing the JSON files on disk.

## Task 7: Generic JSON questionnaire modules (`kind: "survey"`)

**Status:** ✅ Implemented on `orch/questionnaire-files-task/1-questionnaires`

### Researcher guide: adding a questionnaire module

1. **Copy the template:** Copy `private/modules/example_survey/` to `private/modules/<id>/` (where `<id>` matches `/^[a-z][a-z0-9_-]{0,39}$/i`).
2. **Edit `private/modules/<id>/module.json`** (JSON only):
   - Set `"id": "<id>"` (must match the folder name), `"kind": "survey"`, `"status": "ready"`, `"default_enabled": false` (or `true`), `"content": ["clips", "texts"]`.
   - Define `"questions"` (non-empty array). Supported question types:
     - `"text"`: free text (`"required": true|false`, optional `"max_length"` `1..4000` default `500`, optional `"multiline": true|false`).
     - `"single"`: single choice (`"required": true|false`, `"options": ["opt1", "opt2", ...]`).
     - `"multiple"`: multiple choice (`"required": true|false`, `"options": ["opt1", "opt2", ...]`).
     - `"scale"`: rating scale (`"required": true|false`, `"points": 2..11`, default `5`).
3. **Create `private/modules/<id>/texts/en.json` (mandatory):**
   - English is mandatory. If `texts/en.json` is missing, invalid JSON, or missing any required key, the module is marked `invalid` and **not offered** (errors are shown in Admin > Modules).
   - Required keys:
     - `"<id>_title"`: questionnaire page heading
     - `"<id>_q_<qid>"`: question stem for each question
     - `"<id>_q_<qid>_<opt>"`: label for each option on `single` / `multiple` questions
     - `"<id>_q_<qid>_low"`, `"<id>_q_<qid>_high"`: endpoint labels for `scale` questions
   - Optional key: `"<id>_intro"` (intro paragraph).
4. **Add more languages (`private/modules/<id>/texts/<lang>.json`):**
   - Any additional `<lang>.json` is discovered automatically and offered **only when** its JSON is valid and contains all required keys as non-empty strings (`<= 4000` chars), subject to `study.languages` in `config.ini` / Admin > Settings. Incomplete/invalid non-English files are skipped (reasons shown in Admin > Modules) without blocking the module.
5. **Associate recordings, enable & order:**
   - Questionnaires are **recording-based**: assign at least one recording in Admin > Clips (or Group > Clips) before enabling the module. Enabling a `survey` module without recordings is blocked in Admin > Modules and Admin > Groups, and `POST session` rejects sessions without eligible recordings (`503 no_clips`).
   - Participants listen to each assigned recording (respecting `stimuli.require_full_play`, `stimuli.clips_per_participant`, `stimuli.randomise_order`, and `access.min_play_fraction`) and submit the questionnaire once per recording.
6. **Export:** Download wide CSV (`report.php?download=survey&module=<id>`, also linked in Admin > Report) or long CSV (`report.php?download=survey_long`), both including `order_index`, `clip_id`, `filename`, `listen_s`, demographics, ISO metadata, and formula-injection-safe answers via `paq_csv_safe()`.

### Data model & files changed

- `private/schema.sqlite.sql`, `private/schema.mysql.sql`, `private/setup.php` — `survey_sessions`, `survey_presentations`, `survey_play_events`, and `survey_answers` tables (`UNIQUE(participant_id, presentation_id, question_id)`), plus idempotent migrations and `--reset-data` support. On MySQL upgrades from pre-`presentation_id` schemas, `uq_survey_pres_answer` is added before dropping `uq_survey_answer` (which InnoDB uses to back the `participant_id` foreign key); re-run `php private/setup.php` on existing MySQL deployments where `presentation_id` was added while `uq_survey_answer` remained.
- `public/static/survey.js` — surfaces non-400/409 `POST response` errors in the UI instead of failing silently.
- `private/lib/platform.php` — `platform_survey_inspect()`, `platform_modules()` validation, `platform_module_texts()` filtering invalid/incomplete survey languages.
- `private/lib/survey_api.php`, `public/api.php` — `survey_serve()`, `survey_public_config()`, `survey_validate_answers()`, `survey_sessions` lookup for `pidForGroup`, `follow_up_person()`, and `external_id()`.
- `private/lib/config.php`, `private/lib/rgt.php` — `module_kinds` in public config.
- `private/lib/admin.php` — validation errors and language status in Admin > Modules; survey session started/finished counts and clip checks in Admin > Overview.
- `private/lib/core.php` — `paq_code_uses()` includes `survey_sessions` (deduplicated by `person_id` across `participants`, `rgt_participants`, and `survey_sessions` so mixed-module runs count as 1 started and are finished only when all started module sessions are finished), enforcing `max_uses` and surfacing started/finished counts in Admin > Groups and Report > Groups; `paq_delete_access_code()` cascades to `survey_*` tables when deleting a group with its sessions.
- `private/lib/report.php`, `private/lib/rgt_report.php`, `private/report_template.html`, `private/rgt_report_template.html`, `public/report.php`, `public/admin.php` — `survey_export_csv()`, `survey_export_long_csv()`, download endpoints and Report tab links; `paq_report_data()` discovers group names across both `participants` and `survey_sessions` (normalising `access_code` and hiding test groups unless `include_test=1`), scopes PAQ `kpi.started`/`kpi.finished`/`sessions` and `surveys` (`paq_survey_report_data()`) consistently by `include_test` and `Groups` (never exposing test participant rows in `__DATA__` unless `include_test=1` and never mixing survey answers into PAQ circumplex/item calculations), and renders `Questionnaire overview` KPIs (`#survey-kpis`) plus `#s-surveys` Questionnaires section (per-module counts, per-recording breakdown, per-question distributions/escaped free-text samples, legacy pre-`presentation_id` rows, and empty states); `report_template.html` and `rgt_report_template.html` expose clearly named PAQ (`paq_ratings.csv`, `paq_participants.csv`) vs questionnaire (`survey_<id>.csv`, `survey_long.csv`) and RGT CSV links under `4 Data` with `include_test` and `gsel`/`g[]` filter propagation, `public/admin.php` syncs top-bar questionnaire CSV links with the embedded report iframe's active filters, and PAQ, RGT, and survey CSV exports all exclude test groups by default when `include_test` is off.
- `public/static/survey.js`, `public/static/app.js` — generic participant renderer (`text`, `single`, `multiple`, `scale`), required validation, live language switching, and no-volume-page flow when a survey starts first.
- `private/modules/example_survey/` — copyable working example (`en` and `de`, all 4 question types).
- `tests/test_questionnaires.py`, `tests/test_questionnaires_browser.py` — discovery, validation, languages, API, export, and Playwright tests.

### Known limitations

- Questionnaires are single-page block modules (`kind: "survey"`); conditional/branching logic and clip-step survey questions are not implemented.
- No dedicated HTML summary/chart page for `survey` modules yet (data is exported as wide/long CSV).
- Adding a brand-new language code (beyond `de`/`en`) to the global language switcher requires adding that code to `study.languages` in `private/config.ini` (the Admin > Settings UI only lists `de`/`en` checkboxes in `core/module.json`).

## Task 8: (pending)

To be documented as each task completes.

---

## Documentation checklist (when all tasks done)

- [ ] Each feature: how it works, settings, files changed
- [ ] Admin guide: how to enable/configure each module
- [ ] API reference: new endpoints
- [ ] Database schema: new tables/columns
- [ ] Testing guide: how to run tests for each feature
