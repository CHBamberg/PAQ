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
        'clip_duration_s' => (float)$cfg['stimuli']['clip_duration_s'],
        'volume_seconds' => (float)$cfg['stimuli']['volume_seconds'],
        'require_full_play' => (bool)$cfg['stimuli']['require_full_play'],
        'allow_replay' => (bool)($cfg['stimuli']['allow_replay'] ?? true),
        'stimuli' => ['clips_per_participant' => (int)($cfg['stimuli']['clips_per_participant'] ?? 0)],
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
        'soundwalk_mode' => paq_soundwalk_mode($cfg),
        'gps_enabled' => (paq_soundwalk_mode($cfg) === 'soundwalk' && !empty($cfg['soundwalk']['gps_enabled'])),
        'gps_accuracy_min_m' => (float)($cfg['soundwalk']['gps_accuracy_min_m'] ?? 50),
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

function survey_presentation(PDO $pdo, string $pid, int $presId): array {
    $st = $pdo->prepare('SELECT * FROM survey_presentations WHERE presentation_id = ? AND participant_id = ?');
    $st->execute([$presId, $pid]);
    $row = $st->fetch();
    if (!$row) fail(404, 'unknown presentation');
    return $row;
}

function survey_fully_played(PDO $pdo, array $cfg, int $presentationId): bool {
    $min = (float)$cfg['access']['min_play_fraction'] * (float)$cfg['stimuli']['clip_duration_s'];
    $st = $pdo->prepare('SELECT event, logged_at FROM survey_play_events WHERE presentation_id = ? ORDER BY event_id');
    $st->execute([$presentationId]);
    $first = $ended = null;
    foreach ($st->fetchAll() as $r) {
        if ($r['event'] === 'play' && $first === null) $first = paq_ts($r['logged_at']);
        if ($r['event'] === 'ended') $ended = paq_ts($r['logged_at']);
    }
    if ($ended === null) return false;
    return !($min > 0 && ($first === null || $ended - $first < $min));
}

function survey_count_remaining(PDO $pdo, string $pid): int {
    $st = $pdo->prepare('SELECT COUNT(*) FROM survey_presentations p
        WHERE p.participant_id = ? AND NOT EXISTS (SELECT 1 FROM survey_answers a WHERE a.presentation_id = p.presentation_id)');
    $st->execute([$pid]);
    return (int)$st->fetchColumn();
}

function survey_next_item(PDO $pdo, array $p, array $cfg = []): array {
    if ($p['finished_at']) return ['done' => true, 'stop_reason' => $p['stop_reason']];
    $pid = $p['participant_id'];
    $totSt = $pdo->prepare('SELECT COUNT(*) FROM survey_presentations WHERE participant_id = ?');
    $totSt->execute([$pid]);
    $total = (int)$totSt->fetchColumn();
    $swMode = $cfg ? paq_soundwalk_mode($cfg) : 'clip';
    if ($total === 0) {
        // Standalone questionnaire without recordings
        $ansChk = $pdo->prepare('SELECT 1 FROM survey_answers WHERE participant_id = ? LIMIT 1');
        $ansChk->execute([$pid]);
        if ($ansChk->fetch()) {
            $pdo->prepare('UPDATE survey_sessions SET finished_at = ?, stop_reason = ? WHERE participant_id = ? AND finished_at IS NULL')
                ->execute([paq_now(), 'completed', $pid]);
            return ['done' => true, 'stop_reason' => 'completed'];
        }
        return [
            'done' => false,
            'item' => [
                'presentation_id' => null,
                'clip_id' => null,
                'standalone' => true,
                'soundwalk_mode' => $swMode,
                'order_index' => 1,
                'n_done' => 0,
                'n_total' => 1,
            ],
        ];
    }
    $st = $pdo->prepare('SELECT p.* FROM survey_presentations p
        WHERE p.participant_id = ? AND NOT EXISTS (SELECT 1 FROM survey_answers a WHERE a.presentation_id = p.presentation_id)
        ORDER BY p.order_index LIMIT 1');
    $st->execute([$pid]);
    $row = $st->fetch();
    if (!$row) {
        $pdo->prepare('UPDATE survey_sessions SET finished_at = ?, stop_reason = ? WHERE participant_id = ? AND finished_at IS NULL')
            ->execute([paq_now(), 'completed', $pid]);
        return ['done' => true, 'stop_reason' => 'completed'];
    }
    $pdo->prepare('UPDATE survey_presentations SET presented_at = COALESCE(presented_at, ?) WHERE presentation_id = ?')
        ->execute([paq_now(), $row['presentation_id']]);
    $rem = survey_count_remaining($pdo, $pid);
    $fnSt = $pdo->prepare('SELECT filename, label FROM clips WHERE clip_id = ?');
    $fnSt->execute([$row['clip_id']]);
    $clipRow = $fnSt->fetch() ?: ['filename' => '', 'label' => null];
    $fn = (string)$clipRow['filename'];
    $item = [
        'presentation_id' => (int)$row['presentation_id'],
        'clip_id' => (int)$row['clip_id'],
        'url' => 'audio/' . rawurlencode($fn),
        'soundwalk_mode' => $swMode,
        'order_index' => (int)$row['order_index'],
        'n_done' => $total - $rem,
        'n_total' => $total,
    ];
    if ($swMode === 'soundwalk') {
        $item['label'] = ($clipRow['label'] ?? '') !== '' ? $clipRow['label'] : $fn;
    }
    return [
        'done' => false,
        'item' => $item,
    ];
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
function survey_serve(array $cfg, PDO $pdo, string $route, string $method, string $module, string $audioDir = ''): void {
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
        $state = ['finished' => $p['finished_at'] !== null, 'access_code' => $p['access_code'], 'module' => $module];
        $personId = (string)($p['person_id'] ?? '');
        if ($p['finished_at'] === null && $personId !== '') {
            $doneMods = platform_done_modules($pdo, $personId);
            $snap = json_decode((string)($p['config_snapshot'] ?? ''), true);
            $isPostRedesign = is_array($snap) && !empty($snap['_retired_example_survey']);
            if ($isPostRedesign) {
                $runList = is_array($snap['_run_modules'] ?? null) ? $snap['_run_modules'] : ($cfg['_run_modules'] ?? [$module]);
                if ($doneMods || !in_array($module, $runList, true)) {
                    $rem = array_values(array_filter($runList, fn($m) => $m === $module || !isset($doneMods[$m])));
                    if (!in_array($module, $rem, true)) array_unshift($rem, $module);
                    if ($rem) $state['session_modules'] = $rem;
                }
            } else {
                $snapCfg = (is_array($snap) && isset($snap['modules'])) ? ($snap + ['_private_dir' => $cfg['_private_dir']]) : $cfg;
                $rawMods = platform_run_modules_raw($snapCfg, true);
                $isPreDeployFollowUp = ($module === 'example_survey' && $personId !== $p['participant_id'])
                    || ($module !== 'example_survey' && in_array('example_survey', $rawMods, true) && !isset($doneMods['example_survey']));
                if ($isPreDeployFollowUp) {
                    $rem = array_values(array_filter($rawMods, fn($m) => $m === $module || !isset($doneMods[$m])));
                    if (!in_array($module, $rem, true)) array_unshift($rem, $module);
                    if ($rem) $state['session_modules'] = $rem;
                } elseif ($doneMods || !in_array($module, $cfg['_run_modules'] ?? [], true)) {
                    $rem = array_values(array_filter($cfg['_run_modules'] ?? [$module], fn($m) => $m === $module || !isset($doneMods[$m])));
                    if (!in_array($module, $rem, true)) array_unshift($rem, $module);
                    if ($rem) $state['session_modules'] = $rem;
                }
            }
        }
        out($state);

    case 'GET next':
        $p = survey_session($pdo, (string)($_GET['pid'] ?? ''), $module);
        out(survey_next_item($pdo, $p, $cfg));

    case 'POST play':
        $b = body();
        $it = survey_presentation($pdo, (string)($b['participant_id'] ?? ''), (int)($b['presentation_id'] ?? 0));
        $ev = $b['event'] ?? '';
        if (!in_array($ev, ['play', 'pause', 'ended'], true)) fail(400, 'invalid event');
        if (paq_soundwalk_mode($cfg) === 'soundwalk') out(['ok' => true]);
        $pdo->prepare('INSERT INTO survey_play_events (presentation_id, clip_id, event, at_ms, logged_at) VALUES (?,?,?,?,?)')
            ->execute([$it['presentation_id'], $it['clip_id'], $ev, isset($b['at_ms']) ? (int)$b['at_ms'] : null, paq_now()]);
        out(['ok' => true]);

    case 'POST session':
        $b = body();
        $rawCode = trim((string)($b['access_code'] ?? ''));
        $code = $rawCode !== '' ? paq_normalise_code($rawCode) : null;
        $person = isset($b['person_id']) && is_string($b['person_id']) && $b['person_id'] !== ''
            ? follow_up_person($pdo, $b, $code) : null;
        if ($person !== null && !empty(platform_done_modules($pdo, $person)[$module])) {
            fail(409, 'module already completed');
        }
        if (!platform_module_enabled($cfg, $module)) {
            $allowFollowUp = false;
            if ($person !== null && $module === 'example_survey') {
                foreach (['participants', 'rgt_participants'] as $tbl) {
                    try {
                        $stSnap = $pdo->prepare("SELECT config_snapshot FROM $tbl WHERE person_id = ? LIMIT 1");
                        $stSnap->execute([$person]);
                        $snap = json_decode((string)$stSnap->fetchColumn(), true);
                        if (is_array($snap) && empty($snap['_context_before_sounds']) && in_array($module, (array)($snap['modules']['enabled'] ?? []), true)) {
                            $allowFollowUp = true;
                            break;
                        }
                    } catch (Throwable $e) {}
                }
                if (!$allowFollowUp) {
                    $stPrev = $pdo->prepare('SELECT config_snapshot FROM survey_sessions WHERE person_id = ? LIMIT 1');
                    $stPrev->execute([$person]);
                    $prevSnapRaw = $stPrev->fetchColumn();
                    if ($prevSnapRaw !== false) {
                        $prevSnap = $prevSnapRaw !== null && $prevSnapRaw !== '' ? json_decode((string)$prevSnapRaw, true) : null;
                        if ((!is_array($prevSnap) || (empty($prevSnap['_retired_example_survey']) && empty($prevSnap['_context_before_sounds'])))
                            && in_array($module, (array)($cfg['modules']['enabled'] ?? []), true)) {
                            $allowFollowUp = true;
                        }
                    }
                }
            }
            if (!$allowFollowUp) fail(403, 'module_disabled');
        }
        $extId = external_id($pdo, $cfg, $b, $person);
        if ($person === null) {
            if (!paq_ip_allowed($pdo, $cfg)) fail(429, 'too_many_sessions');
            if ($code !== null || $cfg['access']['require_code']) {
                $st = paq_code_status($pdo, $cfg, (string)$code);
                if ($st !== 'ok') fail(403, 'access_code_' . $st);
            }
        }

        $swMode = paq_soundwalk_mode($cfg);
        // example_survey is a pre-sound context questionnaire (shown once, no clips/player/calibration sound),
        // even if historical clip_use/group_clips rows exist. Other survey modules keep recording-based plans.
        $ids = $module === 'example_survey'
            ? []
            : platform_clip_ids($pdo, $cfg, $module, ($audioDir !== '' && $swMode !== 'soundwalk') ? $audioDir : null);
        $plan = $ids ? paq_plan_presentations($ids, (int)$cfg['stimuli']['clips_per_participant'],
            (bool)$cfg['stimuli']['randomise_order'], false, 0, 0, 'none') : [];

        $volumeUrl = null;
        if ($ids && $swMode !== 'soundwalk') {
            $qs = implode(',', array_fill(0, count($ids), '?'));
            $st = $pdo->prepare("SELECT filename FROM clips WHERE clip_id IN ($qs)");
            $st->execute($ids);
            $names = $st->fetchAll(PDO::FETCH_COLUMN);
            if ($names) $volumeUrl = 'audio/' . rawurlencode($names[random_int(0, count($names) - 1)]);
        }

        $pid = 'P-' . rtrim(strtr(base64_encode(random_bytes(9)), '+/', '-_'), '=');
        $lang = in_array($b['language'] ?? null, paq_offered_languages($cfg), true)
            ? $b['language'] : ($info['languages'][0] ?? 'en');
        $invited = in_array($b['invited_mode'] ?? null, ['online', 'in_person'], true) ? $b['invited_mode'] : null;
        $iso = paq_iso_metadata($cfg);
        $snapshot = $cfg; unset($snapshot['_private_dir']);
        $snapshot['_context_before_sounds'] = true;
        $snapshot['_retired_example_survey'] = true;
        paq_begin($pdo);
        try {
            $pdo->prepare('INSERT INTO survey_sessions (participant_id, module_id, person_id, external_id, access_code,
                invited_mode, language, started_at, headphones_model, hearing_problems, listening_device, listening_environment,
                age_group, gender, first_language, first_language_other, sound_expertise, residence,
                site_relation, participant_type, visit_purpose, environment_source, environment_indoor, study_type,
                config_version, config_snapshot, user_agent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')
                ->execute([
                    $pid, $module, $person ?? $pid, $extId, $code, $invited, $lang, paq_now(),
                    str_or_null($b['headphones_model'] ?? null, 200),
                    str_or_null($b['hearing_problems'] ?? null, 200),
                    in_array($b['listening_device'] ?? null, ['headphones', 'speakers'], true) ? $b['listening_device'] : null,
                    in_array($b['listening_environment'] ?? null, ['quiet', 'some_noise', 'noisy'], true) ? $b['listening_environment'] : null,
                    ...demographics($b), ...annex_a2($b), visit_purpose_val($b),
                    $iso['environment_source'], paq_indoor_db($iso['environment_indoor']), $iso['study_type'],
                    (string)$cfg['study']['config_version'], json_encode($snapshot, JSON_UNESCAPED_UNICODE),
                    str_or_null($_SERVER['HTTP_USER_AGENT'] ?? null, 500),
                ]);
            $insPres = $pdo->prepare('INSERT INTO survey_presentations (participant_id, module_id, order_index, clip_id) VALUES (?,?,?,?)');
            foreach ($plan as $row) {
                $insPres->execute([$pid, $module, $row['order_index'], $row['clip_id']]);
            }
            if ($person === null) paq_ip_record($pdo, $cfg);
            paq_commit($pdo);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            error_log('[paq] survey session: ' . $e->getMessage());
            fail(500, 'could not start the session');
        }
        out(['participant_id' => $pid, 'person_id' => $person ?? $pid, 'volume_url' => $volumeUrl, 'soundwalk_mode' => $swMode, 'questions' => $info['questions']]);

    case 'POST response':
        $b = body();
        $pid = (string)($b['participant_id'] ?? '');
        paq_begin($pdo);
        try {
            $p = survey_session($pdo, $pid, $module, true);
            if ($p['finished_at']) throw new DomainException('409|session already finished');
            $presCntSt = $pdo->prepare('SELECT COUNT(*) FROM survey_presentations WHERE participant_id = ?');
            $presCntSt->execute([$pid]);
            $hasPres = (int)$presCntSt->fetchColumn() > 0;
            $it = $hasPres ? survey_presentation($pdo, $pid, (int)($b['presentation_id'] ?? 0)) : null;
            if ($it) {
                $chk = $pdo->prepare('SELECT 1 FROM survey_answers WHERE presentation_id = ? LIMIT 1');
                $chk->execute([$it['presentation_id']]);
                if ($chk->fetch()) throw new DomainException('409|already answered');
                if (paq_soundwalk_mode($cfg) !== 'soundwalk' && $cfg['stimuli']['require_full_play'] && !survey_fully_played($pdo, $cfg, (int)$it['presentation_id']))
                    throw new DomainException('400|the recording must be played to the end');
            } else {
                $chk = $pdo->prepare('SELECT 1 FROM survey_answers WHERE participant_id = ? AND presentation_id IS NULL LIMIT 1');
                $chk->execute([$pid]);
                if ($chk->fetch()) throw new DomainException('409|already answered');
            }
            $given = $b['answers'] ?? null;
            if (!is_array($given)) throw new DomainException('400|answers missing');
            $clean = survey_validate_answers($info['questions'], $given);
            $now = paq_now();
            $ins = $pdo->prepare('INSERT INTO survey_answers (participant_id, module_id, presentation_id, clip_id, question_id, answer_text, submitted_at) VALUES (?,?,?,?,?,?,?)');
            foreach ($clean as $qid => $ans) {
                $ins->execute([$pid, $module, $it ? $it['presentation_id'] : null, $it ? $it['clip_id'] : null, $qid, $ans, $now]);
            }
            [$gpsLat, $gpsLng, $gpsAcc, $gpsTs] = paq_validate_gps($cfg, $b['gps'] ?? null, $now);
            if ($gpsLat !== null) {
                $pdo->prepare('UPDATE survey_sessions SET latitude = COALESCE(latitude, ?), longitude = COALESCE(longitude, ?), accuracy_m = COALESCE(accuracy_m, ?), gps_timestamp = COALESCE(gps_timestamp, ?) WHERE participant_id = ?')
                    ->execute([$gpsLat, $gpsLng, $gpsAcc, $gpsTs, $pid]);
            }
            $done = $it ? (survey_count_remaining($pdo, $pid) === 0) : true;
            if ($done) {
                $pdo->prepare('UPDATE survey_sessions SET finished_at = ?, stop_reason = ? WHERE participant_id = ?')
                    ->execute([$now, 'completed', $pid]);
            }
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
        out(['done' => $done, 'stop_reason' => $done ? 'completed' : null]);

    default:
        fail(404, 'unknown route');
    }
}
