<?php
// JSON API of the PAQ rating study.
// All requests go to api.php?r=<route>. No URL rewriting is needed.

declare(strict_types=1);

// Location of the private folder (configuration, database access, code).
// It is NOT inside the web folder:
//   - on the server, deploy.sh writes its path into private_path.php (not in git);
//   - in the repository (local testing), it is ../private next to public/.
$privateDir = is_file(__DIR__ . '/private_path.php') ? require __DIR__ . '/private_path.php' : dirname(__DIR__) . '/private';

require $privateDir . '/lib/config.php';
require $privateDir . '/lib/core.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

function out(array $data, int $status = 200): never {
    http_response_code($status);
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}

function fail(int $status, string $msg): never {
    out(['detail' => $msg], $status);
}

function body(): array {
    $raw = file_get_contents('php://input');
    $data = json_decode($raw ?: '{}', true);
    if (!is_array($data)) fail(400, 'invalid JSON');
    return $data;
}

function str_or_null($v, int $max): ?string {
    if ($v === null) return null;
    $v = trim((string)$v);
    return $v === '' ? null : mb_substr($v, 0, $max);
}

try {
    $cfg = paq_load_config($privateDir);
    $pdo = paq_db($cfg);
    $pdo->query('SELECT 1 FROM participants LIMIT 1');   // fails if setup.php has not been run
} catch (ConfigError $e) {
    error_log('[paq] configuration error: ' . $e->getMessage());
    fail(500, 'configuration error');
} catch (Throwable $e) {
    error_log('[paq] start-up error: ' . $e->getMessage());
    fail(500, 'server not set up (run php private/setup.php)');
}

function participant(PDO $pdo, string $pid, bool $lock = false): array {
    // FOR UPDATE serialises concurrent answers of the same participant (MariaDB/MySQL)
    $sql = 'SELECT * FROM participants WHERE participant_id = ?' . ($lock && !paq_is_sqlite($pdo) ? ' FOR UPDATE' : '');
    $st = $pdo->prepare($sql);
    $st->execute([$pid]);
    $p = $st->fetch();
    if (!$p) fail(404, 'unknown participant');
    return $p;
}

function presentation(PDO $pdo, string $pid, int $id): array {
    $st = $pdo->prepare('SELECT * FROM presentations WHERE presentation_id = ? AND participant_id = ?');
    $st->execute([$id, $pid]);
    $p = $st->fetch();
    if (!$p) fail(404, 'unknown presentation');
    return $p;
}

function finish(PDO $pdo, string $pid, string $reason): void {
    $pdo->prepare('UPDATE participants SET finished_at = ?, stop_reason = ? WHERE participant_id = ? AND finished_at IS NULL')
        ->execute([paq_now(), $reason, $pid]);
}

function count_remaining(PDO $pdo, string $pid): int {
    $st = $pdo->prepare('SELECT COUNT(*) FROM presentations p LEFT JOIN ratings r ON r.presentation_id = p.presentation_id
        WHERE p.participant_id = ? AND r.rating_id IS NULL');
    $st->execute([$pid]);
    return (int)$st->fetchColumn();
}

function next_item(PDO $pdo, array $p): array {
    if ($p['finished_at']) return ['done' => true, 'stop_reason' => $p['stop_reason']];
    $st = $pdo->prepare('SELECT p.*, c.filename FROM presentations p JOIN clips c ON c.clip_id = p.clip_id
        LEFT JOIN ratings r ON r.presentation_id = p.presentation_id
        WHERE p.participant_id = ? AND r.rating_id IS NULL ORDER BY p.order_index LIMIT 1');
    $st->execute([$p['participant_id']]);
    $it = $st->fetch();
    if (!$it) {
        finish($pdo, $p['participant_id'], 'completed');
        return ['done' => true, 'stop_reason' => 'completed'];
    }
    $pdo->prepare('UPDATE presentations SET presented_at = COALESCE(presented_at, ?) WHERE presentation_id = ?')
        ->execute([paq_now(), $it['presentation_id']]);
    $n = $pdo->prepare('SELECT COUNT(*) FROM presentations WHERE participant_id = ?');
    $n->execute([$p['participant_id']]);
    $total = (int)$n->fetchColumn();
    return ['done' => false, 'item' => [
        'presentation_id' => (int)$it['presentation_id'],
        'n_done' => (int)$it['order_index'] - 1,
        'n_total' => $total,
        'url' => 'audio/' . rawurlencode($it['filename']),
        'item_order' => json_decode($it['item_order'], true),
    ]];
}

/** Demographic answers: only the listed values are stored, anything else as NULL. */
function demographics(array $b): array {
    $allowed = [
        'age_group' => ['18-24', '25-34', '35-44', '45-54', '55-64', '65+', 'na'],
        'gender' => ['female', 'male', 'diverse', 'na'],
        'first_language' => ['de', 'en', 'other', 'na'],
        'sound_expertise' => ['none', 'hobby', 'professional', 'na'],
        'residence' => ['city', 'town', 'rural', 'na'],
    ];
    $v = [];
    foreach ($allowed as $k => $vals) $v[$k] = in_array($b[$k] ?? null, $vals, true) ? $b[$k] : null;
    $other = $v['first_language'] === 'other' ? str_or_null($b['first_language_other'] ?? null, 100) : null;
    return [$v['age_group'], $v['gender'], $v['first_language'], $other, $v['sound_expertise'], $v['residence']];
}

// ------------------------------------------------------------------ routes

$route = $_GET['r'] ?? '';
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';

// group settings ([group.NAME] in config.ini): by the code in the link, or by the participant's code
$groupCode = isset($_GET['c']) ? (string)$_GET['c'] : null;
if ($groupCode === null) {
    $raw = $method === 'POST' ? (json_decode(file_get_contents('php://input') ?: '{}', true) ?: []) : [];
    $pidForGroup = (string)($_GET['pid'] ?? ($raw['participant_id'] ?? ''));
    if (isset($raw['access_code']) && is_string($raw['access_code'])) $groupCode = $raw['access_code'];
    elseif ($pidForGroup !== '') {
        $st = $pdo->prepare('SELECT access_code FROM participants WHERE participant_id = ?');
        $st->execute([$pidForGroup]);
        $groupCode = $st->fetchColumn() ?: null;
    }
}
$cfg = paq_apply_group($cfg, $groupCode);

switch ("$method $route") {

case 'GET config':
    out(paq_public_config($cfg));

case 'GET health':
    out(['ok' => true, 'config_version' => $cfg['study']['config_version']]);

case 'GET access':
    // checked when the page opens, so that an inactive link is reported before the consent page
    out(['status' => paq_code_status($pdo, $cfg, (string)($_GET['c'] ?? '')), 'required' => (bool)$cfg['access']['require_code']]);

case 'POST session':
    $b = body();
    $lang = (string)($b['language'] ?? '');
    if (!in_array($lang, paq_offered_languages($cfg), true)) fail(400, 'unsupported language');
    $invited = in_array($b['invited_mode'] ?? null, ['online', 'in_person'], true) ? $b['invited_mode'] : null;
    // rate limit per IP and group code from the invitation link
    if (!paq_ip_allowed($pdo, $cfg)) fail(429, 'too_many_sessions');
    $code = null;
    if ($cfg['access']['require_code']) {
        $code = paq_normalise_code((string)($b['access_code'] ?? ''));
        $status = paq_code_status($pdo, $cfg, $code);
        if ($status !== 'ok') fail(403, "access_code_$status");
    }
    paq_begin($pdo);
    try {
        $pid = 'P-' . rtrim(strtr(base64_encode(random_bytes(9)), '+/', '-_'), '=');
        $ids = array_map('intval', $pdo->query('SELECT clip_id FROM clips ORDER BY clip_id')->fetchAll(PDO::FETCH_COLUMN));
        $at = $cfg['attention'];
        $plan = paq_plan_presentations($ids, (int)$cfg['stimuli']['clips_per_participant'],
            (bool)$cfg['stimuli']['randomise_order'], (bool)$at['enabled'], (int)$at['n_repeats'], (int)$at['min_gap'],
            (string)$cfg['paq']['item_order']);

        $hpSeq = null; $hpOut = [];
        if ($cfg['headphone_check']['enabled']) {
            // the answer key is kept in the private folder; only the sound files are public
            $manifest = $cfg['_private_dir'] . '/headphone_manifest.csv';
            if (!is_file($manifest)) throw new RuntimeException('headphone answer key missing (private/headphone_manifest.csv)');
            $stimuli = paq_read_csv($manifest);
            $hpSeq = [];
            for ($i = 0; $i < $cfg['headphone_check']['n_trials']; $i++) {
                $s = $stimuli[random_int(0, count($stimuli) - 1)];
                $hpSeq[] = ['file' => $s['filename'], 'target' => (int)$s['target']];
                $hpOut[] = ['trial' => $i + 1, 'url' => 'audio/headphone/' . rawurlencode($s['filename'])];
            }
        }
        $snapshot = $cfg; unset($snapshot['_private_dir']);
        $pdo->prepare('INSERT INTO participants (participant_id, invited_mode, language, started_at, headphone_sequence,
            headphones_model, hearing_problems, config_version, config_snapshot, user_agent, access_code,
            listening_device, listening_environment, age_group, gender, first_language, first_language_other,
            sound_expertise, residence)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')->execute([
            $pid, $invited, $lang, paq_now(), $hpSeq ? json_encode($hpSeq) : null,
            str_or_null($b['headphones_model'] ?? null, 200), str_or_null($b['hearing_problems'] ?? null, 200),
            (string)$cfg['study']['config_version'], json_encode($snapshot, JSON_UNESCAPED_UNICODE),
            str_or_null($_SERVER['HTTP_USER_AGENT'] ?? null, 500), $code,
            in_array($b['listening_device'] ?? null, ['headphones', 'speakers'], true) ? $b['listening_device'] : null,
            in_array($b['listening_environment'] ?? null, ['quiet', 'some_noise', 'noisy'], true) ? $b['listening_environment'] : null,
            ...demographics($b)]);
        $ins = $pdo->prepare('INSERT INTO presentations (participant_id, order_index, clip_id, is_repeat, repeat_of, item_order)
            VALUES (?,?,?,?,?,?)');
        $ids = [];                                   // order_index => presentation_id
        foreach ($plan as $row) {
            $ins->execute([$pid, $row['order_index'], $row['clip_id'], (int)$row['is_repeat'],
                $row['repeat_of'] !== null ? $ids[$row['repeat_of']] : null, json_encode($row['item_order'])]);
            $ids[$row['order_index']] = (int)$pdo->lastInsertId();
        }
        paq_ip_record($pdo, $cfg);
        paq_commit($pdo);
    } catch (Throwable $e) {
        paq_rollback($pdo);
        error_log('[paq] session: ' . $e->getMessage());
        fail(500, 'could not create session');
    }
    out(['participant_id' => $pid, 'headphone_trials' => $hpOut]);

case 'POST headphone':
    $pid = (string)($_GET['pid'] ?? '');
    $p = participant($pdo, $pid);
    if (!$cfg['headphone_check']['enabled']) out(['passed' => true]);
    if ($p['headphone_passed'] !== null) out(['passed' => (bool)$p['headphone_passed']]);
    $answers = body()['answers'] ?? null;
    $seq = json_decode((string)$p['headphone_sequence'], true) ?: [];
    if (!is_array($answers) || count($answers) !== count($seq)) fail(400, 'wrong number of answers');
    $score = 0;
    foreach ($seq as $i => $s) $score += ((int)$answers[$i] === $s['target']) ? 1 : 0;
    $passed = $score >= $cfg['headphone_check']['pass_min_correct'];
    $pdo->prepare('UPDATE participants SET headphone_answers = ?, headphone_score = ?, headphone_passed = ? WHERE participant_id = ?')
        ->execute([json_encode(array_map('intval', $answers)), $score, (int)$passed, $pid]);
    if (!$passed) finish($pdo, $pid, 'headphone_check');
    out(['passed' => $passed]);

case 'GET state':
    $p = participant($pdo, (string)($_GET['pid'] ?? ''));
    out(['language' => $p['language'],
         'headphone_passed' => $p['headphone_passed'] === null ? null : (bool)$p['headphone_passed'],
         'finished' => $p['finished_at'] !== null, 'stop_reason' => $p['stop_reason']]);

case 'GET next':
    $p = participant($pdo, (string)($_GET['pid'] ?? ''));
    if ($cfg['headphone_check']['enabled'] && !$p['headphone_passed'] && !$p['finished_at']) fail(409, 'headphone check not passed');
    out(next_item($pdo, $p));

case 'POST play':
    $b = body();
    $it = presentation($pdo, (string)($b['participant_id'] ?? ''), (int)($b['presentation_id'] ?? 0));
    $ev = $b['event'] ?? '';
    if (!in_array($ev, ['play', 'pause', 'ended'], true)) fail(400, 'invalid event');
    $pdo->prepare('INSERT INTO play_events (presentation_id, clip_id, event, at_ms, logged_at) VALUES (?,?,?,?,?)')
        ->execute([$it['presentation_id'], $it['clip_id'], $ev, isset($b['at_ms']) ? (int)$b['at_ms'] : null, paq_now()]);
    out(['ok' => true]);

case 'POST response':
    $b = body();
    $pid = (string)($b['participant_id'] ?? '');
    paq_begin($pdo);
    try {
        $p = participant($pdo, $pid, true);
        if ($p['finished_at']) throw new DomainException('409|session already finished');
        $it = presentation($pdo, $pid, (int)($b['presentation_id'] ?? 0));
        $chk = $pdo->prepare('SELECT 1 FROM ratings WHERE presentation_id = ?');
        $chk->execute([$it['presentation_id']]);
        if ($chk->fetch()) throw new DomainException('409|already rated');
        if ($cfg['stimuli']['require_full_play'] && !paq_fully_played($pdo, $cfg, (int)$it['presentation_id']))
            throw new DomainException('400|the recording must be played to the end');
        $r = $b['ratings'] ?? null;
        if (!is_array($r)) throw new DomainException('400|ratings missing');
        $vals = [];
        foreach (PAQ_KEYS as $k) {
            $v = $r[$k] ?? null;
            if (!is_int($v) || $v < 1 || $v > 5) throw new DomainException("400|rating for $k must be a whole number from 1 to 5");
            $vals[] = $v;
        }
        $lang = in_array($b['language'] ?? null, paq_offered_languages($cfg), true) ? $b['language'] : null;
        $pdo->prepare('INSERT INTO ratings (presentation_id, ' . implode(', ', PAQ_KEYS) . ', rt_ms, language, submitted_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')->execute([$it['presentation_id'], ...$vals,
            isset($b['rt_ms']) ? (int)$b['rt_ms'] : null, $lang, paq_now()]);
        $done = count_remaining($pdo, $pid) === 0;
        if ($done) finish($pdo, $pid, 'completed');
        paq_commit($pdo);
    } catch (DomainException $e) {
        paq_rollback($pdo);
        [$code, $msg] = explode('|', $e->getMessage(), 2);
        fail((int)$code, $msg);
    } catch (Throwable $e) {
        paq_rollback($pdo);
        error_log('[paq] response: ' . $e->getMessage());
        fail(500, 'could not save the answer');
    }
    out(['done' => $done, 'stop_reason' => $done ? 'completed' : null]);

default:
    fail(404, 'unknown route');
}
