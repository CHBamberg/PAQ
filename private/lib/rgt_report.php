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

/** Plausibility flags (they only mark, they never exclude). */
function rgt_flags(array $p): array {
    $f = [];
    $answered = $p['rows'];
    if (!$p['finished_at']) $f[] = 'unfinished';
    if (!$answered) return $f;
    $rt = array_values(array_filter(array_map(fn($r) => $r['rt_ms'] === null ? null : (float)$r['rt_ms'] / 1000, $answered), fn($x) => $x !== null));
    if ($rt) { sort($rt); if ($rt[intdiv(count($rt), 2)] < 8) $f[] = 'fast_answers'; }
    $poles = [];
    foreach ($answered as $r) if ($r['construct_id']) $poles[rgt_normalise($r['similarity_pole']) . '|' . rgt_normalise($r['contrast_pole'])] = true;
    $nc = count(array_filter($answered, fn($r) => $r['construct_id']));
    if ($nc >= 3 && count($poles) === 1) $f[] = 'same_answer_every_time';
    if ($nc === 0) $f[] = 'no_constructs';
    return $f;
}

function rgt_minutes(array $p): ?float {
    if (!$p['triads_started_at'] || !$p['rows']) return null;
    $last = end($p['rows'])['submitted_at'];
    return round((rgt_ts($last) - rgt_ts($p['triads_started_at'])) / 60, 1);
}

function rgt_report_html(array $cfg, PDO $pdo, array $opt): string {
    $d = rgt_report_load($pdo, $cfg);
    $all = $d['participants'];
    $in = array_filter($all, fn($p) => ($opt['include_test'] || !$p['is_test']) && ($opt['include_marked'] || !$p['excluded'])
        && ($opt['include_unfinished'] || $p['finished_at'])
        && (($opt['groups'] ?? null) === null || in_array($p['group'], $opt['groups'], true)));
    $nCons = 0; $nNew = 0; $groups = []; $stop = [];
    foreach ($in as $p) {
        $c = array_filter($p['rows'], fn($r) => $r['construct_id']);
        $new = array_filter($c, fn($r) => $r['auto_is_new'] === null || (int)$r['auto_is_new'] === 1);
        $nCons += count($c); $nNew += count($new);
        $g =& $groups[$p['group']];
        $g = $g ?? ['n' => 0, 'done' => 0, 'cons' => 0, 'new' => 0];
        $g['n']++; $g['done'] += $p['finished_at'] ? 1 : 0; $g['cons'] += count($c); $g['new'] += count($new);
        unset($g);
        if ($p['stop_reason']) $stop[$p['stop_reason']] = ($stop[$p['stop_reason']] ?? 0) + 1;
    }
    $tpl = (string)file_get_contents($cfg['_private_dir'] . '/report_template.html');
    $head = substr($tpl, 0, (int)strpos($tpl, '<body>') + 6);
    $head = str_replace('<title>PAQ analysis</title>', '<title>Repertory grid analysis</title>', $head);
    $grpBoxes = '';
    $names = array_values(array_unique(array_map(fn($p) => (string)$p['group'], $all)));
    sort($names);
    if ($names) {
        $grpBoxes = '<input type="hidden" name="gsel" value="1"><span class="muted">Groups:</span>';
        foreach ($names as $g) $grpBoxes .= '<label><input type="checkbox" name="g[]" value="' . rgt_h($g) . '"' . (($opt['groups'] ?? null) === null || in_array($g, $opt['groups'], true) ? ' checked' : '') . '> ' . rgt_h($g) . '</label>';
    }
    $chk = fn($k, $label) => '<label><input type="checkbox" name="' . $k . '" value="1"' . (!empty($opt[$k]) ? ' checked' : '') . '> ' . $label . '</label>';
    $h = $head . '<header><div style="float:right;font-size:13px"><a href="admin.php">admin</a> · <a href="report.php?module=rgt">reload</a> · <a href="report.php?logout">log out</a></div>
<h1>Repertory grid – analysis</h1>
<div class="muted">Configuration <b>' . rgt_h($cfg['study']['config_version']) . '</b> · contains participant data: keep private.</div></header>
<form class="controls" method="get" id="opts"><input type="hidden" name="module" value="rgt">'
        . $chk('include_test', 'include test groups') . $chk('include_marked', 'include sessions marked as excluded')
        . $chk('include_unfinished', 'include unfinished sessions')
        . $grpBoxes
        . '<script>document.querySelectorAll("#opts input[type=checkbox]").forEach(function(c){c.onchange=function(){c.form.submit()}})</script></form><main>';

    $h .= '<h2>1 Participation</h2><div class="kpis">'
        . '<div class="kpi"><b>' . count($in) . '</b><span>sessions in the results (' . count($all) . ' started)</span></div>'
        . '<div class="kpi"><b>' . count(array_filter($in, fn($p) => $p['finished_at'])) . '</b><span>finished</span></div>'
        . '<div class="kpi"><b>' . $nCons . '</b><span>constructs</span></div>'
        . '<div class="kpi"><b>' . ($in ? round($nCons / count($in), 1) : '–') . '</b><span>constructs per session</span></div>'
        . '<div class="kpi"><b>' . ($nCons ? round(100 * $nNew / $nCons) . ' %' : '–') . '</b><span>judged new by the automatic check</span></div></div>';
    if ($stop) {
        $h .= '<p class="muted small">Why the sessions ended: ';
        foreach ($stop as $k => $n) $h .= '<span class="chip">' . rgt_h($k) . ' ' . $n . '</span>';
        $h .= '</p>';
    }
    $h .= '<h3>Groups</h3><div class="panel"><table><tr><th>Group</th><th class="num">Sessions</th><th class="num">Finished</th><th class="num">Constructs</th><th class="num">Per session</th><th class="num">New (auto)</th></tr>';
    foreach ($groups as $name => $g) {
        $h .= '<tr><td>' . rgt_h($name) . '</td><td class="num">' . $g['n'] . '</td><td class="num">' . $g['done'] . '</td><td class="num">' . $g['cons']
            . '</td><td class="num">' . round($g['cons'] / $g['n'], 1) . '</td><td class="num">' . ($g['cons'] ? round(100 * $g['new'] / $g['cons']) . ' %' : '–') . '</td></tr>';
    }
    if (!$groups) $h .= '<tr><td colspan="6" class="muted">No sessions yet.</td></tr>';
    $h .= '</table></div>';

    $hasId = (bool)array_filter($all, fn($p) => ($p['external_id'] ?? '') !== '');      // the ID column only appears if the study uses identifiers
    $h .= '<h2>2 Sessions</h2><div class="panel"><table><tr><th>Session</th>' . ($hasId ? '<th>ID</th>' : '') . '<th>Group</th><th>Mode</th><th>Language</th><th>Ended by</th>'
        . '<th class="num">Triads</th><th class="num">Constructs</th><th class="num">Minutes</th><th>Flags</th></tr>';
    foreach ($all as $id => $p) {
        $out = !isset($in[$id]);
        $fl = rgt_flags($p);
        $h .= '<tr class="' . ($out ? 'out ' : '') . ($fl && !$out ? 'flagged' : '') . '"><td>' . rgt_h($id) . '</td>' . ($hasId ? '<td>' . rgt_h($p['external_id'] ?? '') . '</td>' : '') . '<td>' . rgt_h($p['group']) . '</td><td>' . rgt_h($p['mode'])
            . '</td><td>' . rgt_h($p['language']) . '</td><td>' . rgt_h($p['stop_reason'] ?? '–') . '</td><td class="num">' . count($p['rows'])
            . '</td><td class="num">' . count(array_filter($p['rows'], fn($r) => $r['construct_id'])) . '</td><td class="num">' . rgt_h(rgt_minutes($p) ?? '–')
            . '</td><td>' . rgt_h(implode(' ', $fl)) . ($p['excluded'] ? ' <span class="flag">excluded: ' . rgt_h($p['exclusion_reason']) . '</span>' : '') . '</td></tr>';
    }
    if (!$all) $h .= '<tr><td colspan="10" class="muted">No sessions yet.</td></tr>';
    $h .= '</table></div><p class="muted small">Flags: fast_answers = median answer time below 8 s; same_answer_every_time = three or more constructs with identical poles; '
        . 'no_constructs = only “no difference” answers. Excluded or out-of-scope sessions are greyed out.</p>';

    $h .= '<h2>3 Constructs</h2><p class="muted small">Pair = the two recordings called similar; the third is the odd one. “Auto” is the repetition check '
        . '(new / repeated, score of the nearest earlier construct). The interviewer columns appear in interviewer sessions.</p>';
    foreach ($in as $id => $p) {
        if (!$p['rows']) continue;
        $h .= '<details class="panel"><summary>' . rgt_h($id) . ' · ' . rgt_h($p['group']) . ' · ' . count($p['rows']) . ' triads</summary><table><tr><th class="num">#</th><th>Similar pair</th><th>Odd one</th>'
            . '<th>Similarity pole</th><th>Contrast pole</th><th>Auto</th><th>Interviewer</th></tr>';
        foreach ($p['rows'] as $r) {
            $fn = fn($cid) => rgt_h($d['clips'][(int)$cid] ?? $cid);
            if ($r['no_difference']) {
                $h .= '<tr><td class="num">' . $r['order_index'] . '</td><td colspan="6" class="muted">no new difference</td></tr>';
                continue;
            }
            $auto = $r['auto_is_new'] === null ? 'first' : ((int)$r['auto_is_new'] ? 'new' : 'repeat of #' . rgt_h($r['nearest_construct']));
            $auto .= $r['similarity_score'] !== null ? ' <span class="muted">(' . rgt_h($r['similarity_score']) . ', ' . rgt_h($r['similarity_backend']) . ')</span>' : '';
            $iv = '';
            if ($r['judged_new'] !== null) {
                $iv = ((int)$r['judged_new'] ? 'new' : 'same as #' . rgt_h($r['same_as']));
                if ($r['revised_similarity_pole'] || $r['revised_contrast_pole']) $iv .= '<br>revised: ' . rgt_h($r['revised_similarity_pole']) . ' ↔ ' . rgt_h($r['revised_contrast_pole']);
                if ($r['note']) $iv .= '<br><span class="muted">' . rgt_h($r['note']) . '</span>';
            }
            $h .= '<tr><td class="num">' . $r['order_index'] . '</td><td>' . $fn($r['pair_a']) . ', ' . $fn($r['pair_b']) . '</td><td>' . $fn($r['odd_one'])
                . '</td><td>' . rgt_h($r['similarity_pole']) . '</td><td>' . rgt_h($r['contrast_pole']) . '</td><td>' . $auto . '</td><td>' . $iv . '</td></tr>';
        }
        $h .= '</table></details>';
    }

    $h .= '<h2>4 Data</h2><div class="panel"><a href="report.php?download=rgt_constructs">constructs.csv</a> (one row per answered triad, all sessions) · '
        . '<a href="report.php?download=rgt_participants">participants.csv</a> (one row per session)'
        . '<p class="muted small" style="margin:8px 0 0">The files contain all sessions, including test and excluded ones; the columns <code>group</code>, <code>excluded</code> and <code>flags</code> let you filter.</p></div>';
    return $h . '</main></body></html>';
}

// ------------------------------------------------------------------ CSV exports

/** One row per answered triad. */
function rgt_export_constructs($out, PDO $pdo, array $cfg): void {
    $d = rgt_report_load($pdo, $cfg);
    $fn = fn($id) => $id === null ? '' : ($d['clips'][(int)$id] ?? $id);
    paq_csv_row($out, ['participant_id', 'person_id', 'external_id', 'group', 'mode', 'language', 'excluded', 'finished', 'order_index', 'clip_a', 'clip_b', 'clip_c',
        'pair_1', 'pair_2', 'odd_one', 'no_difference', 'similarity_pole', 'contrast_pole', 'construct_id', 'auto_is_new', 'nearest_construct',
        'similarity_score', 'similarity_backend', 'judged_new', 'same_as', 'revised_similarity_pole', 'revised_contrast_pole', 'interviewer_note',
        'rt_ms', 'n_plays', 'hints_shown', 'answer_language', 'session_flags']);
    foreach ($d['participants'] as $p) {
        $flags = implode(' ', rgt_flags($p));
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
function rgt_export_participants($out, PDO $pdo, array $cfg): void {
    $d = rgt_report_load($pdo, $cfg);
    $cols = ['participant_id', 'person_id', 'external_id', 'group', 'mode', 'invited_mode', 'language', 'started_at', 'finished_at', 'stop_reason', 'headphones_model', 'listening_device',
        'listening_environment', 'age_group', 'gender', 'first_language', 'first_language_other', 'sound_expertise', 'residence', 'hearing_problems',
        'config_version', 'excluded', 'exclusion_reason'];
    paq_csv_row($out, array_merge($cols, ['n_triads', 'n_constructs', 'minutes', 'flags']));
    foreach ($d['participants'] as $p) {
        paq_csv_row($out, array_merge(array_map(fn($c) => $p[$c] ?? '', $cols),
            [count($p['rows']), count(array_filter($p['rows'], fn($r) => $r['construct_id'])), rgt_minutes($p) ?? '', implode(' ', rgt_flags($p))]));
    }
}
