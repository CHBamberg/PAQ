<?php
// Admin area, tab "Groups": modules, settings, recordings and texts that differ per group (access code).
// A group inherits the study-wide configuration; only what is changed here is stored (tables group_*).

declare(strict_types=1);

function adm_group_modules_of(array $cfgStudy, PDO $pdo, string $g): array {
    $ov = platform_overrides($pdo, $g);
    $own = isset($ov['modules.enabled']) && is_array($ov['modules.enabled']);
    $c = $cfgStudy;
    if ($own) $c['modules']['enabled'] = $ov['modules.enabled'];
    return [$own, platform_enabled_modules($c)];
}

function adm_register_clip(PDO $pdo, string $name): int {
    $st = $pdo->prepare('SELECT clip_id FROM clips WHERE filename = ?');
    $st->execute([$name]);
    $id = $st->fetchColumn();
    if ($id !== false) return (int)$id;
    $id = (int)$pdo->query('SELECT COALESCE(MAX(clip_id),0)+1 FROM clips')->fetchColumn();
    if ($id > 999) throw new RuntimeException('at most 999 clips');
    $pdo->prepare('INSERT INTO clips (clip_id, filename, label) VALUES (?,?,?)')->execute([$id, $name, null]);
    return $id;
}

// ------------------------------------------------------------------ actions

function adm_group_action(array $cfg0, string $audioDir, PDO $pdo, array $post, string $act): array {
    $g = paq_normalise_code((string)($post['code'] ?? ''));
    if ($g === '' || !isset(paq_access_codes($cfg0)[$g])) return [false, 'Group not found.'];
    $study = platform_apply_db($cfg0, $pdo);
    if ($act === 'group_modules') {
        if (($post['mode'] ?? 'study') !== 'own') {
            platform_store_overrides($pdo, ['modules.enabled'], [], $g);
            return [true, 'The group uses the study-wide modules.'];
        }
        $mods = platform_modules($cfg0['_private_dir']);
        $on = [];
        foreach ((array)($post['modules'] ?? []) as $id) if (is_string($id) && isset($mods[$id]) && $mods[$id]['status'] === 'ready') $on[] = $id;
        if (!$on) return [false, 'Choose at least one module (or use the study-wide modules).'];
        platform_store_overrides($pdo, ['modules.enabled'], ['modules.enabled' => $on], $g);
        $msg = 'Modules of the group: ' . implode(', ', $on) . (count($on) > 1 ? ' (run one after the other in this order).' : '.');
        return [true, $msg];
    }
    if ($act === 'group_settings') return adm_save_settings($cfg0, $pdo, $post, $g);
    if ($act === 'group_texts') {
        return adm_save_texts(adm_study_texts($study, dirname($audioDir)), $pdo, $post, (string)($post['lang'] ?? ''), $g);
    }
    if ($act === 'group_clips') {
        [, $on] = adm_group_modules_of($study, $pdo, $g);
        $mods = adm_clip_modules($cfg0);
        paq_begin($pdo);
        try {
            foreach ($mods as $mid => $m) {
                if ($m['status'] !== 'ready' || !in_array($mid, $on, true)) continue;
                $pdo->prepare('DELETE FROM group_clips WHERE gcode = ? AND module_id = ?')->execute([$g, $mid]);
                if (($post['cmode'][$mid] ?? 'study') !== 'own') continue;
                $files = array_values(array_filter((array)($post['gclip'][$mid] ?? []), 'is_string'));
                $valid = array_intersect($files, adm_audio_files($audioDir));
                if (!$valid) throw new RuntimeException("{$m['name']}: choose at least one recording (or use the study-wide selection)");
                $ins = $pdo->prepare('INSERT INTO group_clips (gcode, module_id, clip_id) VALUES (?,?,?)');
                foreach ($valid as $name) $ins->execute([$g, $mid, adm_register_clip($pdo, $name)]);
            }
            paq_commit($pdo);
        } catch (Throwable $e) {
            paq_rollback($pdo);
            return [false, 'Nothing saved: ' . $e->getMessage()];
        }
        return [true, 'Recordings of the group saved.'];
    }
    return [false, 'Unknown action.'];
}

/** Texts as the study sees them: defaults plus the study-wide changes (the base for group texts). */
function adm_study_texts(array $study, string $publicDir): array {
    $d = platform_default_texts($publicDir);
    foreach ($study['_texts'] ?? [] as $l => $t) foreach ($t as $k => $v) if (isset($d[$l][$k])) $d[$l][$k] = $v;
    return $d;
}

// ------------------------------------------------------------------ pages

/** Create, change or delete a group (access code). Returns [ok, message]. */
function adm_group_admin_action(array $cfg0, PDO $pdo, array $post, string $act): array {
    $name = (string)($post['name'] ?? '');
    $until = trim((string)($post['until'] ?? ''));
    $test = !empty($post['test']);
    try {
        switch ($act) {
            case 'add_group':
                $code = paq_add_access_code($cfg0, $name, (int)($post['max'] ?? 0), $until, $test);
                return [true, 'New group “' . trim($name) . '”' . ($test ? ' (test group)' : '') . ": code $code, link " . paq_site_url($cfg0) . '/?c=' . str_replace('-', '', $code)];
            case 'edit_group':
                paq_update_access_code($cfg0, (string)($post['code'] ?? ''), $name, (int)($post['max'] ?? 0), $until, $test);
                return [true, 'Group “' . trim($name) . '” saved.'];
            default:
                if (!empty($post['with_sessions']) && empty($post['understood'])) return [false, 'Not done: please tick the box to confirm.'];
                paq_delete_access_code($cfg0, $pdo, (string)($post['code'] ?? ''), !empty($post['with_sessions']));
                return [true, !empty($post['with_sessions']) ? 'Group and its sessions deleted.' : 'Group deleted.'];
        }
    } catch (Throwable $e) {
        return [false, 'Not done: ' . $e->getMessage()];
    }
}

function adm_page_groups(array $cfg0, PDO $pdo, string $audioDir, string $csrf, string $publicDir, array $q): string {
    $codes = paq_access_codes($cfg0);
    $study = platform_apply_db($cfg0, $pdo);
    $code = paq_normalise_code((string)($q['code'] ?? ''));
    if ($code !== '' && isset($codes[$code])) return adm_page_group($cfg0, $study, $pdo, $audioDir, $csrf, $publicDir, $code, $codes[$code], (string)($q['part'] ?? 'modules'), (string)($q['lang'] ?? ''));
    $del = paq_normalise_code((string)($q['delete'] ?? ''));
    if ($del !== '' && isset($codes[$del])) {                       // confirmation page (no pop-up dialog, works in every browser)
        $n = (int)(paq_code_uses($pdo)[$del]['n'] ?? 0);
        $name = adm_h($codes[$del]['note'] ?? '');
        if ($n > 0) {
            return '<p><a href="admin.php?tab=groups">← all groups</a></p><div class="card"><form method="post" action="admin.php?tab=groups">'
                . '<input type="hidden" name="csrf" value="' . adm_h($csrf) . '"><input type="hidden" name="code" value="' . adm_h($del) . '"><input type="hidden" name="with_sessions" value="1">'
                . '<p><b>' . $name . '</b> has ' . $n . ' session' . ($n > 1 ? 's' : '') . '. The usual way to retire a group is an end date in the past: the link stops working and the data stays.</p>'
                . '<p>If these are test sessions, you can delete the group <b>together with its ' . $n . ' session' . ($n > 1 ? 's' : '') . '</b>: participants, ratings and play events are removed permanently and cannot be recovered. '
                . 'Download the data first if you may need it (<a href="report.php?download=ratings">ratings</a>, <a href="report.php?download=participants">participants</a>).</p>'
                . '<label class="chk"><input type="checkbox" name="understood" value="1" required> I understand that this cannot be undone</label><br>'
                . '<button class="danger" name="action" value="delete_group">Delete group and sessions</button> <a class="btn sec" href="admin.php?tab=groups">Cancel</a></form></div>';
        }
        return '<p><a href="admin.php?tab=groups">← all groups</a></p><div class="card"><form method="post" action="admin.php?tab=groups">'
            . '<input type="hidden" name="csrf" value="' . adm_h($csrf) . '"><input type="hidden" name="code" value="' . adm_h($del) . '">'
            . '<p>Delete the group <b>' . $name . '</b> (code ' . adm_h(substr($del, 0, 4) . '-' . substr($del, 4)) . ')? Its link stops working and its own settings, recordings and texts are removed.</p>'
            . '<button name="action" value="delete_group">Yes, delete</button> <a class="btn sec" href="admin.php?tab=groups">Cancel</a></form></div>';
    }
    $mods = platform_modules($cfg0['_private_dir']);
    $site = paq_site_url($cfg0);
    $rows = '';
    $forms = '';
    $uses = paq_code_uses($pdo);
    $hid = '<input type="hidden" name="csrf" value="' . adm_h($csrf) . '">';
    foreach ($codes as $c => $r) {
        [$own, $on] = adm_group_modules_of($study, $pdo, $c);
        $n = 0;
        foreach (['group_settings', 'group_texts', 'group_clips'] as $t) {
            $n += (int)$pdo->query("SELECT COUNT(*) FROM $t WHERE gcode = " . $pdo->quote($c) . ($t === 'group_settings' ? " AND skey <> 'modules.enabled'" : ''))->fetchColumn();
        }
        $names = array_map(fn($id) => $mods[$id]['short_name'] ?? $id, $on);
        $sessions = (int)($uses[$c]['n'] ?? 0);
        $f = 'g' . $c;
        $forms .= '<form method="post" action="admin.php?tab=groups" id="' . $f . '"></form>'
            . '<input form="' . $f . '" type="hidden" name="csrf" value="' . adm_h($csrf) . '"><input form="' . $f . '" type="hidden" name="code" value="' . adm_h($c) . '">';
        $rows .= '<tr>'
            . '<td><input form="' . $f . '" name="name" required maxlength="60" value="' . adm_h($r['note'] ?? '') . '" style="width:150px"></td>'
            . '<td><code>' . adm_h(substr($c, 0, 4) . '-' . substr($c, 4)) . '</code><br><a href="' . adm_h($site . '/?c=' . $c) . '" class="mut" style="font-size:12px">link</a></td>'
            . '<td><input form="' . $f . '" name="max" type="number" min="0" max="100000" value="' . (int)($r['max_uses'] ?? 0) . '" style="width:70px"></td>'
            . '<td><input form="' . $f . '" name="until" type="date" value="' . adm_h($r['valid_until'] ?? '') . '"></td>'
            . '<td><input form="' . $f . '" name="test" type="checkbox" value="1"' . (paq_code_is_test($r) ? ' checked' : '') . '></td>'
            . '<td>' . $sessions . '</td>'
            . '<td>' . adm_h(implode(', ', $names) ?: '–') . ($own ? '' : ' <span class="mut">(study-wide)</span>') . '<br><span class="mut" style="font-size:12px">' . ($n ? $n . ' own value(s)' : 'no own values') . '</span></td>'
            . '<td style="white-space:nowrap"><a class="btn" href="admin.php?tab=groups&code=' . adm_h($c) . '">Configure</a> '
            . '<button form="' . $f . '" name="action" value="edit_group">Save</button> '
            . '<a class="btn danger" href="admin.php?tab=groups&delete=' . adm_h($c) . '">Delete</a>'
            . ($sessions > 0 ? '<br><span class="mut" style="font-size:12px">has ' . $sessions . ' session' . ($sessions > 1 ? 's' : '') . ': cannot be deleted</span>' : '') . '</td></tr>';
    }
    $untils = array_filter(array_map(fn($r) => trim((string)($r['valid_until'] ?? '')), $codes));
    $defUntil = $untils ? array_search(max(array_count_values($untils)), array_count_values($untils), true) : '';
    $add = '<form method="post" action="admin.php?tab=groups" class="card" style="display:flex;gap:10px;flex-wrap:wrap;align-items:end">' . $hid
        . '<input type="hidden" name="action" value="add_group">'
        . '<label>New group<br><input name="name" required maxlength="60" placeholder="e.g. Seminar WS26"></label>'
        . '<label>Max. sessions (0 = unlimited)<br><input name="max" type="number" min="0" max="100000" value="100" style="width:110px"></label>'
        . '<label>Valid until (empty = no end)<br><input name="until" type="date" value="' . adm_h($defUntil) . '"></label>'
        . '<label><input name="test" type="checkbox" value="1"> test group</label>'
        . '<button>Create link</button></form>';
    return '<p class="mut">Each group has its own invitation link and can run its own modules, with its own settings, recordings and texts. Everything not set for a group is taken from the study-wide pages. '
        . 'Test groups are left out of the report unless “include test groups” is ticked there.</p>' . $add
        . ($rows ? '<div style="overflow-x:auto"><table><tr><th>Group</th><th>Code / link</th><th>Max.</th><th>Valid until</th><th>Test</th><th>Sessions</th><th>Modules</th><th></th></tr>' . $rows . '</table></div>' . $forms
            . '<p class="mut">Renaming changes the group name of all its sessions. A group with sessions cannot be deleted; end it with a past date.</p>' : '<p>No groups yet.</p>');
}

function adm_page_group(array $cfg0, array $study, PDO $pdo, string $audioDir, string $csrf, string $publicDir, string $g, array $row, string $part, string $lang): string {
    $parts = ['modules' => 'Modules', 'settings' => 'Settings', 'clips' => 'Recordings', 'texts' => 'Texts'];
    if (!isset($parts[$part])) $part = 'modules';
    $site = paq_site_url($cfg0);
    $h = '<p><a href="admin.php?tab=groups">← all groups</a></p><h2 style="margin-top:6px">' . adm_h($row['note'] ?? '') . '</h2>'
        . '<p class="mut">Code ' . adm_h(substr($g, 0, 4) . '-' . substr($g, 4)) . ' · link <a href="' . adm_h($site . '/?c=' . $g) . '">' . adm_h($site . '/?c=' . $g) . '</a></p><p>';
    foreach ($parts as $k => $label) $h .= '<a href="admin.php?tab=groups&code=' . adm_h($g) . '&part=' . $k . '" style="margin-right:14px;' . ($k === $part ? 'font-weight:700' : '') . '">' . adm_h($label) . '</a>';
    $h .= '</p>';
    $hidden = '<input type="hidden" name="code" value="' . adm_h($g) . '">';
    [$own, $on] = adm_group_modules_of($study, $pdo, $g);
    $cfgG = platform_apply_group_db($study, $pdo, $g);
    if ($own) $cfgG['modules']['enabled'] = $on;
    $mods = platform_modules($cfg0['_private_dir']);

    if ($part === 'modules') {
        $inner = $hidden . '<label class="chk"><input type="radio" name="mode" value="study"' . ($own ? '' : ' checked') . '> same modules as the whole study</label><br>'
            . '<label class="chk"><input type="radio" name="mode" value="own"' . ($own ? ' checked' : '') . '> own modules:</label>';
        foreach ($mods as $id => $m) {
            $inner .= '<div class="card"><label class="chk"><input type="checkbox" name="modules[]" value="' . adm_h($id) . '"' . (in_array($id, $on, true) ? ' checked' : '')
                . ($m['status'] === 'ready' ? '' : ' disabled') . '> <b>' . adm_h($m['name']) . '</b></label>'
                . ($m['status'] === 'ready' ? '' : ' <span class="mut">not available yet</span>') . '</div>';
        }
        return $h . adm_form($csrf, $inner . '<p class="help">If several modules are ticked, participants do them one after the other in the order of this list (PAQ, then repertory grid). Consent, questions about the person, listening situation and volume are asked once. Modules that are not available yet cannot be ticked.</p><button>Save modules</button>', 'group_modules');
    }
    if ($part === 'settings') {
        return $h . adm_page_settings($cfgG, $csrf, ['defs' => platform_group_defs($cfg0['_private_dir']), 'action' => 'group_settings', 'hidden' => $hidden,
            'note' => '<p class="mut">Shown are the values this group uses now. Only values that differ from the study-wide settings are stored for the group; to go back to the study-wide value, set it to that value again. Settings of a <code>[group.NAME]</code> section in config.ini still take precedence.</p>']);
    }
    if ($part === 'clips') {
        $files = adm_audio_files($audioDir);
        $reg = [];
        foreach ($pdo->query('SELECT clip_id, filename FROM clips')->fetchAll() as $r) $reg[$r['filename']] = (int)$r['clip_id'];
        $present = array_flip(array_values(array_intersect_key($reg, array_flip($files))));      // clip ids whose audio file exists
        $inner = $hidden;
        $any = false;
        foreach (adm_clip_modules($cfg0) as $mid => $m) {
            if ($m['status'] !== 'ready' || !in_array($mid, $on, true)) continue;
            $any = true;
            $st = $pdo->prepare('SELECT clip_id FROM group_clips WHERE gcode = ? AND module_id = ?');
            $st->execute([$g, $mid]);
            $mine = array_map('intval', $st->fetchAll(PDO::FETCH_COLUMN));
            $study_ids = array_map('intval', $pdo->query("SELECT clip_id FROM clip_use WHERE module_id = " . $pdo->quote($mid))->fetchAll(PDO::FETCH_COLUMN));
            $inner .= '<h3>' . adm_h($m['name']) . '</h3><label class="chk"><input type="radio" name="cmode[' . adm_h($mid) . ']" value="study"' . ($mine ? '' : ' checked') . '> same recordings as the whole study (' . count(array_filter($study_ids, fn($i) => isset($present[$i]))) . ')</label><br>'
                . '<label class="chk"><input type="radio" name="cmode[' . adm_h($mid) . ']" value="own"' . ($mine ? ' checked' : '') . '> own selection:</label><table>';
            foreach ($files as $f) {
                $isOn = $mine ? in_array($reg[$f] ?? -1, $mine, true) : in_array($reg[$f] ?? -1, $study_ids, true);
                $info = platform_audio_info($audioDir . '/' . $f);
                $inner .= '<tr><td><input type="checkbox" name="gclip[' . adm_h($mid) . '][]" value="' . adm_h($f) . '"' . ($isOn ? ' checked' : '') . '></td><td>' . adm_h($f) . '</td>'
                    . '<td class="mut">' . ($info ? number_format($info['duration'], 1) . ' s' : 'unreadable') . '</td></tr>';
            }
            $inner .= '</table>';
        }
        if (!$any) return $h . '<p>No module of this group uses recordings.</p>';
        return $h . '<p class="mut">The files are those in the audio folder (add more in the Clips tab). Clips that differ in length from the clip length setting need that setting changed for this group.</p>'
            . adm_form($csrf, $inner . '<button>Save recordings</button>', 'group_clips');
    }
    $langs = $cfgG['study']['languages'];
    $lang = in_array($lang, $langs, true) ? $lang : $langs[0];
    return $h . adm_page_texts($cfgG, adm_study_texts($study, dirname($audioDir)), $lang, $csrf, ['url' => 'admin.php?tab=groups&code=' . $g . '&part=texts', 'action' => 'group_texts', 'hidden' => $hidden]);
}
