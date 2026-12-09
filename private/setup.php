<?php
// Set-up and check script. Run on the server via SSH:
//     php /path/to/private/setup.php --public-dir /path/to/httpdocs/paq
//         check requirements, validate config, create/update the database tables
//     ... --set-token   additionally create a new random admin password (for admin.php and report.php)
//     ... --reload-terms   replace the PAQ terms in the database by those of private/data/paq_terms.csv
//     ... --set-password   set your own admin password (asked twice, not shown while typing, min. 12 characters)
//     ... --add-code "GROUP" MAX_USES [VALID_UNTIL] [--test]   create a group code for an invitation link (--test: test group,
//                       left out of the report unless requested)
//     ... --set-code CODE MAX_USES [VALID_UNTIL|-]    change a code (MAX_USES 0 = unlimited)
//     ... --list-codes  show the group codes and how often each was used
//     ... --exclude PARTICIPANT_ID "reason"   mark a session as excluded (kept in the data, left out of the report)
//     ... --include PARTICIPANT_ID            remove that mark
//     ... --reset-data  delete all sessions and answers (test data); clips, terms, texts and settings are kept;
//                       asks for confirmation; make a backup first (php private/backup.php)
// deploy.sh runs this automatically. Without --public-dir, the web folder of the last deploy
// (private/web_dir.txt) is checked, or else the public/ folder next to this folder (repository layout).

declare(strict_types=1);

if (PHP_SAPI !== 'cli') {
    http_response_code(403);
    exit("Run this script from the command line.\n");
}

$privateDir = __DIR__;
$publicDir = dirname(__DIR__) . '/public';
if (is_file(__DIR__ . '/web_dir.txt') && is_dir($d = trim((string)file_get_contents(__DIR__ . '/web_dir.txt')))) $publicDir = $d;
$i = array_search('--public-dir', $argv, true);
if ($i !== false && isset($argv[$i + 1])) $publicDir = rtrim($argv[$i + 1], '/');
$ok = true;

function line(string $status, string $msg): void { echo str_pad("[$status]", 8) . $msg . PHP_EOL; }

// 1. PHP version and extensions
if (version_compare(PHP_VERSION, '8.1.0', '<')) { line('FAIL', 'PHP 8.1 or newer is required, found ' . PHP_VERSION); $ok = false; }
else line('ok', 'PHP ' . PHP_VERSION);
foreach (['mbstring', 'json'] as $ext) {
    if (extension_loaded($ext)) line('ok', "extension $ext");
    else { line('FAIL', "PHP extension $ext is missing (enable it in the hosting control panel)"); $ok = false; }
}
if (!$ok) exit(1);

require $privateDir . '/lib/config.php';
require $privateDir . '/lib/core.php';
require $privateDir . '/lib/platform.php';

// 2. configuration
try {
    $cfg = paq_load_config($privateDir);
    line('ok', 'config.ini valid (version ' . $cfg['study']['config_version'] . ')');
} catch (ConfigError $e) {
    line('FAIL', 'config.ini: ' . $e->getMessage());
    exit(1);
}
// 4. database
$driver = $cfg['server']['db_driver'];
$ext = $driver === 'mysql' ? 'pdo_mysql' : 'pdo_sqlite';
if (!extension_loaded($ext)) {
    line('FAIL', "PHP extension $ext is missing (needed for db_driver = \"$driver\")");
    exit(1);
}
line('ok', "extension $ext");
if (in_array('--reset-data', $argv, true)) {
    echo "This deletes ALL sessions and answers from the database (clips, terms, texts and settings are kept). Make a backup first\n"
        . "(php private/backup.php). Type DELETE to continue: ";
    $answer = trim((string)fgets(STDIN));
    if ($answer !== 'DELETE') { line('note', 'nothing deleted'); exit(1); }
    $pdo = paq_db($cfg);
    try { $pdo->exec('UPDATE presentations SET repeat_of = NULL'); } catch (Throwable $e) {}
    try { $pdo->exec('UPDATE rgt_constructs SET nearest_construct = NULL'); } catch (Throwable $e) {}
    foreach (['survey_answers', 'survey_play_events', 'survey_presentations', 'survey_sessions', 'scale_answers', 'interview_steps', 'rgt_play_events', 'rgt_judgements', 'rgt_responses', 'rgt_constructs', 'rgt_triads', 'rgt_participants',
              'ratings', 'play_events', 'presentations', 'participants', 'session_starts'] as $table) {
        try { $n = $pdo->exec("DELETE FROM $table"); line('ok', "deleted $n rows from $table"); }
        catch (Throwable $e) { line('note', "$table: " . $e->getMessage()); }
    }
}
try {
    paq_init_db($cfg);
    
    // Add comments table if it doesn't exist (migration for existing installations)
    $pdoM = paq_db($cfg);
    try {
        $pdoM->query('SELECT 1 FROM comments LIMIT 1');
    } catch (Throwable $e) {
        $schemaFile = $cfg['_private_dir'] . '/schema.' . (paq_is_sqlite($pdoM) ? 'sqlite' : 'mysql') . '.sql';
        $schema = file_get_contents($schemaFile);
        $stmts = array_filter(array_map('trim', explode(';', preg_replace('/--[^\n]*/', '', $schema))));
        foreach ($stmts as $stmt) {
            if (stripos($stmt, 'CREATE TABLE IF NOT EXISTS comments') !== false) {
                try { $pdoM->exec($stmt); } catch (Throwable $e) {}
                break;
            }
        }
    }

    // ISO/TS 12913-2 source-of-judgment columns on participants (migration for existing installations; a column that
    // exists is left alone, so running setup.php again changes nothing). Old sessions get the defaults.
    $isoType = paq_is_sqlite($pdoM)
        ? ['environment_source' => "TEXT NOT NULL DEFAULT 'recorded'", 'environment_indoor' => 'INTEGER NULL', 'study_type' => "TEXT NOT NULL DEFAULT 'laboratory'"]
        : ['environment_source' => "VARCHAR(10) NOT NULL DEFAULT 'recorded'", 'environment_indoor' => 'TINYINT NULL', 'study_type' => "VARCHAR(12) NOT NULL DEFAULT 'laboratory'"];
    foreach ($isoType as $col => $type) {
        try { $pdoM->query("SELECT $col FROM participants LIMIT 1"); }
        catch (Throwable $e) {
            $pdoM->exec("ALTER TABLE participants ADD COLUMN $col $type");
            line('ok', "participants.$col added (ISO/TS 12913-2 metadata)");
        }
    }

    // ISO/TS 12913-2 Annex A.2 classification (resident or visitor, lay or expert): nullable, unanswered sessions stay NULL
    $annexA2 = ['site_relation' => 'VARCHAR(10) NULL', 'participant_type' => 'VARCHAR(10) NULL'];
    if (paq_is_sqlite($pdoM)) $annexA2 = ['site_relation' => 'TEXT NULL', 'participant_type' => 'TEXT NULL'];
    foreach ($annexA2 as $col => $type) {
        try { $pdoM->query("SELECT $col FROM participants LIMIT 1"); }
        catch (Throwable $e) {
            $pdoM->exec("ALTER TABLE participants ADD COLUMN $col $type");
            line('ok', "participants.$col added (ISO/TS 12913-2 Annex A.2)");
        }
    }

    // Circumplex response format: ratings.response_format, iso_pleasant, iso_eventful, and nullable PAQ item columns
    $circCols = paq_is_sqlite($pdoM)
        ? ['response_format' => "TEXT NOT NULL DEFAULT 'items'", 'iso_pleasant' => 'REAL NULL', 'iso_eventful' => 'REAL NULL']
        : ['response_format' => "VARCHAR(16) NOT NULL DEFAULT 'items'", 'iso_pleasant' => 'DOUBLE NULL', 'iso_eventful' => 'DOUBLE NULL'];
    foreach ($circCols as $col => $type) {
        try { $pdoM->query("SELECT $col FROM ratings LIMIT 1"); }
        catch (Throwable $e) {
            $pdoM->exec("ALTER TABLE ratings ADD COLUMN $col $type");
            line('ok', "ratings.$col added (circumplex format)");
        }
    }
    if (paq_is_sqlite($pdoM)) {
        $colsInfo = $pdoM->query('PRAGMA table_info(ratings)')->fetchAll();
        $hasNotNull = false;
        foreach ($colsInfo as $ci) {
            if (in_array($ci['name'], PAQ_KEYS, true) && (int)$ci['notnull'] === 1) { $hasNotNull = true; break; }
        }
        if ($hasNotNull) {
            $pdoM->exec('PRAGMA foreign_keys = OFF');
            $pdoM->beginTransaction();
            try {
                $pdoM->exec("CREATE TABLE ratings_new (
                    rating_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    presentation_id INTEGER NOT NULL UNIQUE REFERENCES presentations(presentation_id),
                    pleasant INTEGER, vibrant INTEGER, eventful INTEGER, chaotic INTEGER,
                    annoying INTEGER, monotonous INTEGER, uneventful INTEGER, calm INTEGER,
                    response_format TEXT NOT NULL DEFAULT 'items',
                    iso_pleasant REAL, iso_eventful REAL,
                    rt_ms INTEGER, language TEXT, submitted_at TEXT NOT NULL)");
                $copyCols = 'rating_id, presentation_id, ' . implode(', ', PAQ_KEYS) . ', response_format, iso_pleasant, iso_eventful, rt_ms, language, submitted_at';
                $pdoM->exec("INSERT INTO ratings_new ($copyCols) SELECT $copyCols FROM ratings");
                $pdoM->exec('DROP TABLE ratings');
                $pdoM->exec('ALTER TABLE ratings_new RENAME TO ratings');
                $pdoM->commit();
                line('ok', 'ratings item columns made nullable (circumplex format)');
            } catch (Throwable $e) {
                $pdoM->rollBack();
                $pdoM->exec('PRAGMA foreign_keys = ON');
                throw $e;
            }
            $pdoM->exec('PRAGMA foreign_keys = ON');
        }
    } else {
        $stNull = $pdoM->prepare("SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'ratings' AND IS_NULLABLE = 'NO'");
        $stNull->execute();
        $nonNull = $stNull->fetchAll(PDO::FETCH_COLUMN);
        foreach (PAQ_KEYS as $col) {
            if (in_array($col, $nonNull, true)) {
                $pdoM->exec("ALTER TABLE ratings MODIFY COLUMN $col TINYINT NULL");
                line('ok', "ratings.$col made nullable (circumplex format)");
            }
        }
    }

    // Soundwalk GPS metadata columns on ratings and survey_sessions
    $gpsCols = paq_is_sqlite($pdoM)
        ? ['latitude' => 'REAL NULL', 'longitude' => 'REAL NULL', 'accuracy_m' => 'REAL NULL', 'gps_timestamp' => 'TEXT NULL']
        : ['latitude' => 'DOUBLE NULL', 'longitude' => 'DOUBLE NULL', 'accuracy_m' => 'FLOAT NULL', 'gps_timestamp' => 'VARCHAR(40) NULL'];
    foreach (['ratings', 'survey_sessions'] as $tbl) {
        foreach ($gpsCols as $col => $type) {
            try { $pdoM->query("SELECT $col FROM $tbl LIMIT 1"); }
            catch (Throwable $e) {
                $pdoM->exec("ALTER TABLE $tbl ADD COLUMN $col $type");
                line('ok', "$tbl.$col added (soundwalk GPS)");
            }
        }
    }

    // Survey sessions: idempotent migration for demographics, listening situation, and ISO metadata columns
    $surveyMetaCols = paq_is_sqlite($pdoM)
        ? [
            'headphones_model' => 'TEXT NULL', 'hearing_problems' => 'TEXT NULL',
            'listening_device' => 'TEXT NULL', 'listening_environment' => 'TEXT NULL',
            'age_group' => 'TEXT NULL', 'gender' => 'TEXT NULL', 'first_language' => 'TEXT NULL',
            'first_language_other' => 'TEXT NULL', 'sound_expertise' => 'TEXT NULL', 'residence' => 'TEXT NULL',
            'site_relation' => 'TEXT NULL', 'participant_type' => 'TEXT NULL',
            'environment_source' => "TEXT NOT NULL DEFAULT 'recorded'", 'environment_indoor' => 'INTEGER NULL',
            'study_type' => "TEXT NOT NULL DEFAULT 'laboratory'", 'config_snapshot' => 'TEXT NULL',
        ]
        : [
            'headphones_model' => 'VARCHAR(200) NULL', 'hearing_problems' => 'VARCHAR(200) NULL',
            'listening_device' => 'VARCHAR(30) NULL', 'listening_environment' => 'VARCHAR(30) NULL',
            'age_group' => 'VARCHAR(20) NULL', 'gender' => 'VARCHAR(20) NULL', 'first_language' => 'VARCHAR(20) NULL',
            'first_language_other' => 'VARCHAR(100) NULL', 'sound_expertise' => 'VARCHAR(30) NULL', 'residence' => 'VARCHAR(30) NULL',
            'site_relation' => 'VARCHAR(10) NULL', 'participant_type' => 'VARCHAR(10) NULL',
            'environment_source' => "VARCHAR(10) NOT NULL DEFAULT 'recorded'", 'environment_indoor' => 'TINYINT NULL',
            'study_type' => "VARCHAR(12) NOT NULL DEFAULT 'laboratory'", 'config_snapshot' => 'MEDIUMTEXT NULL',
        ];
    foreach ($surveyMetaCols as $col => $type) {
        try { $pdoM->query("SELECT $col FROM survey_sessions LIMIT 1"); }
        catch (Throwable $e) {
            $pdoM->exec("ALTER TABLE survey_sessions ADD COLUMN $col $type");
            line('ok', "survey_sessions.$col added");
        }
    }

    // Visit purpose on participants, rgt_participants, survey_sessions (moved from standalone example_survey to listening situation intake)
    $vpType = paq_is_sqlite($pdoM) ? 'TEXT NULL' : 'VARCHAR(20) NULL';
    foreach (['participants', 'rgt_participants', 'survey_sessions'] as $tbl) {
        try { $pdoM->query("SELECT visit_purpose FROM $tbl LIMIT 1"); }
        catch (Throwable $e) {
            $pdoM->exec("ALTER TABLE $tbl ADD COLUMN visit_purpose $vpType");
            line('ok', "$tbl.visit_purpose added");
        }
    }

    // Per-sound/place context fields on ratings (noticed_sounds, comfort, optional notes)
    $ratingCtxCols = paq_is_sqlite($pdoM)
        ? ['noticed_sounds' => 'TEXT NULL', 'comfort' => 'INTEGER NULL', 'notes' => 'TEXT NULL']
        : ['noticed_sounds' => 'VARCHAR(100) NULL', 'comfort' => 'TINYINT NULL', 'notes' => 'TEXT NULL'];
    foreach ($ratingCtxCols as $col => $type) {
        try { $pdoM->query("SELECT $col FROM ratings LIMIT 1"); }
        catch (Throwable $e) {
            $pdoM->exec("ALTER TABLE ratings ADD COLUMN $col $type");
            line('ok', "ratings.$col added");
        }
    }

    // Survey answers: idempotent migration to add presentation_id and clip_id while preserving existing rows
    $hasSurveyPres = true;
    try { $pdoM->query('SELECT presentation_id FROM survey_answers LIMIT 1'); }
    catch (Throwable $e) { $hasSurveyPres = false; }
    if (!$hasSurveyPres) {
        if (paq_is_sqlite($pdoM)) {
            $pdoM->exec('PRAGMA foreign_keys = OFF');
            $pdoM->beginTransaction();
            try {
                $pdoM->exec("CREATE TABLE survey_answers_new (
                    answer_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    participant_id TEXT NOT NULL REFERENCES survey_sessions(participant_id),
                    module_id TEXT NOT NULL,
                    presentation_id INTEGER REFERENCES survey_presentations(presentation_id),
                    clip_id INTEGER REFERENCES clips(clip_id),
                    question_id TEXT NOT NULL,
                    answer_text TEXT,
                    submitted_at TEXT NOT NULL,
                    UNIQUE (participant_id, presentation_id, question_id))");
                $pdoM->exec("INSERT INTO survey_answers_new (answer_id, participant_id, module_id, question_id, answer_text, submitted_at)
                    SELECT answer_id, participant_id, module_id, question_id, answer_text, submitted_at FROM survey_answers");
                $pdoM->exec('DROP TABLE survey_answers');
                $pdoM->exec('ALTER TABLE survey_answers_new RENAME TO survey_answers');
                $pdoM->exec('CREATE INDEX IF NOT EXISTS idx_survey_answers_module ON survey_answers (module_id)');
                $pdoM->commit();
                line('ok', 'survey_answers migrated (presentation_id, clip_id)');
            } catch (Throwable $e) {
                $pdoM->rollBack();
                $pdoM->exec('PRAGMA foreign_keys = ON');
                throw $e;
            }
            $pdoM->exec('PRAGMA foreign_keys = ON');
        } else {
            $pdoM->exec('ALTER TABLE survey_answers ADD COLUMN presentation_id INT NULL AFTER module_id, ADD COLUMN clip_id INT NULL AFTER presentation_id');
            line('ok', 'survey_answers.presentation_id and clip_id added');
        }
    }
    // MySQL: add uq_survey_pres_answer BEFORE dropping uq_survey_answer (which backs the participant_id FK;
    // runs independently of $hasSurveyPres so deployments that already added presentation_id also get fixed).
    if (!paq_is_sqlite($pdoM)) {
        $stIdx = $pdoM->prepare("SELECT DISTINCT INDEX_NAME FROM INFORMATION_SCHEMA.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'survey_answers'");
        $stIdx->execute();
        $idxs = $stIdx->fetchAll(PDO::FETCH_COLUMN);
        if (!in_array('uq_survey_pres_answer', $idxs, true)) {
            $pdoM->exec('ALTER TABLE survey_answers ADD UNIQUE KEY uq_survey_pres_answer (participant_id, presentation_id, question_id)');
            line('ok', 'survey_answers.uq_survey_pres_answer added');
        }
        if (in_array('uq_survey_answer', $idxs, true)) {
            $pdoM->exec('ALTER TABLE survey_answers DROP INDEX uq_survey_answer');
            line('ok', 'survey_answers.uq_survey_answer dropped');
        }
    }
    
    if ($driver === 'sqlite') {
        $db = paq_path($cfg, $cfg['server']['db_path']);
        @chmod($db, 0600);
        line('ok', "database ready: $db");
    } else {
        $credFile = paq_path($cfg, $cfg['server']['db_credentials']);
        $cr = parse_ini_file($credFile, false, INI_SCANNER_RAW);
        @chmod($credFile, 0600);
        line('ok', "database ready: MySQL database '{$cr['dbname']}' on {$cr['host']}");
    }
} catch (Throwable $e) {
    line('FAIL', 'database: ' . $e->getMessage());
    exit(1);
}

// --reload-terms: replace all database terms with the CSV. Normal setup seeds an empty table and
// performs a one-time fill of missing standard Italian items, but does not replace existing terms.
if (in_array('--reload-terms', $argv, true)) {
    $pdoT = paq_db($cfg);
    $pdoT->exec('DELETE FROM paq_terms');
    paq_init_db($cfg);
    line('ok', 'PAQ terms reloaded from private/data/paq_terms.csv (' . (int)$pdoT->query('SELECT COUNT(*) FROM paq_terms')->fetchColumn() . ' rows)');
}

// effective configuration (config.ini + settings, terms and texts changed in the admin area)
$cfg = platform_apply_db($cfg, paq_db($cfg));
$pdoClips = paq_db($cfg)->query('SELECT c.filename FROM clips c JOIN clip_use u ON u.clip_id = c.clip_id AND u.module_id = \'paq\' ORDER BY c.clip_id')->fetchAll(PDO::FETCH_COLUMN);
$unverified = array_values(array_diff($cfg['study']['languages'], paq_verified_languages($cfg)));
if ($unverified) {
    line('WARN', 'PAQ terms not verified for: ' . implode(', ', $unverified)
        . ' (database table paq_terms). Edit them in the admin tab "PAQ terms", or after correcting private/data/paq_terms.csv run:  php private/setup.php --reload-terms');
}

// 3. audio files
line('ok', "web folder checked: $publicDir");
$audio = $publicDir . '/audio';
$missing = [];
foreach ($pdoClips as $name) if (!is_file("$audio/$name")) $missing[] = $name;
if (!$pdoClips) line('WARN', 'no clips registered: add recordings in the admin area (Content > Clips)');
elseif ($missing) line('WARN', 'audio files missing in audio/: ' . implode(', ', $missing));
else line('ok', count($pdoClips) . ' clip(s) found in audio/');
// Firefox does not play FLAC files with a tag (e.g. ID3) in front of the FLAC data
$bad = [];
foreach (glob("$audio/*.flac") ?: [] as $f) {
    if (file_get_contents($f, false, null, 0, 4) !== 'fLaC') $bad[] = basename($f);
    elseif ((fileperms($f) & 0004) === 0) $bad[] = basename($f) . ' (not readable by the web server: chmod 644)';
}
if ($bad) line('WARN', 'audio files that browsers may not play: ' . implode(', ', $bad)
    . ' (upload again with scripts/upload_server_files.sh)');

// 5. mark / unmark sessions
$i = array_search('--exclude', $argv, true);
if ($i !== false) {
    $id = $argv[$i + 1] ?? '';
    $why = $argv[$i + 2] ?? '';
    $n = paq_db($cfg)->prepare('UPDATE participants SET excluded = 1, exclusion_reason = ? WHERE participant_id = ?');
    $n->execute([$why, $id]);
    line($n->rowCount() ? 'ok' : 'FAIL', $n->rowCount() ? "session $id marked as excluded" : "session $id not found");
}
$i = array_search('--include', $argv, true);
if ($i !== false) {
    $id = $argv[$i + 1] ?? '';
    $n = paq_db($cfg)->prepare('UPDATE participants SET excluded = 0, exclusion_reason = NULL WHERE participant_id = ?');
    $n->execute([$id]);
    line($n->rowCount() ? 'ok' : 'FAIL', $n->rowCount() ? "session $id included again" : "session $id not found");
}

// 6. group codes for the invitation links (the note of a code is the group name)
$codesFile = paq_path($cfg, $cfg['access']['codes_file']);
$i = array_search('--set-code', $argv, true);
if ($i !== false) {
    $want = paq_normalise_code($argv[$i + 1] ?? '');
    $maxArg = $argv[$i + 2] ?? '';
    $until = $argv[$i + 3] ?? null;
    if ($want === '' || !preg_match('/^\d+$/', $maxArg) || ($until !== null && $until !== '-' && !preg_match('/^\d{4}-\d{2}-\d{2}$/', $until))) {
        line('FAIL', 'usage: --set-code CODE MAX_USES [VALID_UNTIL as YYYY-MM-DD, or - for none]   (MAX_USES 0 = unlimited)');
        exit(1);
    }
    $found = paq_modify_access_codes($cfg, function (array &$rows) use ($want, $maxArg, $until) {
        $found = false;
        foreach ($rows as &$r) {
            if (paq_normalise_code($r['code']) === $want) {
                $r['max_uses'] = (string)(int)$maxArg;
                if ($until !== null) $r['valid_until'] = $until === '-' ? '' : $until;
                $found = true;
            }
        }
        return $found;
    });
    if (!$found) { line('FAIL', "code $want not found"); exit(1); }
    line('ok', "code $want changed");
}
$i = array_search('--add-code', $argv, true);
if ($i !== false) {
    $note = $argv[$i + 1] ?? '';
    $maxArg = $argv[$i + 2] ?? '';
    $max = (int)$maxArg;
    $until = isset($argv[$i + 3]) && !str_starts_with($argv[$i + 3], '--') ? $argv[$i + 3] : '';
    if ($note === '' || !preg_match('/^\d+$/', $maxArg) || ($until !== '' && !preg_match('/^\d{4}-\d{2}-\d{2}$/', $until))) {
        line('FAIL', 'usage: --add-code "GROUP" MAX_USES [VALID_UNTIL as YYYY-MM-DD]   (MAX_USES 0 = unlimited)');
        exit(1);
    }
    try {
        $pretty = paq_add_access_code($cfg, $note, $max, $until, in_array('--test', $argv, true));
    } catch (InvalidArgumentException $e) {
        line('FAIL', $e->getMessage());
        exit(1);
    }
    line('ok', "new code $pretty for group \"$note\"" . (in_array('--test', $argv, true) ? ' [test group]' : '') . ' (' . ($max > 0 ? "max. $max sessions" : 'unlimited sessions')
        . ($until ? ", until $until" : '') . ')');
    $site = $cfg['access']['site_url'] ?: 'https://<your site>/paq/';
    echo "        invitation link: " . rtrim($site, '/') . '/?c=' . str_replace('-', '', $pretty) . "\n";
}
if ($cfg['access']['require_code']) {
    $codes = paq_access_codes($cfg);
    if (!$codes) line('WARN', 'no group codes yet: sessions cannot start (php private/setup.php --add-code "GROUP" MAX_USES)');
    else line('ok', count($codes) . ' group code(s) in ' . $cfg['access']['codes_file']);
    if (in_array('--list-codes', $argv, true)) {
        $uses = paq_code_uses(paq_db($cfg));
        foreach ($codes as $c => $r) {
            $u = $uses[$c] ?? ['n' => 0, 'done' => 0];
            printf("        %s-%s  used %d of %s (finished %d)%s  %s\n", substr($c, 0, 4), substr($c, 4), $u['n'],
                (int)$r['max_uses'] > 0 ? (string)(int)$r['max_uses'] : 'unlimited', $u['done'],
                ($r['valid_until'] ?? '') !== '' ? ", until {$r['valid_until']}" : '', $r['note'] ?? '');
        }
    }
} else {
    line('note', 'group codes are switched off ([access] require_code = false): anyone with the link can start');
}

// 7. admin password
$tokenFile = $privateDir . '/admin_token.hash';
if (in_array('--set-token', $argv, true)) {
    $token = rtrim(strtr(base64_encode(random_bytes(12)), '+/', '-_'), '=');
    file_put_contents($tokenFile, password_hash($token, PASSWORD_DEFAULT));
    @chmod($tokenFile, 0600);
    line('ok', 'new admin password: ' . $token);
    echo "        Keep it safe. Only a hash is stored on the server.\n";
} elseif (in_array('--set-password', $argv, true)) {
    if (!posix_isatty(STDIN)) { line('FAIL', '--set-password needs an interactive terminal'); exit(1); }
    $hide = trim((string)@shell_exec('command -v stty 2>/dev/null')) !== '';
    if (!$hide) line('note', 'stty is not available here: the password will be visible while you type (clear the terminal afterwards)');
    $ask = function (string $prompt) use ($hide): string {
        echo $prompt;
        if ($hide) system('stty -echo');
        $v = rtrim((string)fgets(STDIN), "\r\n");
        if ($hide) { system('stty echo'); echo "\n"; }
        return $v;
    };
    $p1 = $ask('New admin password: ');
    if (mb_strlen($p1) < 12) { line('FAIL', 'the password must have at least 12 characters; nothing changed'); exit(1); }
    if ($p1 !== $ask('Repeat password: ')) { line('FAIL', 'the two entries differ; nothing changed'); exit(1); }
    file_put_contents($tokenFile, password_hash($p1, PASSWORD_DEFAULT));
    @chmod($tokenFile, 0600);
    line('ok', 'admin password set (only a hash is stored on the server)');
} elseif (!is_file($tokenFile)) {
    line('note', 'no admin password yet (php private/setup.php --set-password)');
}

// 8. the private folder must not be inside the web folder
$realPriv = realpath($privateDir) ?: $privateDir;
$realPub = realpath($publicDir) ?: $publicDir;
if (str_starts_with($realPriv . '/', $realPub . '/')) {
    line('WARN', 'the private folder is inside the web folder; it is then protected only by .htaccess');
} else {
    line('ok', 'private folder is outside the web folder');
}
