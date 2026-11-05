# Modular soundscape survey tool – architecture (branch `modular-tool`)

Status: first milestone. The PAQ study runs as the first module on a small platform layer; the RGT module is
registered as a placeholder and still has to be ported from its own repository.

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
Only the PAQ module can run today; a group with several modules will run them one after another once a second module exists (not built).

## Groups (codes)

Group codes are in `private/access_codes.csv` (code, max_uses, valid_until, note, test). The report page creates, edits and deletes them. A group
flagged `test` is left out of the results unless "include test groups" is ticked. A group with sessions cannot be deleted (it would lose its name).

## Tests

`pytest tests/` runs everything without a server set-up: `test_api.py` (API, access codes, checks, report), `test_admin.py` (admin area), `test_browser.py`
(a simulated participant in headless Chromium: desktop, Pixel 5 and iPhone 13 profiles, English and German; needs `pip install playwright && playwright install chromium`).

## Not done yet / open decisions

1. **RGT module**: port from the RGT repository (items, elicitation, grid), with its own manifest, tables and report part.
2. **Per-group settings** (`[group.NAME]`) are still edited in `config.ini`; the admin shows only the study-wide values.
3. **Group codes** are still `private/access_codes.csv` (the report page creates them); moving them to the database would allow editing in the admin.
4. **Several studies on one installation** (separate databases/settings per study) is not planned yet; today one installation = one study.
5. Language list is limited to de/en in the manifest; a new language needs texts and PAQ terms.
6. The admin area writes to the web folder (audio). Check write permissions of `public/audio/` on the server.
7. Open points of the PAQ study itself (verified German terms, scale direction, thresholds, consent text, ethics review) are in README.md.
