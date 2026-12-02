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

**Status:** in progress (branch `task/3-iso-source`)

## Task 4-8: (pending)

To be documented as each task completes.

---

## Documentation checklist (when all tasks done)

- [ ] Each feature: how it works, settings, files changed
- [ ] Admin guide: how to enable/configure each module
- [ ] API reference: new endpoints
- [ ] Database schema: new tables/columns
- [ ] Testing guide: how to run tests for each feature
