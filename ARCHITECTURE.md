# Modular soundscape survey tool – architecture (branch `modular-tool`)

Status: two modules run on a small platform layer: the PAQ rating study and the repertory grid (RGT) elicitation, ported from
the standalone `rtg_create_labels` site. A link can run both, one after the other (see "Modules in a group").

## Layers

| Layer | Where | Task |
|---|---|---|
| Platform | `private/lib/platform.php`, `adminauth.php`, `admin.php`, `public/admin.php` | module manifests, settings stored in the database, texts, audio helpers, admin area |
| Module | `private/modules/<id>/module.json` (+ code) | declares name, status, content types and the settings it needs |
| Report | `public/report.php`, `private/lib/report.php` | analysis and CSV export (same login as the admin area) |

## Settings

`config.ini` stays the starting point. Settings declared in a module manifest can be changed in the admin area
(Settings tab); they are written to the table `settings` (key, JSON value). Precedence:

    [group.NAME] in config.ini  >  group settings (admin, Groups tab)  >  study-wide settings (admin)  >  config.ini

Not editable online (by design): database access, file paths, the admin password. Values are validated before
they are saved; an invalid combination found at runtime is ignored and logged, so a bad value cannot stop the site.
Only values that differ from `config.ini` are stored; setting a value back to the `config.ini` value removes the override.

## Modules

`module.json` fields: `id`, `name`, `description`, `status` (`ready` or `planned`), `default_enabled`, `order`,
`content` (what the admin can edit: `clips`, `terms`, `texts`) and `settings` (key, type, label, help, group,
min/max/options). Types: bool, int, float, string, enum, enum_multi, angles. The admin form is generated from these
definitions, so a new module adds settings without admin code. Switching a module off (Modules tab) makes the API
answer 503 and the participant page shows a notice. Only `ready` modules can be switched on.

## Content stored in the database

| Table | Content | Seeded from |
|---|---|---|
| `clips` | registered recordings (id, file name, internal label) | `private/data/clips.csv`, only while the table is empty |
| `clip_use` | which module offers which clip (clip_id, module_id); one column per module in the Clips tab | databases from before: all clips (or the active ones) go to PAQ once |
| `paq_terms` | PAQ terms per language, verified flag, source | `private/data/paq_terms.csv`, only while empty |
| `text_overrides` | interface texts that differ from `public/static/texts.json` | – |
| `settings` | see above | – |

The Clips tab lists the files in `public/audio/` with a tick per module. Files are uploaded there (.flac, .wav; magic bytes checked, file names sanitised, tags before FLAC data removed) or copied to the folder by hand. Unticking a clip never deletes data: rated clips stay in the report.
`setup.php --reset-data` deletes only participant data.

## Admin area

`admin.php` has the tabs Overview, Settings, Modules, Clips, PAQ terms, Texts and Report (the report page shown inside the admin). The login is
shared with `report.php` (one password, `setup.php --set-token`). Every change is a POST with a CSRF token.

## Participant interface

`static/texts.json` holds all texts (de/en); the configuration sent to the browser carries the changed ones.
(`i18n.js` was removed.)

## Groups with their own configuration

Each group (access code = invitation link) can differ from the study in four respects (admin area, tab Groups > Configure):

| What | Stored in | Rule |
|---|---|---|
| Modules | `group_settings` (`modules.enabled`) | own list, or the study-wide list |
| Settings | `group_settings` | only values that differ from the study-wide settings; settings marked `"per_group": false` in a manifest (config version, code requirement, site URL) are study-wide only |
| Recordings | `group_clips` (group, module, clip) | own selection per module, or the study-wide selection (`clip_use`) |
| Texts | `group_texts` | only texts that differ from the study-wide texts |

The API takes the group from the code in the link (or the participant's code) and applies the group layer after the study layer. Two groups can therefore run
the same module with different recordings, texts and settings, or different modules, in parallel. Each session stores the configuration it ran with.
Deleting a group deletes its configuration; renaming keeps it (the key is the code). PAQ terms and the clip registry stay study-wide.
## Modules in a group

A link (group) runs **all its enabled modules one after the other**, in the order saved for the group (position numbers on the Modules page, stored as the order of the list `modules.enabled`; without a saved list the manifest `order` applies: PAQ, then RGT). Consent, the questions about the person,
the listening situation and the volume page come once, at the start. When a module is finished the browser shows "Part 2 of 2" and starts the next module with the
configuration of that module (`api.php?r=config&module=rgt`); the next session is created at that moment, so a reload continues in the new part.

- **Linking**: the sessions of one person share `person_id` (= `participant_id` of the first session) in `participants` and `rgt_participants`; the CSV exports contain it.
  The demographic and listening answers are stored in both sessions.
- **Participant identifier** (`external_id`): the participant's own identifier, separate from `person_id`. Mode per group: `interface.participant_id` = `off` | `ask` | `url`.
  `external_id()` in `public/api.php` validates it (`^[A-Za-z0-9._-]{1,40}$`, required when the mode is not `off`, ignored when it is `off`); a later module copies it from the
  first session instead of trusting the request. Interviewer sessions (RGT) never carry one. The page is `showIdentifier()` in `static/app.js`.
- **Code uses**: one person counts once against a group's maximum, however many modules they do. A later module may only start if the earlier session is finished and has
  the same group code (`follow_up_person()` in `public/api.php`); it is not counted again by the IP limit.
- **Routing**: `public/api.php` sends a request to the module of its session (`state` returns it); `config` takes `module=`, `POST session` takes `module` in the body.
- **Interviewer mode** (`&mode=interviewer`) applies to the repertory grid part; the password is checked at the welcome page (`interviewer_check`), so a wrong password is noticed before the PAQ part.
- Texts of a module can replace shared texts with the key `<module>_<key>` (e.g. `rgt_welcome_text`, `rgt_part_text`); they apply while that module runs.
- **Order**: the Modules page (study-wide) and Groups > Modules (per group) have a position number for each ticked module; smaller runs first. `platform_run_modules()` returns the block modules in that order.
- **Clip steps** (`"kind": "clip_step"` in `module.json`: `interview`, `prss`, `ros`): not blocks of their own but steps on the page of each PAQ clip; the player stays on the page.
  `platform_clip_steps()` gives the steps in the saved order, e.g. `["interview","paq","prss"]`; the browser shows one step after the other. With listening enforced only the (locked) rating is visible
  until the clip was heard; the other steps appear afterwards. **Nothing is saved until the last step is done**: the PAQ ratings, the scale answers and the language go in one `POST response`, so a reload
  never leaves a half-finished clip (the clip is shown again). The clip-step modules need the PAQ module (saving without it is refused).
  `GET next` returns `steps` and `scales` for each item; attention-check repeats get only the PAQ step.
  - *Interview*: `POST interview` logs `shown` / `done` in `interview_steps`; the ratings CSV has `interview_s` (first shown to last done).
  - *Rating scales* (`prss`, `ros`) are defined by the manifest key `scale` (`points`, `items`, `subscales`, `total`); texts `<id>_instr`, `<id>_low`, `<id>_high`, `<id>_item_<n>` (de/en, editable under Texts).
    The answers go to `scale_answers` (one row per item); the ratings CSV gets one column per item, per subscale and for the total (mean of the items, empty if not answered).
    A further scale of this kind needs only a manifest and texts.
  - Not built: other clip-based modules (grid rating stage), a plain interview page between blocks, different clips for different methods.
- **Test groups** (column `test` of access_codes.csv): the "play to the end" rule is switched off for PAQ and RGT, and a bar "TEST GROUP" is shown. Other groups still enforce it.

## Repertory grid module

- **Recordings**: the clips ticked in the column RGT of Clips (or the group's own clips). At least 3; files that are missing are never offered.
- **Triads**: a minimal set of triads in which every pair of recordings occurs at least once (`private/data/triad_sets.json` for 3 to 24 recordings,
  made by `scripts/make_triad_sets_json.py`; more recordings use a greedy, not minimal, cover). Each participant gets a random assignment of the recordings
  to the design, random triad order and random positions A/B/C (switchable). `rgt.max_triads` cuts the list.
- **Task**: listen to all three (checked on the server from the play events), choose the two most alike, write the similarity pole and the contrast pole.
  The button "I cannot think of a new difference" appears after `rgt.no_difference_delay_s`. Optional thinking prompts ("Need an idea?"); the numbers of the prompts
  that were opened are saved with the answer.
- **Stopping rule**: after each answer the server stops the session on `max_triads`, on `time_limit_min` (from the first triad) or on saturation
  (at least `min_triads` answered and `consecutive_not_new` triads in a row without a new construct; "no difference" counts as not new if configured).
- **Repetition check**: the new poles are compared with the participant's earlier constructs, in both orientations. `similarity_backend = "embedding"`:
  the browser embeds the poles with a multilingual MiniLM model that is served from the same web space (no text goes to a third party) and sends the vectors;
  cosine similarity is compared with `threshold_embedding`. If the model is not available within `embedding_wait_s`, or the backend is `text`, the server uses text
  similarity (`threshold_text`). The backend used is stored with every construct.
- **Interviewer mode**: link with `&mode=interviewer`, protected by the admin password (header `X-Interviewer-Token`). After every answer the interviewer sees the
  answer and follow-up questions, but not the automatic judgement, and records whether the construct is new (or the same as an earlier one), revised poles and a note.
- **Tables**: `rgt_participants`, `rgt_triads`, `rgt_constructs`, `rgt_responses`, `rgt_judgements`, `rgt_play_events` (created by `php private/setup.php`).
- **Report**: admin > Report > Repertory grid (`report.php?module=rgt`): participation, sessions with flags, constructs per session, CSV downloads
  `rgt_constructs` and `rgt_participants`.
- **Not ported** from the standalone site: headphone check, practice triad, rating stage (rating the constructs on the recordings).

## Groups (codes)

Group codes are in `private/access_codes.csv` (code, max_uses, valid_until, note, test). The report page creates, edits and deletes them. A group
flagged `test` is left out of the results unless "include test groups" is ticked. A group with sessions cannot be deleted (it would lose its name).

## Tests

`pytest tests/` runs everything without a server set-up: `test_api.py` (API, access codes, checks, report), `test_admin.py` (admin area), `test_rgt.py` (repertory grid API,
report, deleting a group), `test_interview.py` / `test_interview_browser.py` (interview step and module order), `test_rgt_browser.py` (grid sessions in Chromium; the embedding test runs only if `python3 scripts/fetch_assets.py` was run), `test_browser.py`
(a simulated participant in headless Chromium: desktop, Pixel 5 and iPhone 13 profiles, English and German; needs `pip install playwright && playwright install chromium`).
Also: `test_participant_id.py` / `test_participant_id_browser.py` (identifier: API, validation, later modules, reports, CSV; whole questionnaire for "url" and "ask"),
`test_sql_injection.py` (payloads against every route and admin form, stored text, CSV formulas), `test_security_headers.py`, `test_input_validation.py` (4 expected failures that document
known bugs in unused helpers), `test_sequence*.py` (PAQ then RGT). `test_live_survey.py` fills in a survey on a real site from a full link (`--live-url`, `--live-headed`, `--live-timeout`; options in
`conftest.py`); it is skipped without `--live-url`. The suite takes about 3 minutes with the browser tests.

## Security

- **Headers**: `paq_security_headers($isApi, $isAdmin, $allowSameOriginFrame)` in `private/lib/security.php`. The report page may be framed by the admin area (same origin), so it sends `SAMEORIGIN` and `frame-ancestors 'self'`;
  API and admin send `DENY` / `'none'`. The CSP still allows inline scripts, so it does not stop an injected inline script.
- **SQL**: values are bound parameters. The remaining interpolations (table names from fixed arrays, generated `?` lists, fixed column constants, `PDO::quote()` on normalised codes or module ids) are listed in
  SECURITY_REVIEW.md; `scripts/sqlscan.py` finds them again after code changes, `test_sql_injection.py` tests the routes. The tests run on SQLite, not MySQL.
- **CSV**: `paq_csv_safe()` in `private/lib/report.php` puts an apostrophe before text that starts with `= + - @` (tab, CR); numbers are untouched.
- **Participant identifiers** are restricted to letters, digits and `. _ -`, so they cannot carry free text.
- **Unused code**: most helpers in `private/lib/security.php` (`paq_sanitize_*`, `paq_get_*`, `paq_post_*`, `paq_escape_*`, ...) are not called anywhere. They protect nothing; see SECURITY_REVIEW.md.

## Not done yet / open decisions

1. **RGT module**: elicitation is ported (see above). Open: the rating stage (rating the constructs on the recordings).
2. **Per-group settings** (`[group.NAME]`) are still edited in `config.ini`; the admin shows only the study-wide values.
3. **Group codes** are still `private/access_codes.csv` (the report page creates them); moving them to the database would allow editing in the admin.
4. **Several studies on one installation** (separate databases/settings per study) is not planned yet; today one installation = one study.
5. Language list is limited to de/en in the manifest; a new language needs texts and PAQ terms.
6. The admin area writes to the web folder (audio). Check write permissions of `public/audio/` on the server.
7. Open points of the PAQ study itself (verified German terms, scale direction, thresholds, consent text, ethics review) are in README.md.
