<?php
// Analysis for the report page and the CSV exports: plausibility flags, results per group and clip,
// ISO coordinates. Read-only; used by public/report.php and private/report.php.

declare(strict_types=1);

require_once __DIR__ . '/legacy_example_survey.php';


function paq_mean(array $v): ?float { return $v ? array_sum($v) / count($v) : null; }

function paq_sd(array $v): ?float {
    $n = count($v);
    if ($n < 2) return null;
    $m = array_sum($v) / $n;
    return sqrt(array_sum(array_map(fn($x) => ($x - $m) ** 2, $v)) / ($n - 1));
}

function paq_median(array $v): ?float {
    if (!$v) return null;
    sort($v);
    $n = count($v);
    return $n % 2 ? (float)$v[intdiv($n, 2)] : ($v[$n / 2 - 1] + $v[$n / 2]) / 2;
}

function paq_r(?float $x, int $d = 2): ?float { return $x === null ? null : round($x, $d); }

/** Group name of each code: normalised code => note. */
function paq_group_names(array $cfg): array {
    $out = [];
    foreach (paq_access_codes($cfg) as $c => $r) $out[$c] = trim((string)($r['note'] ?? '')) ?: '(no name)';
    return $out;
}

/**
 * Load everything once: participants with their presentations, ratings and listening times.
 * Returns ['participants' => id => row, 'presentations' => list, 'clips' => id => row].
 */
function paq_load_all(PDO $pdo, array $cfg): array {
    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);
    $parts = [];
    foreach ($pdo->query('SELECT * FROM participants ORDER BY started_at')->fetchAll() as $p) {
        $code = (string)($p['access_code'] ?? '');
        $p['group'] = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $p['is_test'] = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);     // test groups: see access_codes.csv
        $parts[$p['participant_id']] = $p;
    }
    $clips = [];
    foreach ($pdo->query('SELECT * FROM clips ORDER BY clip_id')->fetchAll() as $c) $clips[(int)$c['clip_id']] = $c;

    $listen = [];
    $first = [];
    foreach ($pdo->query('SELECT presentation_id, event, logged_at FROM play_events ORDER BY event_id')->fetchAll() as $e) {
        $id = (int)$e['presentation_id'];
        if ($e['event'] === 'play' && !isset($first[$id])) $first[$id] = paq_ts($e['logged_at']);
        if ($e['event'] === 'ended' && isset($first[$id])) $listen[$id] = paq_ts($e['logged_at']) - $first[$id];
    }

    $items = implode(', ', array_map(fn($k) => "r.$k", PAQ_KEYS));
    $rows = $pdo->query("SELECT p.presentation_id, p.participant_id, p.order_index, p.clip_id, p.is_repeat, p.repeat_of,
            $items, r.response_format, r.iso_pleasant, r.iso_eventful, r.rt_ms, r.language AS rating_language, r.submitted_at,
            r.latitude, r.longitude, r.accuracy_m, r.gps_timestamp, (r.rating_id IS NOT NULL) AS rated
        FROM presentations p LEFT JOIN ratings r ON r.presentation_id = p.presentation_id
        ORDER BY p.participant_id, p.order_index")->fetchAll();
    $pres = [];
    foreach ($rows as $r) {
        $r['presentation_id'] = (int)$r['presentation_id'];
        $r['clip_id'] = (int)$r['clip_id'];
        $r['rated'] = (bool)$r['rated'];
        $r['is_repeat'] = (bool)$r['is_repeat'];
        $r['listen_s'] = $listen[$r['presentation_id']] ?? null;
        if ($r['rated']) {
            $r['response_format'] = ($r['response_format'] ?? 'items') === 'circumplex' ? 'circumplex' : 'items';
            if ($r['response_format'] === 'circumplex') {
                foreach (PAQ_KEYS as $k) $r[$k] = null;
                $r['iso_pleasant'] = $r['iso_pleasant'] !== null ? round((float)$r['iso_pleasant'], 3) : null;
                $r['iso_eventful'] = $r['iso_eventful'] !== null ? round((float)$r['iso_eventful'], 3) : null;
            } else {
                $lang = $r['rating_language'] ?: ($parts[$r['participant_id']]['language'] ?? null);
                $vals = [];
                foreach (PAQ_KEYS as $k) { $r[$k] = (int)$r[$k]; $vals[$k] = $r[$k]; }
                [$r['iso_pleasant'], $r['iso_eventful']] = paq_iso($vals, paq_angles($cfg, $lang));
            }
        }
        $pres[] = $r;
    }
    return ['participants' => $parts, 'presentations' => $pres, 'clips' => $clips];
}

/** Plausibility flags of one participant (list of short codes). Flags only mark; they never exclude. */
function paq_flags(array $cfg, array $p, array $rows): array {
    $flags = [];
    $rated = array_values(array_filter($rows, fn($r) => $r['rated']));
    if (preg_match('/bot|crawl|spider|curl|wget|python|headless|phantom/i', (string)($p['user_agent'] ?? ''))) $flags[] = 'script_user_agent';
    if (!$rated) return $flags;

    $rts = array_filter(array_map(fn($r) => $r['rt_ms'] !== null ? (int)$r['rt_ms'] : null, $rated), fn($x) => $x !== null);
    if ($rts && paq_median($rts) < 3000) $flags[] = 'fast_answers';

    $dur = (float)$cfg['stimuli']['clip_duration_s'];
    $short = array_filter($rated, fn($r) => $r['listen_s'] !== null && $r['listen_s'] < 0.8 * $dur);
    if ($short) $flags[] = 'short_listening';

    $flat = 0; $vectors = []; $pairs = 0; $contra = 0; $itemRated = 0;
    foreach ($rated as $r) {
        if (($r['response_format'] ?? 'items') !== 'items' || $r['pleasant'] === null) continue;
        $itemRated++;
        $v = array_map(fn($k) => $r[$k], PAQ_KEYS);
        if (count(array_unique($v)) === 1) $flat++;
        $vectors[] = implode('', $v);
        foreach (PAQ_OPPOSITES as [$a, $b]) { $pairs++; if ($r[$a] >= 4 && $r[$b] >= 4) $contra++; }
    }
    if ($itemRated >= 3 && $flat / $itemRated >= 0.5) $flags[] = 'straightlining';
    if ($itemRated >= 3 && count(array_unique($vectors)) === 1) $flags[] = 'identical_ratings';
    if ($pairs && $contra / $pairs > 0.25) $flags[] = 'contradictory_pairs';

    $d = paq_repeat_diff($rows);
    if ($d !== null && $cfg['attention']['enabled'] && $d > (float)$cfg['attention']['max_mean_abs_diff']) $flags[] = 'repeat_inconsistent';

    if ($p['finished_at'] && count($rated) >= 3) {
        $span = paq_ts(end($rated)['submitted_at']) - paq_ts($p['started_at']);
        if ($span < 0.8 * $dur * count($rated)) $flags[] = 'session_too_short';
    }
    return $flags;
}

/** Mean absolute difference between the two ratings of repeated recordings (null if none). */
function paq_repeat_diff(array $rows): ?float {
    $byId = [];
    foreach ($rows as $r) $byId[$r['presentation_id']] = $r;
    $diffs = [];
    foreach ($rows as $r) {
        if (!$r['is_repeat'] || !$r['rated'] || $r['repeat_of'] === null) continue;
        $o = $byId[$r['repeat_of']] ?? null;
        if (!$o || !$o['rated']) continue;
        if (($r['response_format'] ?? 'items') !== 'items' || ($o['response_format'] ?? 'items') !== 'items') continue;
        $diffs[] = array_sum(array_map(fn($k) => abs($r[$k] - $o[$k]), PAQ_KEYS)) / count(PAQ_KEYS);
    }
    return $diffs ? array_sum($diffs) / count($diffs) : null;
}

/**
 * Data for the report page. $opt: include_test, include_marked, include_unfinished, include_repeats (bool).
 */
function paq_report_data(PDO $pdo, array $cfg, array $opt): array {
    $all = paq_load_all($pdo, $cfg);
    $byPart = [];
    foreach ($all['presentations'] as $r) $byPart[$r['participant_id']][] = $r;

    $sessions = []; $included = [];
    foreach ($all['participants'] as $id => $p) {
        $isTest = !empty($p['is_test']);
        if ($isTest && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array($p['group'], $opt['groups'], true)) continue;
        $rows = $byPart[$id] ?? [];
        $flags = paq_flags($cfg, $p, $rows);
        $done = $p['finished_at'] !== null && $p['stop_reason'] === 'completed';
        $use = true;
        if ((int)$p['excluded'] === 1 && empty($opt['include_marked'])) $use = false;
        if (!$done && empty($opt['include_unfinished'])) $use = false;
        $rated = count(array_filter($rows, fn($r) => $r['rated']));
        $sessions[] = [
            'id' => $id, 'external_id' => ($p['external_id'] ?? '') !== '' ? $p['external_id'] : null, 'group' => $p['group'], 'language' => $p['language'], 'started_at' => $p['started_at'],
            'minutes' => $p['finished_at'] ? paq_r((paq_ts($p['finished_at']) - paq_ts($p['started_at'])) / 60, 1) : null,
            'status' => $p['stop_reason'] ?: 'running', 'n_rated' => $rated, 'n_total' => count($rows),
            'device' => $p['listening_device'], 'environment' => $p['listening_environment'],
            'repeat_diff' => paq_r(paq_repeat_diff($rows)), 'flags' => $flags,
            'excluded' => (int)$p['excluded'] === 1, 'exclusion_reason' => $p['exclusion_reason'],
            'included' => $use,
        ];
        if ($use) $included[$id] = $p;
    }

    // ratings of the included sessions
    $sel = array_values(array_filter($all['presentations'], fn($r) =>
        $r['rated'] && isset($included[$r['participant_id']]) && (!$r['is_repeat'] || !empty($opt['include_repeats']))));

    $stat = function (array $rows) {
        $out = ['n' => count($rows)];
        foreach (['iso_pleasant', 'iso_eventful'] as $f) {
            $v = array_values(array_filter(array_column($rows, $f), fn($x) => $x !== null));
            $out[$f] = paq_r(paq_mean($v), 3);
            $out[$f . '_sd'] = paq_r(paq_sd($v), 3);
        }
        $byFmt = ['items' => [], 'circumplex' => []];
        foreach ($rows as $r) $byFmt[($r['response_format'] ?? 'items') === 'circumplex' ? 'circumplex' : 'items'][] = $r;
        foreach (['items', 'circumplex'] as $fmt) {
            $sub = $byFmt[$fmt];
            $out['iso_' . $fmt] = $sub ? [
                'n' => count($sub),
                'iso_pleasant' => paq_r(paq_mean(array_values(array_filter(array_column($sub, 'iso_pleasant'), fn($x) => $x !== null))), 3),
                'iso_eventful' => paq_r(paq_mean(array_values(array_filter(array_column($sub, 'iso_eventful'), fn($x) => $x !== null))), 3),
            ] : null;
        }
        $out['items'] = [];
        foreach (PAQ_KEYS as $k) {
            $v = array_values(array_filter(array_column($rows, $k), fn($x) => $x !== null));
            $out['items'][$k] = paq_r(paq_mean($v), 2);
        }
        return $out;
    };

    $groups = []; $perClip = [];
    foreach ($sel as $r) {
        $g = $included[$r['participant_id']]['group'];
        $perClip['all'][$r['clip_id']][] = $r;
        $perClip[$g][$r['clip_id']][] = $r;
    }
    $results = [];
    foreach ($perClip as $g => $byClip) {
        ksort($byClip);
        foreach ($byClip as $cid => $rows) {
            $c = $all['clips'][$cid] ?? ['filename' => (string)$cid, 'label' => null];
            $results[$g][] = ['clip_id' => $cid, 'filename' => $c['filename'], 'label' => $c['label']] + $stat($rows);
        }
    }

    // distributions of the answers (1..5) per item (skips circumplex rows where item columns are NULL)
    $dist = [];
    foreach (PAQ_KEYS as $k) {
        $d = [1 => 0, 2 => 0, 3 => 0, 4 => 0, 5 => 0];
        foreach ($sel as $r) if ($r[$k] !== null && isset($d[$r[$k]])) $d[$r[$k]]++;
        $dist[$k] = array_values($d);
    }

    // demographics of the included sessions
    $demo = [];
    // (environment_source, environment_indoor, study_type: ISO/TS 12913-2 A.3, always filled in by the session)
    // (site_relation, participant_type: ISO/TS 12913-2 A.2; empty when the participant did not answer)
    foreach (['age_group', 'gender', 'first_language', 'sound_expertise', 'residence', 'listening_device', 'listening_environment', 'language',
              'environment_source', 'environment_indoor', 'study_type', 'site_relation', 'participant_type'] as $f) {
        $cnt = [];
        foreach ($included as $p) {
            $v = $f === 'environment_indoor' ? paq_indoor_label($p[$f] ?? null) : ($p[$f] ?? null);
            $cnt[$v === null || $v === '' ? '(missing)' : $v] = ($cnt[$v === null || $v === '' ? '(missing)' : $v] ?? 0) + 1;
        }
        ksort($cnt);
        $demo[$f] = $cnt;
    }

    // group (code) table
    $uses = paq_code_uses($pdo);
    $site = paq_site_url($cfg);
    $codes = [];
    foreach (paq_access_codes($cfg) as $c => $r) {
        $max = (int)($r['max_uses'] ?? 0);
        $codes[] = [
            'group' => trim((string)($r['note'] ?? '')) ?: '(no name)', 'test' => paq_code_is_test($r),
            'code' => substr($c, 0, 4) . '-' . substr($c, 4),
            'max_uses' => $max, 'valid_until' => trim((string)($r['valid_until'] ?? '')),
            'status' => paq_code_status($pdo, $cfg, $c),
            'started' => $uses[$c]['n'] ?? 0, 'finished' => $uses[$c]['done'] ?? 0,
            'link' => $site . '/?c=' . $c,
        ];
    }

    // checks
    $unverified = array_values(array_diff($cfg['study']['languages'], paq_verified_languages($cfg)));
    $warnings = [];
    if ($unverified) $warnings[] = 'unverified_terms:' . implode(',', $unverified);
    $att = array_filter($sessions, fn($s) => $s['included'] && in_array('repeat_inconsistent', $s['flags'], true));
    $flagged = array_filter($sessions, fn($s) => $s['included'] && $s['flags']);

    // group names across PAQ and generic survey sessions (respecting include_test so test groups are hidden when filter is off)
    $groupNames = [];
    foreach ($all['participants'] as $p) {
        if (empty($opt['include_test']) && !empty($p['is_test'])) continue;
        $groupNames[(string)$p['group']] = true;
    }
    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);
    try {
        foreach ($pdo->query('SELECT DISTINCT access_code FROM survey_sessions')->fetchAll(PDO::FETCH_COLUMN) as $ac) {
            $code = paq_normalise_code((string)($ac ?? ''));
            $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
            if (empty($opt['include_test']) && $isTest) continue;
            $groupNames[$code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)')] = true;
        }
    } catch (Throwable $e) { /* survey_sessions missing before setup.php */ }
    $surveyMods = [];
    foreach (platform_modules($cfg['_private_dir']) as $mid => $m) {
        if ((($m['kind'] ?? '') === 'survey' || isset($m['questions'])) && !empty($m['_survey']['valid'])) {
            $surveyMods[] = ['id' => $mid, 'name' => (string)($m['name'] ?? $mid), 'short_name' => (string)($m['short_name'] ?? $mid)];
        }
    }
    $surveys = paq_survey_report_data($pdo, $cfg, $opt);

    return [
        'generated_at' => paq_now(),
        'study' => ['config_version' => $cfg['study']['config_version'], 'n_clips' => (int)$pdo->query('SELECT COUNT(*) FROM clip_use WHERE module_id = \'paq\'')->fetchColumn(),
                    'attention' => (bool)$cfg['attention']['enabled'], 'max_mean_abs_diff' => (float)$cfg['attention']['max_mean_abs_diff']],
        'options' => array_map('boolval', array_diff_key($opt, ['groups' => 1])),
        'all_groups' => array_keys($groupNames),
        'groups_on' => $opt['groups'] ?? null,
        'survey_modules' => $surveyMods,
        'surveys' => $surveys,
        'kpi' => [
            'started' => count($sessions),
            'finished' => count(array_filter($sessions, fn($s) => $s['status'] === 'completed')),
            'included' => count($included),
            'flagged_included' => count($flagged),
            'repeat_failed' => count($att),
            'ratings' => count($sel),
        ],
        'warnings' => $warnings,
        'codes' => $codes,
        'sessions' => $sessions,
        'demographics' => $demo,
        'results' => $results,
        'distribution' => $dist,
        'item_keys' => PAQ_KEYS,
        'angles' => array_map(fn($l) => paq_angles($cfg, $l), array_combine($cfg['study']['languages'], $cfg['study']['languages'])),
        'default_language' => $cfg['study']['default_language'],
        'soundwalk_mode' => paq_soundwalk_mode($cfg),
        'gps_ratings' => count(array_filter($sel, fn($r) => ($r['latitude'] ?? null) !== null)),
    ];
}

/** The report page: report_template.html with the data inserted (placeholder __DATA__). */
function paq_report_html(array $cfg, PDO $pdo, array $opt): string {
    $tpl = file_get_contents($cfg['_private_dir'] . '/report_template.html');
    $json = json_encode(paq_report_data($pdo, $cfg, $opt), JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_PARTIAL_OUTPUT_ON_ERROR);
    return str_replace('__DATA__', $json, $tpl);
}

// ------------------------------------------------------------------ CSV exports

/** Spreadsheet programs run cells that start with = + - @ (or tab/CR) as formulas. Free text from participants must not do that,
 *  so such text values get a leading apostrophe. Real numbers (also negative ones) are left alone. */
function paq_csv_safe($v) {
    if (!is_string($v) || $v === '' || is_numeric($v)) return $v;
    return strpbrk($v[0], "=+-@\t\r") !== false ? "'" . $v : $v;
}
function paq_csv_row($out, array $row): void { fputcsv($out, array_map('paq_csv_safe', $row), ',', '"', ''); }

/** One row per rated presentation, with ISO coordinates. Includes all sessions; flags are given per row. */
/** Columns of the rating scales (manifest "scale"): the items, then the subscale means and the total mean. */
function paq_scale_columns(array $cfg): array {
    $cols = [];
    foreach (platform_modules($cfg['_private_dir']) as $id => $m) {
        if (empty($m['scale']) || ($m['status'] ?? '') !== 'ready') continue;
        foreach ($m['scale']['items'] as $k) $cols[] = $k;
        foreach (array_keys($m['scale']['subscales'] ?? []) as $sub) $cols[] = "{$id}_$sub";
        if (!empty($m['scale']['total'])) $cols[] = "{$id}_total";
    }
    return $cols;
}

/** presentation_id => module_id => item_key => value. */
function paq_scale_answers(PDO $pdo): array {
    $res = [];
    try {
        foreach ($pdo->query('SELECT presentation_id, module_id, item_key, value FROM scale_answers') as $r)
            $res[(int)$r['presentation_id']][$r['module_id']][$r['item_key']] = (int)$r['value'];
    } catch (Throwable $e) {}
    return $res;
}

/** The cells for paq_scale_columns of one rating; empty if the scale was not answered. Subscale and total = mean of their items. */
function paq_scale_cells(array $cfg, array $answers): array {
    $cells = [];
    foreach (platform_modules($cfg['_private_dir']) as $id => $m) {
        if (empty($m['scale']) || ($m['status'] ?? '') !== 'ready') continue;
        $a = $answers[$id] ?? [];
        $mean = function (array $keys) use ($a) {
            $v = array_filter(array_map(fn($k) => $a[$k] ?? null, $keys), fn($x) => $x !== null);
            return count($v) === count($keys) && $keys ? round(array_sum($v) / count($v), 3) : '';
        };
        foreach ($m['scale']['items'] as $k) $cells[] = $a[$k] ?? '';
        foreach ($m['scale']['subscales'] ?? [] as $keys) $cells[] = $mean($keys);
        if (!empty($m['scale']['total'])) $cells[] = $mean($m['scale']['items']);
    }
    return $cells;
}

/** Seconds from the first time the interview step was shown to the last click on "done", per presentation (empty if no interview). */
function paq_interview_seconds(PDO $pdo): array {
    $res = [];
    try {
        $first = []; $last = [];
        foreach ($pdo->query('SELECT presentation_id, event, logged_at FROM interview_steps ORDER BY step_id') as $r) {
            $t = strtotime($r['logged_at']);
            if ($r['event'] === 'shown') $first[$r['presentation_id']] = $first[$r['presentation_id']] ?? $t;
            else $last[$r['presentation_id']] = $t;
        }
        foreach ($last as $id => $t) if (isset($first[$id])) $res[$id] = max(0, $t - $first[$id]);
    } catch (Throwable $e) {}
    return $res;
}

/** participant_id => comment_text (or empty string if no comment). */
function paq_comments(PDO $pdo): array {
    $res = [];
    try {
        foreach ($pdo->query('SELECT participant_id, comment_text FROM comments') as $r)
            $res[$r['participant_id']] = $r['comment_text'] ?? '';
    } catch (Throwable $e) {}
    return $res;
}

function paq_export_ratings($out, PDO $pdo, array $cfg, array $opt = []): void {
    $all = paq_load_all($pdo, $cfg);
    $byPart = [];
    foreach ($all['presentations'] as $r) $byPart[$r['participant_id']][] = $r;
    paq_csv_row($out, array_merge(['participant_id', 'person_id', 'external_id', 'group', 'language', 'excluded', 'finished', 'order_index', 'clip_id',
        'filename', 'is_repeat', 'response_format'], PAQ_KEYS, ['iso_pleasant', 'iso_eventful', 'rt_ms', 'listen_s', 'interview_s'], paq_scale_columns($cfg),
        ['latitude', 'longitude', 'accuracy_m', 'gps_timestamp', 'comment', 'session_flags']));
    $iv = paq_interview_seconds($pdo);
    $sc = paq_scale_answers($pdo);
    $cm = paq_comments($pdo);
    foreach ($all['presentations'] as $r) {
        if (!$r['rated']) continue;
        $p = $all['participants'][$r['participant_id']];
        if (!empty($p['is_test']) && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array((string)$p['group'], $opt['groups'], true)) continue;
        $flags = implode(' ', paq_flags($cfg, $p, $byPart[$r['participant_id']]));
        paq_csv_row($out, array_merge([$p['participant_id'], $p['person_id'], $p['external_id'] ?? '', $p['group'], $r['rating_language'] ?: $p['language'], $p['excluded'],
            $p['stop_reason'] === 'completed' ? 1 : 0, $r['order_index'], $r['clip_id'],
            $all['clips'][$r['clip_id']]['filename'] ?? '', (int)$r['is_repeat'], $r['response_format'] ?? 'items'],
            array_map(fn($k) => $r[$k] ?? '', PAQ_KEYS),
            [$r['iso_pleasant'], $r['iso_eventful'], $r['rt_ms'], $r['listen_s'] !== null ? round($r['listen_s'], 1) : '', $iv[$r['presentation_id']] ?? ''],
            paq_scale_cells($cfg, $sc[$r['presentation_id']] ?? []),
            [$r['latitude'] ?? '', $r['longitude'] ?? '', $r['accuracy_m'] ?? '', $r['gps_timestamp'] ?? '', $cm[$p['participant_id']] ?? '', $flags]));
    }
}

/** One row per participant (no user agent, no IP, no configuration snapshot). */
function paq_export_participants($out, PDO $pdo, array $cfg, array $opt = []): void {
    $all = paq_load_all($pdo, $cfg);
    $byPart = [];
    foreach ($all['presentations'] as $r) $byPart[$r['participant_id']][] = $r;
    $cols = ['participant_id', 'person_id', 'external_id', 'group', 'invited_mode', 'language', 'started_at', 'finished_at', 'stop_reason',
        'headphones_model', 'listening_device', 'listening_environment', 'age_group', 'gender', 'first_language',
        'first_language_other', 'sound_expertise', 'residence', 'hearing_problems', 'environment_source', 'environment_indoor',
        'study_type', 'site_relation', 'participant_type', 'config_version', 'excluded', 'exclusion_reason'];
    paq_csv_row($out, array_merge($cols, ['n_rated', 'repeat_diff', 'flags']));
    foreach ($all['participants'] as $id => $p) {
        if (!empty($p['is_test']) && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array((string)$p['group'], $opt['groups'], true)) continue;
        $rows = $byPart[$id] ?? [];
        $d = paq_repeat_diff($rows);
        // environment_indoor is written as words (indoor | outdoor | unspecified), not as the database value 1 / 0 / NULL
        paq_csv_row($out, array_merge(array_map(fn($c) => $c === 'environment_indoor' ? paq_indoor_label($p[$c] ?? null) : ($p[$c] ?? ''), $cols),
            [count(array_filter($rows, fn($r) => $r['rated'])), $d === null ? '' : round($d, 2), implode(' ', paq_flags($cfg, $p, $rows))]));
    }
}

/** Per-module summary of generic survey sessions & answers, filtered consistently by $opt (never exposes test data unless include_test is set). */
function paq_survey_report_data(PDO $pdo, array $cfg, array $opt): array {
    $hasSurvey = paq_table_exists($pdo, 'survey_sessions');
    $hasQuest = paq_table_exists($pdo, 'questionnaire_answers');
    if (!$hasSurvey && !$hasQuest) return [];
    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);
    $clips = [];
    foreach ($pdo->query('SELECT clip_id, filename FROM clips')->fetchAll() as $c) $clips[(int)$c['clip_id']] = (string)$c['filename'];

    $out = [];
    foreach (platform_modules($cfg['_private_dir']) as $mid => $m) {
        if ((($m['kind'] ?? '') !== 'survey' && !isset($m['questions'])) || empty($m['_survey']['valid'])) continue;
        $started = $finished = 0;
        $includedPids = [];
        if ($hasSurvey) {
            $st = $pdo->prepare('SELECT participant_id, access_code, finished_at, excluded FROM survey_sessions WHERE module_id = ? ORDER BY started_at');
            $st->execute([$mid]);
            foreach ($st->fetchAll() as $s) {
                $code = paq_normalise_code((string)($s['access_code'] ?? ''));
                $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
                $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
                if ($isTest && empty($opt['include_test'])) continue;
                if (($opt['groups'] ?? null) !== null && !in_array($grp, $opt['groups'], true)) continue;
                $started++;
                $done = ($s['finished_at'] ?? null) !== null;
                if ($done) $finished++;
                $use = true;
                if ((int)($s['excluded'] ?? 0) === 1 && empty($opt['include_marked'])) $use = false;
                if (!$done && empty($opt['include_unfinished'])) $use = false;
                if ($use) $includedPids[$s['participant_id']] = $grp;
            }
        }

        $responses = 0;
        $byClip = [];
        $qAnswers = [];
        $qTexts = [];
        $seenResp = [];
        $seenClip = [];
        if ($hasSurvey && $includedPids) {
            $ansSt = $pdo->prepare('SELECT participant_id, presentation_id, clip_id, question_id, answer_text FROM survey_answers WHERE module_id = ? ORDER BY answer_id');
            $ansSt->execute([$mid]);
            foreach ($ansSt->fetchAll() as $r) {
                $pid = $r['participant_id'];
                if (!isset($includedPids[$pid])) continue;
                $respKey = $pid . ':' . ($r['presentation_id'] ?? '0');
                $seenResp[$respKey] = true;
                $cid = $r['clip_id'] !== null ? (int)$r['clip_id'] : null;
                if ($cid !== null) {
                    $clipRespKey = $cid . ':' . $respKey;
                    if (!isset($seenClip[$clipRespKey])) {
                        $seenClip[$clipRespKey] = true;
                        $byClip[$cid]['clip_id'] = $cid;
                        $byClip[$cid]['filename'] = $clips[$cid] ?? (string)$cid;
                        $byClip[$cid]['n_responses'] = ($byClip[$cid]['n_responses'] ?? 0) + 1;
                    }
                }
                $qid = (string)$r['question_id'];
                $qAnswers[$qid][] = $r['answer_text'];
                $txt = trim((string)($r['answer_text'] ?? ''));
                if ($txt !== '') {
                    $qTexts[$qid][] = ['group' => $includedPids[$pid], 'clip' => $cid !== null ? ($clips[$cid] ?? (string)$cid) : '', 'text' => $txt];
                }
            }
        }
        $includedNewPids = [];
        if ($hasQuest) {
            $qSt = $pdo->prepare('SELECT q.presentation_id, q.question_id, q.answer_text,
                    p.participant_id, p.clip_id, p.is_repeat, pt.access_code, pt.finished_at, pt.excluded
                FROM questionnaire_answers q
                JOIN presentations p ON p.presentation_id = q.presentation_id
                JOIN participants pt ON pt.participant_id = p.participant_id
                WHERE q.module_id = ?
                ORDER BY pt.started_at, p.order_index, q.answer_id');
            $qSt->execute([$mid]);
            $seenNewPart = [];
            foreach ($qSt->fetchAll() as $r) {
                $code = paq_normalise_code((string)($r['access_code'] ?? ''));
                $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
                $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
                if ($isTest && empty($opt['include_test'])) continue;
                if (($opt['groups'] ?? null) !== null && !in_array($grp, $opt['groups'], true)) continue;
                $pid = (string)$r['participant_id'];
                $done = ($r['finished_at'] ?? null) !== null;
                if (!isset($seenNewPart[$pid])) {
                    $seenNewPart[$pid] = true;
                    $started++;
                    if ($done) $finished++;
                    $use = true;
                    if ((int)($r['excluded'] ?? 0) === 1 && empty($opt['include_marked'])) $use = false;
                    if (!$done && empty($opt['include_unfinished'])) $use = false;
                    if ($use) $includedNewPids[$pid] = $grp;
                }
                if (!isset($includedNewPids[$pid])) continue;
                if (empty($opt['include_repeats']) && (int)($r['is_repeat'] ?? 0) === 1) continue;
                $respKey = 'Q:' . $r['presentation_id'];
                $seenResp[$respKey] = true;
                $cid = $r['clip_id'] !== null ? (int)$r['clip_id'] : null;
                if ($cid !== null) {
                    $clipRespKey = $cid . ':' . $respKey;
                    if (!isset($seenClip[$clipRespKey])) {
                        $seenClip[$clipRespKey] = true;
                        $byClip[$cid]['clip_id'] = $cid;
                        $byClip[$cid]['filename'] = $clips[$cid] ?? (string)$cid;
                        $byClip[$cid]['n_responses'] = ($byClip[$cid]['n_responses'] ?? 0) + 1;
                    }
                }
                $qid = (string)$r['question_id'];
                $qAnswers[$qid][] = $r['answer_text'];
                $txt = trim((string)($r['answer_text'] ?? ''));
                if ($txt !== '') {
                    $qTexts[$qid][] = ['group' => $grp, 'clip' => $cid !== null ? ($clips[$cid] ?? (string)$cid) : '', 'text' => $txt];
                }
            }
        }
        $responses = count($seenResp);
        ksort($byClip);

        $enTexts = platform_module_texts($cfg['_private_dir'], [$mid], ['en'])['en'] ?? ($m['texts']['en'] ?? []);
        $qDefs = $m['_survey']['questions'] ?? [];
        if ($mid === 'example_survey' && $includedPids) {
            $legInfo = legacy_example_survey_info();
            $legTexts = legacy_example_survey_texts()['en'] ?? [];
            if (!$includedNewPids) {
                $qDefs = $legInfo['questions'];
                $enTexts = $legTexts;
            } else {
                $seenQ = array_flip(array_column($qDefs, 'id'));
                foreach ($legInfo['questions'] as $lq) {
                    if (!isset($seenQ[$lq['id']])) $qDefs[] = $lq;
                }
                $enTexts = array_merge($legTexts, $enTexts);
            }
        }
        $qSummary = [];
        foreach ($qDefs as $q) {
            $qid = (string)$q['id'];
            $qType = (string)$q['type'];
            $label = (string)($enTexts[$mid . '_q_' . $qid] ?? $enTexts['q_' . $qid] ?? $qid);
            $vals = $qAnswers[$qid] ?? [];
            if ($qType === 'text') {
                $samples = $qTexts[$qid] ?? [];
                $qSummary[] = ['id' => $qid, 'type' => $qType, 'label' => $label, 'n' => count($samples), 'samples' => array_slice($samples, 0, 50)];
            } elseif ($qType === 'multiple') {
                $cnt = [];
                foreach ($q['options'] ?? [] as $optVal) $cnt[(string)$optVal] = 0;
                $nAns = 0;
                foreach ($vals as $raw) {
                    $arr = json_decode((string)$raw, true);
                    if (!is_array($arr)) continue;
                    $nAns++;
                    foreach ($arr as $v) $cnt[(string)$v] = ($cnt[(string)$v] ?? 0) + 1;
                }
                $qSummary[] = ['id' => $qid, 'type' => $qType, 'label' => $label, 'n' => $nAns, 'counts' => $cnt];
            } elseif ($qType === 'scale') {
                $cnt = [];
                $min = (int)($q['min'] ?? 1); $max = (int)($q['points'] ?? ($q['max'] ?? 5));
                for ($v = $min; $v <= $max; $v++) $cnt[(string)$v] = 0;
                $nAns = 0;
                foreach ($vals as $v) {
                    if ($v === null || $v === '') continue;
                    $nAns++;
                    $cnt[(string)$v] = ($cnt[(string)$v] ?? 0) + 1;
                }
                $qSummary[] = ['id' => $qid, 'type' => $qType, 'label' => $label, 'n' => $nAns, 'counts' => $cnt];
            } else {
                $cnt = [];
                foreach ($q['options'] ?? [] as $optVal) $cnt[(string)$optVal] = 0;
                $nAns = 0;
                foreach ($vals as $v) {
                    if ($v === null || $v === '') continue;
                    $nAns++;
                    $cnt[(string)$v] = ($cnt[(string)$v] ?? 0) + 1;
                }
                $qSummary[] = ['id' => $qid, 'type' => $qType, 'label' => $label, 'n' => $nAns, 'counts' => $cnt];
            }
        }

        $out[] = [
            'id' => $mid,
            'name' => (string)($m['name'] ?? $mid),
            'short_name' => (string)($m['short_name'] ?? $mid),
            'started' => $started,
            'finished' => $finished,
            'included' => count($includedPids) + count($includedNewPids),
            'responses' => $responses,
            'by_clip' => array_values($byClip),
            'questions' => $qSummary,
        ];
    }
    return $out;
}

/** Export answers of one survey module (wide CSV: one row per recording presentation, with per-clip and session metadata). */
function survey_export_csv($out, PDO $pdo, array $cfg, string $module, array $opt = []): void {
    $mods = platform_modules($cfg['_private_dir']);
    $m = $mods[$module] ?? null;
    $questions = ($m && (($m['kind'] ?? '') === 'survey' || isset($m['questions']))) ? ($m['_survey']['questions'] ?? []) : [];
    if ($module === 'example_survey') {
        $hasLegacyRows = false;
        if (paq_table_exists($pdo, 'survey_sessions')) {
            $chk = $pdo->prepare('SELECT 1 FROM survey_sessions WHERE module_id = ? LIMIT 1');
            $chk->execute([$module]);
            $hasLegacyRows = (bool)$chk->fetchColumn();
        }
        $hasNewRows = false;
        if (paq_table_exists($pdo, 'questionnaire_answers')) {
            $chk = $pdo->prepare('SELECT 1 FROM questionnaire_answers WHERE module_id = ? LIMIT 1');
            $chk->execute([$module]);
            $hasNewRows = (bool)$chk->fetchColumn();
        }
        if ($hasLegacyRows && !$hasNewRows) {
            $questions = legacy_example_survey_info()['questions'];
        } elseif ($hasLegacyRows && $hasNewRows) {
            $seenQ = array_flip(array_column($questions, 'id'));
            foreach (legacy_example_survey_info()['questions'] as $lq) {
                if (!isset($seenQ[$lq['id']])) $questions[] = $lq;
            }
        }
    }
    $qIds = array_column($questions, 'id');
    $qTypes = array_column($questions, 'type', 'id');

    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);
    $metaCols = ['participant_id', 'person_id', 'external_id', 'group', 'language', 'started_at', 'finished_at', 'stop_reason',
        'order_index', 'clip_id', 'filename', 'listen_s',
        'headphones_model', 'listening_device', 'listening_environment', 'age_group', 'gender', 'first_language',
        'first_language_other', 'sound_expertise', 'residence', 'hearing_problems', 'site_relation', 'participant_type',
        'environment_source', 'environment_indoor', 'study_type', 'latitude', 'longitude', 'accuracy_m', 'gps_timestamp', 'excluded'];
    paq_csv_row($out, array_merge($metaCols, $qIds));

    $clips = [];
    foreach ($pdo->query('SELECT clip_id, filename FROM clips')->fetchAll() as $c) $clips[(int)$c['clip_id']] = $c['filename'];

    $listen = [];
    $first = [];
    try {
        foreach ($pdo->query('SELECT presentation_id, event, logged_at FROM survey_play_events ORDER BY event_id')->fetchAll() as $e) {
            $id = (int)$e['presentation_id'];
            if ($e['event'] === 'play' && !isset($first[$id])) $first[$id] = paq_ts($e['logged_at']);
            if ($e['event'] === 'ended' && isset($first[$id])) $listen[$id] = paq_ts($e['logged_at']) - $first[$id];
        }
    } catch (Throwable $e) {}

    $sessions = [];
    $presByPart = [];
    $byPres = [];
    $legacyByPart = [];
    if (paq_table_exists($pdo, 'survey_sessions')) {
        $st = $pdo->prepare('SELECT * FROM survey_sessions WHERE module_id = ? ORDER BY started_at');
        $st->execute([$module]);
        $sessions = $st->fetchAll();

        $presSt = $pdo->prepare('SELECT * FROM survey_presentations WHERE module_id = ? ORDER BY participant_id, order_index');
        $presSt->execute([$module]);
        foreach ($presSt->fetchAll() as $p) $presByPart[$p['participant_id']][] = $p;

        $ansSt = $pdo->prepare('SELECT participant_id, presentation_id, question_id, answer_text FROM survey_answers WHERE module_id = ?');
        $ansSt->execute([$module]);
        foreach ($ansSt->fetchAll() as $r) {
            if ($r['presentation_id'] !== null) $byPres[(int)$r['presentation_id']][$r['question_id']] = $r['answer_text'];
            else $legacyByPart[$r['participant_id']][$r['question_id']] = $r['answer_text'];
        }
    }

    $writeRow = function (array $s, ?array $p, array $ans) use ($out, $names, $clips, $listen, $qIds, $qTypes): void {
        $code = paq_normalise_code((string)($s['access_code'] ?? ''));
        $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $presId = $p ? (int)$p['presentation_id'] : null;
        $cid = $p ? (int)$p['clip_id'] : null;
        $ls = $presId !== null && isset($listen[$presId]) ? round($listen[$presId], 1) : '';
        $cells = [];
        foreach ($qIds as $qid) {
            $v = $ans[$qid] ?? null;
            if ($v !== null && ($qTypes[$qid] ?? '') === 'multiple') {
                $arr = json_decode((string)$v, true);
                $v = is_array($arr) ? implode('|', $arr) : $v;
            }
            $cells[] = $v ?? '';
        }
        paq_csv_row($out, array_merge([
            $s['participant_id'], $s['person_id'] ?? '', $s['external_id'] ?? '', $grp, $s['language'],
            $s['started_at'], $s['finished_at'] ?? '', $s['stop_reason'] ?? '',
            $p ? (int)$p['order_index'] : '', $cid ?? '', $cid !== null ? ($clips[$cid] ?? '') : '', $ls,
            $s['headphones_model'] ?? '', $s['listening_device'] ?? '', $s['listening_environment'] ?? '',
            $s['age_group'] ?? '', $s['gender'] ?? '', $s['first_language'] ?? '', $s['first_language_other'] ?? '',
            $s['sound_expertise'] ?? '', $s['residence'] ?? '', $s['hearing_problems'] ?? '',
            $s['site_relation'] ?? '', $s['participant_type'] ?? '',
            $s['environment_source'] ?? '', paq_indoor_label($s['environment_indoor'] ?? null), $s['study_type'] ?? '',
            $s['latitude'] ?? '', $s['longitude'] ?? '', $s['accuracy_m'] ?? '', $s['gps_timestamp'] ?? '',
            (int)$s['excluded'],
        ], $cells));
    };

    foreach ($sessions as $s) {
        $code = paq_normalise_code((string)($s['access_code'] ?? ''));
        $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
        if ($isTest && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array($grp, $opt['groups'], true)) continue;
        $pid = $s['participant_id'];
        $plist = $presByPart[$pid] ?? [];
        if ($plist) {
            foreach ($plist as $p) {
                $ans = $byPres[(int)$p['presentation_id']] ?? [];
                if ($ans) $writeRow($s, $p, $ans);
            }
        } elseif (!empty($legacyByPart[$pid])) {
            $writeRow($s, null, $legacyByPart[$pid]);
        }
    }
    if (paq_table_exists($pdo, 'questionnaire_answers')) {
        $newListen = [];
        $newFirst = [];
        try {
            foreach ($pdo->query('SELECT presentation_id, event, logged_at FROM play_events ORDER BY event_id')->fetchAll() as $e) {
                $id = (int)$e['presentation_id'];
                if ($e['event'] === 'play' && !isset($newFirst[$id])) $newFirst[$id] = paq_ts($e['logged_at']);
                if ($e['event'] === 'ended' && isset($newFirst[$id])) $newListen[$id] = paq_ts($e['logged_at']) - $newFirst[$id];
            }
        } catch (Throwable $e) {}
        $qSt = $pdo->prepare('SELECT q.presentation_id, q.question_id, q.answer_text,
                p.order_index, p.clip_id,
                pt.*, r.latitude, r.longitude, r.accuracy_m, r.gps_timestamp
            FROM questionnaire_answers q
            JOIN presentations p ON p.presentation_id = q.presentation_id
            JOIN participants pt ON pt.participant_id = p.participant_id
            LEFT JOIN ratings r ON r.presentation_id = p.presentation_id
            WHERE q.module_id = ?
            ORDER BY pt.started_at, p.order_index, q.answer_id');
        $qSt->execute([$module]);
        $byNewPres = [];
        $metaNewPres = [];
        foreach ($qSt->fetchAll() as $r) {
            $prId = (int)$r['presentation_id'];
            $byNewPres[$prId][$r['question_id']] = $r['answer_text'];
            $metaNewPres[$prId] = $r;
        }
        foreach ($byNewPres as $prId => $ans) {
            $s = $metaNewPres[$prId];
            $code = paq_normalise_code((string)($s['access_code'] ?? ''));
            $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
            $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
            if ($isTest && empty($opt['include_test'])) continue;
            if (($opt['groups'] ?? null) !== null && !in_array($grp, $opt['groups'], true)) continue;
            $listen[$prId] = $newListen[$prId] ?? null;
            $writeRow($s, ['presentation_id' => $prId, 'order_index' => $s['order_index'], 'clip_id' => $s['clip_id']], $ans);
        }
    }
}

/** Export all survey_answers rows in long format. */
function survey_export_long_csv($out, PDO $pdo, array $cfg, array $opt = []): void {
    $names = paq_group_names($cfg);
    $codeRows = paq_access_codes($cfg);
    paq_csv_row($out, ['participant_id', 'module_id', 'person_id', 'external_id', 'group', 'language',
        'order_index', 'clip_id', 'filename', 'question_id', 'answer_text', 'latitude', 'longitude', 'accuracy_m', 'gps_timestamp', 'submitted_at']);
    $rows = $pdo->query('SELECT s.participant_id, s.module_id, s.person_id, s.external_id, s.access_code, s.language,
            s.latitude, s.longitude, s.accuracy_m, s.gps_timestamp,
            p.order_index, a.clip_id, c.filename, a.question_id, a.answer_text, a.submitted_at
        FROM survey_answers a
        JOIN survey_sessions s ON s.participant_id = a.participant_id
        LEFT JOIN survey_presentations p ON p.presentation_id = a.presentation_id
        LEFT JOIN clips c ON c.clip_id = a.clip_id
        ORDER BY s.started_at, p.order_index, a.answer_id')->fetchAll();
    foreach ($rows as $r) {
        $code = paq_normalise_code((string)($r['access_code'] ?? ''));
        $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
        if ($isTest && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array($grp, $opt['groups'], true)) continue;
        paq_csv_row($out, [
            $r['participant_id'], $r['module_id'], $r['person_id'] ?? '', $r['external_id'] ?? '', $grp,
            $r['language'], $r['order_index'] ?? '', $r['clip_id'] ?? '', $r['filename'] ?? '',
            $r['question_id'], $r['answer_text'] ?? '',
            $r['latitude'] ?? '', $r['longitude'] ?? '', $r['accuracy_m'] ?? '', $r['gps_timestamp'] ?? '',
            $r['submitted_at'],
        ]);
    }
    try {
        $rows2 = $pdo->query('SELECT q.answer_id, q.module_id, q.question_id, q.answer_text, q.submitted_at,
                p.participant_id, p.order_index, p.clip_id, c.filename,
                pt.person_id, pt.external_id, pt.access_code, pt.language,
                r.latitude, r.longitude, r.accuracy_m, r.gps_timestamp
            FROM questionnaire_answers q
            JOIN presentations p ON p.presentation_id = q.presentation_id
            JOIN participants pt ON pt.participant_id = p.participant_id
            LEFT JOIN clips c ON c.clip_id = p.clip_id
            LEFT JOIN ratings r ON r.presentation_id = p.presentation_id
            ORDER BY pt.started_at, p.order_index, q.answer_id')->fetchAll();
    } catch (Throwable $e) {
        $rows2 = [];
    }
    foreach ($rows2 as $r) {
        $code = paq_normalise_code((string)($r['access_code'] ?? ''));
        $grp = $code === '' ? '(no code)' : ($names[$code] ?? '(unknown code)');
        $isTest = $code !== '' && isset($codeRows[$code]) && paq_code_is_test($codeRows[$code]);
        if ($isTest && empty($opt['include_test'])) continue;
        if (($opt['groups'] ?? null) !== null && !in_array($grp, $opt['groups'], true)) continue;
        paq_csv_row($out, [
            $r['participant_id'], $r['module_id'], $r['person_id'] ?? '', $r['external_id'] ?? '', $grp,
            $r['language'], $r['order_index'] ?? '', $r['clip_id'] ?? '', $r['filename'] ?? '',
            $r['question_id'], $r['answer_text'] ?? '',
            $r['latitude'] ?? '', $r['longitude'] ?? '', $r['accuracy_m'] ?? '', $r['gps_timestamp'] ?? '',
            $r['submitted_at'],
        ]);
    }
}
