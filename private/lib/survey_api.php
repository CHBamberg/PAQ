<?php
// Routes and helpers for generic JSON questionnaire modules (kind = 'survey').
// Called by public/api.php when a link runs a survey module.

declare(strict_types=1);

/** Public config payload for a survey module. */
function survey_public_config(array $cfg, string $module): array {
    $mods = platform_modules($cfg['_private_dir']);
    $m = $mods[$module] ?? null;
    $info = $m['_survey'] ?? ['valid' => false, 'languages' => [], 'questions' => []];
    $studyLangs = paq_offered_languages($cfg);
    $validLangs = $info['languages'] ?? [];
    $langs = array_values(array_intersect($studyLangs, $validLangs));
    if (!$langs && in_array('en', $validLangs, true)) $langs = ['en'];
    $defLang = in_array($cfg['study']['default_language'], $langs, true) ? $cfg['study']['default_language'] : ($langs[0] ?? 'en');
    $kinds = [];
    foreach ($cfg['_run_modules'] ?? [] as $id) $kinds[$id] = $mods[$id]['kind'] ?? 'block';
    return [
        'module' => $module,
        'languages' => $langs ?: $studyLangs,
        'default_language' => $defLang,
        'block_mobile' => (bool)$cfg['device']['block_mobile'],
        'require_code' => (bool)$cfg['access']['require_code'],
        'interface' => [
            'pause_when_hidden' => (bool)$cfg['interface']['pause_when_hidden'],
            'pause_on_blur' => (bool)$cfg['interface']['pause_on_blur'],
            'demographics' => (bool)$cfg['interface']['demographics'],
            'annex_a2_required' => (bool)$cfg['interface']['annex_a2_required'],
            'listening_situation' => (bool)$cfg['interface']['listening_situation'],
            'show_credits' => (bool)$cfg['interface']['show_credits'],
            'participant_id' => (string)$cfg['interface']['participant_id'],
            'participant_id_param' => (string)$cfg['interface']['participant_id_param'],
        ],
        'group' => $cfg['_group'] ?? null,
        'test_group' => !empty($cfg['_test_group']),
        'modules' => $cfg['_run_modules'] ?? [],
        'module_kinds' => $kinds,
        'interviewer_enabled' => in_array('rgt', $cfg['_run_modules'] ?? [], true) && !empty($cfg['rgt']['interviewer_enabled']),
        'module_enabled' => platform_module_enabled($cfg, $module) && !empty($info['valid']),
        'questions' => $info['questions'] ?? [],
        'texts' => $cfg['_texts'] ?? new stdClass(),
    ];
}

function survey_session(PDO $pdo, string $pid, string $module, bool $lock = false): array {
    $sql = 'SELECT * FROM survey_sessions WHERE participant_id = ? AND module_id = ?' . ($lock && !paq_is_sqlite($pdo) ? ' FOR UPDATE' : '');
    $st = $pdo->prepare($sql);
    $st->execute([$pid, $module]);
    $row = $st->fetch();
    if (!$row) fail(404, 'unknown participant');
    return $row;
}

/** Validate and normalize submitted answers against the module's question schema. */
function survey_validate_answers(array $questions, array $given): array {
    $out = [];
    foreach ($questions as $q) {
        $qid = $q['id'];
        $req = $q['required'] !== false;
        $raw = $given[$qid] ?? null;

        if ($q['type'] === 'text') {
            $val = is_string($raw) ? trim(str_replace("\r\n", "\n", $raw)) : '';
            if ($val === '') {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (mb_strlen($val) > (int)$q['max_length']) {
                throw new DomainException("400|answer for $qid exceeds max length {$q['max_length']}");
            }
            $out[$qid] = $val;
        } elseif ($q['type'] === 'single') {
            if ($raw === null || $raw === '') {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (!is_string($raw) || !in_array($raw, $q['options'], true)) {
                throw new DomainException("400|invalid option for $qid");
            }
            $out[$qid] = $raw;
        } elseif ($q['type'] === 'multiple') {
            if ($raw === null || $raw === []) {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (!is_array($raw)) throw new DomainException("400|answer for $qid must be a list");
            $picked = [];
            foreach ($raw as $v) {
                if (!is_string($v) || !in_array($v, $q['options'], true)) {
                    throw new DomainException("400|invalid option for $qid");
                }
                if (!in_array($v, $picked, true)) $picked[] = $v;
            }
            if (!$picked && $req) throw new DomainException("400|answer for $qid is required");
            $out[$qid] = $picked ? json_encode($picked, JSON_UNESCAPED_UNICODE) : null;
        } elseif ($q['type'] === 'scale') {
            if ($raw === null || $raw === '') {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (!is_int($raw) || $raw < 1 || $raw > (int)$q['points']) {
                throw new DomainException("400|rating for $qid must be a whole number from 1 to {$q['points']}");
            }
            $out[$qid] = (string)$raw;
        }
    }
    return $out;
}

/** Handle one API request for a survey module. */
function survey_serve(array $cfg, PDO $pdo, string $route, string $method, string $module): void {
    $mods = platform_modules($cfg['_private_dir']);
    $m = $mods[$module] ?? null;
    $info = $m['_survey'] ?? ['valid' => false, 'questions' => []];
    if (!$info['valid'] && !in_array($route, ['config', 'health'], true)) fail(503, 'module_invalid');

    switch ("$method $route") {
    case 'GET config':
        out(survey_public_config($cfg, $module));

    case 'GET access':
        out(['status' => paq_code_status($pdo, $cfg, (string)($_GET['c'] ?? ''))]);

    case 'GET state':
        $p = survey_session($pdo, (string)($_GET['pid'] ?? ''), $module);
        out(['finished' => $p['finished_at'] !== null, 'access_code' => $p['access_code'], 'module' => $module]);

    case 'POST session':
        $b = body();
        $person = isset($b['person_id']) && is_string($b['person_id']) && $b['person_id'] !== ''
            ? follow_up_person($pdo, $b, $b['access_code'] ?? null) : null;
        $extId = external_id($pdo, $cfg, $b, $person);
        $code = null;
        if ($person === null) {
            if ($cfg['access']['require_code']) {
                $st = paq_code_status($pdo, $cfg, (string)($b['access_code'] ?? ''));
                if ($st !== 'ok') fail(403, 'access_code_' . $st);
            }
            $rawCode = trim((string)($b['access_code'] ?? ''));
            if ($rawCode !== '') $code = paq_normalise_code($rawCode);
            if (!paq_ip_allowed($pdo, $cfg)) fail(429, 'too_many_sessions');
        } else {
            $rawCode = trim((string)($b['access_code'] ?? ''));
            if ($rawCode !== '') $code = paq_normalise_code($rawCode);
        }
        $pid = 'P-' . rtrim(strtr(base64_encode(random_bytes(9)), '+/', '-_'), '=');
        $lang = in_array($b['language'] ?? null, paq_offered_languages($cfg), true)
            ? $b['language'] : ($info['languages'][0] ?? 'en');
        $invited = in_array($b['invited_mode'] ?? null, ['online', 'in_person'], true) ? $b['invited_mode'] : null;
        $iso = paq_iso_metadata($cfg);
        paq_begin($pdo);
        try {
            $pdo->prepare('INSERT INTO survey_sessions (participant_id, module_id, person_id, external_id, access_code,
                invited_mode, language, started_at, headphones_model, hearing_problems, listening_device, listening_environment,
                age_group, gender, first_language, first_language_other, sound_expertise, residence,
                site_relation, participant_type, environment_source, environment_indoor, study_type,
                config_version, user_agent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')
                ->execute([
                    $pid, $module, $person ?? $pid, $extId, $code, $invited, $lang, paq_now(),
                    str_or_null($b['headphones_model'] ?? null, 200),
                    str_or_null($b['hearing_problems'] ?? null, 200),
                    in_array($b['listening_device'] ?? null, ['headphones', 'speakers'], true) ? $b['listening_device'] : null,
                    in_array($b['listening_environment'] ?? null, ['quiet', 'some_noise', 'noisy'], true) ? $b['listening_environment'] : null,
                    ...demographics($b), ...annex_a2($b),
                    $iso['environment_source'], paq_indoor_db($iso['environment_indoor']), $iso['study_type'],
                    (string)$cfg['study']['config_version'], str_or_null($_SERVER['HTTP_USER_AGENT'] ?? null, 500),
                ]);
            if ($person === null) paq_ip_record($pdo, $cfg);
            paq_commit($pdo);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            error_log('[paq] survey session: ' . $e->getMessage());
            fail(500, 'could not start the session');
        }
        out(['participant_id' => $pid, 'person_id' => $person ?? $pid, 'volume_url' => null, 'questions' => $info['questions']]);

    case 'POST response':
        $b = body();
        $pid = (string)($b['participant_id'] ?? '');
        paq_begin($pdo);
        try {
            $p = survey_session($pdo, $pid, $module, true);
            if ($p['finished_at']) throw new DomainException('409|session already finished');
            $given = $b['answers'] ?? null;
            if (!is_array($given)) throw new DomainException('400|answers missing');
            $clean = survey_validate_answers($info['questions'], $given);
            $now = paq_now();
            $ins = $pdo->prepare('INSERT INTO survey_answers (participant_id, module_id, question_id, answer_text, submitted_at) VALUES (?,?,?,?,?)');
            foreach ($clean as $qid => $ans) {
                $ins->execute([$pid, $module, $qid, $ans, $now]);
            }
            $pdo->prepare('UPDATE survey_sessions SET finished_at = ?, stop_reason = ? WHERE participant_id = ?')
                ->execute([$now, 'completed', $pid]);
            paq_commit($pdo);
        } catch (DomainException $e) {
            paq_rollback($pdo);
            [$code, $msg] = explode('|', $e->getMessage(), 2);
            fail((int)$code, $msg);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            error_log('[paq] survey response: ' . $e->getMessage());
            fail(500, 'could not save the answers');
        }
        out(['done' => true, 'stop_reason' => 'completed']);

    default:
        fail(404, 'unknown route');
    }
}
