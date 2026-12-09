<?php
// Report of the repertory grid module: participation, constructs per participant, plausibility flags, CSV exports.
// Read-only. Used by public/report.php (?module=rgt). The page is built on the server and uses the style of the PAQ report.

declare(strict_types=1);

function rgt_h($s): string { return htmlspecialchars((string)$s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'); }

/** Everything of the module in memory: participants, answered triads (with constructs and judgements), clips. */
function rgt_report_load(PDO $pdo, array $cfg): array {
    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);
    $parts = [];
    foreach ($pdo->query('SELECT * FROM rgt_participants ORDER BY started_at')->fetchAll() as $p) {
        $code = (string)($p['access_code'] ?? '');
        $p['group'] = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $p['is_test'] = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
        $p['rows'] = [];
        $parts[$p['participant_id']] = $p;
    }
    $clips = [];
    foreach ($pdo->query('SELECT clip_id, filename FROM clips')->fetchAll() as $c) $clips[(int)$c['clip_id']] = $c['filename'];
    $rows = $pdo->query('SELECT t.participant_id, t.triad_id, t.order_index, t.pos_a, t.pos_b, t.pos_c,
            r.pair_a, r.pair_b, r.odd_one, r.no_difference, r.rt_ms, r.language AS answer_language, r.hints_shown, r.submitted_at,
            c.construct_id, c.similarity_pole, c.contrast_pole, c.auto_is_new, c.nearest_construct, c.similarity_score, c.similarity_backend,
            j.judged_new, j.same_as, j.revised_similarity_pole, j.revised_contrast_pole, j.note
        FROM rgt_triads t JOIN rgt_responses r ON r.triad_id = t.triad_id
        LEFT JOIN rgt_constructs c ON c.construct_id = r.construct_id
        LEFT JOIN rgt_judgements j ON j.construct_id = c.construct_id
        ORDER BY t.participant_id, t.order_index')->fetchAll();
    foreach ($rows as $r) if (isset($parts[$r['participant_id']])) $parts[$r['participant_id']]['rows'][] = $r;
    $plays = [];
    foreach ($pdo->query("SELECT triad_id, COUNT(*) AS n FROM rgt_play_events WHERE event = 'play' GROUP BY triad_id")->fetchAll() as $r) $plays[(int)$r['triad_id']] = (int)$r['n'];
    foreach ($parts as &$p) foreach ($p['rows'] as &$r) $r['n_plays'] = $plays[(int)$r['triad_id']] ?? 0;
    unset($p, $r);
    return ['participants' => $parts, 'clips' => $clips];
}

// ------------------------------------------------------------------ analysis
// Ported from the standalone repertory grid site (rtg_create_labels, private/lib/report.php) so that both give the same numbers.
// Differences in the data model: tables rgt_*, clips (filename, label) instead of elements, no practice triads. Practice triads
// (order_index 0) of imported data are ignored, like in the standalone report.

const RGT_R_SCRIPT_UA = '/python|curl|wget|headless|bot\b|crawler|spider|selenium|playwright|puppeteer|phantom|httpclient|go-http|java\/|okhttp|node-fetch|axios/i';
const RGT_R_GENERIC = ['good', 'bad', 'nice', 'not nice', 'ok', 'okay', 'yes', 'no', 'a', 'b', 'c', 'x', 'y', 'gut', 'schlecht',
                       'schön', 'nicht schön', 'ja', 'nein', 'same', 'different', 'gleich', 'anders', 'test', 'asdf'];

function rgt_r_rows(PDO $pdo, string $sql): array {
    return array_map(fn($r) => array_map(fn($v) => $v === null ? null : (string)$v, $r), $pdo->query($sql)->fetchAll(PDO::FETCH_ASSOC));
}
function rgt_r_ts(?string $s): ?DateTimeImmutable {
    if ($s === null || $s === '') return null;
    try { return new DateTimeImmutable(str_replace(' ', 'T', $s)); } catch (Exception $e) { return null; }
}
function rgt_r_secs(DateTimeImmutable $a, DateTimeImmutable $b): float {
    return (float)$b->format('U.u') - (float)$a->format('U.u');
}
function rgt_r_median(array $a): ?float {
    if (!$a) return null;
    sort($a);
    $n = count($a);
    return $n % 2 ? (float)$a[intdiv($n, 2)] : ($a[$n / 2 - 1] + $a[$n / 2]) / 2;
}
function rgt_r_low(string $s): string { return mb_strtolower(trim($s)); }
function rgt_r_short(string $pid): string { return str_starts_with($pid, 'P-') ? substr($pid, 2, 8) : substr($pid, 0, 8); }
function rgt_r_gibberish(?string $s): bool {
    if ($s === null || $s === '') return false;
    $t = rgt_r_low($s);
    if (mb_strlen($t) < 3 || in_array($t, RGT_R_GENERIC, true) || preg_match('/^(.)\1+$/u', $t)) return true;
    $letters = preg_replace('/[^a-zäöüß]/u', '', $t);
    return mb_strlen($letters) >= 4 && !preg_match('/[aeiouyäöü]/u', $letters);
}
function rgt_r_browser(string $ua): string {
    if ($ua === '') return '–';
    foreach (['Edge' => 'Edg/', 'Firefox' => 'Firefox/', 'Chrome' => 'Chrome/', 'Safari' => 'Safari/'] as $name => $pat) {
        if (str_contains($ua, $pat)) {
            $os = str_contains($ua, 'Mac OS') ? 'macOS' : (str_contains($ua, 'Windows') ? 'Windows' : (str_contains($ua, 'Linux') ? 'Linux' : ''));
            return trim("$name $os");
        }
    }
    return substr($ua, 0, 30);
}

/**
 * Sessions, answers and plausibility checks of the module, as plain arrays (the page and the CSV exports use the same numbers).
 * 'people' = one entry per session, 'rows' = one entry per answered real triad, 'clips' = id => name.
 */
function rgt_report_analysis(array $cfg, PDO $pdo): array {
    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);

    $clipFiles = [];
    foreach (rgt_r_rows($pdo, 'SELECT clip_id, filename, label FROM clips') as $c) {
        $name = preg_replace('/\.[A-Za-z0-9]{2,5}$/', '', (string)$c['filename']);
        if (trim((string)($c['label'] ?? '')) !== '') $name .= ' · ' . trim((string)$c['label']);
        $clipFiles[(int)$c['clip_id']] = $name;
    }

    $participants = rgt_r_rows($pdo, 'SELECT * FROM rgt_participants ORDER BY started_at');
    $triads = [];
    foreach (rgt_r_rows($pdo, 'SELECT * FROM rgt_triads') as $t) $triads[$t['triad_id']] = $t;
    $constructs = [];
    foreach (rgt_r_rows($pdo, 'SELECT * FROM rgt_constructs') as $c) $constructs[$c['construct_id']] = $c;
    $respByP = [];
    foreach (rgt_r_rows($pdo, 'SELECT * FROM rgt_responses') as $r) {
        if (isset($triads[$r['triad_id']])) $respByP[$triads[$r['triad_id']]['participant_id']][] = $r;
    }
    $plays = [];
    foreach (rgt_r_rows($pdo, 'SELECT triad_id, event, logged_at FROM rgt_play_events') as $e) $plays[$e['triad_id']][] = $e;

    $isReal = fn(array $c) => isset($triads[$c['triad_id']]) && (int)$triads[$c['triad_id']]['order_index'] >= 1 && ($c['is_practice'] ?? '0') !== '1';
    $labelset = [];                      // label pairs per participant, to find identical answers across sessions
    foreach ($constructs as $c) {
        if (!$isReal($c)) continue;
        $labelset[$c['participant_id']][rgt_r_low($c['similarity_pole']) . "\x1f" . rgt_r_low($c['contrast_pole'])] = true;
    }

    $people = $rows = [];
    $usedClips = [];
    foreach ($participants as $p) {
        $pid = $p['participant_id'];
        $code = (string)($p['access_code'] ?? '');
        $group = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
        $rs = $respByP[$pid] ?? [];
        usort($rs, fn($a, $b) => strcmp($a['submitted_at'], $b['submitted_at']));
        $real = array_values(array_filter($rs, fn($r) => (int)$triads[$r['triad_id']]['order_index'] >= 1));
        $rts = array_values(array_map(fn($r) => (int)$r['rt_ms'] / 1000, array_filter($real, fn($r) => $r['rt_ms'] !== null)));
        $snap = json_decode((string)$p['config_snapshot'], true);
        $clipS = (float)($snap['stimuli']['clip_duration_s'] ?? 15);

        $listen = [];
        $replays = 0;
        foreach ($real as $r) {
            $evs = $plays[$r['triad_id']] ?? [];
            $replays += max(0, count(array_filter($evs, fn($e) => $e['event'] === 'play')) - 3);
            // listening time by the server clock: first "play" to last "ended"
            $st = array_filter(array_map(fn($e) => $e['event'] === 'play' ? rgt_r_ts($e['logged_at']) : null, $evs));
            $en = array_filter(array_map(fn($e) => $e['event'] === 'ended' ? rgt_r_ts($e['logged_at']) : null, $evs));
            if ($st && $en) $listen[] = rgt_r_secs(min($st), max($en));
        }
        $started = rgt_r_ts($p['started_at']);
        $finished = rgt_r_ts($p['finished_at'] ?? null);
        $end = $finished ?? ($rs ? rgt_r_ts(end($rs)['submitted_at']) : null);
        $dur = ($started && $end) ? rgt_r_secs($started, $end) / 60 : null;
        $cons = [];
        foreach ($real as $r) if ($r['construct_id'] !== null && isset($constructs[$r['construct_id']])) $cons[] = $constructs[$r['construct_id']];
        $langs = array_unique(array_filter(array_map(fn($r) => $r['language'] ?? null, $rs)));

        // plausibility checks (they only mark, they never exclude)
        $flags = [];
        $minRt = 3 * $clipS;
        $medRt = rgt_r_median($rts);
        $fast = count(array_filter($rts, fn($x) => $x < $minRt));
        if ($medRt !== null && $medRt < $minRt + 15) $flags[] = sprintf('median answer time %.0f s (listening alone takes %.0f s)', $medRt, $minRt);
        elseif ($fast) $flags[] = sprintf('%d answer(s) faster than the three clips last (%.0f s)', $fast, $minRt);
        $medListen = rgt_r_median($listen);
        if ($medListen !== null && $medListen < 0.9 * $clipS) $flags[] = sprintf('server-side listening per comparison only %.0f s', $medListen);
        $ua = (string)($p['user_agent'] ?? '');
        if ($ua === '') $flags[] = 'no browser string';
        elseif (preg_match(RGT_R_SCRIPT_UA, $ua)) $flags[] = 'browser string of a script or automated browser';
        $texts = [];
        foreach ($cons as $c) { $texts[] = $c['similarity_pole']; $texts[] = $c['contrast_pole']; }
        if ($texts) {
            $gen = count(array_filter($texts, fn($t) => in_array(rgt_r_low($t), RGT_R_GENERIC, true)));
            if ($gen / count($texts) >= 0.5) $flags[] = "$gen of " . count($texts) . ' labels generic (good/bad, …)';
            $pairs = array_count_values(array_map(fn($c) => rgt_r_low($c['similarity_pole']) . "\x1f" . rgt_r_low($c['contrast_pole']), $cons));
            $rep = array_sum(array_map(fn($n) => $n - 1, $pairs));
            if ($rep >= 2) $flags[] = "$rep labels repeated word for word";
            $meanLen = array_sum(array_map('mb_strlen', $texts)) / count($texts);
            if ($meanLen > 45) $flags[] = sprintf('very long labels (mean %.0f characters)', $meanLen);
            $sentences = count(array_filter($texts, fn($t) => count(preg_split('/\s+/u', trim($t))) >= 8));
            if ($sentences >= 2 && $meanLen <= 45) $flags[] = "$sentences labels are whole sentences";
        }
        // identical answers in another session; short common pairs ("calm - loud") are expected to
        // recur between real people, so only distinctive pairs (at least 25 characters together) count
        $mine = array_filter(array_keys($labelset[$pid] ?? []), fn($k) => mb_strlen($k) - 1 >= 25);
        if (count($mine) >= 2) {
            foreach ($labelset as $other => $theirs) {
                if ($other === $pid) continue;
                $same = count(array_filter($mine, fn($k) => isset($theirs[$k])));
                if ($same >= 2) { $flags[] = "$same distinctive labels identical to session " . rgt_r_short($other); break; }
            }
        }
        if (rgt_r_gibberish($p['headphones_model'] ?? null)) $flags[] = 'device model looks random (“' . $p['headphones_model'] . '”)';
        if ($dur !== null && $finished && count($real) >= 6 && $dur < 6 * $minRt / 60 + 5)
            $flags[] = sprintf('finished %d comparisons in %.0f min', count($real), $dur);
        $demo = array_map(fn($k) => $p[$k] ?? null, ['age_group', 'gender', 'first_language', 'sound_expertise', 'residence']);
        if (!array_filter($demo, fn($d) => $d !== null && $d !== 'na')) $flags[] = 'no demographic answer given (weak sign)';

        $short = rgt_r_short($pid);
        $people[] = [
            'pid' => $pid, 'short' => $short, 'group' => $group, 'is_test' => $isTest, 'external_id' => ($p['external_id'] ?? '') !== '' ? $p['external_id'] : null,
            'mode' => $p['mode'], 'language' => $p['language'], 'lang_switch' => count($langs) > 1,
            'started' => $p['started_at'], 'finished' => $p['finished_at'] ?? null, 'stop' => $p['stop_reason'] ?? null,
            'n_answers' => count($real), 'n_constructs' => count($cons),
            'n_new' => count(array_filter($cons, fn($c) => $c['auto_is_new'] === '1')),
            'n_nodiff' => count(array_filter($real, fn($r) => $r['no_difference'] === '1')),
            'hints' => count(array_filter($real, fn($r) => !in_array($r['hints_shown'] ?? null, [null, '', '[]'], true))),
            'dur_min' => $dur !== null ? round($dur, 1) : null,
            'rt_median' => $medRt !== null ? (int)round($medRt) : null,
            'rt_min' => $rts ? (int)round(min($rts)) : null,
            'listen_median' => $medListen !== null ? (int)round($medListen) : null,
            'replays' => $replays,
            'device' => $p['listening_device'] ?? null, 'environment' => $p['listening_environment'] ?? null,
            'model' => $p['headphones_model'] ?? null, 'hearing' => $p['hearing_problems'] ?? null,
            'age' => $p['age_group'] ?? null, 'gender' => $p['gender'] ?? null,
            'first_language' => $p['first_language'] ?? null, 'first_language_other' => $p['first_language_other'] ?? null,
            'expertise' => $p['sound_expertise'] ?? null, 'residence' => $p['residence'] ?? null,
            'ua' => $ua, 'browser' => rgt_r_browser($ua), 'config' => $p['config_version'],
            'excluded' => $p['excluded'] === '1', 'exclusion_reason' => $p['exclusion_reason'] ?? null, 'flags' => $flags,
        ];
        foreach ($real as $r) {
            $t = $triads[$r['triad_id']];
            $c = $r['construct_id'] !== null ? ($constructs[$r['construct_id']] ?? null) : null;
            foreach ([(int)$t['pos_a'], (int)$t['pos_b'], (int)$t['pos_c']] as $cid) $usedClips[$cid] = true;
            $rows[] = [
                'pid' => $pid, 'short' => $short, 'ext' => ($p['external_id'] ?? '') !== '' ? $p['external_id'] : null, 'group' => $group, 'n' => (int)$t['order_index'],
                'shown' => [(int)$t['pos_a'], (int)$t['pos_b'], (int)$t['pos_c']],
                'pair' => array_values(array_map('intval', array_filter([$r['pair_a'], $r['pair_b']], fn($x) => $x !== null))),
                'odd' => $r['odd_one'] !== null ? (int)$r['odd_one'] : null,
                'nodiff' => $r['no_difference'] === '1',
                'sim' => $c['similarity_pole'] ?? null, 'con' => $c['contrast_pole'] ?? null,
                'new' => ($c && $c['auto_is_new'] !== null) ? $c['auto_is_new'] === '1' : null,
                'score' => ($c && $c['similarity_score'] !== null) ? round((float)$c['similarity_score'], 2) : null,
                'rt' => $r['rt_ms'] !== null ? (int)round((int)$r['rt_ms'] / 1000) : null,
                'lang' => $r['language'] ?? null,
            ];
        }
    }

    // the clips of the module (also those without a session yet) and every clip that appears in a triad
    try {
        foreach ($pdo->query("SELECT clip_id FROM clip_use WHERE module_id = 'rgt'")->fetchAll(PDO::FETCH_COLUMN) as $cid) $usedClips[(int)$cid] = true;
    } catch (Throwable $e) { /* older databases without clip_use */ }
    $clips = [];
    ksort($usedClips);
    foreach (array_keys($usedClips) as $cid) $clips[(string)$cid] = $clipFiles[$cid] ?? "clip $cid";

    $groupNames = array_values(array_unique(array_map(fn($p) => $p['group'], $people)));
    sort($groupNames);
    return ['people' => $people, 'rows' => $rows, 'clips' => $clips, 'groups' => $groupNames];
}

/** Per participant_id: the entry of 'people' (flags, minutes, …), for the CSV exports. */
function rgt_session_info(array $cfg, PDO $pdo): array {
    $out = [];
    foreach (rgt_report_analysis($cfg, $pdo)['people'] as $p) $out[$p['pid']] = $p;
    return $out;
}
function rgt_session_flags(array $cfg, PDO $pdo): array {
    return array_map(fn($p) => $p['flags'], rgt_session_info($cfg, $pdo));
}

/** The report page: the template with the data embedded; tables, filters and charts are drawn in the browser. */
function rgt_report_html(array $cfg, PDO $pdo, array $opt): string {
    $an = rgt_report_analysis($cfg, $pdo);
    $data = ['people' => $an['people'], 'rows' => $an['rows'], 'clips' => (object)$an['clips'], 'all_groups' => $an['groups'],
             'config_version' => (string)($cfg['study']['config_version'] ?? ''), 'opts' => (object)$opt,
             'made' => gmdate('Y-m-d H:i') . ' UTC'];
    $json = json_encode($data, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_HEX_TAG | JSON_HEX_AMP | JSON_INVALID_UTF8_SUBSTITUTE);
    return str_replace('__DATA__', $json, (string)file_get_contents($cfg['_private_dir'] . '/rgt_report_template.html'));
}

// ------------------------------------------------------------------ CSV exports

/** One row per answered triad. */
function rgt_export_constructs($out, PDO $pdo, array $cfg, array $opt = []): void {
    $d = rgt_report_load($pdo, $cfg);
    $flagsOf = rgt_session_flags($cfg, $pdo);
    $fn = fn($id) => $id === null ? '' : ($d['clips'][(int)$id] ?? $id);
    paq_csv_row($out, ['participant_id', 'person_id', 'external_id', 'group', 'mode', 'language', 'excluded', 'finished', 'order_index', 'clip_a', 'clip_b', 'clip_c',
        'pair_1', 'pair_2', 'odd_one', 'no_difference', 'similarity_pole', 'contrast_pole', 'construct_id', 'auto_is_new', 'nearest_construct',
        'similarity_score', 'similarity_backend', 'judged_new', 'same_as', 'revised_similarity_pole', 'revised_contrast_pole', 'interviewer_note',
        'rt_ms', 'n_plays', 'hints_shown', 'answer_language', 'session_flags']);
    foreach ($d['participants'] as $p) {
        if (!empty($p['is_test']) && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array((string)$p['group'], $opt['groups'], true)) continue;
        $flags = implode(' | ', $flagsOf[$p['participant_id']] ?? []);
        foreach ($p['rows'] as $r) {
            paq_csv_row($out, [$p['participant_id'], $p['person_id'], $p['external_id'] ?? '', $p['group'], $p['mode'], $p['language'], $p['excluded'], $p['finished_at'] ? 1 : 0, $r['order_index'],
                $fn($r['pos_a']), $fn($r['pos_b']), $fn($r['pos_c']), $fn($r['pair_a']), $fn($r['pair_b']), $fn($r['odd_one']), $r['no_difference'],
                $r['similarity_pole'], $r['contrast_pole'], $r['construct_id'], $r['auto_is_new'], $r['nearest_construct'], $r['similarity_score'],
                $r['similarity_backend'], $r['judged_new'], $r['same_as'], $r['revised_similarity_pole'], $r['revised_contrast_pole'], $r['note'],
                $r['rt_ms'], $r['n_plays'], $r['hints_shown'], $r['answer_language'], $flags]);
        }
    }
}

/** One row per session (no user agent, no configuration snapshot). */
function rgt_export_participants($out, PDO $pdo, array $cfg, array $opt = []): void {
    $d = rgt_report_load($pdo, $cfg);
    $an = rgt_session_info($cfg, $pdo);
    $cols = ['participant_id', 'person_id', 'external_id', 'group', 'mode', 'invited_mode', 'language', 'started_at', 'finished_at', 'stop_reason', 'headphones_model', 'listening_device',
        'listening_environment', 'visit_purpose', 'age_group', 'gender', 'first_language', 'first_language_other', 'sound_expertise', 'residence', 'hearing_problems',
        'config_version', 'excluded', 'exclusion_reason'];
    paq_csv_row($out, array_merge($cols, ['n_triads', 'n_constructs', 'minutes', 'flags']));
    foreach ($d['participants'] as $p) {
        if (!empty($p['is_test']) && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array((string)$p['group'], $opt['groups'], true)) continue;
        paq_csv_row($out, array_merge(array_map(fn($c) => $p[$c] ?? '', $cols),
            [count($p['rows']), count(array_filter($p['rows'], fn($r) => $r['construct_id'])), $an[$p['participant_id']]['dur_min'] ?? '', implode(' | ', $an[$p['participant_id']]['flags'] ?? [])]));
    }
}
