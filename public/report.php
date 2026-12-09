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
require $privateDir . '/lib/rgt.php';
require $privateDir . '/lib/rgt_report.php';
require $privateDir . '/lib/platform.php';
require $privateDir . '/lib/adminauth.php';
require $privateDir . '/lib/security.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex, nofollow');
paq_security_headers(isApi: false, isAdmin: true, allowSameOriginFrame: true);   // shown in an iframe of the admin area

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
    $opt = [];
    $isRgt = ($_GET['module'] ?? '') === 'rgt';
    // the RGT page filters in the browser: only options given in the address are passed on (the others keep the defaults of the page)
    foreach (['include_test', 'include_marked', 'include_unfinished', 'include_repeats'] as $k) if (!$isRgt || isset($_GET[$k])) $opt[$k] = !empty($_GET[$k]);
    if ($isRgt && isset($_GET['include_excluded'])) $opt['include_excluded'] = !empty($_GET['include_excluded']);
    $opt['groups'] = isset($_GET['gsel']) ? array_values(array_map('strval', (array)($_GET['g'] ?? []))) : null;   // groups switched on (null = all)
    if (isset($_GET['download'])) {
        $what = (string)$_GET['download'];
        $exports = ['ratings' => 'paq_export_ratings', 'participants' => 'paq_export_participants',
                    'rgt_constructs' => 'rgt_export_constructs', 'rgt_participants' => 'rgt_export_participants',
                    'survey_long' => 'survey_export_long_csv'];
        if ($what === 'survey') {
            $mod = (string)($_GET['module'] ?? '');
            $mods = platform_modules($cfg['_private_dir']);
            if (!isset($mods[$mod]) || (($mods[$mod]['kind'] ?? '') !== 'survey' && !isset($mods[$mod]['questions']))) { http_response_code(404); exit('unknown survey module'); }
            header('Content-Type: text/csv; charset=utf-8');
            header('Content-Disposition: attachment; filename="survey_' . preg_replace('/[^a-z0-9_-]/i', '_', $mod) . '_' . gmdate('Ymd_His') . '.csv"');
            $out = fopen('php://output', 'w');
            fwrite($out, "\xEF\xBB\xBF");
            survey_export_csv($out, $pdo, $cfg, $mod, $opt);
            exit;
        }
        if (!isset($exports[$what])) { http_response_code(404); exit('unknown download'); }
        header('Content-Type: text/csv; charset=utf-8');
        header('Content-Disposition: attachment; filename="' . (str_starts_with($what, 'rgt_') ? '' : 'paq_') . $what . '_' . gmdate('Ymd_His') . '.csv"');
        $out = fopen('php://output', 'w');
        fwrite($out, "\xEF\xBB\xBF");                                             // BOM: Excel reads UTF-8
        $exports[$what]($out, $pdo, $cfg, $opt);
        exit;
    }
    $page = $isRgt ? rgt_report_html($cfg, $pdo, $opt) : paq_report_html($cfg, $pdo, $opt);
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
