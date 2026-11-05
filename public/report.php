<?php
// Analysis report in the browser: <study URL>/report.php
// Protected by the admin password (php private/setup.php --set-token). After logging in, the page is
// built fresh from the live database on every visit (reload = current data). The login lasts until the
// browser is closed, or at most 2 hours. ?logout ends it.
// Logged in, the page can also create new group codes (form under the group table); they are appended
// to private/access_codes.csv, exactly like  php private/setup.php --add-code.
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

// group actions (only when logged in, with the form token of this session): add, edit, delete
if ($_SERVER['REQUEST_METHOD'] === 'POST' && in_array($_POST['action'] ?? '', ['add_group', 'edit_group', 'delete_group'], true)) {
    if (!$loggedIn) admin_login_page();
    if (!admin_csrf_ok()) {
        $_SESSION['flash'] = ['err', 'The form has expired. Please try again.'];
    } else {
        try {
            $name = (string)($_POST['name'] ?? '');
            $until = trim((string)($_POST['until'] ?? ''));
            $test = !empty($_POST['test']);
            switch ($_POST['action']) {
                case 'add_group':
                    $code = paq_add_access_code($cfg, $name, (int)($_POST['max'] ?? 0), $until, $test);
                    $link = rtrim((string)$cfg['access']['site_url'], '/') . '/?c=' . str_replace('-', '', $code);
                    $_SESSION['flash'] = ['ok', 'New group “' . trim($name) . '”' . ($test ? ' (test group)' : '') . ": code $code, link $link"];
                    error_log("[paq] report.php: new group code $code");
                    break;
                case 'edit_group':
                    paq_update_access_code($cfg, (string)($_POST['code'] ?? ''), $name, (int)($_POST['max'] ?? 0), $until, $test);
                    $_SESSION['flash'] = ['ok', 'Group “' . trim($name) . '” saved.'];
                    error_log('[paq] report.php: group changed ' . paq_normalise_code((string)$_POST['code']));
                    break;
                default:
                    paq_delete_access_code($cfg, paq_db($cfg), (string)($_POST['code'] ?? ''));
                    $_SESSION['flash'] = ['ok', 'Group deleted.'];
                    error_log('[paq] report.php: group deleted ' . paq_normalise_code((string)$_POST['code']));
            }
        } catch (Throwable $e) {
            $_SESSION['flash'] = ['err', 'Not done: ' . $e->getMessage()];
        }
    }
    header('Location: ' . strtok($_SERVER['REQUEST_URI'], '?') . (isset($_GET['embed']) ? '?embed=1' : '') . '#t-codes', true, 303);
    exit;
}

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

// form for a new group; the default end date is the most common one of the existing codes
$untils = array_filter(array_map(fn($r) => trim((string)($r['valid_until'] ?? '')), paq_access_codes($cfg)));
$defUntil = $untils ? array_search(max(array_count_values($untils)), array_count_values($untils), true) : '';
$flash = $_SESSION['flash'] ?? null;
unset($_SESSION['flash']);
$h = fn($s) => htmlspecialchars((string)$s, ENT_QUOTES);
$codes = paq_access_codes($cfg);
$uses = paq_code_uses($pdo);
$rowsHtml = '';
foreach ($codes as $c => $r) {
    $pretty = substr($c, 0, 4) . '-' . substr($c, 4);
    $n = $uses[$c]['n'] ?? 0;
    $rowsHtml .= '<tr><form method="post" id="g' . $c . '"><input type="hidden" name="csrf" value="' . $h($_SESSION['csrf'] ?? '') . '"><input type="hidden" name="code" value="' . $h($c) . '"></form>'
        . '<td><code>' . $h($pretty) . '</code></td>'
        . '<td><input form="g' . $c . '" name="name" required maxlength="60" value="' . $h($r['note'] ?? '') . '" style="width:150px"></td>'
        . '<td><input form="g' . $c . '" name="max" type="number" min="0" max="100000" value="' . $h((int)($r['max_uses'] ?? 0)) . '" style="width:80px"></td>'
        . '<td><input form="g' . $c . '" name="until" type="date" value="' . $h($r['valid_until'] ?? '') . '"></td>'
        . '<td><input form="g' . $c . '" name="test" type="checkbox" value="1"' . (paq_code_is_test($r) ? ' checked' : '') . '></td>'
        . '<td>' . $n . '</td>'
        . '<td><button form="g' . $c . '" name="action" value="edit_group">Save</button> '
        . '<button form="g' . $c . '" name="action" value="delete_group"' . ($n > 0 ? ' disabled title="Sessions exist: set an end date in the past instead"' : ' onclick="return confirm(\'Delete this group?\')"') . '>Delete</button></td></tr>';
}
$admin = ($flash ? '<p class="notice' . ($flash[0] === 'err' ? ' err' : '') . '">' . $h($flash[1]) . '</p>' : '')
    . '<form method="post" class="addgroup"><input type="hidden" name="action" value="add_group">'
    . '<input type="hidden" name="csrf" value="' . $h($_SESSION['csrf'] ?? '') . '">'
    . '<label>New group<input name="name" required maxlength="60" placeholder="e.g. Seminar WS26"></label>'
    . '<label>Max. sessions (0 = unlimited)<input name="max" type="number" min="0" max="100000" value="100" style="width:110px"></label>'
    . '<label>Valid until (empty = no end)<input name="until" type="date" value="' . $h($defUntil) . '"></label>'
    . '<label><span><input name="test" type="checkbox" value="1"> test group</span></label>'
    . '<button>Create link</button></form>'
    . '<p class="muted small">Test groups are left out of the results unless “include test groups” is ticked.</p>'
    . ($codes ? '<details style="margin-top:10px"><summary>Edit or delete groups</summary><div style="overflow-x:auto"><table><tr><th>Code</th><th>Name</th><th>Max.</th><th>Valid until</th><th>Test</th><th>Sessions</th><th></th></tr>'
        . $rowsHtml . '</table></div><p class="muted small">Renaming changes the group name of all its sessions and the <code>[group.NAME]</code> settings that apply. A group with sessions cannot be deleted; end it with a past date.</p></details>' : '');
$page = str_replace('<!--ADMIN-->', $admin, $page);

header('Content-Type: text/html; charset=utf-8');
echo $page;
