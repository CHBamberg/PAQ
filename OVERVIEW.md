# PAQ Online Survey Tool — Feature Overview for Soundscape Research

A self-hosted, browser-based tool for collecting soundscape assessments online. Participants listen to
sound recordings and rate them on the eight **Perceived Affective Quality (PAQ)** attributes of
**ISO/TS 12913-2, Method A**, optionally combined with restorativeness scales, a short interview, and a
**Repertory Grid Technique (RGT)** elicitation — all in one link.

- Live instance: <https://marcellolussana.net/paq/>
- Stack: plain PHP + one JSON API, MySQL (SQLite for local tests), static HTML and vanilla JavaScript, no build step
- Languages: German and English, switchable at any time
- Status: **test version** — see "Caveats before real data collection" below
- Details: [README.md](README.md), [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY_REVIEW.md](SECURITY_REVIEW.md)

---

## 1. Standards-based soundscape measurement (PAQ)

- All eight ISO/TS 12913-2 attributes: **pleasant, vibrant, eventful, chaotic, annoying, monotonous,
  uneventful, calm**, rated on a 5-point agreement scale (stored 1 = strongly disagree … 5 = strongly agree).
- Question stem adapted to online listening to recordings ("To what extent do you agree that the sound
  environment you just heard was …?").
- **ISOPleasant / ISOEventful** projection coordinates computed per ISO/TS 12913-3 (range −1 … +1), with
  configurable circumplex angles per language (`[iso_angles]`) — ready for language-specific adjusted
  angles as recommended by the SATP project (Aletta et al., 2024).
- Item wording per language is data-driven (`paq_terms.csv`) with a **verified flag**; the German set
  currently follows Moshona, Lepa & Fiebig (2023), with alternative published sets (DIN wording, SATP)
  documented and editable in the admin area.
- Item order randomisation: per participant, per clip, or fixed ISO order.
- Exports feed directly into **[Soundscapy](https://github.com/MitchellAcoustics/Soundscapy)** for
  circumplex analysis (the eight columns of `ratings_long.csv`).

## 2. Restorativeness scales as additional steps

Two validated short scales can run on the same clip page, before or after the PAQ rating:

- **PRSS-SF** (Perceived Restorativeness Soundscape Scale – Short Form; 5 items, 7-point, after
  Uebel et al., 2021): subscores Fascination, Being-Away, Compatibility, Extent, and total.
- **ROS** (Restoration Outcome Scale; 6 items, 7-point): subscores Relaxation/Calmness, Attention
  Restoration, Clearing One's Thoughts, and total.

Scoring is automatic; the ratings CSV contains one column per item, subscale and total. New scales of
this kind need only a module manifest and texts — no code changes. (German wording of both scales is
an unvalidated own translation and must be checked before use.)

## 3. Qualitative and mixed-methods modules

- **Interview step**: a timed step on each clip page prompting the participant to take part in a
  researcher-led interview; duration logged (`interview_s` in the CSV).
- **Repertory Grid module** (ported from the standalone RGT study site):
  - Triadic elicitation ("which two soundscapes are most alike, and different from the third?") with
    bipolar similarity/contrast poles.
  - Minimal triad designs covering **every pair of recordings** at least once (precomputed for 3–24
    clips), randomised clip mapping, triad order and A/B/C positions.
  - **Saturation-based stopping rules**: max triads, time limit, or *n* consecutive triads without a
    new construct (all configurable, to be calibrated in a pilot).
  - **Automatic repetition check** with a multilingual MiniLM embedding model running **in the
    browser** (no participant text leaves the server; cosine similarity threshold), with a text
    similarity fallback.
  - **Interviewer mode** (`&mode=interviewer`, password-protected): the researcher sees answers and
    follow-up questions, judges novelty independently of the automatic check, and can record revised
    poles and notes — supports calibrating the automatic judgement against human judgement.
  - Dedicated report: co-occurrence of clips in triads, odd-one-out frequencies, most frequent
    constructs, plausibility checks, CSV export.
- Modules run **one after another in a configurable order** (e.g. PAQ → RGT); sessions of one person
  are linked via `person_id` across modules, so quantitative ratings and qualitative constructs can be
  analysed together.

## 4. Controlled stimulus presentation

- Lossless audio (`.flac` / `.wav`), uploaded via the admin area (file type checked by magic bytes,
  metadata stripped) or placed on the server.
- **Volume-setting page**: the first seconds of a random study clip loop while the participant adjusts
  playback level.
- **Server-verified full playback**: a clip can only be rated after it was played to the end; the
  server checks that the "ended" event arrived at least `min_play_fraction` of the clip duration after
  the first "play" (server time — not spoofable by the client alone).
- Playback **pauses when the tab is hidden or the window loses focus** (switchable per group).
- Randomised clip order per participant; optional random subset of clips per participant
  (`clips_per_participant`); replay allowed.
- Listening-situation questionnaire: playback device (headphones/loudspeakers), surroundings, hearing.
  (No objective headphone check yet.)
- Session **resume after reload** via browser `localStorage`; nothing is saved for a clip until all its
  steps are complete, so a reload never leaves half-finished data.

## 5. Data quality controls

- **Attention checks**: one or more clips are repeated later in the session (minimum gap configurable);
  large rating differences flag the session in the report.
- **Plausibility checks** in the report: answer time vs. listening time, server-side listening time,
  browser/device string, too-fast sessions, missing demographics, generic or cross-session identical
  free-text labels (RGT).
- Checks only **mark** sessions — nothing is excluded automatically; manual exclusion with a logged
  reason (`setup.php --exclude`).
- **Bot/access protection**: invitation code required, per-IP hourly session limit (IPs stored only as
  salted hashes, for one hour), admin login throttling, CSRF tokens on all admin forms.
- **Test groups**: flagged groups are excluded from results by default and relax the playback rules,
  so piloting never contaminates the data.

## 6. Study management: groups and parallel conditions

- Participants are organised in **groups**, each with its own invitation link
  (`…/paq/?c=CODE&lang=en`), use limit and expiry date.
- Per group, four things can differ from the study-wide configuration: **enabled modules, settings,
  clip selection, and interface texts** — e.g. two conditions with different stimuli or wording running
  in parallel on one installation.
- Web **admin area** (password-protected): settings, modules and their order, clip registry with
  per-module assignment, PAQ terms, all interface texts (de/en), group management, embedded report.
- **Configuration versioning**: a copy of the active configuration is stored with every session, so
  later changes remain traceable; every export carries group and config-version columns.

## 7. Privacy and participant identifiers

- **Anonymous by default**: no identifier is asked for; anything a browser sends is ignored.
- Optional identifier modes per group: `ask` (participant types a code) or `url` (taken from the link,
  e.g. `?PROLIFIC_PID=…` for panel recruitment). Strictly validated (`[A-Za-z0-9._-]{1,40}`), stored as
  `external_id` and included in exports — making those groups **pseudonymous**, which the consent text
  must state.
- IP addresses only as salted hashes, kept for one hour (rate limiting).
- Self-hosted: audio, responses and the RGT embedding model all stay on the researcher's own server;
  no third-party services in the participant flow.
- Consent page included; **text is a placeholder** and ethics/data-protection approval is an open point.

## 8. Reporting, export and analysis

- Password-protected **report page**: participation per group, demographics, plausibility flags, and
  results per group — **circumplex plot**, ISOPleasant/ISOEventful per clip, item means, answer
  distributions; RGT analysis on a separate tab.
- **CSV exports** for analysis: `ratings_long.csv` (one row per clip × participant, eight PAQ items,
  ISO coordinates, scale items/subscores, listening times, interview duration, group, identifiers) and
  `participants.csv` (demographics, listening situation, device, flags). Spreadsheet-formula injection
  in free text is neutralised in exports.
- **Import** of sessions from another PAQ installation (its two report CSVs), with dry-run mode,
  duplicate protection and marking of imported sessions.
- Backup script (`private/backup.php`) plus a Python export helper (`scripts/export.py`).
- Analysis note: repeated clips and multiple ratings per participant are not independent — use mixed
  models for inference.

## 9. Reliability and openness

- Automated **end-to-end test suite** (pytest): API, admin, access codes, imports, security headers,
  SQL-injection payloads against every route, plus full simulated participant sessions in headless
  Chromium on desktop and phone profiles, in both languages.
- Documented **security review** with explicit methods and limits ([SECURITY_REVIEW.md](SECURITY_REVIEW.md)).
- No build step, no framework dependencies; deployable on ordinary PHP/MySQL web hosting; local
  testing with SQLite and the PHP built-in server.
- Open source (see [LICENSE](LICENSE)).

---

## Caveats before real data collection (be transparent about these)

1. **German PAQ wording**: choose between Moshona et al. (2023) strategy 1 (current), strategy 2
   (scale-invariant to English), DIN ISO wording, or SATP (Aletta et al., 2024); set the verified flag.
2. **Scale direction**: stored as 5 = strongly agree; the ISO printed scale runs the other way — check
   against Soundscapy/analysis tools and recode on export if needed (sign of ISO coordinates flips).
3. **Adjusted circumplex angles** per language (SATP) not yet entered; ISO angles used for both.
4. **No headphone check**; listening situation is self-report only.
5. Several thresholds are marked **TEST** (clip duration, play fraction, attention tolerance, RGT
   saturation/embedding thresholds) and need pilot calibration.
6. **Consent text, ethics review and data-protection wording** (incl. retention of IP hashes/sessions)
   are placeholders and must be approved.
7. RGT **rating stage** (rating elicited constructs on the recordings) and practice triad are not
   ported from the standalone site; one installation currently hosts one study.

## Key references

- ISO/TS 12913-2:2018 — Soundscape data collection and reporting requirements (Method A questionnaire).
- ISO/TS 12913-3:2019 — Data analysis (ISOPleasant/ISOEventful projection).
- Moshona, Lepa & Fiebig (2023). German PAQ attribute wording. *Applied Acoustics* 207, 109338.
- Aletta et al. (2024). SATP: soundscape attribute translation project. *Applied Acoustics* 224, 110109.
- Uebel et al. (2021). PRSS-SF: short form of the Perceived Restorativeness Soundscape Scale.
- Mitchell et al. — Soundscapy: Python toolbox for soundscape circumplex analysis.
