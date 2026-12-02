# Feature Implementation Notes

This document tracks how each implemented feature works and which settings control it.
Updated after each feature is approved and merged.

---

## Task 1: Visual Progress Bar

**Status:** ✅ Merged to `orch/paq-features`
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

**Status:** ✅ Approved and merged to `orch/paq-features` (`d6e68c5`)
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

**Status:** ✅ Implemented on `task/3-iso-source`, awaiting review (not yet merged to `orch/paq-features`)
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

## Task 4-8: (pending)

To be documented as each task completes.

---

## Documentation checklist (when all tasks done)

- [ ] Each feature: how it works, settings, files changed
- [ ] Admin guide: how to enable/configure each module
- [ ] API reference: new endpoints
- [ ] Database schema: new tables/columns
- [ ] Testing guide: how to run tests for each feature
