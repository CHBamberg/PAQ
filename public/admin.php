<?php
// Admin area: <study URL>/admin.php  (same password and login as report.php)
// Settings, modules, recordings, PAQ terms and interface texts are edited here and stored in the database.

declare(strict_types=1);

$privateDir = is_file(__DIR__ . '/private_path.php') ? require __DIR__ . '/private_path.php' : dirname(__DIR__) . '/private';
require $privateDir . '/lib/config.php';
require $privateDir . '/lib/core.php';
require $privateDir . '/lib/report.php';
require $privateDir . '/lib/platform.php';
require $privateDir . '/lib/adminauth.php';
require $privateDir . '/lib/admin.php';
require $privateDir . '/lib/admin_groups.php';
require $privateDir . '/lib/security.php';

header('Cache-Control: no-store');
header('X-Robots-Tag: noindex, nofollow');
paq_security_headers(isApi: false, isAdmin: true);

admin_session();
try {
    $cfg0 = paq_load_config($privateDir, false);
} catch (Throwable $e) {
    http_response_code(500);
    exit('configuration error');
}
if (isset($_GET['logout'])) { admin_logout(); admin_login_page('Logged out.'); }

if ($_SERVER['REQUEST_METHOD'] === 'POST' && !admin_logged_in()) {
    if (admin_try_login($cfg0)) { header('Location: admin.php', true, 303); exit; }
    admin_login_page('Wrong password.');
}
if (!admin_logged_in()) admin_login_page();

$audioDir = __DIR__ . '/audio';
$pdo = paq_db($cfg0);
paq_init_db($cfg0);                                    // creates missing tables after an update
$tabs = ['overview', 'settings', 'modules', 'clips', 'terms', 'texts', 'groups', 'report'];
$tab = in_array($_GET['tab'] ?? '', $tabs, true) ? $_GET['tab'] : 'overview';

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $act = (string)($_POST['action'] ?? '');
    $map = ['save_settings' => 'settings', 'save_modules' => 'modules', 'clip_upload' => 'clips', 'clip_save' => 'clips', 'save_terms' => 'terms', 'save_texts' => 'texts',
            'group_modules' => 'groups', 'group_settings' => 'groups', 'group_clips' => 'groups', 'group_texts' => 'groups',
            'add_group' => 'groups', 'edit_group' => 'groups', 'delete_group' => 'groups'];
    if (!isset($map[$act])) { http_response_code(400); exit('unknown action'); }
    if (!admin_csrf_ok()) {
        $_SESSION['flash'] = ['err', 'The form has expired. Please try again.'];
    } else {
        try {
            $cfg1 = platform_apply_db($cfg0, $pdo);                    // current effective config (terms, texts)
            switch ($act) {
                case 'save_settings': $r = adm_save_settings($cfg0, $pdo, $_POST); break;
                case 'save_modules':  $r = adm_save_modules($cfg0, $pdo, $_POST); break;
                case 'save_terms':    $r = adm_save_terms($cfg0, $pdo, $_POST); break;
                case 'save_texts':    $r = adm_save_texts(platform_default_texts(__DIR__), $pdo, $_POST, (string)($_POST['lang'] ?? '')); break;
                case 'group_modules': case 'group_settings': case 'group_clips': case 'group_texts':
                                      $r = adm_group_action($cfg0, $audioDir, $pdo, $_POST, $act); break;
                case 'add_group': case 'edit_group': case 'delete_group':
                                      $r = adm_group_admin_action($cfg0, $pdo, $_POST, $act); break;
                default:              $r = adm_clip_action($cfg1, $audioDir, $pdo, $_POST, $_FILES);
            }
            $_SESSION['flash'] = [$r[0] ? 'ok' : 'err', $r[1]];
            if ($r[0]) error_log("[paq] admin: $act");
        } catch (Throwable $e) {
            error_log('[paq] admin: ' . $e->getMessage());
            $_SESSION['flash'] = ['err', 'The change could not be saved (see the PHP error log).'];
        }
    }
    $q = in_array($act, ['save_texts', 'group_texts'], true) ? '&lang=' . urlencode((string)($_POST['lang'] ?? '')) : '';
    if (in_array($act, ['group_modules', 'group_settings', 'group_clips', 'group_texts'], true)) $q = '&code=' . urlencode((string)($_POST['code'] ?? '')) . '&part=' . substr($act, 6) . $q;
    header('Location: admin.php?tab=' . $map[$act] . $q, true, 303);
    exit;
}

$flash = $_SESSION['flash'] ?? null;
unset($_SESSION['flash']);
$cfg = platform_apply_db($cfg0, $pdo);
$csrf = admin_csrf();
switch ($tab) {
    case 'settings': $body = adm_page_settings($cfg, $csrf); break;
    case 'modules':  $body = adm_page_modules($cfg, $csrf); break;
    case 'clips':    $body = adm_page_clips($cfg, $pdo, $audioDir, $csrf); break;
    case 'report':
        $rm = ($_GET['module'] ?? '') === 'rgt' ? 'rgt' : 'paq';
        $surveyLinks = '';
        foreach (platform_modules($cfg['_private_dir']) as $mid => $m) {
            if ((($m['kind'] ?? '') === 'survey' || isset($m['questions'])) && !empty($m['_survey']['valid'])) {
                $base = 'report.php?download=survey&amp;module=' . adm_h($mid);
                $surveyLinks .= ' <a class="btn sec survey-csv" data-base="' . $base . '" href="' . $base . '">' . adm_h($m['short_name'] ?? $mid) . ' CSV</a>';
            }
        }
        $body = '<p>Report of: <a class="btn' . ($rm === 'paq' ? '' : ' sec') . '" href="admin.php?tab=report">PAQ</a> <a class="btn' . ($rm === 'rgt' ? '' : ' sec') . '" href="admin.php?tab=report&amp;module=rgt">Repertory grid</a>' . $surveyLinks . '</p>'
            . '<iframe id="rep-frame" src="report.php?embed=1' . ($rm === 'rgt' ? '&amp;module=rgt' : '') . '" title="Report" style="width:100%;border:0;min-height:80vh" onload="try{this.style.height=(this.contentDocument.documentElement.scrollHeight+40)+\'px\';var q=new URLSearchParams(this.contentWindow.location.search);q.delete(\'embed\');q.delete(\'module\');var s=q.toString();document.querySelectorAll(\'a.survey-csv\').forEach(function(a){a.href=a.dataset.base+(s?\'&\'+s:\'\');});}catch(e){}"></iframe>';
        break;
    case 'groups':   $body = adm_page_groups($cfg0, $pdo, $audioDir, $csrf, __DIR__, $_GET); break;
    case 'terms':    $body = adm_page_terms($cfg, $csrf); break;
    case 'texts':    $body = adm_page_texts($cfg, platform_default_texts(__DIR__), (string)($_GET['lang'] ?? $cfg['study']['default_language']), $csrf); break;
    default:         $body = adm_page_overview($cfg, $pdo, $audioDir);
}
header('Content-Type: text/html; charset=utf-8');
echo adm_layout($tab, $body, $flash, $csrf);
