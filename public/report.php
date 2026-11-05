<?php
// Analysis report in the browser: <study URL>/report.php
// Protected by the admin password (php private/setup.php --set-token). After logging in, the page is
// built fresh from the live database on every visit (reload = current data). The login lasts until the
// browser is closed, or at most 2 hours. ?logout ends it.
// Groups (access codes) are created, changed and deleted in the admin area, tab Groups.
// ?download=ratings or ?download=participants gives a CSV file (also behind the login).
// The page shows participant data: open it only on your own devices.

declare(strict_types=1);

$privateDir = is_file(__DIR__ . '/private_path.php') ? require __DIR__ . '/private_path.php' : dirname(__DIR__) . '/private';
require $privateDir . '/lib/config.php';
require $privateDir . '/lib/core.php';
require $privateDir . '/lib/report.php';
require $privateDir . '/lib/platform.php';
require $privateDir . '/lib/adminauth.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex, nofollow');
header('X-Frame-Options: SAMEORIGIN');
header('Referrer-Policy: no-referrer');

admin_session();

try {
    $cfg = paq_load_config($privateDir);
} catch (Throwable $e) {
    http_response_code(500);
    exit('configuration error');
}

if (isset($_GET['logout'])) {
    admin_logout();
    admin_login_page('Logged out.');
}

$loggedIn = admin_logged_in();

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (admin_try_login($cfg)) {
        header('Location: ' . strtok($_SERVER['REQUEST_URI'], '?'), true, 303);   // reload with GET
        exit;
    }
    admin_login_page('Wrong password.');
}

if (!$loggedIn) admin_login_page();

try {
    $pdo = paq_db($cfg);
    $cfg = platform_apply_db($cfg, $pdo);
    if (isset($_GET['download'])) {
        $what = (string)$_GET['download'];
        if (!in_array($what, ['ratings', 'participants'], true)) { http_response_code(404); exit('unknown download'); }
        header('Content-Type: text/csv; charset=utf-8');
        header('Content-Disposition: attachment; filename="paq_' . $what . '_' . gmdate('Ymd_His') . '.csv"');
        $out = fopen('php://output', 'w');
        fwrite($out, "\xEF\xBB\xBF");                                             // BOM: Excel reads UTF-8
        $what === 'ratings' ? paq_export_ratings($out, $pdo, $cfg) : paq_export_participants($out, $pdo, $cfg);
        exit;
    }
    $opt = [];
    foreach (['include_test', 'include_marked', 'include_unfinished', 'include_repeats'] as $k) $opt[$k] = !empty($_GET[$k]);
    $page = paq_report_html($cfg, $pdo, $opt);
    if (isset($_GET['embed'])) {                                               // shown inside the admin area (Report tab)
        $page = preg_replace('#<div style="float:right;font-size:13px">.*?</div>#s', '', $page, 1);
        $page = str_replace('<form class="controls" method="get" id="opts">', '<form class="controls" method="get" id="opts"><input type="hidden" name="embed" value="1">', $page);
    }
} catch (Throwable $e) {
    error_log('[paq] report: ' . $e->getMessage());
    http_response_code(500);
    exit('The report could not be built (see the PHP error log).');
}

$page = str_replace('<!--ADMIN-->', '', $page);

header('Content-Type: text/html; charset=utf-8');
echo $page;
