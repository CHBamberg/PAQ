<?php
// Database, planning of the presentations, ISO projection, access protection.

declare(strict_types=1);

/** Base URL for invitation links. On a web request it is taken from the address the page was opened at (so a copied
 *  config.ini cannot print the link of another installation); on the command line, access.site_url is used. */
function paq_site_url(array $cfg): string {
    if (PHP_SAPI !== 'cli' && PHP_SAPI !== 'phpdbg' && !empty($_SERVER['HTTP_HOST'])) {
        $https = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off')
            || strtolower((string)($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '')) === 'https';
        $dir = rtrim(str_replace('\\', '/', dirname((string)($_SERVER['SCRIPT_NAME'] ?? '/'))), '/');
        return ($https ? 'https://' : 'http://') . $_SERVER['HTTP_HOST'] . $dir;
    }
    return rtrim((string)($cfg['access']['site_url'] ?? ''), '/');
}

function paq_now(): string {
    return (new DateTimeImmutable('now', new DateTimeZone('UTC')))->format('Y-m-d\TH:i:s.vP');
}

// ------------------------------------------------------------------ database
// Two drivers: "mysql" (MariaDB/MySQL, used on the web hosting) and "sqlite"
// (local testing). The SQL used below works on both.

function paq_db(array $cfg): PDO {
    $opts = [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
        PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
        PDO::ATTR_TIMEOUT => 10,
    ];
    if ($cfg['server']['db_driver'] === 'mysql') {
        $file = paq_path($cfg, $cfg['server']['db_credentials']);
        if (!is_file($file)) {
            throw new RuntimeException("database access data not found: $file (copy db_credentials.example.ini)");
        }
        $cr = parse_ini_file($file, false, INI_SCANNER_RAW);
        foreach (['host', 'dbname', 'user', 'password'] as $k) {
            if (!isset($cr[$k])) throw new RuntimeException("db_credentials.ini: '$k' missing");
        }
        $dsn = sprintf('mysql:host=%s;port=%d;dbname=%s;charset=utf8mb4', $cr['host'], (int)($cr['port'] ?? 3306), $cr['dbname']);
        $pdo = new PDO($dsn, $cr['user'], $cr['password'], $opts + [PDO::ATTR_EMULATE_PREPARES => false]);
        $pdo->exec("SET time_zone = '+00:00'");
        return $pdo;
    }
    $path = paq_path($cfg, $cfg['server']['db_path']);
    $dir = dirname($path);
    if (!is_dir($dir) && !mkdir($dir, 0700, true)) {
        throw new RuntimeException("cannot create database folder $dir");
    }
    $pdo = new PDO('sqlite:' . $path, null, null, $opts);
    $pdo->exec('PRAGMA journal_mode = WAL');
    $pdo->exec('PRAGMA foreign_keys = ON');
    $pdo->exec('PRAGMA busy_timeout = 10000');
    return $pdo;
}

function paq_is_sqlite(PDO $pdo): bool {
    return $pdo->getAttribute(PDO::ATTR_DRIVER_NAME) === 'sqlite';
}

/** Start a write transaction. SQLite takes the write lock at once to avoid lock upgrades. */
function paq_begin(PDO $pdo): void {
    if (paq_is_sqlite($pdo)) $pdo->exec('BEGIN IMMEDIATE');
    else $pdo->beginTransaction();
}

function paq_commit(PDO $pdo): void {
    if (paq_is_sqlite($pdo)) $pdo->exec('COMMIT');
    else $pdo->commit();
}

function paq_rollback(PDO $pdo): void {
    try {
        if (paq_is_sqlite($pdo)) $pdo->exec('ROLLBACK');
        elseif ($pdo->inTransaction()) $pdo->rollBack();
    } catch (Throwable $e) { /* nothing to roll back */ }
}

/** Create tables and register the clips from the clips file. Safe to run repeatedly. */
function paq_init_db(array $cfg): void {
    $pdo = paq_db($cfg);
    $schema = file_get_contents($cfg['_private_dir'] . '/schema.' . (paq_is_sqlite($pdo) ? 'sqlite' : 'mysql') . '.sql');
    $schema = preg_replace('/--[^\n]*/', '', $schema);
    foreach (array_filter(array_map('trim', explode(';', $schema))) as $stmt) {
        $pdo->exec($stmt);
    }
    // databases from before modules could run one after the other: person_id links the sessions of one person
    foreach (['participants', 'rgt_participants'] as $table) {
        try { $pdo->query("SELECT person_id FROM $table LIMIT 1"); }
        catch (Throwable $e) { $pdo->exec("ALTER TABLE $table ADD COLUMN person_id " . (paq_is_sqlite($pdo) ? 'TEXT' : 'VARCHAR(32) NULL')); }
        try { $pdo->query("SELECT external_id FROM $table LIMIT 1"); }
        catch (Throwable $e) { $pdo->exec("ALTER TABLE $table ADD COLUMN external_id " . (paq_is_sqlite($pdo) ? 'TEXT' : 'VARCHAR(40) NULL')); }
    }
    $gpsCols = paq_is_sqlite($pdo)
        ? ['latitude' => 'REAL NULL', 'longitude' => 'REAL NULL', 'accuracy_m' => 'REAL NULL', 'gps_timestamp' => 'TEXT NULL']
        : ['latitude' => 'DOUBLE NULL', 'longitude' => 'DOUBLE NULL', 'accuracy_m' => 'FLOAT NULL', 'gps_timestamp' => 'VARCHAR(40) NULL'];
    foreach (['ratings', 'survey_sessions'] as $tbl) {
        foreach ($gpsCols as $col => $type) {
            try { $pdo->query("SELECT $col FROM $tbl LIMIT 1"); }
            catch (Throwable $e) { $pdo->exec("ALTER TABLE $tbl ADD COLUMN $col $type"); }
        }
    }
    // Clips and PAQ terms are managed in the admin area; seed empty tables without replacing edits.
    paq_begin($pdo);
    try {
        if ((int)$pdo->query('SELECT COUNT(*) FROM clips')->fetchColumn() === 0) {
            $ins = $pdo->prepare('INSERT INTO clips (clip_id, filename, label) VALUES (?,?,?)');
            foreach (paq_clips($cfg) as $c) $ins->execute([$c['clip_id'], $c['filename'], $c['label']]);
        }
        if ((int)$pdo->query('SELECT COUNT(*) FROM paq_terms')->fetchColumn() === 0) {
            $ins = $pdo->prepare('INSERT INTO paq_terms (item_key, lang, term, verified, source) VALUES (?,?,?,?,?)');
            foreach (paq_terms($cfg) as $key => $byLang) {
                foreach ($byLang as $lang => $t) $ins->execute([$key, $lang, $t['term'], (int)$t['verified'], $t['source']]);
            }
        }
        if ((int)$pdo->query("SELECT COUNT(*) FROM settings WHERE skey = 'terms.italian_migrated'")->fetchColumn() === 0) {
            // Older installations predate the Italian translation. Fill only missing standard
            // Italian items, leaving existing wording, metadata and all other languages untouched.
            $csvCfg = $cfg;
            unset($csvCfg['_terms']);
            $terms = paq_terms($csvCfg);
            $exists = $pdo->prepare('SELECT 1 FROM paq_terms WHERE item_key = ? AND lang = ?');
            $ins = $pdo->prepare('INSERT INTO paq_terms (item_key, lang, term, verified, source) VALUES (?,?,?,?,?)');
            foreach (PAQ_KEYS as $key) {
                if (!isset($terms[$key]['it'])) continue;
                $exists->execute([$key, 'it']);
                if ($exists->fetchColumn() !== false) continue;
                $t = $terms[$key]['it'];
                $ins->execute([$key, 'it', $t['term'], (int)$t['verified'], $t['source']]);
            }
            // Retry on a later setup if the configured CSV does not yet contain the complete set.
            if (count(array_filter(PAQ_KEYS, fn($key) => isset($terms[$key]['it']))) === count(PAQ_KEYS)) {
                $pdo->prepare('INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)')
                    ->execute(['terms.italian_migrated', '1', paq_now()]);
            }
        }
        // once: databases from before clip_use existed offer all their clips (or the ones flagged active) in the PAQ module
        if ((int)$pdo->query("SELECT COUNT(*) FROM settings WHERE skey = 'clips.use_migrated'")->fetchColumn() === 0) {
            $where = '';
            try { $pdo->query('SELECT active FROM clips LIMIT 1'); $where = ' WHERE active = 1'; } catch (Throwable $e) {}
            $pdo->exec("INSERT INTO clip_use (clip_id, module_id) SELECT clip_id, 'paq' FROM clips$where");
            $pdo->prepare('INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)')->execute(['clips.use_migrated', '1', paq_now()]);
        }
        paq_commit($pdo);
    } catch (Throwable $e) {
        paq_rollback($pdo);
        throw $e;
    }
}

// ------------------------------------------------------------------ planning of the presentations

/**
 * Plan the recordings one participant rates.
 *   - $clipIds: ids of all study clips; if $perParticipant > 0, a random subset of that size is used
 *   - order: random if $randOrder
 *   - attention check: $nRepeats randomly chosen recordings are presented a second time, at least $minGap
 *     positions after their first presentation
 *   - the order of the eight items per recording follows $itemOrder:
 *     'participant' (one random order for the participant), 'clip' (new order per recording), 'none' (ISO order)
 * Returns a list of rows: order_index (from 1), clip_id, is_repeat, repeat_of (order_index of the first
 * presentation, or null), item_order (list of the eight item keys).
 */
function paq_plan_presentations(array $clipIds, int $perParticipant, bool $randOrder, bool $attention,
                                int $nRepeats, int $minGap, string $itemOrder = 'participant'): array {
    sort($clipIds);
    if ($perParticipant > 0 && $perParticipant < count($clipIds)) {
        shuffle($clipIds);
        $clipIds = array_slice($clipIds, 0, $perParticipant);
        sort($clipIds);
    }
    if ($randOrder) shuffle($clipIds);
    $seq = [];
    foreach ($clipIds as $i => $id) $seq[] = ['id' => $id, 'rep' => false, 'ref' => $i, 'of' => null];
    if ($attention && $nRepeats > 0) {
        $count = count($seq);
        $cand = array_values(array_filter(range(0, $count - 1), fn($i) => $i + $minGap <= $count));
        shuffle($cand);
        foreach (array_slice($cand, 0, $nRepeats) as $orig) {
            $pos = 0;
            foreach ($seq as $p => $s) if (!$s['rep'] && $s['ref'] === $orig) { $pos = $p; break; }
            $at = random_int($pos + $minGap, count($seq));
            array_splice($seq, $at, 0, [['id' => $seq[$pos]['id'], 'rep' => true, 'ref' => null, 'of' => $orig]]);
        }
    }
    $order = [];
    foreach ($seq as $p => $s) if (!$s['rep']) $order[$s['ref']] = $p + 1;
    $base = PAQ_KEYS;
    if ($itemOrder === 'participant') shuffle($base);
    $plan = [];
    foreach ($seq as $p => $s) {
        $items = PAQ_KEYS;
        if ($itemOrder === 'participant') $items = $base;
        elseif ($itemOrder === 'clip') shuffle($items);
        $plan[] = ['order_index' => $p + 1, 'clip_id' => $s['id'], 'is_repeat' => $s['rep'],
                   'repeat_of' => $s['rep'] ? $order[$s['of']] : null, 'item_order' => $items];
    }
    return $plan;
}

// ------------------------------------------------------------------ ISO projection

/**
 * ISOPleasant and ISOEventful of one rating (ISO/TS 12913-3, generalised to any angles).
 * $values: item key => 1..5 (5 = strongly agree). $anglesDeg: the eight angles in PAQ_KEYS order;
 * with 0, 45, ..., 315 degrees this is the projection of ISO/TS 12913-3:
 *   P = ((pleasant - annoying) + cos45 (calm - chaotic) + cos45 (vibrant - monotonous)) / (4 + sqrt(32))
 *   E = ((eventful - uneventful) + cos45 (chaotic - calm) + cos45 (vibrant - monotonous)) / (4 + sqrt(32))
 * The result lies between -1 and +1. With adjusted angles (Aletta et al. 2024) the scaling factor
 * is recomputed from the angles. Returns [ISOPleasant, ISOEventful].
 */
function paq_iso(array $values, array $anglesDeg): array {
    $rho = 4.0;                         // range of the 5-point scale
    $sp = $se = $lp = $le = 0.0;
    foreach (PAQ_KEYS as $i => $k) {
        $t = deg2rad((float)$anglesDeg[$i]);
        $sp += cos($t) * (float)$values[$k];
        $se += sin($t) * (float)$values[$k];
        $lp += abs(cos($t));
        $le += abs(sin($t));
    }
    return [round($sp / ($rho / 2 * $lp), 4), round($se / ($rho / 2 * $le), 4)];
}

// ------------------------------------------------------------------ access protection

/** Codes are compared without case, spaces and dashes: "k7m2-qx9p" = "K7M2QX9P". */
function paq_normalise_code(string $code): string {
    return strtoupper((string)preg_replace('/[^A-Za-z0-9]/', '', $code));
}

/** The group codes from private/access_codes.csv (code, max_uses, valid_until, note), keyed by normalised code. */
function paq_access_codes(array $cfg): array {
    $file = paq_path($cfg, $cfg['access']['codes_file']);
    if (!is_file($file)) return [];
    $codes = [];
    foreach (paq_read_csv($file) as $r) {
        $c = paq_normalise_code((string)($r['code'] ?? ''));
        if ($c !== '') $codes[$c] = $r;
    }
    return $codes;
}

/** Is this group a test group (its sessions are left out of the results unless requested)? Old files without the column: the group named "test". */
function paq_code_is_test(array $row): bool {
    $t = trim((string)($row['test'] ?? ''));
    if ($t !== '') return $t === '1';
    return strtolower(trim((string)($row['note'] ?? ''))) === 'test';
}

/** Check and clean the fields of a group; throws InvalidArgumentException. Returns the cleaned name. */
function paq_check_group_fields(string $note, int $max, string $until): string {
    $note = trim((string)preg_replace('/[\x00-\x1f\x7f]+/u', ' ', $note));
    if ($note === '' || mb_strlen($note) > 60) throw new InvalidArgumentException('the group name must have 1 to 60 characters');
    if ($max < 0 || $max > 100000) throw new InvalidArgumentException('the maximum must be between 0 (unlimited) and 100000');
    if ($until !== '' && (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $until) || !checkdate((int)substr($until, 5, 2), (int)substr($until, 8, 2), (int)substr($until, 0, 4))))
        throw new InvalidArgumentException('the end date must be YYYY-MM-DD');
    return $note;
}

/**
 * Change private/access_codes.csv under a lock: $fn receives the rows (by reference; keys code, max_uses, valid_until, note, test)
 * and may change them; the file is then written again with all five columns. Returns what $fn returns.
 */
function paq_modify_access_codes(array $cfg, callable $fn) {
    $file = paq_path($cfg, $cfg['access']['codes_file']);
    $h = @fopen($file, 'c+');
    if ($h === false) throw new RuntimeException("cannot write $file");
    try {
        flock($h, LOCK_EX);
        $rows = filesize($file) > 0 ? paq_read_csv($file) : [];
        foreach ($rows as &$r) $r = ['code' => $r['code'] ?? '', 'max_uses' => $r['max_uses'] ?? '0', 'valid_until' => $r['valid_until'] ?? '',
                                      'note' => $r['note'] ?? '', 'test' => paq_code_is_test($r) ? '1' : '0'];
        unset($r);
        $result = $fn($rows);
        ftruncate($h, 0);
        rewind($h);
        fputcsv($h, ['code', 'max_uses', 'valid_until', 'note', 'test'], ',', '"', '');
        foreach ($rows as $r) fputcsv($h, [$r['code'], $r['max_uses'], $r['valid_until'], $r['note'], $r['test']], ',', '"', '');
        fflush($h);
        flock($h, LOCK_UN);
    } finally {
        fclose($h);
    }
    @chmod($file, 0600);
    return $result;
}

/**
 * Create a new group code and append it to private/access_codes.csv. Returns the code as XXXX-XXXX.
 * $note = group name (also the key for [group.NAME] settings), $max = maximum sessions (0 = unlimited),
 * $until = last valid day YYYY-MM-DD or '', $test = test group. Used by setup.php --add-code and the report page.
 */
function paq_add_access_code(array $cfg, string $note, int $max, string $until = '', bool $test = false): string {
    $note = paq_check_group_fields($note, $max, $until);
    $alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';           // no 0/O, 1/I
    $code = paq_modify_access_codes($cfg, function (array &$rows) use ($alphabet, $note, $max, $until, $test) {
        $have = array_map(fn($r) => paq_normalise_code($r['code']), $rows);
        do {
            $code = '';
            for ($k = 0; $k < 8; $k++) $code .= $alphabet[random_int(0, strlen($alphabet) - 1)];
        } while (in_array($code, $have, true));
        $rows[] = ['code' => $code, 'max_uses' => (string)$max, 'valid_until' => $until, 'note' => $note, 'test' => $test ? '1' : '0'];
        return $code;
    });
    return substr($code, 0, 4) . '-' . substr($code, 4);
}

/** Change name, maximum, end date and test flag of a code. Renaming changes the group of all its sessions in the report. */
function paq_update_access_code(array $cfg, string $code, string $note, int $max, string $until, bool $test): void {
    $note = paq_check_group_fields($note, $max, $until);
    $want = paq_normalise_code($code);
    paq_modify_access_codes($cfg, function (array &$rows) use ($want, $note, $max, $until, $test) {
        foreach ($rows as &$r) {
            if (paq_normalise_code($r['code']) === $want) {
                $r['note'] = $note; $r['max_uses'] = (string)$max; $r['valid_until'] = $until; $r['test'] = $test ? '1' : '0';
                return;
            }
        }
        throw new InvalidArgumentException('code not found');
    });
}

/** True if $table exists in the current SQLite or MySQL database. */
function paq_table_exists(PDO $pdo, string $table): bool {
    if (paq_is_sqlite($pdo)) {
        $st = $pdo->prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?");
        $st->execute([$table]);
        return (bool)$st->fetchColumn();
    }
    $st = $pdo->prepare('SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?');
    $st->execute([$table]);
    return (bool)$st->fetchColumn();
}

/** Remove a code. Refused if sessions were started with it (they would lose their group); end such a group with "valid until" instead. */
function paq_delete_access_code(array $cfg, PDO $pdo, string $code, bool $withSessions = false): void {
    $want = paq_normalise_code($code);
    $n = paq_code_uses($pdo)[$want]['n'] ?? 0;
    if ($n > 0 && !$withSessions) throw new InvalidArgumentException("$n session(s) were started with this code; deleting it would remove their group name. Set an end date in the past instead, or delete the group together with its sessions");
    if ($n > 0) {                                           // permanent: the sessions of this group with all their data
        paq_begin($pdo);
        try {
            $pids = "SELECT participant_id FROM participants WHERE access_code = " . $pdo->quote($want);
            $pres = "SELECT presentation_id FROM presentations WHERE participant_id IN ($pids)";
            $pdo->exec("DELETE FROM play_events WHERE presentation_id IN ($pres)");
            $pdo->exec("DELETE FROM interview_steps WHERE presentation_id IN ($pres)");
            $pdo->exec("DELETE FROM scale_answers WHERE presentation_id IN ($pres)");
            if (paq_table_exists($pdo, 'questionnaire_answers')) $pdo->exec("DELETE FROM questionnaire_answers WHERE presentation_id IN ($pres)");
            $pdo->exec("DELETE FROM ratings WHERE presentation_id IN ($pres)");
            $pdo->exec("UPDATE presentations SET repeat_of = NULL WHERE participant_id IN ($pids)");
            $pdo->exec("DELETE FROM presentations WHERE participant_id IN ($pids)");
            if (paq_table_exists($pdo, 'comments')) $pdo->exec("DELETE FROM comments WHERE participant_id IN ($pids)");
            $pdo->exec("DELETE FROM participants WHERE access_code = " . $pdo->quote($want));
            // repertory grid sessions of the group
            $rp = "SELECT participant_id FROM rgt_participants WHERE access_code = " . $pdo->quote($want);
            $rt = "SELECT triad_id FROM rgt_triads WHERE participant_id IN ($rp)";
            $rc = "SELECT construct_id FROM rgt_constructs WHERE participant_id IN ($rp)";
            $pdo->exec("DELETE FROM rgt_play_events WHERE triad_id IN ($rt)");
            $pdo->exec("DELETE FROM rgt_responses WHERE triad_id IN ($rt)");
            $pdo->exec("DELETE FROM rgt_judgements WHERE construct_id IN ($rc)");
            $pdo->exec("UPDATE rgt_constructs SET nearest_construct = NULL WHERE participant_id IN ($rp)");
            $pdo->exec("DELETE FROM rgt_constructs WHERE participant_id IN ($rp)");
            $pdo->exec("DELETE FROM rgt_triads WHERE participant_id IN ($rp)");
            $pdo->exec("DELETE FROM rgt_participants WHERE access_code = " . $pdo->quote($want));
            // generic survey sessions of the group (skip only when the table genuinely does not exist)
            $sp = "SELECT participant_id FROM survey_sessions WHERE access_code = " . $pdo->quote($want);
            $spr = "SELECT presentation_id FROM survey_presentations WHERE participant_id IN ($sp)";
            if (paq_table_exists($pdo, 'survey_sessions')) {
                if (paq_table_exists($pdo, 'survey_play_events')) $pdo->exec("DELETE FROM survey_play_events WHERE presentation_id IN ($spr)");
                if (paq_table_exists($pdo, 'survey_answers')) $pdo->exec("DELETE FROM survey_answers WHERE participant_id IN ($sp)");
                if (paq_table_exists($pdo, 'survey_presentations')) $pdo->exec("DELETE FROM survey_presentations WHERE participant_id IN ($sp)");
                $pdo->exec("DELETE FROM survey_sessions WHERE access_code = " . $pdo->quote($want));
            }
            paq_commit($pdo);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            throw $e;
        }
    }
    foreach (['group_settings', 'group_texts', 'group_clips'] as $t) {
        try { $pdo->prepare("DELETE FROM $t WHERE gcode = ?")->execute([$want]); } catch (Throwable $e) { /* table missing */ }
    }
    paq_modify_access_codes($cfg, function (array &$rows) use ($want) {
        $before = count($rows);
        $rows = array_values(array_filter($rows, fn($r) => paq_normalise_code($r['code']) !== $want));
        if (count($rows) === $before) throw new InvalidArgumentException('code not found');
    });
}

/** 'ok' | 'missing' | 'invalid' | 'expired' | 'used_up' */
function paq_code_status(PDO $pdo, array $cfg, string $code): string {
    $code = paq_normalise_code($code);
    if ($code === '') return $cfg['access']['require_code'] ? 'missing' : 'ok';
    $row = paq_access_codes($cfg)[$code] ?? null;
    if ($row === null) return 'invalid';
    $until = trim((string)($row['valid_until'] ?? ''));
    if ($until !== '' && gmdate('Y-m-d') > $until) return 'expired';
    $max = (int)($row['max_uses'] ?? 0);
    if ($max > 0) {
        if ((paq_code_uses($pdo)[$code]['n'] ?? 0) >= $max) return 'used_up';
    }
    return 'ok';
}

function paq_code_uses(PDO $pdo): array {
    // one use = one person; the sessions of the modules a person went through (PAQ, RGT, survey) share a person_id
    $persons = [];                                                      // person key => [code, all sessions finished]
    foreach (['participants', 'rgt_participants', 'survey_sessions'] as $table) {
        try {
            $rows = $pdo->query("SELECT COALESCE(person_id, participant_id) AS person, access_code, finished_at FROM $table WHERE access_code IS NOT NULL AND access_code <> ''")->fetchAll();
        } catch (Throwable $e) { continue; }                           // table missing before setup.php has run
        foreach ($rows as $r) {
            $k = $r['person'];
            $c = paq_normalise_code((string)$r['access_code']);
            if ($c === '') continue;
            $persons[$k] = ['code' => $c, 'done' => ($persons[$k]['done'] ?? true) && $r['finished_at'] !== null];
        }
    }
    $out = [];
    foreach ($persons as $p) {
        $out[$p['code']]['n'] = ($out[$p['code']]['n'] ?? 0) + 1;
        $out[$p['code']]['done'] = ($out[$p['code']]['done'] ?? 0) + ($p['done'] ? 1 : 0);
    }
    return $out;
}

/** Salted hash of the client IP; the salt is a random key in the private folder (not in git). */
function paq_ip_hash(array $cfg): string {
    $file = $cfg['_private_dir'] . '/ip_salt.key';
    $salt = is_file($file) ? trim((string)file_get_contents($file)) : '';
    if ($salt === '') {
        $salt = bin2hex(random_bytes(32));
        if (@file_put_contents($file, $salt) !== false) @chmod($file, 0600);
    }
    return hash_hmac('sha256', (string)($_SERVER['REMOTE_ADDR'] ?? ''), $salt);
}

/** True if this IP may start another session; old entries (> 1 hour) are deleted on the way. */
function paq_ip_allowed(PDO $pdo, array $cfg): bool {
    $max = (int)$cfg['access']['max_sessions_per_ip_hour'];
    if ($max <= 0) return true;
    $now = time();
    $pdo->prepare('DELETE FROM session_starts WHERE started_unix < ?')->execute([$now - 3600]);
    $st = $pdo->prepare('SELECT COUNT(*) FROM session_starts WHERE ip_hash = ?');
    $st->execute([paq_ip_hash($cfg)]);
    return (int)$st->fetchColumn() < $max;
}

function paq_ip_record(PDO $pdo, array $cfg): void {
    if ((int)$cfg['access']['max_sessions_per_ip_hour'] <= 0) return;
    $pdo->prepare('INSERT INTO session_starts (ip_hash, started_unix) VALUES (?, ?)')->execute([paq_ip_hash($cfg), time()]);
}

/** Seconds since the epoch of a timestamp written by paq_now(). */
function paq_ts(string $ts): float {
    return (float)(new DateTimeImmutable($ts))->format('U.u');
}

/**
 * Was the recording of this presentation played to the end? With min_play_fraction > 0, "ended" counts only
 * if it arrived at least that share of the clip duration after the first "play" (server time),
 * so a script cannot skip the listening.
 */
function paq_fully_played(PDO $pdo, array $cfg, int $presentationId): bool {
    $min = (float)$cfg['access']['min_play_fraction'] * (float)$cfg['stimuli']['clip_duration_s'];
    $st = $pdo->prepare('SELECT event, logged_at FROM play_events WHERE presentation_id = ? ORDER BY event_id');
    $st->execute([$presentationId]);
    $first = $ended = null;
    foreach ($st->fetchAll() as $r) {
        if ($r['event'] === 'play' && $first === null) $first = paq_ts($r['logged_at']);
        if ($r['event'] === 'ended') $ended = paq_ts($r['logged_at']);
    }
    if ($ended === null) return false;
    return !($min > 0 && ($first === null || $ended - $first < $min));
}
