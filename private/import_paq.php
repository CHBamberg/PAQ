<?php
// Import PAQ sessions that were exported from another PAQ database (the two CSV files of the report page:
// "Participants (CSV)" and "Ratings (CSV)") into this database. Run on the server via SSH:
//
//     php private/import_paq.php PARTICIPANTS.csv RATINGS.csv --code GROUPCODE --id OLD_PARTICIPANT_ID=NEW_ID [--id ...] [--apply]
//
// Without --apply nothing is written: the script only checks the files and lists what it would do.
// --code   the group code the sessions should belong to (must be in the list of group codes)
// --id     the identifier (external_id) of a session, e.g. --id P-4MkX78zvFk4m=03; optional
// The participant_id of the old database is kept, so a second run is refused (no duplicates).
// Not in the export, so left empty: play events (listening time), exact time of each answer (the end of the session is used),
// browser string. The order of the eight scale items is not in the export either; the standard order is stored. Imported sessions have config_version "imported (...)"
// and "imported": true in their stored configuration. Make a backup first: php private/backup.php

declare(strict_types=1);

if (PHP_SAPI !== 'cli') { http_response_code(403); exit; }

require __DIR__ . '/lib/config.php';
require __DIR__ . '/lib/core.php';
require __DIR__ . '/lib/report.php';

function imp_fail(string $m): never { fwrite(STDERR, "ERROR: $m\n"); exit(1); }

$args = array_slice($argv, 1);
$apply = false; $code = ''; $ids = []; $files = [];
for ($i = 0; $i < count($args); $i++) {
    $a = $args[$i];
    if ($a === '--apply') $apply = true;
    elseif ($a === '--code') $code = (string)($args[++$i] ?? '');
    elseif ($a === '--id') {
        $kv = (string)($args[++$i] ?? '');
        if (!preg_match('/^(P-[A-Za-z0-9_-]+)=([A-Za-z0-9._-]{1,40})$/', $kv, $m)) imp_fail("--id must look like P-xxxx=03 (letters, digits . _ - only), got '$kv'");
        $ids[$m[1]] = $m[2];
    } else $files[] = $a;
}
if (count($files) !== 2 || $code === '') imp_fail('usage: php private/import_paq.php PARTICIPANTS.csv RATINGS.csv --code GROUPCODE [--id OLD_ID=NEW_ID ...] [--apply]');

function imp_csv(string $file): array {
    if (!is_file($file)) imp_fail("file not found: $file");
    $fh = fopen($file, 'r');
    $head = fgetcsv($fh, 0, ',', '"', '');
    if (!$head) imp_fail("$file is empty");
    $head[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string)$head[0]);
    $rows = [];
    while (($r = fgetcsv($fh, 0, ',', '"', '')) !== false) {
        if (count($r) === 1 && $r[0] === null) continue;
        if (!array_filter($r, fn($v) => $v !== null && $v !== '')) continue;          // empty lines (the export has some)
        if (count($r) !== count($head)) imp_fail("$file: a row has " . count($r) . ' fields, expected ' . count($head));
        $rows[] = array_combine($head, $r);
    }
    fclose($fh);
    return [$head, $rows];
}

[$ph, $parts] = imp_csv($files[0]);
[$rh, $rates] = imp_csv($files[1]);
foreach (['participant_id', 'language', 'started_at', 'finished_at', 'stop_reason'] as $c) if (!in_array($c, $ph, true)) imp_fail("participants file: column $c missing");
foreach (array_merge(['participant_id', 'order_index', 'filename', 'is_repeat', 'rt_ms'], PAQ_KEYS) as $c) if (!in_array($c, $rh, true)) imp_fail("ratings file: column $c missing");

$cfg = paq_load_config(__DIR__, false);
$pdo = paq_db($cfg);
$code = paq_normalise_code($code);
$codes = paq_access_codes($cfg);
if (!isset($codes[$code])) imp_fail("group code $code is not in the list of group codes (create it first: php private/setup.php --add-code ...)");
$group = paq_group_names($cfg)[$code] ?? $code;

$clips = [];
foreach ($pdo->query('SELECT clip_id, filename FROM clips')->fetchAll() as $c) $clips[$c['filename']] = (int)$c['clip_id'];
$byP = [];
foreach ($rates as $r) $byP[$r['participant_id']][] = $r;
foreach ($byP as $pid => $_) if (!in_array($pid, array_column($parts, 'participant_id'), true)) imp_fail("ratings of $pid, but no such session in the participants file");
foreach ($ids as $pid => $_) if (!in_array($pid, array_column($parts, 'participant_id'), true)) imp_fail("--id given for $pid, which is not in the participants file");
if (count(array_unique($ids)) !== count($ids)) imp_fail('the same identifier was given twice');

$plan = [];
foreach ($parts as $p) {
    $pid = $p['participant_id'];
    if (!preg_match('/^P-[A-Za-z0-9_-]+$/', $pid)) imp_fail("unexpected participant_id '$pid'");
    $st = $pdo->prepare('SELECT 1 FROM participants WHERE participant_id = ?'); $st->execute([$pid]);
    if ($st->fetchColumn()) imp_fail("$pid exists already in this database (imported before?)");
    if (isset($ids[$pid])) {
        $st = $pdo->prepare('SELECT participant_id FROM participants WHERE external_id = ? AND access_code = ?'); $st->execute([$ids[$pid], $code]);
        if ($st->fetchColumn()) imp_fail("identifier {$ids[$pid]} is already used in group $group");
    }
    $rs = $byP[$pid] ?? [];
    usort($rs, fn($a, $b) => (int)$a['order_index'] <=> (int)$b['order_index']);
    $seen = [];
    foreach ($rs as $r) {
        if (!isset($clips[$r['filename']])) imp_fail("clip {$r['filename']} (session $pid) is not in the clips table of this database");
        if ((int)$r['is_repeat'] === 1) imp_fail("session $pid has a repeated recording; the importer does not support these");
        if (isset($seen[(int)$r['order_index']])) imp_fail("session $pid: order_index {$r['order_index']} twice");
        $seen[(int)$r['order_index']] = true;
        foreach (PAQ_KEYS as $k) if (!preg_match('/^[1-5]$/', (string)$r[$k])) imp_fail("session $pid, clip {$r['filename']}: $k = '{$r[$k]}' is not 1 to 5");
    }
    if ($p['finished_at'] === '' && $p['stop_reason'] === 'completed') imp_fail("$pid: completed without end time");
    $plan[] = [$p, $rs];
}

echo ($apply ? 'IMPORT' : 'DRY RUN (nothing is written)') . " into group \"$group\" (code $code)\n";
foreach ($plan as [$p, $rs]) {
    printf("  %s  id=%s  %s  %s  %d ratings: %s\n", $p['participant_id'], $ids[$p['participant_id']] ?? '-', $p['language'], $p['stop_reason'] ?: 'unfinished',
        count($rs), implode(' ', array_map(fn($r) => $r['order_index'] . ':' . $r['filename'], $rs)));
}
if (!$apply) { echo "Check the clip names: the files must be the same recordings as in the old database. Add --apply to write.\n"; exit(0); }

paq_begin($pdo);
try {
    $insP = $pdo->prepare('INSERT INTO participants (participant_id, invited_mode, language, started_at, finished_at, stop_reason, headphones_model,
        listening_device, listening_environment, age_group, gender, first_language, first_language_other, sound_expertise, residence, hearing_problems,
        config_version, config_snapshot, user_agent, access_code, person_id, external_id, excluded, exclusion_reason)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)');
    $insPr = $pdo->prepare('INSERT INTO presentations (participant_id, order_index, clip_id, is_repeat, repeat_of, item_order) VALUES (?,?,?,?,?,?)');
    $insR = $pdo->prepare('INSERT INTO ratings (presentation_id, ' . implode(', ', PAQ_KEYS) . ', rt_ms, language, submitted_at) VALUES (?,' . implode(',', array_fill(0, count(PAQ_KEYS), '?')) . ',?,?,?)');
    $n = 0;
    foreach ($plan as [$p, $rs]) {
        $nul = fn($k) => ($p[$k] ?? '') === '' ? null : $p[$k];
        $insP->execute([$p['participant_id'], $nul('invited_mode'), $p['language'], $p['started_at'], $nul('finished_at'), $nul('stop_reason'), $nul('headphones_model'),
            $nul('listening_device'), $nul('listening_environment'), $nul('age_group'), $nul('gender'), $nul('first_language'), $nul('first_language_other'),
            $nul('sound_expertise'), $nul('residence'), $nul('hearing_problems'),
            'imported (' . ($p['config_version'] ?? '') . ')', json_encode(['imported' => true, 'source_config_version' => $p['config_version'] ?? null, 'source_group' => $p['group'] ?? null]),
            null, $code, $p['participant_id'], $ids[$p['participant_id']] ?? null, (int)($p['excluded'] ?? 0), $nul('exclusion_reason')]);
        foreach ($rs as $r) {
            $insPr->execute([$p['participant_id'], (int)$r['order_index'], $clips[$r['filename']], 0, null, json_encode(PAQ_KEYS)]);
            $presId = (int)$pdo->lastInsertId();
            $insR->execute(array_merge([$presId], array_map(fn($k) => (int)$r[$k], PAQ_KEYS),
                [$r['rt_ms'] === '' ? null : (int)$r['rt_ms'], $r['language'] ?: $p['language'], $p['finished_at'] ?: $p['started_at']]));
            $n++;
        }
    }
    paq_commit($pdo);
} catch (Throwable $e) {
    paq_rollback($pdo);
    imp_fail('nothing was written: ' . $e->getMessage());
}
echo "Imported " . count($plan) . " sessions with $n ratings.\n";
