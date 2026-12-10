# Modular soundscape survey tool (PAQ, RGT & questionnaires)

An online platform for soundscape listening studies. It supports **perceived affective quality (PAQ)** ratings (ISO/TS 12913-2 Method A, either the 8-item scale or direct 2D circumplex rating), **repertory grid (RGT)** triadic elicitation, **clip-step** scales and interviews (**Interview**, **PRSS-SF**, **ROS**, **Comment**), and **generic JSON questionnaires** (`kind: "survey"`).

Plain PHP + JSON API, MySQL (SQLite for local tests), static HTML and vanilla JavaScript — no build step.
Installation: [INSTALL.md](INSTALL.md) · Architecture: [ARCHITECTURE.md](ARCHITECTURE.md) · Feature details: [FEATURE_NOTES.md](FEATURE_NOTES.md).

> **Status: test version.** Before real data collection, review "Open points before real data collection" below.

## Modules

Modules are enabled, ordered, and configured in **Admin > Modules** (or per group under **Admin > Groups > Configure**). Enabled block modules run sequentially in the saved order:

- **PAQ (`paq`)** — ISO/TS 12913-2 Method A soundscape rating per recording. Supports two response formats (`paq.response_format`):
  - `items` (default): eight 5-point agreement items (`pleasant`, `vibrant`, `eventful`, `chaotic`, `annoying`, `monotonous`, `uneventful`, `calm`).
  - `circumplex`: single 2D point placement (`ISOPleasant` × `ISOEventful` in `[-1, 1]`) on an accessible SVG square (mouse, touch, keyboard).
  - Each PAQ clip/soundwalk place also collects `noticed_sounds` (required multiple-choice), `comfort` (required 5-point scale), and optional `notes` (stored on `ratings`, including attention-check repeats, and exported in `paq_ratings.csv`).
- **Repertory grid (`rgt`)** — triadic elicitation of personal constructs (listen to 3 recordings, choose the odd one out, name similarity/contrast poles), optional `&mode=interviewer`, stopping rules, and text/MiniLM embedding repetition check (`python3 scripts/fetch_assets.py` for the local embedding model).
- **Generic questionnaires (`kind: "survey"`)** — researcher-defined JSON questionnaires (`private/modules/<id>/module.json` + `texts/en.json` + optional `texts/<lang>.json`). The legacy standalone **Short Context Questionnaire (`example_survey`)** is retired for new sessions (`status: "retired"`): its questions were moved into listening-situation intake (`visit_purpose`) and per-clip/place PAQ (`noticed_sounds`, `comfort`, `notes`), while historical `example_survey` sessions can still resume and export. Custom `survey` modules with `"clips"` in `content` run per assigned recording in their configured relative order. English is mandatory; additional valid/complete language files are offered automatically.
- **Clip-step modules** (run alongside each PAQ recording in the saved step order):
  - **Interview (`interview`)** — researcher-led interview prompt between/around PAQ ratings (`interview_s` exported).
  - **PRSS-SF (`prss`)** — 5-item Perceived Restorativeness Soundscape Scale (7-point, subscale & total scores exported).
  - **ROS (`ros`)** — 6-item Restoration Outcome Scale (7-point, subscale & total scores exported).
  - **Comment (`comment`)** — free-text comment per clip (`comment.per_clip = true`) or once at the end (`false`), configurable `max_length` and `optional` flag.

## What participants do

1. **Consent** (plus optional participant identifier `interface.participant_id`: `off`, `ask`, or `url`).
2. **Demographics & ISO Annex A.2** (if `interface.demographics` is enabled) — runs first; standard demographics plus `site_relation` (`resident`/`visitor`/`na`) and `participant_type` (`lay`/`expert`/`na`), required by default (`interface.annex_a2_required`). Required fields are marked with `*`.
3. **Listening situation** (if `interface.listening_situation` is enabled) — pre-session intake for playback device (`headphones`/`speakers`), surroundings (`quiet`/`some_noise`/`noisy`), optional headphone model, hearing notes, and `visit_purpose` (`walk`/`commute`/`rest`/`other`) once per participant (`NULL` when disabled).
4. **Volume check & instructions** — calibration sound runs before the first sound-bearing module (`paq` or `rgt`) in clip mode (skipped in soundwalk mode).
5. **Selected modules** (`paq`, `rgt`, custom `survey` modules) — run in the researcher-configured relative order (no standalone Short Context Questionnaire in new sessions; if `paq` is disabled, PAQ and its per-clip `noticed_sounds`/`comfort`/`notes` fields are not shown). A full-width **progress bar** below the header advances per completed recording (or module block). Playback enforcement checks that recordings are played to the end (`min_play_fraction`), optional pause-on-blur, and attention-check repeats (`[attention]`). Sessions (including historical `example_survey` sessions) can be resumed after reload (`localStorage`).
6. **End page** with optional credits (`public/credits.html`).

- **Languages:** German and English out of the box, switchable at any time; core, PAQ, and survey modules use file-based texts (`private/modules/<id>/texts/<lang>.json`) with online overrides in Admin.
- **ISO/TS 12913-2 metadata:** `study.environment_source` (`real`/`recorded`/`virtual`), `study.environment_indoor` (`unspecified`/`indoor`/`outdoor`), and `study.study_type` (`field`/`laboratory`) are stored per session from the group's effective settings.

## Groups and admin area

Manage everything online at `admin.php` (password set via `php private/setup.php --set-token`):

- **Overview** — study languages, started/finished session counts (PAQ, RGT, Survey), and clip/term checks.
- **Settings** — study-wide module and interface settings.
- **Modules** — enable/disable and drag-to-order modules (and clip steps); shows validation/language status for `survey` modules.
- **Clips** — upload `.flac`/`.wav` recordings and tick which module uses each clip.
- **PAQ terms** — edit and verify the eight PAQ terms per language.
- **Texts** — edit interface texts per language.
- **Groups** — create/edit/delete invitation links (`?c=XXXX-XXXX`), set `max_uses`, `valid_until`, `test` flag (skips playback enforcement and is excluded from reports unless included), and click **Configure** to override **Modules**, **Settings**, **Recordings**, and **Texts** per group.
- **Report** — embedded analysis report (`report.php`) with CSV download links.

## Report and data export

Open `report.php` (or **Admin > Report**):

- **Participation & Groups** — per-code started/finished counts (deduplicated across multi-module runs by `person_id`), **PAQ overview**, **Questionnaire overview**, demographics, and all sessions.
- **Checks** — plausibility flags (marked, never auto-excluded; manual exclusion via `php private/setup.php --exclude P-xxxx "reason"`).
- **Results** — PAQ circumplex plot (both `items` diamonds and direct `circumplex` circles), per-clip stats, item distributions, **Questionnaires** summary (per-recording counts, bar charts, escaped free-text answers), and **Repertory grid** report (`report.php?module=rgt`).
- **Consistent filtering** — `include test groups` and `Groups` checkboxes filter all overview KPIs, results, and CSV downloads (`paq_ratings.csv`, `paq_participants.csv`, `survey_<id>.csv`, `survey_long.csv`, `rgt_constructs.csv`, `rgt_participants.csv`). Test groups are excluded by default.
- **Backup & import** — `php private/backup.php` writes CSV dumps (`python scripts/export.py <dump>` creates `ratings_long.csv` for [Soundscapy](https://github.com/MitchellAcoustics/Soundscapy)); `php private/import_paq.php` imports PAQ CSVs.

## Rating coding and ISO coordinates

PAQ items store **1 = strongly disagree … 5 = strongly agree**. `ISOPleasant` and `ISOEventful` follow ISO/TS 12913-3 (`[-1, +1]`), computed from item ratings or stored directly in `circumplex` mode.

## Repository layout

```
public/    web root: index.html, api.php, admin.php, report.php, static/, audio/ (not in git)
private/   config.ini, modules/<id>/ (manifests & texts), lib/, schema.*.sql, setup.php (not web-accessible)
scripts/   Python helpers: make_clips_csv.py, make_placeholder_audio.py, export_module_texts.py, fetch_assets.py, export.py
tests/     pytest API + Playwright browser test suite (SQLite + PHP built-in server)
```

Local run: copy `private/config.local.ini` with `[server] db_driver = "sqlite"`, run `python scripts/make_placeholder_audio.py`, `php private/setup.php`, `php -S 127.0.0.1:8000 -t public`.
Full test suite: `pip install -r scripts/requirements.txt && playwright install chromium && python -m pytest tests/ -q`.

## Open points before real data collection

1. **German PAQ item wording** — `private/data/paq_terms.csv` uses Moshona, Lepa & Fiebig (2023) strategy 1; check whether strategy 2 or SATP (Aletta et al., 2024) fits your study (editable in **Admin > PAQ terms**).
2. **PRSS-SF & ROS German wording** — current German translations are unvalidated; review in **Admin > Texts** (`prss_*`, `ros_*`).
3. **Scale direction & ISO angles** — stored as `5 = strongly agree` with default ISO angles (`[iso_angles]`); check against Soundscapy/SATP before analysis.
4. **RGT thresholds** — values in `[rgt]` (`threshold_embedding`, `threshold_text`, `min_triads`, `consecutive_not_new`, `time_limit_min`) should be calibrated in a pilot using interviewer mode.
5. **No headphone check** — listening device is self-reported, not tested.
6. **TEST defaults, recordings & credits** — review `config.ini` values marked `TEST`, replace `public/credits.html`, and upload real `.flac`/`.wav` clips.
7. **Data protection and ethics** — replace placeholder consent text and document IP-hash/retention policy (especially if `interface.participant_id` is enabled).
8. **Statistical non-independence** — repeated clips and multiple ratings per participant require mixed models for inference.

## Local Graphify hook

To update the code-derived Graphify graph after commits in the primary checkout,
install Graphify (`graphifyy`) and run `sh hooks/install-graphify`. This installs
only a local post-commit hook; it refuses to run when `core.hooksPath` is set,
so it does not change the server deployment hook. Each clone needs its own
installation. The installed Graphify version must expose its hook installer
internals; if installation fails, consult the installed Graphify documentation.

The rebuild runs in the background and changes `graphify-out/` after the code
commit; review and commit those outputs separately if they should be shared.
The standard hook skips linked worktrees and does not refresh documentation or
image semantics. Use a manual Graphify update for those. Set
`GRAPHIFY_SKIP_HOOK=1` on a commit to skip the rebuild.

## Licence

See [LICENSE](LICENSE).
