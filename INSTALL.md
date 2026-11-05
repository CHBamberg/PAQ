# Installation on the netcup webspace

Target: `https://marcellolussana.net/paq/`. Requirements: Apache with `.htaccess`, PHP 8.1+ (8.3 recommended) with
`pdo_mysql` and `mbstring`, MySQL 8.4. The repository is cloned **outside** the web folder; `public/` is copied into the web folder.

## 1. One-time set-up

1. In the netcup control panel, create a MySQL database and user (note host, database, user, password).
2. Over SSH, clone the repository outside `httpdocs` (the webspace is `/` for SSH on netcup):
   ```
   cd ~
   git clone https://github.com/<you>/PAQ.git PAQ
   cd PAQ
   git config core.hooksPath hooks
   git config paq.webdir "$HOME/marcellolussana.net/httpdocs/paq"
   ```
3. Database access (never in git):
   ```
   cp private/db_credentials.example.ini private/db_credentials.ini
   nano private/db_credentials.ini
   ```
4. First deployment: `bash deploy.sh` (copies `public/` to the web folder, writes `private_path.php`, runs `setup.php`).
5. Admin password and a first group:
   ```
   php private/setup.php --set-token
   php private/setup.php --add-code "pilot" 20 2026-12-31
   ```
6. On your computer: put the audio (`.flac` or `.wav`) into `public/audio/`. Every file there is a study clip; the volume
   page plays the first 15 s of a random one. Then let the scripts write the clip list and upload the audio:
   ```
   python scripts/make_clips_csv.py                # writes private/data/clips.csv (seed for the database)
   bash scripts/upload_server_files.sh <ssh-login> # audio to the server
   ```
   Commit and push `clips.csv` and `config.ini`, then `git pull` on the server. If test sessions already exist there,
   run `php private/setup.php --reset-data` first (the clip set cannot change once sessions exist).
7. Check: `php private/setup.php` must show no `FAIL`. Open `https://marcellolussana.net/paq/api.php?r=health` (expects `{"ok":true,...}`).
   If it fails with an `open_basedir` message, the path in `public/private_path.php` is wrong (it is relative to the web folder).

## 2. Updating

`git pull` in `~/PAQ` runs the post-merge hook, which calls `deploy.sh`. Do **not** run `git clean -x` there: it deletes
the git-ignored server files (`db_credentials.ini`, `admin_token.hash`, `access_codes.csv`, `ip_salt.key`).

## 3. Before real data collection

Work through "Open points" in `README.md` (German wording, scale direction, thresholds, consent text). For the repertory grid, see "Settings to decide before real data collection" at the end of `README.md`.
After the test phase delete the test sessions: `php private/backup.php`, then `php private/setup.php --reset-data`.
Use `config_version` in `config.ini` to mark every change of settings.

## 4. Backups

`php private/backup.php` → `private/dumps/dump-<time>/*.csv`. Download with SFTP, delete old dumps on the server.
Analysis file: `python scripts/export.py dump-<time>`.


## Admin area (branch `modular-tool`)

Open `https://<site>/paq/admin.php` and log in with the report password. `public/audio/` must be writable by the web server for uploads. After `git pull` run `php private/setup.php` once (creates the new tables).

## Repertory grid module: model files for the repetition check

The browser embeds the poles of a construct with a small multilingual model, served from your own web space. The files (about 160 MB) are not in git
and `deploy.sh` does not touch them, so they have to be placed in the web folder once:

    python3 ~/PAQ/scripts/fetch_assets.py --out ~/marcellolussana.net/httpdocs/PAQ-modular

(run on the server if it has Python 3 and internet access; otherwise run `python3 scripts/fetch_assets.py` on your computer and upload `public/static/vendor`
and `public/models`, or use `scripts/upload_server_files.sh`). Check in the browser that `static/vendor/transformers.min.js` is reachable. Without the files the
repetition check falls back to text similarity. After updating, run `php private/setup.php` once: it creates the `rgt_*` tables.
