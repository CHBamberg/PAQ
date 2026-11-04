<?php
// Database, planning of the presentations, ISO projection, access protection.

declare(strict_types=1);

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
    paq_begin($pdo);
    try {
        // the clip set may still change while no session has been started
        $started = (int)$pdo->query('SELECT COUNT(*) FROM participants')->fetchColumn() > 0;
        $get = $pdo->prepare('SELECT filename FROM clips WHERE clip_id = ?');
        $clips = paq_clips($cfg);
        foreach ($clips as $c) {
            $get->execute([$c['clip_id']]);
            $row = $get->fetch();
            $get->closeCursor();
            if ($row === false) {
                $pdo->prepare('INSERT INTO clips (clip_id, filename, label) VALUES (?,?,?)')
                    ->execute([$c['clip_id'], $c['filename'], $c['label']]);
            } elseif ($row['filename'] !== $c['filename']) {
                if ($started) {
                    throw new RuntimeException("clip {$c['clip_id']} is '{$row['filename']}' in the database but "
                        . "'{$c['filename']}' in the clips file, and sessions already exist. "
                        . 'Use a new (empty) database for a new clip set (setup.php --reset-data).');
                }
                $pdo->prepare('UPDATE clips SET filename = ?, label = ? WHERE clip_id = ?')
                    ->execute([$c['filename'], $c['label'], $c['clip_id']]);
            } else {
                $pdo->prepare('UPDATE clips SET label = ? WHERE clip_id = ?')->execute([$c['label'], $c['clip_id']]);
            }
        }
        $ids = array_map(fn($c) => (int)$c['clip_id'], $clips);
        $stale = array_values(array_filter(
            array_map('intval', $pdo->query('SELECT clip_id FROM clips')->fetchAll(PDO::FETCH_COLUMN)),
            fn($id) => !in_array($id, $ids, true)));
        if ($stale) {
            if ($started) {
                throw new RuntimeException('the database contains clips (clip_id ' . implode(', ', $stale)
                    . ') that are not in the clips file, and sessions already exist. '
                    . 'Use a new (empty) database for a new clip set (setup.php --reset-data).');
            }
            $pdo->prepare('DELETE FROM clips WHERE clip_id IN (' . implode(',', array_fill(0, count($stale), '?')) . ')')
                ->execute($stale);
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

/**
 * Create a new group code and append it to private/access_codes.csv. Returns the code as XXXX-XXXX.
 * $note = group name (also the key for [group.NAME] settings), $max = maximum sessions (0 = unlimited),
 * $until = last valid day YYYY-MM-DD or ''. Used by setup.php --add-code and the report page.
 */
function paq_add_access_code(array $cfg, string $note, int $max, string $until = ''): string {
    $note = trim((string)preg_replace('/[\x00-\x1f\x7f]+/u', ' ', $note));
    if ($note === '' || mb_strlen($note) > 60) throw new InvalidArgumentException('the group name must have 1 to 60 characters');
    if ($max < 0 || $max > 100000) throw new InvalidArgumentException('the maximum must be between 0 (unlimited) and 100000');
    if ($until !== '' && (!preg_match('/^\d{4}-\d{2}-\d{2}$/', $until) || !checkdate((int)substr($until, 5, 2), (int)substr($until, 8, 2), (int)substr($until, 0, 4))))
        throw new InvalidArgumentException('the end date must be YYYY-MM-DD');
    $file = paq_path($cfg, $cfg['access']['codes_file']);
    $alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';           // no 0/O, 1/I
    $h = @fopen($file, 'c+');
    if ($h === false) throw new RuntimeException("cannot write $file");
    try {
        flock($h, LOCK_EX);
        $existing = paq_access_codes($cfg);
        do {
            $code = '';
            for ($k = 0; $k < 8; $k++) $code .= $alphabet[random_int(0, strlen($alphabet) - 1)];
        } while (isset($existing[$code]));
        fseek($h, 0, SEEK_END);
        if (ftell($h) === 0) fputcsv($h, ['code', 'max_uses', 'valid_until', 'note'], ',', '"', '');
        fputcsv($h, [$code, $max, $until, $note], ',', '"', '');
        fflush($h);
        flock($h, LOCK_UN);
    } finally {
        fclose($h);
    }
    @chmod($file, 0600);
    return substr($code, 0, 4) . '-' . substr($code, 4);
}

/** 'ok' | 'missing' | 'invalid' | 'expired' | 'used_up' */
function paq_code_status(PDO $pdo, array $cfg, string $code): string {
    if (!$cfg['access']['require_code']) return 'ok';
    $code = paq_normalise_code($code);
    if ($code === '') return 'missing';
    $row = paq_access_codes($cfg)[$code] ?? null;
    if ($row === null) return 'invalid';
    $until = trim((string)($row['valid_until'] ?? ''));
    if ($until !== '' && gmdate('Y-m-d') > $until) return 'expired';
    $max = (int)($row['max_uses'] ?? 0);
    if ($max > 0) {
        $st = $pdo->prepare('SELECT COUNT(*) FROM participants WHERE access_code = ?');
        $st->execute([$code]);
        if ((int)$st->fetchColumn() >= $max) return 'used_up';
    }
    return 'ok';
}

function paq_code_uses(PDO $pdo): array {
    $rows = $pdo->query('SELECT access_code, COUNT(*) AS n, SUM(CASE WHEN finished_at IS NOT NULL THEN 1 ELSE 0 END) AS done
        FROM participants WHERE access_code IS NOT NULL GROUP BY access_code')->fetchAll();
    $out = [];
    foreach ($rows as $r) $out[$r['access_code']] = ['n' => (int)$r['n'], 'done' => (int)$r['done']];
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
