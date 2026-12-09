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
require $privateDir . '/lib/platform.php';
require $privateDir . '/lib/rgt.php';
require $privateDir . '/lib/security.php';

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
paq_security_headers(isApi: true);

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
    $cfg = platform_apply_db($cfg, $pdo);                // settings, terms and texts changed in the admin area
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

function session_cfg(array $p, array $cfg, string $privateDir): array {
    $snap = json_decode((string)($p['config_snapshot'] ?? ''), true);
    if (!is_array($snap) || !isset($snap['stimuli'], $snap['study'], $snap['paq'])) return $cfg;
    $snap['_private_dir'] = $privateDir;
    if (!isset($snap['_frozen_clip_steps'])) $snap['_legacy_snapshot'] = true;
    return $snap;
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

function next_item(PDO $pdo, array $p, array $cfg = []): array {
    if ($p['finished_at']) return ['done' => true, 'stop_reason' => $p['stop_reason']];
    $st = $pdo->prepare('SELECT p.*, c.filename, c.label FROM presentations p JOIN clips c ON c.clip_id = p.clip_id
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
    $swMode = $cfg ? paq_soundwalk_mode($cfg) : 'clip';
    $qmods = $cfg ? platform_clip_questions($cfg) : [];
    $smods = $cfg ? platform_clip_scales($cfg) : [];
    $item = [
        'presentation_id' => (int)$it['presentation_id'],
        'n_done' => (int)$it['order_index'] - 1,
        'n_total' => $total,
        'url' => 'audio/' . rawurlencode($it['filename']),
        'soundwalk_mode' => $swMode,
        'item_order' => json_decode($it['item_order'], true),
        // steps on the page of this clip/station (the player stays). Questionnaire modules run on every
        // sound/station (repeats included); interview and scale modules keep legacy skip-on-repeat semantics.
        'steps' => array_values(array_filter($cfg ? platform_clip_steps($cfg) : ['paq'],
            fn($s) => $s === 'paq' || isset($qmods[$s]) || !(int)$it['is_repeat'])),
        'scales' => (int)$it['is_repeat'] || !$cfg ? new stdClass : (object)array_map(fn($s) => ['points' => (int)$s['points'], 'items' => $s['items']], $smods),
        'questions' => $cfg ? (object)$qmods : new stdClass,
    ];
    if ($swMode === 'soundwalk') {
        $item['label'] = ($it['label'] ?? '') !== '' ? $it['label'] : $it['filename'];
    }
    return ['done' => false, 'item' => $item];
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

/**
 * ISO/TS 12913-2 Annex A.2 classification, PAQ sessions only: site_relation (resident | visitor | na) and
 * participant_type (lay | expert | na). Anything else, or no answer, is NULL. Returns [site_relation, participant_type].
 */
function annex_a2(array $b): array {
    $site = in_array($b['site_relation'] ?? null, ['resident', 'visitor', 'na'], true) ? $b['site_relation'] : null;
    $type = in_array($b['participant_type'] ?? null, ['lay', 'expert', 'na'], true) ? $b['participant_type'] : null;
    return [$site, $type];
}

/**
 * A later module of a person who has already finished an earlier one: the browser sends the person_id of that session.
 * Returns the person id, or null for a new person. The earlier session must be finished and have the same group code.
 */
function follow_up_person(PDO $pdo, array $b, ?string $code): ?string {
    $first = (string)($b['person_id'] ?? '');
    if ($first === '') return null;
    foreach (['participants', 'rgt_participants', 'survey_sessions'] as $table) {
        try {
            $st = $pdo->prepare("SELECT participant_id, person_id, access_code, finished_at FROM $table WHERE participant_id = ?");
            $st->execute([$first]);
            $r = $st->fetch();
        } catch (Throwable $e) { $r = false; }
        if (!$r) continue;
        if ($r['finished_at'] === null) fail(409, 'the earlier part is not finished');
        if (paq_normalise_code((string)($r['access_code'] ?? '')) !== paq_normalise_code((string)($code ?? ''))) fail(403, 'invalid follow-up');
        return $r['person_id'] ?: $r['participant_id'];
    }
    fail(404, 'unknown person');
}

// ------------------------------------------------------------------ routes

$route = $_GET['r'] ?? '';
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';

// group settings ([group.NAME] in config.ini): by the code in the link, or by the participant's code
$groupCode = isset($_GET['c']) ? (string)$_GET['c'] : null;
$raw = $method === 'POST' ? (json_decode(file_get_contents('php://input') ?: '{}', true) ?: []) : [];
$pidForGroup = (string)($_GET['pid'] ?? ($raw['participant_id'] ?? ''));
$pidModule = null;                                   // module of the session a request is about
$pidSurveyLegacy = false;                            // true when pid belongs to a legacy survey_sessions row
if ($pidForGroup !== '') {
    foreach (['participants' => 'paq', 'rgt_participants' => 'rgt', 'survey_sessions' => null] as $table => $mod) {
        try {
            $cols = $mod === null ? 'access_code, module_id' : 'access_code';
            $st = $pdo->prepare("SELECT $cols FROM $table WHERE participant_id = ?");
            $st->execute([$pidForGroup]);
            $row = $st->fetch();
        } catch (Throwable $e) { $row = false; }
        if ($row) { $pidModule = $mod ?? $row['module_id']; $pidSurveyLegacy = $mod === null; if ($groupCode === null) $groupCode = $row['access_code'] ?: null; break; }
    }
}
if ($groupCode === null && isset($raw['access_code']) && is_string($raw['access_code'])) $groupCode = $raw['access_code'];
$cfg = platform_apply_group_db($cfg, $pdo, $groupCode);       // group settings from the admin area
$cfg = paq_apply_group($cfg, $groupCode);                    // then [group.NAME] from config.ini

// Test groups (access_codes.csv, column test): listening is not enforced, so a tester can answer without waiting for the recordings.
$cfg['_test_group'] = false;
if ($groupCode !== null && $groupCode !== '') {
    $codeRow = paq_access_codes($cfg)[paq_normalise_code($groupCode)] ?? null;
    if ($codeRow && paq_code_is_test($codeRow)) {
        $cfg['_test_group'] = true;
        $cfg['stimuli']['require_full_play'] = false;
        $cfg['rgt']['require_full_play'] = false;
        $cfg['access']['min_play_fraction'] = 0.0;
    }
}

// a link runs one module: the first enabled one (PAQ before RGT)
// a link runs all its modules one after the other; a request goes to the module it is about
$runModules = platform_run_modules($cfg);
$cfg['_run_modules'] = $runModules;
$module = $runModules[0] ?? 'paq';
if ($pidModule !== null) $module = $pidModule;
elseif ($route === 'config' && isset($_GET['module'])) $module = (string)$_GET['module'];
elseif ($method === 'POST' && $route === 'session' && isset($raw['module'])) $module = (string)$raw['module'];
if ($runModules && !in_array($module, $runModules, true) && !$pidSurveyLegacy && !($pidModule !== null && $route !== 'session')) fail(400, 'module not available');
if ($route === 'texts' && $method === 'GET') {
    out(platform_module_texts($cfg['_private_dir'], null, paq_offered_languages($cfg)));
}
if ($route === 'interviewer_check') {                 // the interviewer password is checked before anything is asked
    require_once $privateDir . '/lib/rgt_api.php';
    out(['ok' => in_array('rgt', $runModules, true) && (bool)$cfg['rgt']['interviewer_enabled'] && rgt_interviewer_ok($cfg)]);
}
/**
 * The participant's own identifier (interface.participant_id = "ask" or "url"). "off" (the default) keeps sessions anonymous:
 * whatever a browser sends is ignored. A later module takes the identifier over from the first session. Letters, digits . _ -
 * only, so it cannot hold a free-text name, and it is safe in the CSV exports.
 */
function external_id(PDO $pdo, array $cfg, array $b, ?string $person): ?string {
    if (($cfg['interface']['participant_id'] ?? 'off') === 'off') return null;
    if ($person !== null) {
        foreach (['participants', 'rgt_participants', 'survey_sessions'] as $table) {
            try {
                $st = $pdo->prepare("SELECT external_id FROM $table WHERE participant_id = ?");
                $st->execute([$person]);
                $r = $st->fetch();
            } catch (Throwable $e) { $r = false; }
            if ($r) return ($r['external_id'] ?? '') !== '' ? $r['external_id'] : null;
        }
        return null;
    }
    $id = trim((string)($b['external_id'] ?? ''));
    if ($id === '') fail(400, 'participant_id_required');
    if (!preg_match('/^[A-Za-z0-9._-]{1,40}$/', $id)) fail(400, 'participant_id_invalid');
    return $id;
}

if ($module === 'rgt') {
    require_once $privateDir . '/lib/rgt_api.php';
    rgt_serve($cfg, $pdo, $route, $method, __DIR__ . '/audio');
}
$allMods = platform_modules($privateDir);
if (($pidSurveyLegacy && $route !== 'session') || ($allMods[$module]['kind'] ?? '') === 'survey') {
    require_once $privateDir . '/lib/survey_api.php';
    survey_serve($cfg, $pdo, $route, $method, $module, __DIR__ . '/audio');
}

// a module that is switched off in the admin area serves nothing but its config (the page then says so);
// clip-step modules still run on the clip page without PAQ, and underway sessions can always finish
if (!platform_module_enabled($cfg, 'paq') && !platform_clip_steps($cfg) && !($pidModule === 'paq' && $route !== 'session') && !in_array($route, ['config', 'health'], true)) fail(503, 'module_disabled');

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
    $rawCode = trim((string)($b['access_code'] ?? ''));
    $code = $rawCode !== '' ? paq_normalise_code($rawCode) : null;
    $person = follow_up_person($pdo, $b, $code);                // set if this is the second module of a person
    $extId = external_id($pdo, $cfg, $b, $person);              // null if the group is anonymous
    if ($person === null) {
        // rate limit per IP and group code from the invitation link
        if (!paq_ip_allowed($pdo, $cfg)) fail(429, 'too_many_sessions');
        if ($code !== null || $cfg['access']['require_code']) {
            $status = paq_code_status($pdo, $cfg, (string)$code);
            if ($status !== 'ok') fail(403, "access_code_$status");
        }
    }
    paq_begin($pdo);
    try {
        $pid = 'P-' . rtrim(strtr(base64_encode(random_bytes(9)), '+/', '-_'), '=');
        $swMode = paq_soundwalk_mode($cfg);
        $ids = platform_clip_ids($pdo, $cfg, 'paq', $swMode === 'soundwalk' ? null : __DIR__ . '/audio');
        $at = $cfg['attention'];
        $plan = paq_plan_presentations($ids, (int)$cfg['stimuli']['clips_per_participant'],
            (bool)$cfg['stimuli']['randomise_order'], (bool)$at['enabled'], (int)$at['n_repeats'], (int)$at['min_gap'],
            (string)$cfg['paq']['item_order']);

        $volumeUrl = null;
        if ($swMode !== 'soundwalk') {
            // clip for the volume-setting page: a random study clip (the page plays its first seconds)
            $names = [];
            if ($ids) {
                $qs = implode(',', array_fill(0, count($ids), '?'));
                $st = $pdo->prepare("SELECT filename FROM clips WHERE clip_id IN ($qs)");
                $st->execute($ids);
                $names = $st->fetchAll(PDO::FETCH_COLUMN);
            }
            if (!$names) { paq_rollback($pdo); fail(503, 'no_clips'); }
            $volumeUrl = 'audio/' . rawurlencode($names[random_int(0, count($names) - 1)]);
        } elseif (!$ids) {
            paq_rollback($pdo); fail(503, 'no_clips');
        }
        $snapshot = $cfg; unset($snapshot['_private_dir']);
        $snapshot['_frozen_clip_steps'] = platform_clip_steps($cfg);
        $snapshot['_frozen_clip_questions'] = platform_clip_questions($cfg);
        $snapshot['_frozen_clip_scales'] = platform_clip_scales($cfg);
        $iso = paq_iso_metadata($cfg);                 // ISO/TS 12913-2 A.3, from the settings of this session's group
        $pdo->prepare('INSERT INTO participants (participant_id, invited_mode, language, started_at,
            headphones_model, hearing_problems, config_version, config_snapshot, user_agent, access_code,
            listening_device, listening_environment, age_group, gender, first_language, first_language_other,
            sound_expertise, residence, site_relation, participant_type, person_id, external_id, environment_source, environment_indoor, study_type)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')->execute([
            $pid, $invited, $lang, paq_now(),
            str_or_null($b['headphones_model'] ?? null, 200), str_or_null($b['hearing_problems'] ?? null, 200),
            (string)$cfg['study']['config_version'], json_encode($snapshot, JSON_UNESCAPED_UNICODE),
            str_or_null($_SERVER['HTTP_USER_AGENT'] ?? null, 500), $code,
            in_array($b['listening_device'] ?? null, ['headphones', 'speakers'], true) ? $b['listening_device'] : null,
            in_array($b['listening_environment'] ?? null, ['quiet', 'some_noise', 'noisy'], true) ? $b['listening_environment'] : null,
            ...demographics($b), ...annex_a2($b), $person ?? $pid, $extId,
            $iso['environment_source'], paq_indoor_db($iso['environment_indoor']), $iso['study_type']]);
        $ins = $pdo->prepare('INSERT INTO presentations (participant_id, order_index, clip_id, is_repeat, repeat_of, item_order)
            VALUES (?,?,?,?,?,?)');
        $ids = [];                                   // order_index => presentation_id
        foreach ($plan as $row) {
            $ins->execute([$pid, $row['order_index'], $row['clip_id'], (int)$row['is_repeat'],
                $row['repeat_of'] !== null ? $ids[$row['repeat_of']] : null, json_encode($row['item_order'])]);
            $ids[$row['order_index']] = (int)$pdo->lastInsertId();
        }
        if ($person === null) paq_ip_record($pdo, $cfg);
        paq_commit($pdo);
    } catch (Throwable $e) {
        paq_rollback($pdo);
        error_log('[paq] session: ' . $e->getMessage());
        fail(500, 'could not create session');
    }
    out(['participant_id' => $pid, 'volume_url' => $volumeUrl, 'soundwalk_mode' => $swMode]);

case 'GET state':
    $p = participant($pdo, (string)($_GET['pid'] ?? ''));
    out(['module' => 'paq', 'access_code' => (string)($p['access_code'] ?? ''), 'language' => $p['language'],
         'finished' => $p['finished_at'] !== null, 'stop_reason' => $p['stop_reason']]);

case 'GET next':
    $p = participant($pdo, (string)($_GET['pid'] ?? ''));
    out(next_item($pdo, $p, session_cfg($p, $cfg, $privateDir)));

case 'POST interview':
    $b = body();
    $p = participant($pdo, (string)($b['participant_id'] ?? ''));
    $it = presentation($pdo, (string)($b['participant_id'] ?? ''), (int)($b['presentation_id'] ?? 0));
    $ev = $b['event'] ?? '';
    if (!in_array($ev, ['shown', 'done'], true)) fail(400, 'invalid event');
    if (!in_array('interview', platform_clip_steps(session_cfg($p, $cfg, $privateDir)), true)) fail(400, 'interview not available');
    $pdo->prepare('INSERT INTO interview_steps (presentation_id, event, logged_at) VALUES (?,?,?)')->execute([$it['presentation_id'], $ev, paq_now()]);
    out(['ok' => true]);

case 'POST play':
    $b = body();
    $p = participant($pdo, (string)($b['participant_id'] ?? ''));
    $it = presentation($pdo, (string)($b['participant_id'] ?? ''), (int)($b['presentation_id'] ?? 0));
    $ev = $b['event'] ?? '';
    if (!in_array($ev, ['play', 'pause', 'ended'], true)) fail(400, 'invalid event');
    if (paq_soundwalk_mode(session_cfg($p, $cfg, $privateDir)) === 'soundwalk') out(['ok' => true]);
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
        $cfg = session_cfg($p, $cfg, $privateDir);
        $it = presentation($pdo, $pid, (int)($b['presentation_id'] ?? 0));
        $chk = $pdo->prepare('SELECT 1 FROM ratings WHERE presentation_id = ?');
        $chk->execute([$it['presentation_id']]);
        if ($chk->fetch()) throw new DomainException('409|already rated');
        if (paq_soundwalk_mode($cfg) !== 'soundwalk' && $cfg['stimuli']['require_full_play'] && !paq_fully_played($pdo, $cfg, (int)$it['presentation_id']))
            throw new DomainException('400|the recording must be played to the end');
        $paqOn = in_array('paq', platform_clip_steps($cfg), true);
        $fmt = $paqOn ? paq_response_format($cfg) : 'none';
        $vals = null;
        $isoP = null;
        $isoE = null;
        if (!$paqOn) {
            // clip_step-only mode: ratings row marks completion with NULL PAQ columns
        } elseif ($fmt === 'circumplex') {
            $isoP = $b['iso_pleasant'] ?? null;
            $isoE = $b['iso_eventful'] ?? null;
            foreach (['iso_pleasant' => $isoP, 'iso_eventful' => $isoE] as $k => $v) {
                if ((!is_int($v) && !is_float($v)) || !is_finite((float)$v))
                    throw new DomainException("400|$k must be a finite number");
                if ((float)$v < -1.0 || (float)$v > 1.0)
                    throw new DomainException("400|$k must be between -1 and 1");
            }
            $isoP = round((float)$isoP, 4);
            $isoE = round((float)$isoE, 4);
        } else {
            $r = $b['ratings'] ?? null;
            if (!is_array($r)) throw new DomainException('400|ratings missing');
            $vals = [];
            foreach (PAQ_KEYS as $k) {
                $v = $r[$k] ?? null;
                if (!is_int($v) || $v < 1 || $v > 5) throw new DomainException("400|rating for $k must be a whole number from 1 to 5");
                $vals[] = $v;
            }
        }
        // rating scales of the other modules on this clip page (e.g. PRSS-SF): all items are required; not asked for repeated recordings
        $scaleRows = [];
        if (!(int)$it['is_repeat']) {
            $given = is_array($b['scales'] ?? null) ? $b['scales'] : [];
            foreach (platform_clip_scales($cfg) as $mid => $sc) {
                $a = is_array($given[$mid] ?? null) ? $given[$mid] : [];
                foreach ($sc['items'] as $k) {
                    $v = $a[$k] ?? null;
                    if (!is_int($v) || $v < 1 || $v > (int)$sc['points']) throw new DomainException("400|answer for $k must be a whole number from 1 to {$sc['points']}");
                    $scaleRows[] = [$mid, $k, $v];
                }
            }
        }
        // per-sound/per-station questionnaire modules (e.g. fixed ISO/TS 12913-2 context): validated and stored atomically
        $qGiven = is_array($b['questions'] ?? null) ? $b['questions'] : [];
        $qRows = [];
        foreach (platform_clip_questions($cfg) as $mid => $qs) {
            $chkQ = $pdo->prepare('SELECT 1 FROM questionnaire_answers WHERE presentation_id = ? AND module_id = ? LIMIT 1');
            $chkQ->execute([$it['presentation_id'], $mid]);
            if ($chkQ->fetch()) throw new DomainException("409|already answered ($mid)");
            $a = is_array($qGiven[$mid] ?? null) ? $qGiven[$mid] : [];
            $clean = platform_validate_questions($qs, $a);
            foreach ($clean as $qid => $ans) $qRows[] = [$mid, (string)$qid, $ans];
        }
        $lang = in_array($b['language'] ?? null, paq_offered_languages($cfg), true) ? $b['language'] : null;
        $rtMs = isset($b['rt_ms']) ? (int)$b['rt_ms'] : null;
        $now = paq_now();
        [$gpsLat, $gpsLng, $gpsAcc, $gpsTs] = paq_validate_gps($cfg, $b['gps'] ?? null, $now);
        if (!$paqOn) {
            $pdo->prepare('INSERT INTO ratings (presentation_id, response_format, rt_ms, language, submitted_at, latitude, longitude, accuracy_m, gps_timestamp)
                VALUES (?,?,?,?,?,?,?,?,?)')->execute([$it['presentation_id'], 'none', $rtMs, $lang, $now, $gpsLat, $gpsLng, $gpsAcc, $gpsTs]);
        } elseif ($fmt === 'circumplex') {
            $pdo->prepare('INSERT INTO ratings (presentation_id, response_format, iso_pleasant, iso_eventful, rt_ms, language, submitted_at, latitude, longitude, accuracy_m, gps_timestamp)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)')->execute([$it['presentation_id'], 'circumplex', $isoP, $isoE, $rtMs, $lang, $now, $gpsLat, $gpsLng, $gpsAcc, $gpsTs]);
        } else {
            $pdo->prepare('INSERT INTO ratings (presentation_id, ' . implode(', ', PAQ_KEYS) . ', response_format, rt_ms, language, submitted_at, latitude, longitude, accuracy_m, gps_timestamp)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')->execute([$it['presentation_id'], ...$vals, 'items', $rtMs, $lang, $now, $gpsLat, $gpsLng, $gpsAcc, $gpsTs]);
        }
        foreach ($scaleRows as [$mid, $k, $v])
            $pdo->prepare('INSERT INTO scale_answers (presentation_id, module_id, item_key, value, submitted_at) VALUES (?,?,?,?,?)')->execute([$it['presentation_id'], $mid, $k, $v, paq_now()]);
        foreach ($qRows as [$mid, $qid, $ans])
            $pdo->prepare('INSERT INTO questionnaire_answers (presentation_id, module_id, question_id, answer_text, submitted_at) VALUES (?,?,?,?,?)')->execute([$it['presentation_id'], $mid, $qid, $ans, $now]);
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

case 'POST comment':
    $b = body();
    $pid = (string)($b['participant_id'] ?? '');
    paq_begin($pdo);
    try {
        $p = participant($pdo, $pid, true);
        if ($p['finished_at']) throw new DomainException('409|session already finished');
        
        $maxLen = (int)($cfg['comment']['max_length'] ?? 500);
        $optional = (bool)($cfg['comment']['optional'] ?? true);
        $commentTextRaw = $b['comment_text'] ?? null;
        
        // Validate: if not optional and no text provided
        if (!$optional && ($commentTextRaw === null || trim((string)$commentTextRaw) === '')) {
            throw new DomainException('400|comment required');
        }
        
        // Validate: if text provided but too long
        if ($commentTextRaw !== null) {
            $commentTextRaw = (string)$commentTextRaw;
            if (mb_strlen($commentTextRaw) > $maxLen) {
                throw new DomainException('400|comment too long');
            }
        }
        
        // Process comment: null if empty and optional, otherwise trimmed text
        $commentText = $commentTextRaw === null ? null : trim($commentTextRaw);
        if ($commentText === '' && $optional) {
            $commentText = null;
        }
        
        $pdo->prepare('INSERT INTO comments (participant_id, comment_text, logged_at) VALUES (?,?,?)')
            ->execute([$pid, $commentText, paq_now()]);
        paq_commit($pdo);
    } catch (DomainException $e) {
        paq_rollback($pdo);
        [$code, $msg] = explode('|', $e->getMessage(), 2);
        fail((int)$code, $msg);
    } catch (Throwable $e) {
        paq_rollback($pdo);
        error_log('[paq] comment: ' . $e->getMessage());
        fail(500, 'could not save the comment');
    }
    out(['ok' => true]);

default:
    fail(404, 'unknown route');
}
