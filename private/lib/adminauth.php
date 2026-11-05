<?php
// Login for the admin area and the report page (one password, one session).
// The password hash is private/admin_token.hash (php private/setup.php --set-token).

declare(strict_types=1);

const ADMIN_LOGIN_S = 7200;

function admin_session(): void {
    session_name('paq_admin');
    session_set_cookie_params(['lifetime' => 0, 'path' => rtrim(dirname($_SERVER['SCRIPT_NAME'] ?? '/'), '/') . '/',
                               'secure' => !empty($_SERVER['HTTPS']), 'httponly' => true, 'samesite' => 'Strict']);
    session_start();
}

function admin_logged_in(): bool {
    return ($_SESSION['report_until'] ?? 0) >= time();
}

function admin_csrf(): string {
    return (string)($_SESSION['csrf'] ?? '');
}

function admin_csrf_ok(): bool {
    return admin_csrf() !== '' && hash_equals(admin_csrf(), (string)($_POST['csrf'] ?? ''));
}

function admin_logout(): void {
    $_SESSION = [];
    session_destroy();
}

/** Check the posted password; on success the session is renewed. */
function admin_try_login(array $cfg): bool {
    $hashFile = $cfg['_private_dir'] . '/admin_token.hash';
    $given = (string)($_POST['password'] ?? '');
    if ($given !== '' && is_file($hashFile) && password_verify($given, trim((string)file_get_contents($hashFile)))) {
        session_regenerate_id(true);
        $_SESSION['report_until'] = time() + ADMIN_LOGIN_S;
        $_SESSION['csrf'] = bin2hex(random_bytes(16));
        return true;
    }
    sleep(2);                                                                    // slows down guessing
    error_log('[paq] failed admin login');
    return false;
}

function admin_login_page(string $msg = ''): never {
    header('Content-Type: text/html; charset=utf-8');
    $m = $msg ? '<p style="color:#a33b2f">' . htmlspecialchars($msg) . '</p>' : '';
    echo <<<HTML
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>PAQ analysis – login</title>
<style>body{font:15px system-ui,sans-serif;background:#f6f5f1;color:#1f2421;display:grid;place-items:center;min-height:90vh;margin:0}
@media (prefers-color-scheme:dark){body{background:#161917;color:#e6e8e5}input{background:#1f2321;color:#e6e8e5}}
form{display:grid;gap:10px;width:min(320px,90vw)}input,button{font:inherit;padding:8px 10px;border-radius:8px;border:1px solid #ccc}
button{background:#2e6b4f;color:#fff;border:0;cursor:pointer}</style></head>
<body><form method="post"><h1 style="font-size:20px;margin:0">PAQ analysis</h1>$m
<input type="password" name="password" placeholder="Admin password" autocomplete="current-password" autofocus required>
<button>Log in</button></form></body></html>
HTML;
    exit;
}
