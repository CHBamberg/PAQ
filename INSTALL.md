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
6. On your computer: put the audio into `public/audio/` (FLAC) and the volume clip named in `config.ini`; create the
   headphone-check sounds and upload everything:
   ```
   python scripts/make_headphone_stimuli.py
   bash scripts/upload_server_files.sh <ssh-login>
   ```
7. Check: `php private/setup.php` must show no `FAIL`. Open `https://marcellolussana.net/paq/api.php?r=health` (expects `{"ok":true,...}`).
   If it fails with an `open_basedir` message, the path in `public/private_path.php` is wrong (it is relative to the web folder).

## 2. Updating

`git pull` in `~/PAQ` runs the post-merge hook, which calls `deploy.sh`. Do **not** run `git clean -x` there: it deletes
the git-ignored server files (`db_credentials.ini`, `admin_token.hash`, `access_codes.csv`, `headphone_manifest.csv`, `ip_salt.key`).

## 3. Before real data collection

Work through "Open points" in `README.md` (German wording, scale direction, headphone check, thresholds, consent text).
After the test phase delete the test sessions: `php private/backup.php`, then `php private/setup.php --reset-data`.
Use `config_version` in `config.ini` to mark every change of settings.

## 4. Backups

`php private/backup.php` → `private/dumps/dump-<time>/*.csv`. Download with SFTP, delete old dumps on the server.
Analysis file: `python scripts/export.py dump-<time>`.
