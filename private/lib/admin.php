<?php
// Admin area: actions (save settings, modules, clips, PAQ terms, texts) and page rendering.
// Everything is written to the database (see platform.php); config.ini stays the starting point.

declare(strict_types=1);

function adm_h($s): string { return htmlspecialchars((string)$s, ENT_QUOTES); }

/** Config without the database layer (config.ini only, plus the terms of the database). */
function adm_base_config(array $cfg, PDO $pdo): array {
    $c = $cfg;
    $t = platform_db_terms($pdo);
    if ($t) $c['_terms'] = $t;
    return $c;
}

function adm_get_path(array $cfg, string $key) {
    [$s, $k] = explode('.', $key, 2);
    return $cfg[$s][$k] ?? null;
}

// ------------------------------------------------------------------ actions

/** Save the settings of the submitted form. Returns [ok, message]. */
function adm_save_settings(array $cfg0, PDO $pdo, array $post): array {
    $defs = platform_settings_defs($cfg0['_private_dir']);
    $ini = $cfg0;                                               // config.ini values (before any override)
    $new = [];
    $errors = [];
    foreach ($defs as $key => $d) {
        $f = str_replace('.', '__', $key);
        if (!array_key_exists($f, $post) && $d['type'] !== 'enum_multi' && $d['type'] !== 'bool') continue;
        if ($d['type'] === 'enum_multi') $raw = $post[$f] ?? [];
        elseif ($d['type'] === 'bool') $raw = $post[$f] ?? '0';
        else $raw = $post[$f];
        [$v, $err] = platform_parse_value($d, $raw);
        if ($err) { $errors[] = ($d['label'] ?? $key) . ': ' . $err; continue; }
        $new[$key] = $v;
    }
    if ($errors) return [false, 'Nothing saved. ' . implode('; ', $errors)];
    // only values that differ from config.ini are stored
    $store = [];
    foreach ($new as $k => $v) {
        $base = adm_get_path($ini, $k);
        if ($base != $v || gettype($base) !== gettype($v) && !is_numeric($base)) $store[$k] = $v;
    }
    $test = platform_apply_overrides(adm_base_config($cfg0, $pdo), $store, $defs);
    $problems = platform_validate($test);
    if ($problems) return [false, 'Nothing saved. ' . implode('; ', $problems)];
    platform_store_overrides($pdo, array_keys($defs), $store);
    return [true, 'Settings saved.'];
}

function adm_save_modules(array $cfg0, PDO $pdo, array $post): array {
    $mods = platform_modules($cfg0['_private_dir']);
    $on = [];
    foreach ((array)($post['modules'] ?? []) as $id) {
        if (is_string($id) && isset($mods[$id]) && $mods[$id]['status'] === 'ready') $on[] = $id;
    }
    platform_store_overrides($pdo, ['modules.enabled'], ['modules.enabled' => $on]);
    return [true, $on ? 'Modules saved: ' . implode(', ', $on) . '.' : 'All modules are off now: participants see a notice.'];
}

function adm_clips(PDO $pdo): array {
    return $pdo->query('SELECT c.clip_id, c.filename, c.label, (SELECT COUNT(*) FROM presentations p WHERE p.clip_id = c.clip_id) AS used
                        FROM clips c ORDER BY c.clip_id')->fetchAll();
}

function adm_clip_action(string $audioDir, PDO $pdo, array $post, array $files): array {
    $act = (string)($post['action'] ?? '');
    $msgs = [];
    $ok = true;
    $nextId = fn() => (int)$pdo->query('SELECT COALESCE(MAX(clip_id),0)+1 FROM clips')->fetchColumn();
    $add = function (string $name, string $label) use ($pdo, $nextId) {
        $id = $nextId();
        if ($id > 999) return 'at most 999 clips';
        $pdo->prepare('INSERT INTO clips (clip_id, filename, label) VALUES (?,?,?)')->execute([$id, $name, $label !== '' ? $label : null]);
        return null;
    };
    if ($act === 'clip_upload') {
        $f = $files['audio'] ?? null;
        if (!$f || !is_array($f['name'])) return [false, 'No file chosen.'];
        foreach ($f['name'] as $i => $orig) {
            if ($f['error'][$i] === UPLOAD_ERR_NO_FILE) continue;
            if ($f['error'][$i] !== UPLOAD_ERR_OK) { $ok = false; $msgs[] = "$orig: upload failed (code {$f['error'][$i]}; the PHP upload limit may be too small)"; continue; }
            [$name, $err] = platform_store_audio($f['tmp_name'][$i], $orig, $audioDir, true);
            if ($err) { $ok = false; $msgs[] = $err; continue; }
            $e2 = $add($name, '');
            if ($e2) { @unlink("$audioDir/$name"); $ok = false; $msgs[] = $e2; } else $msgs[] = "$name added";
        }
        return [$ok, $msgs ? implode('; ', $msgs) : 'No file chosen.'];
    }
    if ($act === 'clip_register') {                         // files already in the audio folder (e.g. uploaded by rsync)
        $have = $pdo->query('SELECT filename FROM clips')->fetchAll(PDO::FETCH_COLUMN);
        $n = 0;
        foreach (glob($audioDir . '/*') ?: [] as $p) {
            $b = basename($p);
            if (!preg_match('/^[A-Za-z0-9._-]+\.(flac|wav)$/i', $b) || in_array($b, $have, true) || platform_audio_info($p) === null) continue;
            if (($e = $add($b, '')) !== null) { $msgs[] = $e; break; }
            $n++;
        }
        return [true, "$n file(s) registered." . ($msgs ? ' ' . implode('; ', $msgs) : '')];
    }
    if ($act === 'clip_label') {
        $up = $pdo->prepare('UPDATE clips SET label = ? WHERE clip_id = ?');
        foreach ((array)($post['label'] ?? []) as $id => $l) $up->execute([trim((string)$l) !== '' ? mb_substr(trim((string)$l), 0, 80) : null, (int)$id]);
        return [true, 'Labels saved.'];
    }
    if ($act === 'clip_delete') {
        $id = (int)($post['clip_id'] ?? 0);
        $st = $pdo->prepare('SELECT filename FROM clips WHERE clip_id = ?');
        $st->execute([$id]);
        $name = $st->fetchColumn();
        if ($name === false) return [false, 'Clip not found.'];
        $u = $pdo->prepare('SELECT COUNT(*) FROM presentations WHERE clip_id = ?');
        $u->execute([$id]);
        if ((int)$u->fetchColumn() > 0) return [false, "Clip $id has been rated already and cannot be removed (its data would lose the clip)."];
        $pdo->prepare('DELETE FROM clips WHERE clip_id = ?')->execute([$id]);
        if (!empty($post['delete_file']) && preg_match('/^[A-Za-z0-9._-]+$/', (string)$name) && is_file("$audioDir/$name")) @unlink("$audioDir/$name");
        return [true, "Clip $id removed" . (!empty($post['delete_file']) ? ' (file deleted)' : ' (file kept in the audio folder)') . '.'];
    }
    return [false, 'Unknown action.'];
}

function adm_save_terms(array $cfg0, PDO $pdo, array $post): array {
    $langs = $cfg0['study']['languages'];
    $ins = $pdo->prepare('INSERT INTO paq_terms (item_key, lang, term, verified, source) VALUES (?,?,?,?,?)');
    $del = $pdo->prepare('DELETE FROM paq_terms WHERE item_key = ? AND lang = ?');
    foreach (PAQ_KEYS as $k) foreach ($langs as $l) {
        $term = trim((string)($post["term__{$k}__{$l}"] ?? ''));
        if ($term === '' || mb_strlen($term) > 60) return [false, "Term for $k ($l) is empty or too long. Nothing saved."];
    }
    paq_begin($pdo);
    try {
        foreach (PAQ_KEYS as $k) foreach ($langs as $l) {
            $del->execute([$k, $l]);
            $ins->execute([$k, $l, trim((string)$post["term__{$k}__{$l}"]), empty($post["verified__{$k}__{$l}"]) ? 0 : 1,
                           mb_substr(trim((string)($post["source__{$k}__{$l}"] ?? '')), 0, 200)]);
        }
        paq_commit($pdo);
    } catch (Throwable $e) { paq_rollback($pdo); throw $e; }
    return [true, 'PAQ terms saved.'];
}

function adm_save_texts(array $defaults, PDO $pdo, array $post, string $lang): array {
    if (!isset($defaults[$lang])) return [false, 'Unknown language.'];
    $errors = [];
    $store = [];
    foreach ($defaults[$lang] as $k => $def) {
        $v = trim(str_replace("\r\n", "\n", (string)($post["t__$k"] ?? $def)));
        if ($v === trim($def)) continue;                       // unchanged = no override
        if ($v === '') { $errors[] = "$k is empty"; continue; }
        if (mb_strlen($v) > 4000) { $errors[] = "$k is too long"; continue; }
        if (array_diff(platform_placeholders($def), platform_placeholders($v)))
            $errors[] = "$k must keep the placeholder(s) {" . implode('}, {', platform_placeholders($def)) . '}';
        $store[$k] = $v;
    }
    if ($errors) return [false, 'Nothing saved. ' . implode('; ', $errors)];
    paq_begin($pdo);
    try {
        $pdo->prepare('DELETE FROM text_overrides WHERE lang = ?')->execute([$lang]);
        $ins = $pdo->prepare('INSERT INTO text_overrides (lang, tkey, tvalue) VALUES (?,?,?)');
        foreach ($store as $k => $v) $ins->execute([$lang, $k, $v]);
        paq_commit($pdo);
    } catch (Throwable $e) { paq_rollback($pdo); throw $e; }
    return [true, count($store) . ' text(s) differ from the defaults and are saved for ' . $lang . '.'];
}

// ------------------------------------------------------------------ rendering

function adm_layout(string $tab, string $body, ?array $flash, string $csrf): string {
    $tabs = ['overview' => 'Overview', 'settings' => 'Settings', 'modules' => 'Modules', 'clips' => 'Clips', 'terms' => 'PAQ terms', 'texts' => 'Texts'];
    $nav = '';
    foreach ($tabs as $k => $label) $nav .= '<a href="admin.php?tab=' . $k . '"' . ($k === $tab ? ' class="on"' : '') . '>' . adm_h($label) . '</a>';
    $nav .= '<a href="report.php">Report</a><a href="admin.php?logout=1" style="margin-left:auto">Log out</a>';
    $fl = $flash ? '<p class="notice' . ($flash[0] === 'err' ? ' err' : '') . '">' . adm_h($flash[1]) . '</p>' : '';
    return <<<HTML
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Admin</title>
<style>
:root{--bg:#f6f5f1;--fg:#1f2421;--card:#fff;--line:#d9d6cc;--acc:#2e6b4f;--err:#a33b2f;--mut:#6b716d}
@media (prefers-color-scheme:dark){:root{--bg:#161917;--fg:#e6e8e5;--card:#1f2321;--line:#343a36;--acc:#5aa57f;--err:#e0776b;--mut:#9aa19c}}
body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0}
main{max-width:980px;margin:0 auto;padding:0 16px 60px}
nav{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin:16px 0}
nav a{padding:8px 12px;color:var(--fg);text-decoration:none;border-bottom:3px solid transparent}
nav a.on{border-color:var(--acc);font-weight:600}
h1{font-size:20px}h2{font-size:17px;margin:26px 0 6px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0}
label{display:block;margin:10px 0 2px;font-weight:600}.help{color:var(--mut);font-size:13px;margin:0 0 4px;font-weight:400}
input[type=text],input[type=number],input[type=file],select,textarea{font:inherit;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);width:100%;box-sizing:border-box}
input[type=number]{width:140px}
button{font:inherit;padding:8px 16px;border:0;border-radius:8px;background:var(--acc);color:#fff;cursor:pointer;margin-top:12px}
button.sec{background:transparent;color:var(--fg);border:1px solid var(--line)}
.notice{background:var(--card);border-left:4px solid var(--acc);padding:8px 12px;border-radius:6px}.notice.err{border-color:var(--err);color:var(--err)}
table{border-collapse:collapse;width:100%}td,th{padding:5px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
.chk{display:inline-flex;gap:6px;align-items:center;font-weight:400;margin-right:14px}.warn{color:var(--err)}.mut{color:var(--mut)}
</style></head><body><main><h1>Soundscape survey – admin</h1><nav>$nav</nav>$fl$body</main></body></html>
HTML;
}

function adm_form(string $csrf, string $inner, string $action, string $extra = ''): string {
    return '<form method="post" ' . $extra . '><input type="hidden" name="csrf" value="' . adm_h($csrf) . '"><input type="hidden" name="action" value="' . adm_h($action) . '">' . $inner . '</form>';
}

function adm_page_overview(array $cfg, PDO $pdo, string $audioDir): string {
    $mods = platform_modules($cfg['_private_dir']);
    $on = platform_enabled_modules($cfg);
    $one = fn($sql) => (int)$pdo->query($sql)->fetchColumn();
    $started = $one('SELECT COUNT(*) FROM participants');
    $done = $one('SELECT COUNT(*) FROM participants WHERE finished_at IS NOT NULL');
    $clips = adm_clips($pdo);
    $miss = array_filter($clips, fn($c) => !is_file($audioDir . '/' . $c['filename']));
    $unver = array_diff($cfg['study']['languages'], paq_verified_languages($cfg));
    $h = '<div class="card"><b>Study</b><br>Languages: ' . adm_h(implode(', ', $cfg['study']['languages'])) . '<br>Sessions started: ' . $started . ', finished: ' . $done . '</div>';
    $h .= '<div class="card"><b>Modules</b><br>';
    foreach ($mods as $id => $m) $h .= adm_h($m['name']) . ': ' . (in_array($id, $on, true) ? '<b>on</b>' : 'off') . ($m['status'] !== 'ready' ? ' <span class="mut">(not available yet)</span>' : '') . '<br>';
    $h .= '</div><div class="card"><b>Checks</b><br>';
    $h .= count($clips) . ' clip(s) registered.<br>';
    if (!$clips) $h .= '<span class="warn">No clips: add recordings under Clips.</span><br>';
    if ($miss) $h .= '<span class="warn">Audio file missing: ' . adm_h(implode(', ', array_column($miss, 'filename'))) . '</span><br>';
    if ($unver) $h .= '<span class="warn">PAQ terms not verified for: ' . adm_h(implode(', ', $unver)) . ' (PAQ terms).</span><br>';
    if (!$miss && $clips && !$unver) $h .= 'No problems found.';
    return $h . '</div>';
}

function adm_page_settings(array $cfg, string $csrf): string {
    $mods = platform_modules($cfg['_private_dir']);
    $on = platform_enabled_modules($cfg);
    $inner = '';
    foreach (['core'] + array_keys($mods) as $mid) {
        $m = $mods[$mid] ?? null;
        if (!$m || !$m['settings'] || ($mid !== 'core' && !in_array($mid, $on, true))) continue;
        $inner .= '<h2>' . adm_h($m['name']) . '</h2><div class="card">';
        $lastGroup = null;
        foreach ($m['settings'] as $d) {
            if (($d['group'] ?? '') !== $lastGroup) { $lastGroup = $d['group'] ?? ''; if ($lastGroup) $inner .= '<h3 style="margin:18px 0 0;font-size:14px;color:var(--mut)">' . adm_h($lastGroup) . '</h3>'; }
            $f = str_replace('.', '__', $d['key']);
            $v = adm_get_path($cfg, $d['key']);
            $inner .= '<label for="' . $f . '">' . adm_h($d['label'] ?? $d['key']) . '</label>' . (!empty($d['help']) ? '<p class="help">' . adm_h($d['help']) . '</p>' : '');
            switch ($d['type']) {
                case 'bool':
                    $inner .= '<input type="hidden" name="' . $f . '" value="0"><label class="chk"><input type="checkbox" id="' . $f . '" name="' . $f . '" value="1"' . ($v ? ' checked' : '') . '> on</label>';
                    break;
                case 'enum':
                    $inner .= '<select id="' . $f . '" name="' . $f . '">';
                    foreach ($d['options'] as $o) $inner .= '<option' . ($o === $v ? ' selected' : '') . '>' . adm_h($o) . '</option>';
                    $inner .= '</select>';
                    break;
                case 'enum_multi':
                    foreach ($d['options'] as $o) $inner .= '<label class="chk"><input type="checkbox" name="' . $f . '[]" value="' . adm_h($o) . '"' . (in_array($o, (array)$v, true) ? ' checked' : '') . '> ' . adm_h($o) . '</label>';
                    break;
                case 'int': case 'float':
                    $inner .= '<input type="number" id="' . $f . '" name="' . $f . '" value="' . adm_h($v) . '" step="' . ($d['type'] === 'int' ? '1' : 'any') . '"'
                        . (isset($d['min']) ? ' min="' . $d['min'] . '"' : '') . (isset($d['max']) ? ' max="' . $d['max'] . '"' : '') . '>';
                    break;
                case 'angles':
                    $inner .= '<input type="text" id="' . $f . '" name="' . $f . '" value="' . adm_h(implode('|', (array)$v)) . '">';
                    break;
                default:
                    $inner .= '<input type="text" id="' . $f . '" name="' . $f . '" value="' . adm_h($v) . '">';
            }
        }
        $inner .= '</div>';
    }
    $note = '<p class="mut">Values are stored in the database and override config.ini. Settings of a group in config.ini ([group.NAME]) still take precedence for that group. Database access and file paths are not editable here.</p>';
    return $note . adm_form($csrf, $inner . '<button>Save settings</button>', 'save_settings');
}

function adm_page_modules(array $cfg, string $csrf): string {
    $on = platform_enabled_modules($cfg);
    $inner = '';
    foreach (platform_modules($cfg['_private_dir']) as $id => $m) {
        $ready = $m['status'] === 'ready';
        $inner .= '<div class="card"><label class="chk"><input type="checkbox" name="modules[]" value="' . adm_h($id) . '"' . (in_array($id, $on, true) ? ' checked' : '') . ($ready ? '' : ' disabled') . '> <b>' . adm_h($m['name']) . '</b></label>'
            . ($ready ? '' : ' <span class="mut">not available yet</span>') . '<p class="help">' . adm_h($m['description'] ?? '') . '</p></div>';
    }
    return adm_form($csrf, $inner . '<button>Save modules</button>', 'save_modules');
}

function adm_page_clips(array $cfg, PDO $pdo, string $audioDir, string $csrf): string {
    $rows = '';
    foreach (adm_clips($pdo) as $c) {
        $p = $audioDir . '/' . $c['filename'];
        $info = is_file($p) ? platform_audio_info($p) : null;
        $rows .= '<tr><td>' . (int)$c['clip_id'] . '</td><td>' . adm_h($c['filename']) . '</td><td>'
            . ($info ? number_format($info['duration'], 1) . ' s' : '<span class="warn">file missing</span>') . '</td><td>'
            . '<input type="text" name="label[' . (int)$c['clip_id'] . ']" value="' . adm_h($c['label']) . '" maxlength="80"></td><td>'
            . (int)$c['used'] . ' ratings</td><td>'
            . ($c['used'] ? '' : '<button class="sec" style="margin:0" form="del' . (int)$c['clip_id'] . '">Remove</button>') . '</td></tr>';
    }
    $h = '<p class="mut">Clip length in Settings must match the real length. Accepted: .flac and .wav. Clips that have been rated cannot be removed.</p>';
    $h .= adm_form($csrf, '<table><tr><th>ID</th><th>File</th><th>Length</th><th>Label (internal)</th><th>Used</th><th></th></tr>' . $rows . '</table><button>Save labels</button>', 'clip_label');
    foreach (adm_clips($pdo) as $c) if (!$c['used'])
        $h .= adm_form($csrf, '<input type="hidden" name="clip_id" value="' . (int)$c['clip_id'] . '"><input type="hidden" name="delete_file" value="1">', 'clip_delete', 'id="del' . (int)$c['clip_id'] . '" onsubmit="return confirm(\'Remove this clip and delete its file?\')"');
    $h .= '<h2>Add recordings</h2><div class="card">'
        . adm_form($csrf, '<input type="file" name="audio[]" accept=".flac,.wav,audio/flac,audio/wav" multiple required><button>Upload</button>', 'clip_upload', 'enctype="multipart/form-data"')
        . '<p class="help">Upload limit of this server: ' . adm_h(ini_get('upload_max_filesize')) . ' per file. For larger files use scripts/upload_server_files.sh, then press the button below.</p>'
        . adm_form($csrf, '<button class="sec">Register files already in the audio folder</button>', 'clip_register') . '</div>';
    return $h;
}

function adm_page_terms(array $cfg, string $csrf): string {
    $terms = paq_terms($cfg);
    $langs = $cfg['study']['languages'];
    $rows = '';
    foreach (PAQ_KEYS as $k) foreach ($langs as $l) {
        $t = $terms[$k][$l] ?? ['term' => '', 'verified' => false, 'source' => ''];
        $n = "{$k}__{$l}";
        $rows .= '<tr><td>' . adm_h($k) . '</td><td>' . adm_h($l) . '</td><td><input type="text" name="term__' . $n . '" value="' . adm_h($t['term']) . '" maxlength="60"></td>'
            . '<td><input type="checkbox" name="verified__' . $n . '" value="1"' . (!empty($t['verified']) ? ' checked' : '') . '></td>'
            . '<td><input type="text" name="source__' . $n . '" value="' . adm_h($t['source'] ?? '') . '" maxlength="200"></td></tr>';
    }
    return '<p class="mut">Tick “verified” only for terms taken from a published validation (e.g. ISO/TS 12913-3 or a validated translation) and give the source.</p>'
        . adm_form($csrf, '<table><tr><th>Item</th><th>Lang</th><th>Term</th><th>Verified</th><th>Source</th></tr>' . $rows . '</table><button>Save terms</button>', 'save_terms');
}

function adm_page_texts(array $cfg, array $defaults, string $lang, string $csrf): string {
    $langs = $cfg['study']['languages'];
    if (!isset($defaults[$lang])) $lang = $langs[0];
    $cur = $cfg['_texts'][$lang] ?? [];
    $sel = '';
    foreach ($langs as $l) $sel .= '<a href="admin.php?tab=texts&lang=' . adm_h($l) . '"' . ($l === $lang ? ' style="font-weight:700"' : '') . '>' . adm_h($l) . '</a> ';
    $inner = '<input type="hidden" name="lang" value="' . adm_h($lang) . '">';
    foreach ($defaults[$lang] as $k => $def) {
        $v = $cur[$k] ?? $def;
        $ph = platform_placeholders($def);
        $inner .= '<label for="t__' . adm_h($k) . '">' . adm_h($k) . ($v !== $def ? ' <span class="mut">(changed)</span>' : '') . '</label>'
            . ($ph ? '<p class="help">Keep: {' . adm_h(implode('}, {', $ph)) . '}</p>' : '')
            . '<textarea id="t__' . adm_h($k) . '" name="t__' . adm_h($k) . '" rows="' . max(1, min(8, (int)ceil(mb_strlen($v) / 90))) . '">' . adm_h($v) . '</textarea>';
    }
    return '<p>Language: ' . $sel . '</p><p class="mut">Text may contain basic HTML tags where the original does. Texts identical to the default are not stored, so pasting the original text back restores the default.</p>'
        . adm_form($csrf, $inner . '<button>Save texts</button>', 'save_texts');
}
