# PAQ online rating study

An online tool for rating sound recordings on the eight **perceived affective quality (PAQ)** attributes of
ISO/TS 12913-2, Method A (pleasant, vibrant, eventful, chaotic, annoying, monotonous, uneventful, calm).
Participants listen to each recording in the browser and rate it on a 5-point agreement scale.
Live address: <https://marcellolussana.net/paq/>

It is a from-scratch tool with the same set-up as the repertory grid study site (`rtg_create_labels`):
plain PHP + one JSON API, MySQL (SQLite for local tests), static HTML and vanilla JavaScript, no build step.
Installation on the server: see [INSTALL.md](INSTALL.md).

> **Status: test version.** Before real data collection, read "Open points" below.

## What participants do

consent → demographics → listening situation → set the volume (the first 15 s of a random study clip, looped)
→ instructions → rate each recording (play to the end, then eight rows on a 5-point scale) → end page with credits.

- German and English, switchable at any time.
- A recording must be played to the end before it can be rated. The server checks that the "ended" event came
  at least `min_play_fraction` of the clip length after the first "play".
- Attention check: one or more recordings are repeated later in the session (`[attention]`).
- Playback pauses when the tab is hidden or the window loses focus (switchable).
- A session can be resumed after a reload (browser `localStorage`).
- **Anonymous by default, optional identifier.** Setting `interface.participant_id` (per group; Settings page or `[interface]`):
  `off` (default: nothing is asked, anything a browser sends is ignored), `ask` (page "Your identifier" after the consent page) or
  `url` (taken from the link, e.g. `?pid=ABC123`; the parameter name is `interface.participant_id_param`, e.g. `PROLIFIC_PID`;
  shown on the consent page, asked for if missing or invalid). The identifier is required in these modes and may contain
  letters, digits, `.`, `_` and `-` (up to 40), so it cannot hold a free-text name. It is stored in `external_id`
  (`participants`, `rgt_participants`; run `php private/setup.php` once to add the column) and is a column in the CSV exports.
  An identifier you can link to a person makes the data pseudonymous, not anonymous: say so in the consent text of those groups.
  Not done: warning about the same identifier used twice (compare the `external_id` column in the participants CSV).

## Groups and invitation links

Like the rgt site, participants are organised in **groups**. Every link carries a group code:
`https://marcellolussana.net/paq/?c=K7M2QX9P` (optionally `&lang=en`).

- Codes are in `private/access_codes.csv` (not in git): `code, max_uses, valid_until, note`. The **note is the group name**.
- Create one on the server: `php private/setup.php --add-code "Seminar WS26" 40 2026-12-31`
  or in the admin report (form under the group table).
- Per-group settings: a `[group.NAME]` section in `private/config.ini` (allowed keys are listed there).
  The group `test` is left out of the results unless "include the test group" is ticked.
- Each session stores its code; results and exports have a `group` column; the report shows results per group.

## Admin report and data

- `https://marcellolussana.net/paq/report.php`, password set with `php private/setup.php --set-token`
  (only a hash is stored; session cookie, CSRF token on the form, 2 h login).
- Shows participation per group, demographics, plausibility checks, results per group (circumplex plot,
  ISOPleasant/ISOEventful per clip, item means, answer distributions) and CSV downloads.
- If the study uses participant identifiers (`interface.participant_id`, see above), the session tables of the PAQ and
  RGT reports have an **ID** column (it is left out when no session has an identifier), and the CSV downloads have an `external_id` column.
  `scripts/export.py` writes `external_id` into `participants.csv`; `ratings_long.csv` has no such column (join on `participant_id`).
- Backup: `php private/backup.php` writes CSV dumps; `python scripts/export.py <dump>` creates `ratings_long.csv`
  and `participants.csv` for analysis. `php private/report.php ratings|participants|summary` works on the server.
- Plausibility checks only **mark** sessions; nothing is excluded automatically. Manual exclusion:
  `php private/setup.php --exclude P-xxxx "reason"`.

## Rating coding and ISO coordinates

Stored values: **1 = strongly disagree … 5 = strongly agree**. ISOPleasant and ISOEventful follow ISO/TS 12913-3:

```
P = ((pleasant − annoying) + cos45·(calm − chaotic) + cos45·(vibrant − monotonous)) / (4 + √32)
E = ((eventful − uneventful) + cos45·(chaotic − calm) + cos45·(vibrant − monotonous)) / (4 + √32)
```

Both lie between −1 and +1. For other angles (`[iso_angles]`, per language) the scaling factor is recomputed from the angles.
Analysis in Python: [Soundscapy](https://github.com/MitchellAcoustics/Soundscapy) takes the eight columns of `ratings_long.csv`.

## Repository layout

```
public/    web files (copied to httpdocs/paq by deploy.sh): index.html, api.php, report.php, static/, audio/ (not in git)
private/   configuration, PHP libraries, schema, credentials, exports. Never web-accessible, credentials not in git
  config.ini            all study settings (versioned; a copy is stored with every session)
  data/clips.csv        clips of the study (clip_id, filename, label)
  data/paq_terms.csv    wording of the eight items per language, with a "verified" flag
scripts/   Python helpers: clip list, placeholder audio, upload to the server, export; sqlscan.py (lists SQL calls built from more than a plain string)
tests/     pytest end-to-end tests (PHP built-in server + temporary SQLite database)
hooks/     git post-merge hook for deployment; deploy.sh
```

Local test: copy `private/config.local.ini` (git-ignored) with `[server] db_driver = "sqlite"`, run
`python scripts/make_placeholder_audio.py`, `php private/setup.php`,
`php -S 127.0.0.1:8000 -t public`. Automated tests: `pip install -r scripts/requirements.txt && pytest tests/`.

## Open points before real data collection

1. **German item wording.** `private/data/paq_terms.csv` now holds the set recommended by Moshona, Lepa and Fiebig
   (2023, *Applied Acoustics* 207, 109338; optimisation strategy 1, maximised circumplexity): ereignisreich, lebendig,
   angenehm, ruhig, ereignisarm, eintönig, lästig, hektisch. It differs from the DIN ISO/TS 12913-2 wording in two items
   (lebendig for "vibrant", hektisch for "chaotic"). If the German data are to be compared directly with English ISO scores,
   the authors recommend their strategy 2 set instead (abwechslungsreich for "vibrant", störend for "annoying"; strictly
   invariant to the English scale). The SATP translation (Aletta et al., 2024) is a further published option; check
   which one fits your study. Existing databases keep the old terms: edit them in the admin tab "PAQ terms".
2. **Scale direction.** The SATP paper describes the ISO scale as printed from "strongly agree (1)" to "strongly disagree (5)".
   This tool stores agreement as 5 = strongly agree. If your analysis tool expects the other direction, the ISO coordinates
   change sign. Check against the ISO text and Soundscapy before analysing, and recode in `scripts/export.py` if needed.
3. **Question stem and scale labels** are adapted to listening to recordings online ("To what extent do you agree that the
   sound environment you just heard was …?"). Compare with ISO/TS 12913-2, Annex on Method A, and with the SATP wording.
4. **Adjusted angles.** `[iso_angles]` currently uses the ISO angles for both languages. SATP recommends language-specific
   angles; enter them after checking the paper.
5. **No headphone check.** The study asks what the participant listens with (headphones/loudspeakers, surroundings),
   but does not test it.
6. **Values marked TEST** in `config.ini` (clip duration 30 s, repeat tolerance, play fraction) were not derived from your recordings.
7. **Recordings and credits.** Replace the placeholder text in `public/credits.html` (shown on the end page; switch it off with `[interface] show_credits = false`) and fill `private/data/clips.csv`.
   Put the clips (`.flac` or `.wav`) in `public/audio/` and run `python scripts/make_clips_csv.py`: it writes
   `clips.csv` and seeds the database (afterwards use the admin area). All files in `public/audio/` are study clips. FLAC: `ffmpeg -i in.wav -map_metadata -1 out.flac`.
8. **Data protection and ethics.** The consent text is a placeholder. Get the ethics review and data-protection wording
   (including how long IP hashes and sessions are kept) approved before collecting data.
9. The rating of repeated recordings and several ratings per participant are not independent: use mixed models for inference.

## Licence

See [LICENSE](LICENSE).


## Modular version (branch `modular-tool`)

Settings, modules, recordings, PAQ terms and texts can be edited online at `admin.php` (same password as `report.php`). See ARCHITECTURE.md.

Tests: install PHP 8.1+ (macOS: `brew install php`), then `pip install pytest playwright && playwright install chromium`, then `pytest tests/`. Without PHP the tests are skipped. The browser test plays the questionnaire from start to end on desktop and phone profiles (see ARCHITECTURE.md).
The repertory grid has its own tests: `pytest tests/test_rgt.py tests/test_rgt_browser.py` (interview: `tests/test_interview.py tests/test_interview_browser.py`) (API, report, interviewer mode; a full session in Chromium). One test checks the embedding model in the browser and is skipped unless the model files are in `public/` (`python3 scripts/fetch_assets.py`, about 160 MB, gitignored). The whole suite takes about 3 minutes.
Security tests: `tests/test_sql_injection.py` (injection payloads against every route, see SECURITY_REVIEW.md), `tests/test_security_headers.py`, `tests/test_input_validation.py` (4 `xfail` tests document known bugs in helper functions that nothing calls).
Participant identifier: `tests/test_participant_id.py` (API, reports, CSV) and `tests/test_participant_id_browser.py` (whole questionnaire with an ID from the link and a typed ID).

Filling in a survey on a **real site** (for example to try a new group): `pytest tests/test_live_survey.py -s --live-url "https://example.org/PAQ-modular/?c=TESTGROUPCODE&pid=01"`
(quote the address; `--live-headed` shows the browser, `--live-timeout N` allows N seconds per recording). It plays the whole survey with invented
answers, up to the end page, and checks nothing in the backend. It creates a real finished session, so use the code of a test group. The repertory grid part is not filled in.
Without `--live-url` the test is skipped.

## Security

Security headers come from `paq_security_headers()` (`private/lib/security.php`) for `api.php`, `admin.php` and `report.php`; the participant pages are static files, so
only the `.htaccess` headers apply to them. All SQL values are bound parameters (the few exceptions are listed and checked in SECURITY_REVIEW.md), CSV exports
neutralise text that a spreadsheet would run as a formula, and the admin area uses a CSRF token and a hashed password. **SECURITY_REVIEW.md** describes how this was checked, what was
not checked, and the open items; it makes no claim beyond that.

### Order of the modules and the interview

Under Modules (whole study) and Groups > Modules (per group) every ticked module has a position number; smaller numbers run first. The cards can be dragged (or moved with the arrows) and the numbers follow. The **Interview** module is a step on the page of each PAQ clip:
the participant sees the sentence "Now please take part in the interview with the researcher…" and a button; the player stays on the page. If the interview has a smaller position than the PAQ, the rating
appears after the click; if it has a larger one, the interview follows the rating. The text can be edited under Texts (`interview_text`, `interview_button`). The ratings CSV has the column `interview_s`.
Two rating scales work the same way on the clip page: **PRSS-SF** (5 items, 7-point scale, after Uebel et al., 2021; Fascination = items 1 and 5, Being-Away = 2, Compatibility = 3, Extent = 4, total = mean of all five)
and **ROS** (6 items, 7-point scale; Relaxation and Calmness = items 1, 3, 6, Attention Restoration = 2, Clearing One's Thoughts = 4 and 5, total = mean of all six). The scoring categories are not shown to participants;
the ratings CSV has the items and the scores (`prss_fascination`, `prss_total`, `ros_total`, …). The German wording of both scales is my own translation and not validated: check it under Texts (keys `prss_*`, `ros_*`) before use.
The steps run in the order of the position numbers; the answers of all steps of a clip are saved together when the last step is done.
After updating run `php private/setup.php` once (new tables `interview_steps` and `scale_answers`). Details: ARCHITECTURE.md.

### Repertory grid module

The repertory grid (triadic elicitation of constructs, interviewer mode, repetition check) is a second module. Tick it for a group under Groups > Modules;
if PAQ and the grid are both ticked, participants do them one after the other (PAQ first). For the repetition check with the embedding model, download the model files once with `python3 scripts/fetch_assets.py --out <web folder>`
(about 160 MB; not in git). Without them the check compares the text. Details: ARCHITECTURE.md.

**Settings to decide before real data collection (repertory grid).** The values in `[rgt]` marked TEST were copied from the standalone site and are not validated:
`threshold_embedding` and `threshold_text` (similarity at or above which a construct counts as a repetition; higher = fewer repetitions flagged, longer sessions),
`min_triads` (no saturation stop before this many triads), `consecutive_not_new` (stop after this many triads in a row without a new construct) and
`time_limit_min` (minutes from the first triad; match the duration told to participants). Calibrate with a pilot in interviewer mode: compare `auto_is_new`
with the interviewer's `judged_new` and the `similarity_score` in the constructs CSV, then raise the threshold if too many different constructs are flagged as
repetitions, lower it if repetitions are missed. Change the values in admin > Settings (per group in admin > Groups).
