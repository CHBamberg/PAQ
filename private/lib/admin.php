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

/** Setting definitions of the modules shown on the settings page: core and the modules that are switched on (for a group: its own, if set). */
function adm_shown_defs(array $cfg, bool $forGroup): array {
    $on = array_merge(['core'], platform_enabled_modules($cfg));
    $defs = $forGroup ? platform_group_defs($cfg['_private_dir']) : platform_settings_defs($cfg['_private_dir']);
    return array_filter($defs, fn($d) => in_array($d['module'], $on, true));
}

/**
 * Save the settings of the submitted form. Study-wide ($gcode null): values that differ from config.ini are stored.
 * For a group: values that differ from the study-wide settings are stored for that group. Returns [ok, message].
 * Only the settings that are shown (core and switched-on modules) are touched.
 */
function adm_save_settings(array $cfg0, PDO $pdo, array $post, ?string $gcode = null): array {
    if ($gcode === null) {
        $base = $cfg0;                                              // config.ini values (before any override)
        $shown = adm_shown_defs(platform_apply_db($cfg0, $pdo), false);
        $current = adm_base_config($cfg0, $pdo);
    } else {
        $study = platform_apply_db($cfg0, $pdo);
        $base = $study;
        $current = $study;
        $existing = platform_overrides($pdo, $gcode);
        if (isset($existing['modules.enabled'])) $current['modules']['enabled'] = $existing['modules.enabled'];
        $shown = adm_shown_defs($current, true);
    }
    $new = [];
    $errors = [];
    foreach ($shown as $key => $d) {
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
    $store = [];
    foreach ($new as $k => $v) {
        $b = adm_get_path($base, $k);
        if ($b != $v || gettype($b) !== gettype($v) && !is_numeric($b)) $store[$k] = $v;
    }
    $test = platform_apply_overrides($current, $store, $shown);
    $problems = platform_validate($test);
    if ($problems) return [false, 'Nothing saved. ' . implode('; ', $problems)];
    platform_store_overrides($pdo, array_keys($shown), $store, $gcode);
    return [true, $gcode === null ? 'Settings saved.' : 'Group settings saved (' . count($store) . ' differ from the study-wide settings).'];
}

/** Ticked modules from a form (modules[] and order[id]), sorted by the position numbers; ties keep the form order. */
function adm_posted_modules(array $mods, array $post): array {
    $on = [];
    foreach ((array)($post['modules'] ?? []) as $id) if (is_string($id) && isset($mods[$id]) && $mods[$id]['status'] === 'ready' && !in_array($id, $on, true)) $on[] = $id;
    $pos = (array)($post['order'] ?? []);
    $idx = array_flip($on);
    usort($on, fn($a, $b) => [is_numeric($pos[$a] ?? null) ? (float)$pos[$a] : 1e9, $idx[$a]] <=> [is_numeric($pos[$b] ?? null) ? (float)$pos[$b] : 1e9, $idx[$b]]);
    return $on;
}

/** Cards with checkbox and position number for each module: the ticked ones first, in their order. */
function adm_module_cards(array $mods, array $on, bool $withHelp): string {
    $ids = array_merge(array_values(array_filter($on, fn($id) => isset($mods[$id]))), array_values(array_filter(array_keys($mods), fn($id) => !in_array($id, $on, true))));
    $html = ''; $n = 0;
    foreach ($ids as $id) {
        $m = $mods[$id]; $ready = $m['status'] === 'ready'; $isOn = in_array($id, $on, true);
        $surveyNote = '';
        if (($m['kind'] ?? '') === 'survey' && isset($m['_survey'])) {
            $sv = $m['_survey'];
            if (!$sv['valid']) {
                $surveyNote = '<p class="warn">Invalid questionnaire module (not offered): ' . adm_h(implode('; ', $sv['errors'])) . '</p>';
            } else {
                $langInfo = 'Languages: ' . adm_h(implode(', ', $sv['languages']));
                if ($sv['lang_errors']) {
                    $skipped = [];
                    foreach ($sv['lang_errors'] as $l => $errs) $skipped[] = "$l (" . implode(', ', $errs) . ")";
                    $langInfo .= ' &middot; <span class="warn">Skipped: ' . adm_h(implode('; ', $skipped)) . '</span>';
                }
                $surveyNote = '<p class="mut">' . $langInfo . '</p>';
            }
        }
        $html .= '<div class="card modcard" draggable="true"><span class="drag" title="drag to reorder" aria-hidden="true">&#8942;&#8942;</span> '
            . '<span class="mv"><button type="button" class="mvup" aria-label="move up">&#9650;</button><button type="button" class="mvdn" aria-label="move down">&#9660;</button></span> '
            . '<label class="chk"><input type="checkbox" name="modules[]" value="' . adm_h($id) . '"' . ($isOn ? ' checked' : '') . ($ready ? '' : ' disabled') . '> <b>' . adm_h($m['name']) . '</b></label>'
            . ($ready ? ' &nbsp; <label class="mut">position <input type="number" name="order[' . adm_h($id) . ']" value="' . ($isOn ? ++$n : '') . '" min="1" max="99" style="width:4em" aria-label="position of ' . adm_h($m['name']) . '"></label>' : ' <span class="mut">' . (($m['status'] ?? '') === 'invalid' ? 'invalid configuration' : (($m['status'] ?? '') === 'retired' ? 'retired' : 'not available yet')) . '</span>')
            . ($withHelp ? '<p class="help">' . adm_h($m['description'] ?? '') . '</p>' : '') . $surveyNote . '</div>';
    }
    return '<div class="mods">' . $html . '</div><p class="help">Drag the cards (or use the arrows) to change the order; the position numbers follow.</p>';
}

/** Error text if a clip-step module (interview, PRSS-SF, ROS) is ticked without the PAQ module, else null. */
function adm_clip_step_error(array $mods, array $on): ?string {
    $steps = array_filter($on, fn($id) => ($mods[$id]['kind'] ?? '') === 'clip_step');
    if ($steps && !in_array('paq', $on, true)) return 'Interview, PRSS-SF and ROS run on the PAQ clip pages: tick the PAQ module as well.';
    return null;
}

/** Error text if a survey module has no associated recordings (clip_use / group_clips), else null. */
function adm_survey_clip_error(PDO $pdo, array $cfg, array $mods, array $on, ?string $gcode = null): ?string {
    $checkCfg = $cfg + ['_gcode' => $gcode ?? ''];
    foreach ($on as $id) {
        if (($mods[$id]['kind'] ?? '') !== 'survey') continue;
        if (!platform_clip_ids($pdo, $checkCfg, $id)) {
            return "{$mods[$id]['name']} has no recordings associated: assign at least one recording in Clips first.";
        }
    }
    return null;
}

/** Note shown when the interview is ticked without the PAQ module (the interview runs on the PAQ clip pages). */
function adm_modules_help(): string {
    return '<p class="help">If several modules are ticked, participants do them one after the other in the order of the position numbers (smaller first). The <b>interview</b>, <b>PRSS-SF</b> and <b>ROS</b> are no blocks of their own: they appear on the page of each PAQ clip (the player stays), in the order of the position numbers, relative to the PAQ rating and to each other. They need the PAQ module. Consent, questions about the person, listening situation (including purpose of visit) and volume are asked once; noticed sounds, comfort and optional notes are asked on each PAQ clip/place. The legacy standalone <b>Example Questionnaire</b> is retired for new sessions (historical sessions can still resume and export).</p>';
}

function adm_save_modules(array $cfg0, PDO $pdo, array $post): array {
    $mods = platform_modules($cfg0['_private_dir']);
    $on = adm_posted_modules($mods, $post);
    if ($e = adm_clip_step_error($mods, $on)) return [false, $e];
    platform_store_overrides($pdo, ['modules.enabled'], ['modules.enabled' => $on]);
    $msg = $on ? 'Modules saved: ' . implode(', ', $on) . (count($on) > 1 ? ' (run one after the other in this order).' : '.') : 'All modules are off now: participants see a notice.';
    return [true, $msg];
}

/** Registered clips with the modules that offer them: clip_id, filename, label, used (ratings), modules (list). */
function adm_clips(PDO $pdo): array {
    $rows = $pdo->query('SELECT c.clip_id, c.filename, c.label, (SELECT COUNT(*) FROM presentations p WHERE p.clip_id = c.clip_id) AS used
                         FROM clips c ORDER BY c.clip_id')->fetchAll();
    $use = [];
    foreach ($pdo->query('SELECT clip_id, module_id FROM clip_use')->fetchAll() as $r) $use[(int)$r['clip_id']][] = $r['module_id'];
    foreach ($rows as &$r) $r['modules'] = $use[(int)$r['clip_id']] ?? [];
    return $rows;
}

/** Modules that use recordings (manifest content contains "clips"): id => manifest. */
function adm_clip_modules(array $cfg): array {
    return array_filter(platform_modules($cfg['_private_dir']), fn($m) => in_array('clips', $m['content'], true));
}

/** Audio files in the audio folder (.flac / .wav), sorted by name. */
function adm_audio_files(string $audioDir): array {
    $out = [];
    foreach (glob($audioDir . '/*') ?: [] as $p) {
        $b = basename($p);
        if (is_file($p) && preg_match('/^[A-Za-z0-9._-]+\.(flac|wav)$/i', $b)) $out[] = $b;
    }
    natcasesort($out);
    return array_values($out);
}

function adm_clip_action(array $cfg, string $audioDir, PDO $pdo, array $post, array $files): array {
    $act = (string)($post['action'] ?? '');
    $mods = adm_clip_modules($cfg);
    $ready = array_keys(array_filter($mods, fn($m) => $m['status'] === 'ready'));
    $nextId = fn() => (int)$pdo->query('SELECT COALESCE(MAX(clip_id),0)+1 FROM clips')->fetchColumn();
    $setUse = function (int $id, array $moduleIds) use ($pdo, $ready) {   // only modules that are ready are changed
        $del = $pdo->prepare('DELETE FROM clip_use WHERE clip_id = ? AND module_id = ?');
        $ins = $pdo->prepare('INSERT INTO clip_use (clip_id, module_id) VALUES (?,?)');
        foreach ($ready as $m) {
            $del->execute([$id, $m]);
            if (in_array($m, $moduleIds, true)) $ins->execute([$id, $m]);
        }
    };
    if ($act === 'clip_upload') {
        $f = $files['audio'] ?? null;
        if (!$f || !is_array($f['name'])) return [false, 'No file chosen.'];
        $on = array_values(array_intersect($ready, platform_enabled_modules($cfg)));
        $ok = true; $msgs = [];
        foreach ($f['name'] as $i => $orig) {
            if ($f['error'][$i] === UPLOAD_ERR_NO_FILE) continue;
            if ($f['error'][$i] !== UPLOAD_ERR_OK) { $ok = false; $msgs[] = "$orig: upload failed (code {$f['error'][$i]}; the PHP upload limit may be too small)"; continue; }
            [$name, $err] = platform_store_audio($f['tmp_name'][$i], $orig, $audioDir, true);
            if ($err) { $ok = false; $msgs[] = $err; continue; }
            $id = $nextId();
            if ($id > 999) { @unlink("$audioDir/$name"); $ok = false; $msgs[] = 'at most 999 clips'; continue; }
            $pdo->prepare('INSERT INTO clips (clip_id, filename, label) VALUES (?,?,?)')->execute([$id, $name, null]);
            $setUse($id, $on);
            $msgs[] = "$name added" . ($on ? ' (used by ' . implode(', ', $on) . ')' : '');
        }
        return [$ok, $msgs ? implode('; ', $msgs) : 'No file chosen.'];
    }
    if ($act === 'clip_save') {
        $use = [];                                                     // filename => [module ids]
        foreach ((array)($post['use'] ?? []) as $m => $names) {
            if (!is_string($m) || !in_array($m, $ready, true)) continue;
            foreach ((array)$names as $n) if (is_string($n)) $use[$n][] = $m;
        }
        $labels = (array)($post['label'] ?? []);
        $reg = [];
        foreach ($pdo->query('SELECT clip_id, filename FROM clips')->fetchAll() as $r) $reg[$r['filename']] = (int)$r['clip_id'];
        $setLabel = $pdo->prepare('UPDATE clips SET label = ? WHERE clip_id = ?');
        $insert = $pdo->prepare('INSERT INTO clips (clip_id, filename, label) VALUES (?,?,?)');
        paq_begin($pdo);
        try {
            foreach (adm_audio_files($audioDir) as $name) {
                $label = trim((string)($labels[$name] ?? ''));
                $label = $label !== '' ? mb_substr($label, 0, 80) : null;
                $ids = $use[$name] ?? [];
                if (isset($reg[$name])) {
                    $setLabel->execute([$label, $reg[$name]]);
                    $setUse($reg[$name], $ids);
                } elseif ($ids) {
                    $id = $nextId();
                    if ($id > 999) throw new RuntimeException('at most 999 clips');
                    $insert->execute([$id, $name, $label]);
                    $setUse($id, $ids);
                }
            }
            foreach ($reg as $name => $id) {                       // registered but the file is gone: cannot be used
                if (!is_file($audioDir . '/' . $name)) $setUse($id, []);
            }
            paq_commit($pdo);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            return [false, 'Nothing saved: ' . $e->getMessage()];
        }
        $parts = [];
        foreach ($ready as $m) $parts[] = $m . ': ' . (int)$pdo->query("SELECT COUNT(*) FROM clip_use WHERE module_id = " . $pdo->quote($m))->fetchColumn();
        return [true, 'Saved. Clips in use – ' . implode(', ', $parts) . '.'];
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

function adm_save_texts(array $defaults, PDO $pdo, array $post, string $lang, ?string $gcode = null): array {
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
        if ($gcode === null) {
            $pdo->prepare('DELETE FROM text_overrides WHERE lang = ?')->execute([$lang]);
            $ins = $pdo->prepare('INSERT INTO text_overrides (lang, tkey, tvalue) VALUES (?,?,?)');
            foreach ($store as $k => $v) $ins->execute([$lang, $k, $v]);
        } else {
            $pdo->prepare('DELETE FROM group_texts WHERE lang = ? AND gcode = ?')->execute([$lang, $gcode]);
            $ins = $pdo->prepare('INSERT INTO group_texts (lang, tkey, tvalue, gcode) VALUES (?,?,?,?)');
            foreach ($store as $k => $v) $ins->execute([$lang, $k, $v, $gcode]);
        }
        paq_commit($pdo);
    } catch (Throwable $e) { paq_rollback($pdo); throw $e; }
    return [true, count($store) . ' text(s) differ from the ' . ($gcode === null ? 'defaults' : 'study-wide texts') . ' and are saved for ' . $lang . '.'];
}

// ------------------------------------------------------------------ rendering

function adm_layout(string $tab, string $body, ?array $flash, string $csrf): string {
    $tabs = ['overview' => 'Overview', 'settings' => 'Settings', 'modules' => 'Modules', 'clips' => 'Clips', 'terms' => 'PAQ terms', 'texts' => 'Texts', 'groups' => 'Groups', 'report' => 'Report'];
    $nav = '';
    foreach ($tabs as $k => $label) $nav .= '<a href="admin.php?tab=' . $k . '"' . ($k === $tab ? ' class="on"' : '') . '>' . adm_h($label) . '</a>';
    $nav .= '<a href="admin.php?logout=1" style="margin-left:auto">Log out</a>';
    $maxw = $tab === 'report' ? '1300px' : '980px';
    $fl = $flash ? '<p class="notice' . ($flash[0] === 'err' ? ' err' : '') . '">' . adm_h($flash[1]) . '</p>' : '';
    return <<<HTML
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Admin</title>
<style>
:root{--bg:#f6f5f1;--fg:#1f2421;--card:#fff;--line:#d9d6cc;--acc:#2e6b4f;--err:#a33b2f;--mut:#6b716d}
@media (prefers-color-scheme:dark){:root{--bg:#161917;--fg:#e6e8e5;--card:#1f2321;--line:#343a36;--acc:#5aa57f;--err:#e0776b;--mut:#9aa19c}}
body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0}
main{max-width:$maxw;margin:0 auto;padding:0 16px 60px}
nav{display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin:16px 0}
nav a{padding:8px 12px;color:var(--fg);text-decoration:none;border-bottom:3px solid transparent}
nav a.on{border-color:var(--acc);font-weight:600}
h1{font-size:20px}h2{font-size:17px;margin:26px 0 6px}
.modcard{cursor:grab}.drag{color:var(--mut,#888);letter-spacing:-3px;margin-right:6px;user-select:none}.modcard.over{outline:2px dashed #888}.modcard.dragging{opacity:.5}
.mv button{padding:0 6px;font-size:11px;line-height:1.4;margin:0 1px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:10px 0}
label{display:block;margin:10px 0 2px;font-weight:600}.help{color:var(--mut);font-size:13px;margin:0 0 4px;font-weight:400}
input[type=text],input[type=number],input[type=file],select,textarea{font:inherit;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);width:100%;box-sizing:border-box}
input[type=number]{width:140px}
button{font:inherit;padding:8px 16px;border:0;border-radius:8px;background:var(--acc);color:#fff;cursor:pointer;margin-top:12px}
button.sec{background:transparent;color:var(--fg);border:1px solid var(--line)}
button.danger,a.btn.danger{background:var(--err)}
a.btn{display:inline-block;font:inherit;padding:8px 16px;border-radius:8px;background:var(--acc);color:#fff;text-decoration:none;margin-top:12px;box-sizing:border-box}
a.btn.sec{background:transparent;color:var(--fg);border:1px solid var(--line)}
.notice{background:var(--card);border-left:4px solid var(--acc);padding:8px 12px;border-radius:6px}.notice.err{border-color:var(--err);color:var(--err)}
table{border-collapse:collapse;width:100%}td,th{padding:5px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
.chk{display:inline-flex;gap:6px;align-items:center;font-weight:400;margin-right:14px}.warn{color:var(--err)}.mut{color:var(--mut)}
</style></head><body><main><h1>Soundscape survey – admin</h1><nav>$nav</nav>$fl$body</main><script>
(function () {
  document.querySelectorAll('.mods').forEach(function (box) {
    var drag = null;
    function renumber() {
      var n = 0;
      box.querySelectorAll('.modcard').forEach(function (c) {
        var cb = c.querySelector('input[type=checkbox]'), num = c.querySelector('input[type=number]');
        if (num) num.value = cb && cb.checked ? ++n : '';
      });
    }
    box.addEventListener('dragstart', function (e) { drag = e.target.closest('.modcard'); if (drag) { drag.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', 'm'); } });
    box.addEventListener('dragend', function () { if (drag) drag.classList.remove('dragging'); box.querySelectorAll('.over').forEach(function (c) { c.classList.remove('over'); }); drag = null; });
    box.addEventListener('dragover', function (e) { if (!drag) return; e.preventDefault(); var t = e.target.closest('.modcard'); box.querySelectorAll('.over').forEach(function (c) { c.classList.remove('over'); }); if (t && t !== drag) t.classList.add('over'); });
    box.addEventListener('drop', function (e) {
      if (!drag) return; e.preventDefault();
      var t = e.target.closest('.modcard');
      if (t && t !== drag) {
        var cards = Array.prototype.slice.call(box.querySelectorAll('.modcard'));
        if (cards.indexOf(drag) < cards.indexOf(t)) t.after(drag); else t.before(drag);
      }
      renumber();
    });
    box.addEventListener('click', function (e) {
      var b = e.target.closest('.mvup, .mvdn'); if (!b) return;
      var c = b.closest('.modcard');
      if (b.classList.contains('mvup') && c.previousElementSibling) c.previousElementSibling.before(c);
      if (b.classList.contains('mvdn') && c.nextElementSibling) c.nextElementSibling.after(c);
      renumber();
    });
    box.addEventListener('change', function (e) { if (e.target.type === 'checkbox') renumber(); });
  });
})();
</script></main></body></html>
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
    $allClips = adm_clips($pdo);
    $forMod = fn($id) => array_values(array_filter($allClips, fn($c) => in_array($id, $c['modules'], true)));
    $clips = [];
    foreach ($on as $id) {
        if ($id === 'paq' || $id === 'rgt' || (($mods[$id]['kind'] ?? '') === 'survey' && !empty($mods[$id]['_survey']['valid']))) {
            $clips = array_merge($clips, $forMod($id));
        }
    }
    $miss = array_filter($clips, fn($c) => !is_file($audioDir . '/' . $c['filename']));
    $unver = array_diff($cfg['study']['languages'], paq_verified_languages($cfg));
    $rs = $rd = $ss = $sd = 0;
    try { $rs = $one('SELECT COUNT(*) FROM rgt_participants'); $rd = $one('SELECT COUNT(*) FROM rgt_participants WHERE finished_at IS NOT NULL'); } catch (Throwable $e) { /* tables are created by setup.php */ }
    try { $ss = $one('SELECT COUNT(*) FROM survey_sessions'); $sd = $one('SELECT COUNT(*) FROM survey_sessions WHERE finished_at IS NOT NULL'); } catch (Throwable $e) { /* tables are created by setup.php */ }
    $h = '<div class="card"><b>Study</b><br>Languages: ' . adm_h(implode(', ', $cfg['study']['languages'])) . '<br>PAQ sessions started: ' . $started . ', finished: ' . $done
        . '<br>Repertory grid sessions started: ' . $rs . ', finished: ' . $rd
        . '<br>Survey sessions started: ' . $ss . ', finished: ' . $sd . '</div>';
    $h .= '<div class="card"><b>Modules</b><br>';
    foreach ($mods as $id => $m) $h .= adm_h($m['name']) . ': ' . (in_array($id, $on, true) ? '<b>on</b>' : 'off') . ($m['status'] !== 'ready' ? ' <span class="mut">(' . ($m['status'] === 'retired' ? 'retired' : 'not available yet') . ')</span>' : '') . '<br>';
    $h .= '</div><div class="card"><b>Checks</b><br>';
    foreach ($on as $id) {
        if ($id === 'paq') $label = 'PAQ';
        elseif ($id === 'rgt') $label = 'Repertory grid';
        elseif (($mods[$id]['kind'] ?? '') === 'survey' && !empty($mods[$id]['_survey']['valid'])) $label = $mods[$id]['name'] ?? $id;
        else continue;
        $n = count($forMod($id));
        $isSurvey = ($mods[$id]['kind'] ?? '') === 'survey';
        $h .= $n . ' clip(s) used by the ' . adm_h($label) . ' module' . ($isSurvey && !$n ? ' (standalone questionnaire)' : '') . '.<br>';
        if (!$n && !$isSurvey) $h .= '<span class="warn">No clips for the ' . adm_h($label) . ' module: tick recordings under Clips.</span><br>';
        elseif ($id === 'rgt' && $n < 3) $h .= '<span class="warn">The repertory grid needs at least 3 recordings.</span><br>';
    }
    if ($miss) $h .= '<span class="warn">Audio file missing: ' . adm_h(implode(', ', array_column($miss, 'filename'))) . '</span><br>';
    if ($unver) $h .= '<span class="warn">PAQ terms not verified for: ' . adm_h(implode(', ', $unver)) . ' (PAQ terms).</span><br>';
    $hasSurveyOnly = $on && !array_diff($on, array_keys(array_filter($mods, fn($m) => ($m['kind'] ?? '') === 'survey')));
    if (!$miss && ($clips || $hasSurveyOnly) && !$unver && !(in_array('rgt', $on, true) && count($forMod('rgt')) < 3)) $h .= 'No problems found.';
    return $h . '</div>';
}

function adm_page_settings(array $cfg, string $csrf, array $opts = []): string {
    $mods = platform_modules($cfg['_private_dir']);
    $on = platform_enabled_modules($cfg);
    $allowed = $opts['defs'] ?? null;                              // for a group: only these settings
    $inner = '';
    foreach (['core'] + array_keys($mods) as $mid) {
        $m = $mods[$mid] ?? null;
        if (!$m || !$m['settings'] || ($mid !== 'core' && !in_array($mid, $on, true))) continue;
        $inner .= '<h2>' . adm_h($m['name']) . '</h2><div class="card">';
        $lastGroup = null;
        foreach ($m['settings'] as $d) {
            if ($allowed !== null && !isset($allowed[$d['key']])) continue;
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
    if (isset($opts['action'])) return ($opts['note'] ?? '') . adm_form($csrf, ($opts['hidden'] ?? '') . $inner . '<button>Save settings</button>', $opts['action']);
    return $note . adm_form($csrf, $inner . '<button>Save settings</button>', 'save_settings');
}

function adm_page_modules(array $cfg, string $csrf): string {
    $on = platform_enabled_modules($cfg);
    $inner = adm_module_cards(platform_modules($cfg['_private_dir']), $on, true);
    return adm_form($csrf, $inner . adm_modules_help() . '<p class="help">Groups can have their own modules and order (tab Groups).</p><button>Save modules</button>', 'save_modules');
}

function adm_page_clips(array $cfg, PDO $pdo, string $audioDir, string $csrf): string {
    $mods = adm_clip_modules($cfg);
    $reg = [];
    foreach (adm_clips($pdo) as $c) $reg[$c['filename']] = $c;
    $head = '';
    foreach ($mods as $id => $m) $head .= '<th>' . adm_h($m['short_name'] ?? $id) . ($m['status'] !== 'ready' ? '<br><span class="mut" style="font-weight:400">' . ($m['status'] === 'retired' ? 'retired' : 'not available yet') . '</span>' : '') . '</th>';
    $rows = '';
    $count = array_fill_keys(array_keys($mods), 0);
    foreach (adm_audio_files($audioDir) as $name) {
        $c = $reg[$name] ?? null;
        $info = platform_audio_info($audioDir . '/' . $name);
        $cells = '';
        foreach ($mods as $id => $m) {
            $on = $c && in_array($id, $c['modules'], true);
            $count[$id] += $on ? 1 : 0;
            $cells .= '<td style="text-align:center"><input type="checkbox" name="use[' . adm_h($id) . '][]" value="' . adm_h($name) . '"'
                . ($on ? ' checked' : '') . ($m['status'] === 'ready' ? '' : ' disabled') . ' aria-label="' . adm_h($id) . ': ' . adm_h($name) . '"></td>';
        }
        $rows .= '<tr>' . $cells . '<td>' . adm_h($name) . '</td><td>' . ($info ? number_format($info['duration'], 1) . ' s' : '<span class="warn">unreadable</span>') . '</td>'
            . '<td><input type="text" name="label[' . adm_h($name) . ']" value="' . adm_h($c['label'] ?? '') . '" maxlength="80"></td>'
            . '<td class="mut">' . ($c ? (int)$c['used'] . ' ratings' : 'new') . '</td></tr>';
    }
    $missing = [];
    foreach ($reg as $n => $c) if ($c['modules'] && !is_file($audioDir . '/' . $n)) $missing[] = $n;
    $h = '<p class="mut">Files in the audio folder. Tick the modules that should use each recording. Clips that have been rated stay in the data when you untick them. Accepted: .flac and .wav. The clip length in Settings must match the real length.</p>';
    if ($missing) $h .= '<p class="warn">In use but the file is missing: ' . adm_h(implode(', ', $missing)) . ' (saving switches them off)</p>';
    $sum = [];
    foreach ($mods as $id => $m) $sum[] = adm_h($m['short_name'] ?? $id) . ': ' . $count[$id];
    $h .= $rows
        ? adm_form($csrf, '<table><tr>' . $head . '<th>File</th><th>Length</th><th>Label (internal)</th><th>Status</th></tr>' . $rows . '</table><p>Files in use – ' . implode(', ', $sum) . '</p><button>Save</button>', 'clip_save')
        : '<p>The audio folder has no .flac or .wav files yet.</p>';
    $h .= '<h2>Add recordings</h2><div class="card">'
        . adm_form($csrf, '<input type="file" name="audio[]" accept=".flac,.wav,audio/flac,audio/wav" multiple required><button>Upload</button>', 'clip_upload', 'enctype="multipart/form-data"')
        . '<p class="help">Upload limit of this server: ' . adm_h(ini_get('upload_max_filesize')) . ' per file. Larger files can be copied into the audio folder (scripts/upload_server_files.sh); they then appear in the list above. Uploaded files are used by the modules that are switched on.</p></div>';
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

function adm_page_texts(array $cfg, array $defaults, string $lang, string $csrf, array $o = []): string {
    $langs = $cfg['study']['languages'];
    if (!isset($defaults[$lang])) $lang = $langs[0];
    $cur = $cfg['_texts'][$lang] ?? [];
    $sel = '';
    $url = $o['url'] ?? 'admin.php?tab=texts';
    foreach ($langs as $l) $sel .= '<a href="' . adm_h($url) . '&lang=' . adm_h($l) . '"' . ($l === $lang ? ' style="font-weight:700"' : '') . '>' . adm_h($l) . '</a> ';
    $inner = '<input type="hidden" name="lang" value="' . adm_h($lang) . '">';
    foreach ($defaults[$lang] as $k => $def) {
        $v = $cur[$k] ?? $def;
        $ph = platform_placeholders($def);
        $inner .= '<label for="t__' . adm_h($k) . '">' . adm_h($k) . ($v !== $def ? ' <span class="mut">(changed)</span>' : '') . '</label>'
            . ($ph ? '<p class="help">Keep: {' . adm_h(implode('}, {', $ph)) . '}</p>' : '')
            . '<textarea id="t__' . adm_h($k) . '" name="t__' . adm_h($k) . '" rows="' . max(1, min(8, (int)ceil(mb_strlen($v) / 90))) . '">' . adm_h($v) . '</textarea>';
    }
    return '<p>Language: ' . $sel . '</p><p class="mut">Text may contain basic HTML tags where the original does. Texts identical to the default are not stored, so pasting the original text back restores the default.</p>'
        . adm_form($csrf, ($o['hidden'] ?? '') . $inner . '<button>Save texts</button>', $o['action'] ?? 'save_texts');
}
