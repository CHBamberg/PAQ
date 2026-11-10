# Security review – PAQ application

Date of this revision: 2026-11-10. This replaces the first version of 2026-11-09, which contained claims that were not backed by tests
("verified free of SQL injection", a score of 7/10 → 9/10, an "input validation layer"). Every statement below says how it was checked.
What was not checked is listed explicitly under "Limits".

## 1. SQL injection

### Method

1. **Static audit.** A script (`scripts/sqlscan.py`, see below) lists every `->query()`, `->exec()` and `->prepare()` call in all `.php` files
   and flags the calls whose SQL text is not a plain string literal (variable, concatenation, function call, interpolation).
   Result: 148 SQL calls, 44 of them built from more than a literal. Each of the 44 was traced by hand to the source of the inserted part.
2. **Dynamic tests** (`tests/test_sql_injection.py`, 71 tests). Twelve classic payloads (quote breaking, `OR 1=1`, stacked `DROP TABLE` / `DELETE`,
   `UNION SELECT`, backslash and `#` comment variants, URL-encoded and look-alike quote characters, a sub-select concatenation) are sent to
   - every GET parameter and every JSON field of the participant API (`config`, `access`, `session`, `state`, `next`, `play`, `response`, `interview`),
   - every field of the repertory-grid routes,
   - the report and CSV-download parameters,
   - the admin forms (add/edit/delete group, group modules, group settings and texts, modules, settings, texts, clips, terms) and admin GET parameters.

   The tests check that (a) no request ends in HTTP 500 or shows database error text, (b) an identifier with a payload appended
   (`<real participant id>' OR '1'='1`) is treated as unknown and does not open the real session, (c) a payload is not accepted as a group code,
   (d) after each test no table has disappeared and no table with participant data (`participants`, `presentations`, `ratings`, `clips`,
   `rgt_participants`) has lost rows, (e) free text with a payload is stored literally and the report, the CSV downloads and the admin pages
   still work afterwards (second-order injection), (f) deleting a group with its sessions removes only the sessions of that group.
3. **Check that the tests can fail.** In a copy, the `participant()` function in `public/api.php` was changed to build its SQL by string
   concatenation. 11 of the tests failed. With the original code they all pass (full suite: 165 passed, 1 skipped, 4 expected failures that document known bugs). (This is a sanity check of the tests, not a part of the application.)

### Result

- No place was found where a request value reaches SQL text without a bound parameter or one of the safe forms below.
- The 44 non-literal SQL strings fall into these groups:
  - table names from hard-coded arrays (e.g. `['participants', 'rgt_participants']`);
  - lists of `?` placeholders generated from the number of values (`IN (?,?,?)`), the values are bound;
  - column names from fixed constants (`PAQ_KEYS`, the manifest-defined scale items after a check against the manifest);
  - `PDO::quote()` on values that are first reduced to letters and digits (`paq_normalise_code`) or that are module IDs from the module manifests
    on disk (not from a request). These are in group deletion and group-based filters.
- The dynamic tests found no injection and no server error.

### Limits

- The tests run on **SQLite**. The production database is MySQL/MariaDB. Binding is done by PDO in both cases, but a few details differ
  (quote escaping, `FOR UPDATE`, the `PDO::quote()` calls). No test against MySQL was run. A run of the same test file against a MySQL test
  database would close this gap; it needs a second database in the test setup.
- The tests show that these payloads and these routes are not exploitable; they do not prove that no other input can be. The static audit
  covers the other direction (all SQL call sites), but it is a heuristic scan plus manual reading, not a formal proof.
- Raw SQL that depends on the **content of the database** (for example group codes that were stored in an older version without normalisation)
  is only safe because `PDO::quote()` is used for them. If the project later wants zero `quote()` calls, they can be changed to bound parameters;
  this is a consistency improvement, not a known hole.

## 2. Other findings from this review

### Fixed in this branch
- **Security headers** (`private/lib/security.php`, `paq_security_headers()`): the first version sent `X-Frame-Options: DENY` on the report page, which
  broke the report tab in the admin area (it is shown in an iframe), and its CSP said something different from `X-Frame-Options`. The report now
  sends `SAMEORIGIN` / `frame-ancestors 'self'`, the API and admin pages `DENY` / `'none'`. `X-XSS-Protection` is not sent (deprecated).
  Tested in `tests/test_security_headers.py` (header values for api/admin/report, consistency of the two framing rules, a browser test that the
  report really loads in the iframe).
- **CSV formula injection** (found while testing the stored-text path): free text from participants (headphone model, other first language,
  repertory-grid poles, …) was written to the CSV downloads unchanged. A value such as `=HYPERLINK(...)` would be executed as a formula when a
  researcher opens the file in Excel or LibreOffice. `paq_csv_safe()` in `private/lib/report.php` now puts an apostrophe in front of text values that
  start with `=`, `+`, `-`, `@`, tab or carriage return. Real numbers are untouched. Tests: `test_csv_exports_neutralise_spreadsheet_formulas` and
  `test_csv_safe_helper_leaves_numbers_and_normal_text_alone`. (Not covered: the group-code export in `core.php` and the database backup in
  `backup.php`; the first contains only codes and an admin-written note, the second is meant for restoring, not for spreadsheets.)

### Added later: participant identifier
- The optional participant identifier (`interface.participant_id`, off by default) is a new input from the participant. The server accepts only
  `^[A-Za-z0-9._-]{1,40}$`, ignores any value when the mode is `off`, and stores it with a bound parameter. A payload is answered with HTTP 400 and
  never reaches the database (`test_participant_identifier_field` in `tests/test_sql_injection.py`; `tests/test_participant_id.py` for the rules).
  A later module takes the identifier from the first session and not from the request. The identifier makes data pseudonymous, not anonymous (consent text).

### Corrections to statements in the first version
- **"Input validation layer ✅"** – the helper functions in `security.php` (`paq_sanitize_*`, `paq_get_*`, `paq_post_*`, `paq_get_json_input`,
  `paq_validate_path`, `paq_escape_*`, `paq_random_token`) are **not called anywhere** in the application. They are untested library code, not a
  layer that protects anything. Four of them have known bugs, documented as `xfail(strict=True)` tests in `tests/test_input_validation.py`.
  Recommendation: either wire in the ones that are needed or delete the file's unused part. Input handling in the application is done
  where the values are read (casts, whitelists, normalisation of codes).
- **"Rate limiting should be implemented"** – there is a limit on new sessions per IP address and hour (`access.max_sessions_per_ip_hour`, answer
  429 `too_many_sessions`), for both the questionnaire and the repertory-grid API. There is no general rate limit for other routes.
  Admin login failures wait 2 seconds (`sleep(2)`) per attempt, which slows guessing but does not lock out.
- **CSP** – it limits where a page may load from and send data to. Inline scripts and styles are still allowed, so the CSP does **not** stop an
  injected inline script. It is a second line of defence, not an XSS fix.

### Seen while reading the code (not changed, not tested in depth)
- Admin: password stored as `password_hash`, checked with `password_verify`; CSRF token compared with `hash_equals`; session cookie is
  `HttpOnly` and `SameSite=Strict` (`Secure` when served over HTTPS).
- Audio upload (`platform_store_audio`): only `.flac`/`.wav` names after cleaning, header bytes checked (`fLaC`, `RIFF…WAVE`), no overwrite of existing
  files, readable audio header required. There is no explicit size limit in the application; it depends on the PHP and web-server settings
  (`upload_max_filesize`, `post_max_size`).
- Output escaping in the admin pages uses a helper (`adm_h`); this was not audited place by place. XSS was **not** tested systematically.

## 3. Open items

1. Decide about the unused helpers in security.php (see above). The PSR-4/Composer files from the first version were removed because nothing uses them.
2. Optional: run `tests/test_sql_injection.py` against MySQL/MariaDB.
3. Check on the real server which headers actually arrive: `curl -I https://…/PAQ/api.php?r=config`, the admin page and `report.php`. Apache directives
   (`Header always set`) can override or duplicate headers set by PHP. The participant pages are static files; only the `.htaccess` headers apply to them.
4. Add HSTS at the web-server level if the whole site is served over HTTPS only.
5. A systematic XSS test (payloads in every free-text field, then rendering in the admin pages and the report) has not been done.
6. Make the upload size limits explicit (PHP/Apache settings or a check in the application).

## 4. How to repeat the checks

```
python3 -m pytest tests/test_sql_injection.py tests/test_security_headers.py tests/test_input_validation.py
python3 scripts/sqlscan.py .          # list of SQL calls whose text is not a plain literal
```

No security score is given. The checks above support the statements in this document; they do not support a number.
