<?php
// Command-line export of the analysis files, without the web report:
//     php private/report.php ratings      > ratings.csv
//     php private/report.php participants > participants.csv
//     php private/report.php summary      (text summary per group and clip)

declare(strict_types=1);
if (PHP_SAPI !== 'cli') { http_response_code(403); exit; }

require __DIR__ . '/lib/config.php';
require __DIR__ . '/lib/core.php';
require __DIR__ . '/lib/report.php';
require __DIR__ . '/lib/platform.php';

$cfg = paq_load_config(__DIR__, false);
$pdo = paq_db($cfg);
$cfg = platform_apply_db($cfg, $pdo);
$what = $argv[1] ?? 'summary';
if ($what === 'ratings') { paq_export_ratings(STDOUT, $pdo, $cfg); exit(0); }
if ($what === 'participants') { paq_export_participants(STDOUT, $pdo, $cfg); exit(0); }
if ($what !== 'summary') { fwrite(STDERR, "usage: php private/report.php ratings|participants|summary\n"); exit(1); }

$d = paq_report_data($pdo, $cfg, []);
echo 'sessions started ' . $d['kpi']['started'] . ', finished ' . $d['kpi']['finished'] . ', included ' . $d['kpi']['included']
    . ', ratings ' . $d['kpi']['ratings'] . "\n";
foreach ($d['warnings'] as $w) echo "WARNING: $w\n";
foreach ($d['results'] as $group => $rows) {
    echo "\n== group: $group ==\n";
    printf("%-6s %-18s %4s %12s %12s\n", 'clip', 'file', 'n', 'ISOPleasant', 'ISOEventful');
    foreach ($rows as $r) printf("%-6s %-18s %4d %12s %12s\n", $r['clip_id'], $r['filename'], $r['n'], $r['iso_pleasant'] ?? '-', $r['iso_eventful'] ?? '-');
}
