<?php
// Routes of the repertory grid module. Called by public/api.php when a link runs the RGT module.
// Uses out(), fail(), body(), str_or_null() and demographics() from api.php.

declare(strict_types=1);

const RGT_POS = ['A' => 'pos_a', 'B' => 'pos_b', 'C' => 'pos_c'];

function rgt_interviewer_ok(array $cfg): bool {
    $given = $_SERVER['HTTP_X_INTERVIEWER_TOKEN'] ?? '';
    $file = $cfg['_private_dir'] . '/admin_token.hash';          // the interviewer password is the admin password
    if ($given === '' || !is_file($file)) return false;
    return password_verify($given, trim((string)file_get_contents($file)));
}

function rgt_participant(PDO $pdo, string $pid, bool $lock = false): array {
    $sql = 'SELECT * FROM rgt_participants WHERE participant_id = ?' . ($lock && !paq_is_sqlite($pdo) ? ' FOR UPDATE' : '');
    $st = $pdo->prepare($sql);
    $st->execute([$pid]);
    $p = $st->fetch();
    if (!$p) fail(404, 'unknown participant');
    return $p;
}

function rgt_triad(PDO $pdo, string $pid, int $tid): array {
    $st = $pdo->prepare('SELECT * FROM rgt_triads WHERE triad_id = ? AND participant_id = ?');
    $st->execute([$tid, $pid]);
    $t = $st->fetch();
    if (!$t) fail(404, 'unknown triad');
    return $t;
}

function rgt_finish(PDO $pdo, string $pid, string $reason): void {
    $pdo->prepare('UPDATE rgt_participants SET finished_at = ?, stop_reason = ? WHERE participant_id = ? AND finished_at IS NULL')
        ->execute([paq_now(), $reason, $pid]);
}

/** One bool per answered triad: true = new construct (for the stopping rule). */
function rgt_history(PDO $pdo, string $pid, array $cfg): array {
    $st = $pdo->prepare('SELECT r.no_difference, c.auto_is_new FROM rgt_responses r JOIN rgt_triads t ON t.triad_id = r.triad_id
        LEFT JOIN rgt_constructs c ON c.construct_id = r.construct_id WHERE t.participant_id = ? ORDER BY t.order_index');
    $st->execute([$pid]);
    $h = [];
    foreach ($st->fetchAll() as $r) {
        if ($r['no_difference']) {
            if ($cfg['rgt']['no_difference_counts_as_not_new']) $h[] = false;
        } else {
            $h[] = (bool)$r['auto_is_new'];
        }
    }
    return $h;
}

function rgt_elapsed_min(array $p): float {
    if (!$p['triads_started_at']) return 0.0;
    $start = new DateTimeImmutable($p['triads_started_at']);
    return (microtime(true) - (float)$start->format('U.u')) / 60;
}

function rgt_earlier_constructs(PDO $pdo, string $pid, ?int $exclude = null): array {
    $st = $pdo->prepare('SELECT construct_id, similarity_pole, contrast_pole, emb_similarity, emb_contrast
        FROM rgt_constructs WHERE participant_id = ? AND (? IS NULL OR construct_id <> ?) ORDER BY construct_id');
    $st->execute([$pid, $exclude, $exclude]);
    return $st->fetchAll();
}

function rgt_next_triad(PDO $pdo, array $p, array $cfg = []): array {
    if ($p['finished_at']) return ['done' => true, 'stop_reason' => $p['stop_reason']];
    $st = $pdo->prepare('SELECT t.* FROM rgt_triads t LEFT JOIN rgt_responses r ON r.triad_id = t.triad_id
        WHERE t.participant_id = ? AND r.response_id IS NULL ORDER BY t.order_index LIMIT 1');
    $st->execute([$p['participant_id']]);
    $t = $st->fetch();
    if (!$t) {
        rgt_finish($pdo, $p['participant_id'], 'max_triads');
        return ['done' => true, 'stop_reason' => 'max_triads'];
    }
    $now = paq_now();
    $pdo->prepare('UPDATE rgt_triads SET presented_at = COALESCE(presented_at, ?) WHERE triad_id = ?')->execute([$now, $t['triad_id']]);
    $pdo->prepare('UPDATE rgt_participants SET triads_started_at = COALESCE(triads_started_at, ?) WHERE participant_id = ?')
        ->execute([$now, $p['participant_id']]);
    $n = $pdo->prepare('SELECT COUNT(*) FROM rgt_responses r JOIN rgt_triads t ON t.triad_id = r.triad_id WHERE t.participant_id = ?');
    $n->execute([$p['participant_id']]);
    $swMode = $cfg ? paq_soundwalk_mode($cfg) : 'clip';
    $fn = $pdo->prepare('SELECT filename, label FROM clips WHERE clip_id = ?');
    $clips = [];
    foreach (RGT_POS as $pos => $col) {
        $fn->execute([$t[$col]]);
        $row = $fn->fetch() ?: ['filename' => '', 'label' => null];
        $c = ['position' => $pos, 'url' => 'audio/' . rawurlencode((string)$row['filename'])];
        if ($swMode === 'soundwalk') $c['label'] = ($row['label'] ?? '') !== '' ? $row['label'] : (string)$row['filename'];
        $clips[] = $c;
    }
    return ['done' => false, 'triad' => ['triad_id' => (int)$t['triad_id'], 'n_done' => (int)$n->fetchColumn(), 'soundwalk_mode' => $swMode, 'clips' => $clips]];
}

function rgt_vector($v, int $max = 2048): ?array {
    if (!is_array($v) || !$v || count($v) > $max) return null;
    foreach ($v as $x) if (!is_int($x) && !is_float($x)) return null;
    return array_map('floatval', $v);
}

/** Handles one request of the RGT module (never returns). */
function rgt_serve(array $cfg, PDO $pdo, string $route, string $method, string $audioDir): never {
    switch ("$method $route") {

    case 'GET config':
        out(rgt_public_config($cfg));

    case 'GET health':
        out(['ok' => true, 'module' => 'rgt', 'config_version' => $cfg['study']['config_version'],
             'similarity_backend' => $cfg['rgt']['similarity_backend']]);

    case 'GET access':
        out(['status' => paq_code_status($pdo, $cfg, (string)($_GET['c'] ?? '')), 'required' => (bool)$cfg['access']['require_code']]);

    case 'POST session':
        $b = body();
        $lang = (string)($b['language'] ?? '');
        if (!in_array($lang, $cfg['study']['languages'], true)) fail(400, 'unsupported language');
        $invited = in_array($b['invited_mode'] ?? null, ['online', 'in_person'], true) ? $b['invited_mode'] : null;
        $mode = 'online';
        if (isset($_SERVER['HTTP_X_INTERVIEWER_TOKEN'])) {
            if (!$cfg['rgt']['interviewer_enabled'] || !rgt_interviewer_ok($cfg)) fail(403, 'invalid interviewer password');
            $mode = 'interviewer';
        }
        $swMode = paq_soundwalk_mode($cfg);
        $rawCode = trim((string)($b['access_code'] ?? ''));
        $code = $rawCode !== '' ? paq_normalise_code($rawCode) : null;
        $person = null;                                          // set if this is the second module of a person
        if ($mode === 'online') {
            $person = follow_up_person($pdo, $b, $code);
            if ($person === null) {
                if (!paq_ip_allowed($pdo, $cfg)) fail(429, 'too_many_sessions');
                if ($code !== null || $cfg['access']['require_code']) {
                    $status = paq_code_status($pdo, $cfg, (string)$code);
                    if ($status !== 'ok') fail(403, "access_code_$status");
                }
            }
        } else {
            $person = follow_up_person($pdo, $b, $code);
        }
        $extId = $mode === 'online' ? external_id($pdo, $cfg, $b, $person) : null;   // interviewer sessions stay without one
        $ids = platform_clip_ids($pdo, $cfg, 'rgt', $swMode === 'soundwalk' ? null : $audioDir);
        if (count($ids) < 3) fail(503, 'no_clips');
        paq_begin($pdo);
        try {
            $pid = 'P-' . rtrim(strtr(base64_encode(random_bytes(9)), '+/', '-_'), '=');
            $r = $cfg['rgt'];
            [$mapping, $plan] = rgt_plan_triads(rgt_triad_design($cfg, count($ids)), $ids, (int)$r['max_triads'],
                (bool)$r['randomise_clip_mapping'], (bool)$r['randomise_order'], (bool)$r['randomise_positions']);
            $snapshot = $cfg; unset($snapshot['_private_dir']);
            $snapshot['_context_before_sounds'] = true;
            $snapshot['_retired_example_survey'] = true;
            $pdo->prepare('INSERT INTO rgt_participants (participant_id, mode, invited_mode, language, started_at, headphones_model,
                hearing_problems, config_version, config_snapshot, clip_mapping, user_agent, access_code,
                listening_device, listening_environment, age_group, gender, first_language, first_language_other,
                sound_expertise, residence, visit_purpose, person_id, external_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)')->execute([
                $pid, $mode, $invited, $lang, paq_now(), str_or_null($b['headphones_model'] ?? null, 200),
                str_or_null($b['hearing_problems'] ?? null, 200), (string)$cfg['study']['config_version'],
                json_encode($snapshot, JSON_UNESCAPED_UNICODE), json_encode($mapping),
                str_or_null($_SERVER['HTTP_USER_AGENT'] ?? null, 500), $code,
                in_array($b['listening_device'] ?? null, ['headphones', 'speakers'], true) ? $b['listening_device'] : null,
                in_array($b['listening_environment'] ?? null, ['quiet', 'some_noise', 'noisy'], true) ? $b['listening_environment'] : null,
                ...demographics($b), visit_purpose_val($b), $person ?? $pid, $extId]);
            $ins = $pdo->prepare('INSERT INTO rgt_triads (participant_id, order_index, set_number, pos_a, pos_b, pos_c) VALUES (?,?,?,?,?,?)');
            foreach ($plan as $row) $ins->execute([$pid, $row['order_index'], $row['set_number'], ...$row['clips']]);
            if ($mode === 'online' && $person === null) paq_ip_record($pdo, $cfg);
            paq_commit($pdo);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            error_log('[paq] rgt session: ' . $e->getMessage());
            fail(500, 'could not create session');
        }
        $volumeUrl = null;
        if ($swMode !== 'soundwalk') {
            $q = $pdo->prepare('SELECT filename FROM clips WHERE clip_id = ?');
            $q->execute([$ids[random_int(0, count($ids) - 1)]]);
            $volumeUrl = 'audio/' . rawurlencode((string)$q->fetchColumn());
        }
        out(['participant_id' => $pid, 'mode' => $mode, 'volume_url' => $volumeUrl, 'soundwalk_mode' => $swMode]);

    case 'GET state':
        $p = rgt_participant($pdo, (string)($_GET['pid'] ?? ''));
        $state = ['module' => 'rgt', 'access_code' => (string)($p['access_code'] ?? ''), 'mode' => $p['mode'], 'language' => $p['language'], 'finished' => $p['finished_at'] !== null, 'stop_reason' => $p['stop_reason']];
        $snap = json_decode((string)($p['config_snapshot'] ?? ''), true);
        if ($p['finished_at'] === null && is_array($snap) && empty($snap['_context_before_sounds'])) {
            $snap['_private_dir'] = $cfg['_private_dir'];
            $done = platform_done_modules($pdo, (string)($p['person_id'] ?? ''));
            $rem = array_values(array_filter(platform_run_modules_raw($snap, true), fn($m) => $m === 'rgt' || !isset($done[$m])));
            if ($rem) $state['session_modules'] = $rem;
        }
        out($state);

    case 'GET next':
        $p = rgt_participant($pdo, (string)($_GET['pid'] ?? ''));
        out(rgt_next_triad($pdo, $p, $cfg));

    case 'POST play':
        $b = body();
        $t = rgt_triad($pdo, (string)($b['participant_id'] ?? ''), (int)($b['triad_id'] ?? 0));
        $pos = $b['position'] ?? '';
        $ev = $b['event'] ?? '';
        if (!isset(RGT_POS[$pos]) || !in_array($ev, ['play', 'pause', 'ended'], true)) fail(400, 'invalid event');
        if (paq_soundwalk_mode($cfg) === 'soundwalk') out(['ok' => true]);
        $pdo->prepare('INSERT INTO rgt_play_events (triad_id, clip_id, event, at_ms, logged_at) VALUES (?,?,?,?,?)')
            ->execute([$t['triad_id'], $t[RGT_POS[$pos]], $ev, isset($b['at_ms']) ? (int)$b['at_ms'] : null, paq_now()]);
        out(['ok' => true]);

    case 'POST response':
        $b = body();
        $lab = $cfg['rgt'];
        $pid = (string)($b['participant_id'] ?? '');
        paq_begin($pdo);
        try {
            $p = rgt_participant($pdo, $pid, true);
            if ($p['finished_at']) throw new DomainException('409|session already finished');
            $t = rgt_triad($pdo, $pid, (int)($b['triad_id'] ?? 0));
            $chk = $pdo->prepare('SELECT 1 FROM rgt_responses WHERE triad_id = ?');
            $chk->execute([$t['triad_id']]);
            if ($chk->fetch()) throw new DomainException('409|triad already answered');
            if (paq_soundwalk_mode($cfg) !== 'soundwalk' && $lab['require_full_play'] && !rgt_clips_fully_played($pdo, $cfg, (int)$t['triad_id'], array_map(fn($col) => $t[$col], array_values(RGT_POS))))
                throw new DomainException('400|all clips must be played to the end');
            $noDiff = !empty($b['no_difference']);
            $cid = null; $pairIds = [null, null]; $odd = null;
            if (!$noDiff) {
                $pair = $b['pair'] ?? null;
                if (!is_array($pair) || count($pair) !== 2 || count(array_unique($pair)) !== 2 || array_diff($pair, array_keys(RGT_POS)))
                    throw new DomainException('400|choose exactly two clips');
                $sPole = trim((string)($b['similarity_pole'] ?? ''));
                $cPole = trim((string)($b['contrast_pole'] ?? ''));
                foreach ([$sPole, $cPole] as $pole) {
                    $words = preg_split('/\s+/u', $pole, -1, PREG_SPLIT_NO_EMPTY);
                    if (count($words) < $lab['min_words'] || mb_strlen($pole) > $lab['max_chars']
                        || ($lab['max_words'] > 0 && count($words) > $lab['max_words']))
                        throw new DomainException('400|label length out of range');
                }
                $pairIds = [$t[RGT_POS[$pair[0]]], $t[RGT_POS[$pair[1]]]];
                $odd = $t[RGT_POS[array_values(array_diff(array_keys(RGT_POS), $pair))[0]]];
                $es = rgt_vector($b['embedding']['similarity'] ?? null);
                $ec = rgt_vector($b['embedding']['contrast'] ?? null);
                $earlier = array_map(fn($r) => [
                    'id' => (int)$r['construct_id'], 's' => $r['similarity_pole'], 'c' => $r['contrast_pole'],
                    'es' => $r['emb_similarity'] ? json_decode($r['emb_similarity'], true) : null,
                    'ec' => $r['emb_contrast'] ? json_decode($r['emb_contrast'], true) : null,
                ], rgt_earlier_constructs($pdo, $pid));
                $m = rgt_check_repetition(['s' => $sPole, 'c' => $cPole, 'es' => $es, 'ec' => $ec], $earlier, $cfg);
                $pdo->prepare('INSERT INTO rgt_constructs (participant_id, triad_id, similarity_pole, contrast_pole,
                    auto_is_new, nearest_construct, similarity_score, similarity_backend, emb_similarity, emb_contrast, created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)')->execute([
                    $pid, $t['triad_id'], $sPole, $cPole, (int)$m['is_new'], $m['nearest'], $m['score'], $m['backend'],
                    $es ? json_encode($es) : null, $ec ? json_encode($ec) : null, paq_now()]);
                $cid = (int)$pdo->lastInsertId();
            }
            $lang = in_array($b['language'] ?? null, $cfg['study']['languages'], true) ? $b['language'] : null;
            $hints = array_values(array_filter(is_array($b['hints_shown'] ?? null) ? $b['hints_shown'] : [],
                fn($h) => is_int($h) && $h >= 1 && $h <= 20));
            $pdo->prepare('INSERT INTO rgt_responses (triad_id, pair_a, pair_b, odd_one, no_difference, construct_id, rt_ms, language,
                submitted_at, hints_shown) VALUES (?,?,?,?,?,?,?,?,?,?)')->execute([$t['triad_id'], $pairIds[0], $pairIds[1], $odd,
                (int)$noDiff, $cid, isset($b['rt_ms']) ? (int)$b['rt_ms'] : null, $lang, paq_now(),
                $hints ? json_encode(array_slice($hints, 0, 50)) : null]);
            $reason = rgt_stop_reason(rgt_history($pdo, $pid, $cfg), rgt_elapsed_min($p), (int)$lab['min_triads'],
                (int)$lab['consecutive_not_new'], (int)$lab['max_triads'], (float)$lab['time_limit_min']);
            if ($reason) rgt_finish($pdo, $pid, $reason);
            paq_commit($pdo);
        } catch (DomainException $e) {
            paq_rollback($pdo);
            [$code, $msg] = explode('|', $e->getMessage(), 2);
            fail((int)$code, $msg);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            error_log('[paq] rgt response: ' . $e->getMessage());
            fail(500, 'could not save the answer');
        }
        $result = ['construct_id' => $cid, 'done' => $reason !== null, 'stop_reason' => $reason];
        if ($p['mode'] === 'interviewer' && $cid) {
            // the interviewer sees the earlier constructs, but NOT the automatic judgement
            $result['earlier_constructs'] = array_map(fn($r) => ['construct_id' => (int)$r['construct_id'],
                'similarity_pole' => $r['similarity_pole'], 'contrast_pole' => $r['contrast_pole']],
                rgt_earlier_constructs($pdo, $pid, $cid));
        }
        out($result);

    case 'POST judgement':
        if (!rgt_interviewer_ok($cfg)) fail(403, 'invalid interviewer password');
        $b = body();
        $cid = (int)($b['construct_id'] ?? 0);
        $st = $pdo->prepare('SELECT participant_id FROM rgt_constructs WHERE construct_id = ?');
        $st->execute([$cid]);
        if ($st->fetchColumn() !== ($b['participant_id'] ?? null)) fail(404, 'unknown construct');
        $new = !empty($b['judged_new']);
        $pdo->prepare('DELETE FROM rgt_judgements WHERE construct_id = ?')->execute([$cid]);
        $pdo->prepare('INSERT INTO rgt_judgements (construct_id, judged_new, same_as, revised_similarity_pole, revised_contrast_pole,
            note, judged_at) VALUES (?,?,?,?,?,?,?)')->execute([
            $cid, (int)$new, $new ? null : (isset($b['same_as']) ? (int)$b['same_as'] : null),
            str_or_null($b['revised_similarity_pole'] ?? null, 300), str_or_null($b['revised_contrast_pole'] ?? null, 300),
            str_or_null($b['note'] ?? null, 2000), paq_now()]);
        out(['ok' => true]);

    default:
        fail(404, 'unknown route');
    }
}
