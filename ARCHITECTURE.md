# Modular soundscape survey tool – architecture

The platform runs **block modules** (`paq`, `rgt`, and generic `kind: "survey"` JSON questionnaires) and **clip-step modules** (`interview`, `prss`, `ros`, `comment`) on a shared PHP + JSON API + vanilla JS layer. A group invitation link runs all its enabled block modules sequentially and shares `person_id` across module sessions.

## Layers

| Layer | Where | Task |
|---|---|---|
| Platform | `private/lib/platform.php`, `config.php`, `core.php`, `adminauth.php`, `admin.php`, `admin_groups.php`, `public/admin.php` | module manifests & validation, DB settings/text overrides, audio helpers, group overrides, 8-tab admin UI |
| Block modules | `public/api.php` (`paq`), `private/lib/rgt_api.php` (`rgt`), `private/lib/survey_api.php` (`kind: "survey"`) | session lifecycle, clip planning, playback enforcement, validation, persistence (all PHP 8.0+ compatible) |
| Frontend | `public/index.html`, `public/static/app.js`, `public/static/survey.js`, `public/static/rgt.js` | consent/demographics/listening/volume flow, progress bar, PAQ items & circumplex SVG, generic survey & RGT renderers |
| Report | `public/report.php`, `private/lib/report.php`, `rgt_report.php`, `private/report_template.html`, `rgt_report_template.html` | PAQ + Questionnaire + RGT analysis, consistent filtering, formula-safe CSV exports (shared login with `admin.php`) |

## Settings

`private/config.ini` provides baseline defaults. Settings declared in `private/modules/*/module.json` can be edited in **Admin > Settings** (`settings` table) or per group in **Admin > Groups > Configure** (`group_settings` table). Precedence (highest to lowest):

```
[group.NAME] in config.ini  >  group_settings (DB)  >  settings (DB)  >  config.ini
```

Database credentials, file paths, and the admin password hash are never editable online. Settings marked `"per_group": false` (`config_version`, `require_code`, `site_url`, `annex_a2_required`) are study-wide only.

## Modules & manifests

`platform_modules()` discovers `private/modules/<id>/module.json`:

- **Block modules** (`default` / `kind: "survey"`):
  - `paq`: ISO/TS 12913-2 Method A soundscape rating (`paq.response_format = "items" | "circumplex"`), plus per-clip/place `noticed_sounds` (required multi-select), `comfort` (required 1–5 scale), and optional `notes` stored on `ratings` (including attention-check repeats) and exported in `paq_ratings`.
  - `rgt`: Repertory grid triadic elicitation (`private/lib/rgt_api.php`).
  - `kind: "survey"`: JSON questionnaires inspected by `platform_survey_inspect()`. Requires valid `questions` (`text`, `single`, `multiple`, `scale`) and a complete `texts/en.json`; additional `<lang>.json` files are offered only when valid and complete. Custom `survey` modules with `"clips"` in `content` run per assigned recording (or standalone without clips) in their configured order. `example_survey` has `status: "retired"`, so it is excluded from new sessions (`platform_enabled_modules()` / `POST session`), while historical `survey_sessions` of `example_survey` can still resume via `GET state`/`GET next`/`POST response` and export via `report.php`. Pre-session `visit_purpose` is collected once in listening-situation intake (stored on `participants`, `rgt_participants`, and `survey_sessions`; `NULL` when `interface.listening_situation` is disabled).
- **Clip-step modules** (`kind: "clip_step"`): `interview`, `prss`, `ros`, `comment`. Run on each PAQ clip page in the saved order (`platform_clip_steps()`), sharing the clip player. Nothing is saved until the last step (`POST response` + `POST comment` / `POST interview`). `comment` supports `comment.per_clip = true | false`, `comment.max_length`, and `comment.optional`.

Switching a module off makes `api.php` return `503` (or `400 module not available`). Only `ready` (and for `survey`, valid) modules can be enabled.

## File-based module texts

Per-language module texts live in `private/modules/<id>/texts/<lang>.json`. Precedence (lowest to highest):

```
public/static/texts.json  →  private/modules/<id>/texts/<lang>.json  →  text_overrides (DB)  →  group_texts (DB)
```

- `platform_module_texts()` loads `core` first, then other modules in sorted order, validating keys (`/^[a-z0-9_.-]+$/i`) and non-empty string values (`<= 4000` chars).
- `platform_default_texts()` overlays module text files on `public/static/texts.json` for Admin > Texts comparisons.
- `GET api.php?r=texts` serves validated module text files to the browser; `GET api.php?r=config` sends only DB overrides (`text_overrides` / `group_texts`). `scripts/export_module_texts.py` exports `core`/`paq` texts from `texts.json` (+ optional SQLite `text_overrides`).

## Database schema & content tables

`private/schema.mysql.sql` and `private/schema.sqlite.sql` (migrated idempotently by `private/setup.php`):

- **Content/config tables:** `clips`, `clip_use` (`clip_id, module_id`), `paq_terms`, `settings`, `text_overrides`, `group_settings`, `group_texts`, `group_clips`, `session_starts`.
- **PAQ tables:** `participants`, `presentations`, `ratings`, `play_events`, `interview_steps`, `scale_answers`, `comments`.
  - **Circumplex (`paq.response_format`):** `ratings.response_format` (`items` | `circumplex`), `iso_pleasant` (`DOUBLE`/`REAL`), `iso_eventful` (`DOUBLE`/`REAL`), with nullable item columns (`pleasant`..`calm`).
  - **ISO/TS 12913-2 A.3 metadata:** `environment_source` (`real` | `recorded` | `virtual`), `environment_indoor` (`1`/`0`/`NULL`), `study_type` (`field` | `laboratory`) on `participants` and `survey_sessions` (read via `paq_iso_metadata()`, never trusted from client).
  - **ISO Annex A.2 classification:** `site_relation` (`resident` | `visitor` | `na` | `NULL`), `participant_type` (`lay` | `expert` | `na` | `NULL`) on `participants` and `survey_sessions` (validated by `annex_a2()`, required in browser by default via `interface.annex_a2_required`).
- **RGT tables:** `rgt_participants`, `rgt_triads`, `rgt_constructs`, `rgt_responses`, `rgt_judgements`, `rgt_play_events`.
- **Generic questionnaire tables (`kind: "survey"`):**
  - `survey_sessions`: one row per module run (`participant_id`, `module_id`, `person_id`, `external_id`, `access_code`, demographics, Annex A.2, ISO metadata, `started_at`, `finished_at`, `stop_reason`, `excluded`).
  - `survey_presentations`: assigned recording sequence per session (`presentation_id`, `participant_id`, `module_id`, `order_index`, `clip_id`).
  - `survey_play_events`: server-side playback log (`presentation_id`, `clip_id`, `event`, `at_ms`, `logged_at`) for `survey_fully_played()`.
  - `survey_answers`: per-recording answers (`participant_id`, `module_id`, `presentation_id`, `clip_id`, `question_id`, `answer_text`, `submitted_at`, `UNIQUE(participant_id, presentation_id, question_id)`). Note: on MySQL upgrades from pre-`presentation_id` schemas, `setup.php` adds `uq_survey_pres_answer` before dropping the FK-backing `uq_survey_answer`.

## Groups & multi-module runs

Access codes live in `private/access_codes.csv` (`code, max_uses, valid_until, note, test`), managed in **Admin > Groups** (`admin_groups.php`). Per-group overrides (`modules.enabled`, settings, `group_clips`, `group_texts`) are applied in `platform_apply_group_db()` before `[group.NAME]` from `config.ini`.

- **Linking & deduplication:** `follow_up_person()` and `external_id()` in `public/api.php` check `participants`, `rgt_participants`, and `survey_sessions`. Subsequent modules share `person_id` and `external_id` and copy/preserve metadata without re-counting against `max_sessions_per_ip_hour`.
- **Code uses:** `paq_code_uses()` in `private/lib/core.php` aggregates `COALESCE(person_id, participant_id)` across `participants`, `rgt_participants`, and `survey_sessions` (normalising `access_code` via `paq_normalise_code()`): one person counts once against `max_uses` and is `done` only when all their started module sessions have `finished_at !== null`.
- **Deletion:** `paq_delete_access_code()` uses `paq_table_exists()` so missing `survey_*` tables are skipped on pre-survey DBs while real SQL/FK errors roll back the outer transaction cleanly.

## Admin & participant interface

- `public/admin.php` serves 8 tabs: `overview` (`adm_page_overview()` includes PAQ, RGT, and Survey counts + clip checks), `settings`, `modules`, `clips`, `terms`, `texts`, `groups`, `report` (embeds `report.php?embed=1` in `#rep-frame` and syncs top-bar `.survey-csv` links with the iframe's active query parameters).
- `public/static/app.js` manages flow, progress bar (`initModuleProgress()`, `updateClipProgress()`, `setProgress()`), circumplex SVG, clip steps, and hands off `kind: "survey"` blocks to `public/static/survey.js` (`survey_serve()` in `private/lib/survey_api.php`).

## Report architecture

- `private/lib/report.php`:
  - `paq_report_data($pdo, $cfg, $opt)` discovers `all_groups` across both `participants` and `survey_sessions` (hiding test groups unless `include_test=1`), scopes PAQ `kpi.started`/`kpi.finished`/`sessions` consistently by `include_test` and `groups`, and delegates questionnaire aggregation to `paq_survey_report_data()`. Test participant data is never embedded in `__DATA__` unless `include_test=1`.
  - `paq_survey_report_data($pdo, $cfg, $opt)` computes per-module `started`, `finished`, `included`, `responses`, `by_clip`, and `questions` summaries (handling legacy `presentation_id = NULL` rows and escaping free text in `private/report_template.html` via `esc()`).
- `private/lib/rgt_report.php` (`rgt_report_analysis()`, `private/rgt_report_template.html`) renders the RGT report (`report.php?module=rgt`).
- **CSV exports (`public/report.php`):** `paq_export_ratings`, `paq_export_participants`, `survey_export_csv`, `survey_export_long_csv`, `rgt_export_constructs`, and `rgt_export_participants` all accept `$opt`, exclude test groups by default when `include_test` is off, honor `gsel`/`g[]` group selection, and sanitize cells via `paq_csv_safe()`. `report_template.html` and `rgt_report_template.html` propagate `include_test` and `gsel`/`g[]` to all `4 Data` download links.

## Tests

`python -m pytest tests/ -q` runs the full suite against the PHP built-in server + temporary SQLite DB (`test_api.py`, `test_admin.py`, `test_browser.py`, `test_circumplex*.py`, `test_annex_a2*.py`, `test_iso_metadata.py`, `test_comment.py`, `test_interview*.py`, `test_module_texts*.py`, `test_questionnaires*.py`, `test_report_audit.py`, `test_rgt*.py`, `test_sql_injection.py`, etc.).

## Not done yet / open decisions

1. **RGT rating stage:** triadic elicitation is implemented; rating constructs on recordings is not ported.
2. **Generic survey limitations:** `kind: "survey"` modules are single-page block modules; conditional branching and `clip_step` survey questions are not implemented.
3. **Several studies on one installation:** one installation = one database/study.
4. **Admin language list:** `core/module.json` Settings checkboxes only expose `de`/`en`; additional language codes require editing `study.languages` in `private/config.ini`.
5. **Group codes storage:** `private/access_codes.csv` remains file-backed (managed via **Admin > Groups**); `public/audio/` requires server write permissions for admin uploads.
6. **PHP 8.0 compatibility:** production server runs PHP 8.0.30; avoid PHP 8.1+ syntax (e.g. `never`, `readonly`, `enum`, `array_is_list`).
