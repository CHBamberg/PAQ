# Feature roadmap — from the meeting notes (`notes.txt`)

Status: 2026-11-30. Each item from `notes.txt` is mapped to the current state of the
`modular-tool` branch, an implementation approach, and a suggested order. The overall
framing question from the notes — *what is the scientific contribution?* — is answered at
the end.

## 1. Resolved: "source of the quality of sound judgement" (the ISO item)

This is the reporting requirement of **ISO/TS 12913-2:2018**, clause 5 b) with Annex A.3:

> "it shall be reported whether a **real, recorded or virtual** environment (indoor or
> outdoor) is considered and whether it is a **laboratory or field study**"

Annex A.2 adds the participant classification that shall be recorded: how participants were
selected, lay people vs. experts, **residents vs. visitors** to the study site, age and gender
distribution, hearing ability.

**Implementation:**
- Per session, store `environment_source` (`real` | `recorded` | `virtual`), `environment_indoor`
  (bool), `study_type` (`field` | `laboratory`) — a new column in `participants`, set from the
  group/study settings, exported in `participants.csv`.
- Per clip where relevant (mixed designs), the clip registry gets a source column.
- Demographics page gains the Annex A.2 items: resident/visitor, lay/expert (hearing ability and
  age/gender are already asked).
- In soundwalk mode (item 7) the source is by definition `real` / `field`.

## 2. Standardized rating modules (PAQ, PRSS, ROS)

**Status: largely done.** `paq` is a block module; `prss` and `ros` are `clip_step` modules
(`private/modules/*/module.json`) with manifest-declared scales, subscales and totals, editable
texts and per-group ordering. Remaining work: label them explicitly as *standardized* modules in
the admin (Modules tab) and cite the source scales in the module description (PRSS-SF after
Uebel et al. 2021; ROS after Korpela et al.; PAQ after ISO/TS 12913-2 Method A).

## 3. Free survey module (build your own questions)

New block module kind `survey`:
- The researcher defines questions in the admin: type (free text | single choice | multiple
  choice | rating scale with n points and end labels), optional, per module order.
- Question definitions live in the module's data files (see item 5), so a survey is portable.
- Participant UI: one generic renderer in `app.js`; answers go to a new `survey_answers` table
  (session, question_id, value), exported as a long CSV plus a wide CSV.
- Clip-based surveys (one question set per recording) reuse the `clip_step` mechanism.

## 4. Edit the questions of a module

**Status: partially done** — interface texts are editable in the admin (Texts tab, stored in
`text_overrides`) and PAQ terms in the PAQ terms tab. With item 5 (file-based module
definitions), *all* module content — including scale items and survey questions — becomes an
editable text file, so this is covered by item 5 rather than a separate feature.

## 5. Modules as text files, one file per language, publicly accessible

Redesign of module content storage:
- `modules/<id>/module.json` — structure: id, kind, settings schema, scale definition (as today).
- `modules/<id>/texts/<lang>.json` (or `.yaml`) — **all** texts of the module in that language:
  welcome/instruction texts, question stems, scale items, button labels. One file per language.
- The files live in a folder that is served read-only to the browser (or exposed via the API) and
  committed to git, so anyone can read, reuse and fork a module definition — this is what makes
  the tool shareable between researchers.
- Admin edits write these files (with validation); the DB tables `text_overrides`/`paq_terms`
  become an override layer on top, or are migrated into the files.
- Migration path: export current texts to files with a `scripts/export_module_texts.py`.

## 6. Free-text comment module

Small block or clip-step module: one textarea (configurable: per clip or once at the end),
max length, optional. Answers stored in `ratings.comment` / a `comments` table, exported in the
CSV (already formula-injection-safe via `paq_csv_safe()`). Quick win.

## 7. Soundwalk mode (no audio playback)

New module kind `soundwalk`:
- "Clips" become **locations**: label, optional photo/map pin, no audio file; the play-time check
  is off by definition.
- Participants walk (individually or in a group) and rate the live environment with any clip-step
  modules (PAQ, PRSS, ROS, comment, survey) — Method A/B hybrid per ISO/TS 12913-2.
- Optional: GPS stamp per location (browser geolocation, with consent), time of day.
- Session metadata: `environment_source = real`, `study_type = field` (item 1).

## 8. Further languages, standardized from the literature

- Extend `study.languages` beyond `de`/`en`. Source for validated PAQ translations: the **SATP
  dataset** (Aletta et al. 2024, *Applied Acoustics* 224, 110109; Zenodo — validated descriptors
  in ~18 languages) plus per-language circumplex angles from SATP Table 4 (`[iso_angles]` per
  language, already supported).
- With item 5, each new language is one new `texts/<lang>.json` file per module plus PAQ terms —
  no code changes.

## 9. Progress bar

**Status: partially done** — `setProgress()` currently shows text ("clip x of y") in the header.
Add a visual bar: total steps = all clips × their steps + block modules; width updated on every
saved answer, across modules ("Part 1 of 2" already exists; extend the same counter).

## 10. Nice to have: direct circumplex (x/y) rating as an alternative response format

The note asks for a way of rating the soundscape **on the x/y graphic instead of the eight
1–5 items**: the participant places a point directly on the two-dimensional circumplex
(x = eventfulness/ISOEventful, y = pleasantness/ISOPleasant), continuous or on a grid
(canvas/SVG, no library). The P/E coordinates then come straight from the point position —
no projection formula needed — and the two response formats (8 items vs. direct 2D point) can be
compared within the same study. Implementation: a `clip_step` variant of the PAQ module whose
rating widget is the circumplex instead of the eight rows; stored in the same ratings row
(`iso_pleasant`, `iso_eventful` columns), so the report and CSV exports work unchanged. The
report's circumplex plot can additionally show the direct points vs. the projected item ratings.

## Open questions from the notes

- **Volume calibration**: options to evaluate — (a) current approach (participant sets a
  comfortable level on a looped excerpt); (b) calibration tone at a known SPL with a match task;
  (c) reproduce recordings at their recorded SPL (requires calibrated binaural recording per
  ISO/TS 12913-2 Annex D + headphone transfer function — see Tarlao et al. 2022 on the ecological
  validity of soundscape reproduction). In soundwalk mode no calibration is needed.
- **Validation study for the publication**: replicate an existing published study — e.g. re-rate
  ISD (International Soundscape Database) recordings already rated in the literature and compare
  ISOPleasant/ISOEventful distributions and item means against the published values.

## Suggested implementation order

1. Progress bar (visual) + free-text comment module — small, no schema change beyond one column.
2. ISO source-of-judgment metadata + Annex A.2 participant classification (schema migration in
   `setup.php`; one-time).
3. File-based module texts, one file per language (item 5) — unlocks 4 and 8.
4. Soundwalk module (item 7) — reuses clip-step machinery, no playback checks.
5. Free survey builder (item 3).
6. More languages from SATP (item 8).
7. Participant-facing circumplex plot (item 10).
8. Volume calibration decision + validation study (publication).

## Two-week plan (10 h/week, 20 h total) — 2026-11-30 to 2026-12-13 — AI-assisted allocation

Estimates assume AI-assisted implementation: traditional estimate × ~0.65, which already includes
review, tests and integration (coding ~50 %, review/tests ~30–40 % of the original). Compared with
the traditional plan, this frees ~8–10 h, enough to pull the soundwalk module forward.

### Week 1 (Mon 30 Nov – Sun 6 Dec), 10 h

| # | Task | h | Deliverable |
|---|------|---|-------------|
| 1 | Visual progress bar across all modules | 1.0 | CSS bar in the header; total steps = clips × clip-steps + block modules; width updated on every saved answer; covered in `test_browser.py` |
| 2 | Free-text comment module | 1.5 | New `comment` module (clip-step and/or end-of-survey textarea, max chars, optional); storage column; CSV export (already formula-safe); admin toggle |
| 3 | ISO source-of-judgment metadata (item 1) | 2.0 | Migration in `setup.php`: `environment_source` (real/recorded/virtual), `study_type` (field/lab), `environment_indoor` on `participants`; settings in the `core` module manifest; columns in `participants.csv`; shown in report |
| 4 | Annex A.2 participant classification | 1.0 | Demographics page gains resident/visitor and lay/expert; stored and exported |
| 5 | Direct circumplex (x/y) rating (item 10) | 2.5 | `clip_step` variant of PAQ: participant places a point on the P/E circumplex (SVG, no library); coordinates stored directly in the existing `iso_pleasant`/`iso_eventful` columns; report shows direct points vs. item-projected ratings |
| 6 | Tests + docs | 2.0 | Full `pytest` suite green; README/ARCHITECTURE/FEATURES updated |

### Week 2 (Mon 7 Dec – Sun 13 Dec), 10 h

| # | Task | h | Deliverable |
|---|------|---|-------------|
| 7 | File-based module texts, phase 1 (item 5) | 2.5 | `scripts/export_module_texts.py` (texts.json + DB overrides → `modules/<id>/texts/<lang>.json`); loader reads files first, DB overrides on top; pilot with `core` + `paq` (de/en) |
| 8 | Soundwalk module (item 7) | 4.0 | Locations instead of audio files (label, optional photo/pin), play-time check off, any clip-step modules (PAQ/PRSS/ROS/comment) rate the live environment, optional GPS stamp, session source = real/field; admin + report + CSV |
| 9 | First SATP language pilot (item 8), e.g. Italian | 1.0 | One `texts/it.json` per module + PAQ terms + SATP adjusted angles from Aletta et al. (2024) Table 4; `study.languages` extended |
| 10 | Buffer: browser tests, deploy to the test site, regression check | 2.5 | `marcellolussana.net/PAQ-modular` updated; full suite green on desktop + phone profiles |

### Deferred to a follow-up block (AI-assisted estimates)

- Free survey builder (item 3): ~5–6 h — question types, generic renderer, `survey_answers` table, CSV export.
- Remaining SATP languages (item 8): ~1 h per language once item 7 is done.
- Volume calibration decision: literature + one experiment, ~3 h (non-coding part is judgment, not AI-bound).
- Validation study (replication of a published ISD/SATP study): design + analysis, ~8–10 h.

Swap rule: if the survey builder is more urgent than the soundwalk, replace task 8 with it
(~5–6 h) and move the soundwalk to the deferred list.

## Scientific contribution (framing from the notes)

The tool's contribution is a **modular, standards-grounded, self-hosted platform for soundscape
data collection**: standardized rating modules (PAQ per ISO/TS 12913-2 Method A with ISO/TS
12913-3 coordinates, PRSS-SF, ROS), qualitative modules (RGT, interview, free text), in-situ
soundwalk mode, ISO-compliant reporting metadata (source of the judgment, participant
classification per Annex A), shareable file-based module definitions in many validated languages,
and built-in data-quality controls (play-time verification, attention checks, plausibility flags) —
with a validation study (replication of a published ISD study) to support the publication.
