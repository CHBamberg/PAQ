<?php
// Platform layer: module manifests, settings that can be changed online (stored in the database and
// overriding config.ini), editable interface texts and PAQ terms, audio file helpers.
//
// Order of precedence for a setting:  [group.NAME] in config.ini  >  admin area (database)  >  config.ini
// Settings that must stay outside the web (database access, file paths) are not editable online.

declare(strict_types=1);

// ------------------------------------------------------------------ module manifests

/** All modules: id => manifest (private/modules/<id>/module.json). */
function platform_modules(string $privateDir): array {
    $mods = [];
    foreach (glob($privateDir . '/modules/*/module.json') ?: [] as $f) {
        $dirId = basename(dirname($f));
        $m = json_decode((string)file_get_contents($f), true);
        if (!is_array($m) || empty($m['id']) || !is_string($m['id']) || $m['id'] !== $dirId || !preg_match('/^[a-z][a-z0-9_-]{0,39}$/i', $m['id'])) {
            error_log("[paq] invalid module manifest $f");
            continue;
        }
        $m += ['settings' => [], 'content' => [], 'status' => 'planned', 'default_enabled' => false, 'order' => 50];
        // Inspect both legacy "survey" modules and clip_step modules that declare fixed "questions"
        if (($m['kind'] ?? 'block') === 'survey' || isset($m['questions'])) {
            $info = platform_survey_inspect($privateDir, $m);
            $m['_survey'] = $info;
            if (!$info['valid']) $m['status'] = 'invalid';
        }
        $mods[$m['id']] = $m;
    }
    uasort($mods, fn($a, $b) => $a['order'] <=> $b['order']);
    return $mods;
}

/**
 * Validate a survey module's question structure and per-language text files.
 * English (texts/en.json) is mandatory and must be complete; other languages are offered only when valid and complete.
 */
function platform_survey_inspect(string $privateDir, array $m): array {
    $id = (string)$m['id'];
    $errors = [];
    $questions = [];
    $rawQs = $m['questions'] ?? null;
    if (!is_array($rawQs) || !$rawQs) {
        $errors[] = 'questions must be a non-empty array';
    } else {
        $seen = [];
        foreach ($rawQs as $idx => $q) {
            if (!is_array($q)) { $errors[] = "question #$idx must be an object"; continue; }
            $qid = $q['id'] ?? '';
            if (!is_string($qid) || !preg_match('/^[a-z][a-z0-9_]{0,39}$/i', $qid)) {
                $errors[] = "question #$idx has invalid id"; continue;
            }
            if (isset($seen[$qid])) { $errors[] = "duplicate question id '$qid'"; continue; }
            $seen[$qid] = true;
            $type = $q['type'] ?? '';
            if (!in_array($type, ['text', 'single', 'multiple', 'scale'], true)) {
                $errors[] = "question '$qid' has unsupported type '$type'"; continue;
            }
            $norm = ['id' => $qid, 'type' => $type, 'required' => ($q['required'] ?? true) !== false];
            if ($type === 'text') {
                $max = $q['max_length'] ?? 500;
                if (!is_int($max) || $max < 1 || $max > 4000) { $errors[] = "question '$qid' max_length must be 1..4000"; continue; }
                $norm['max_length'] = $max;
                $norm['multiline'] = !empty($q['multiline']);
            } elseif ($type === 'single' || $type === 'multiple') {
                $opts = $q['options'] ?? null;
                if (!is_array($opts) || !$opts) { $errors[] = "question '$qid' must define non-empty options"; continue; }
                $optSeen = [];
                $badOpt = false;
                foreach ($opts as $opt) {
                    if (!is_string($opt) || !preg_match('/^[a-z0-9_-]{1,40}$/i', $opt) || isset($optSeen[$opt])) {
                        $errors[] = "question '$qid' has invalid or duplicate option"; $badOpt = true; break;
                    }
                    $optSeen[$opt] = true;
                }
                if ($badOpt) continue;
                $norm['options'] = array_values($opts);
            } elseif ($type === 'scale') {
                $pts = $q['points'] ?? 5;
                if (!is_int($pts) || $pts < 2 || $pts > 11) { $errors[] = "question '$qid' points must be 2..11"; continue; }
                $norm['points'] = $pts;
            }
            $questions[] = $norm;
        }
    }

    $reqKeys = ["{$id}_title"];
    foreach ($questions as $q) {
        $reqKeys[] = "{$id}_q_{$q['id']}";
        if ($q['type'] === 'single' || $q['type'] === 'multiple') {
            foreach ($q['options'] as $opt) $reqKeys[] = "{$id}_q_{$q['id']}_{$opt}";
        } elseif ($q['type'] === 'scale') {
            $reqKeys[] = "{$id}_q_{$q['id']}_low";
            $reqKeys[] = "{$id}_q_{$q['id']}_high";
        }
    }

    $validateLang = function (string $file) use ($reqKeys): array {
        if (!is_file($file)) return ['missing file'];
        $raw = json_decode((string)file_get_contents($file), true);
        if (!is_array($raw)) return ['invalid JSON'];
        $errs = [];
        foreach ($reqKeys as $k) {
            $v = $raw[$k] ?? null;
            if (!is_string($v) || trim($v) === '') $errs[] = "missing or empty key '$k'";
            elseif (mb_strlen($v) > 4000) $errs[] = "key '$k' exceeds 4000 chars";
        }
        return $errs;
    };

    $tdir = "$privateDir/modules/$id/texts";
    $enErrs = $validateLang("$tdir/en.json");
    foreach ($enErrs as $e) $errors[] = "texts/en.json: $e";

    $languages = [];
    $langErrors = [];
    if (!$errors) {
        $languages[] = 'en';
        if (is_dir($tdir)) {
            $files = glob("$tdir/*.json") ?: [];
            sort($files);
            foreach ($files as $f) {
                $lang = basename($f, '.json');
                if ($lang === 'en' || !preg_match('/^[a-z0-9_-]+$/i', $lang)) continue;
                $le = $validateLang($f);
                if ($le) $langErrors[$lang] = $le;
                else $languages[] = $lang;
            }
        }
    }

    return [
        'valid' => !$errors,
        'errors' => $errors,
        'languages' => $languages,
        'lang_errors' => $langErrors,
        'questions' => $questions,
    ];
}

/** Definitions of all editable settings: key => definition (with the module id). */
function platform_settings_defs(string $privateDir): array {
    $defs = [];
    foreach (platform_modules($privateDir) as $id => $m) {
        foreach ($m['settings'] as $d) $defs[$d['key']] = $d + ['module' => $id];
    }
    return $defs;
}

/** Ids of the enabled modules (admin setting, else the manifests' default). Only "ready" modules can run. */
function platform_enabled_modules(array $cfg): array {
    $mods = platform_modules($cfg['_private_dir']);
    $on = $cfg['modules']['enabled'] ?? null;
    if (!is_array($on)) $on = array_keys(array_filter($mods, fn($m) => $m['default_enabled']));
    return array_values(array_filter($on, fn($id) => isset($mods[$id]) && $mods[$id]['status'] === 'ready'));
}

/** The modules a link runs, one after the other: the enabled block modules in the saved order (the group's order).
 *  Modules of kind "clip_step" (interview, scales, questionnaires) run on the clip page of the PAQ runner,
 *  so if any clip_step module is enabled without PAQ, the PAQ clip-page runner is still included at its position. */
function platform_run_modules(array $cfg): array {
    $mods = platform_modules($cfg['_private_dir']);
    $out = [];
    $paqAdded = false;
    foreach (platform_enabled_modules($cfg) as $id) {
        if ($id === 'core') continue;
        if ($id === 'paq' || ($mods[$id]['kind'] ?? 'block') === 'clip_step') {
            if (!$paqAdded) { $out[] = 'paq'; $paqAdded = true; }
        } else {
            $out[] = $id;
        }
    }
    return $out;
}

/** The steps on the page of each clip in the PAQ module, in the saved order, e.g. ["interview", "paq"].
 *  Without the PAQ module the clip page still runs the enabled clip-step modules (no PAQ rating step). */
function platform_clip_steps(array $cfg, string $module = 'paq'): array {
    if ($module === 'paq' && isset($cfg['_frozen_clip_steps']) && is_array($cfg['_frozen_clip_steps'])) {
        return $cfg['_frozen_clip_steps'];
    }
    $mods = platform_modules($cfg['_private_dir']);
    $on = platform_enabled_modules($cfg);
    if ($module !== 'paq') return in_array($module, $on, true) ? [$module] : [];
    $legacy = !empty($cfg['_legacy_snapshot']);
    return array_values(array_filter($on, fn($id) => $id === 'paq'
        || (($mods[$id]['kind'] ?? '') === 'clip_step' && (!$legacy || !isset($mods[$id]['questions'])))));
}

/** Rating scales shown as steps on the clip page (manifest key "scale"): module id => ['points' => n, 'items' => [keys], 'subscales' => ..., 'total' => bool]. */
function platform_clip_scales(array $cfg): array {
    if (isset($cfg['_frozen_clip_scales']) && is_array($cfg['_frozen_clip_scales'])) {
        return $cfg['_frozen_clip_scales'];
    }
    $mods = platform_modules($cfg['_private_dir']);
    $res = [];
    foreach (platform_clip_steps($cfg) as $id) if (!empty($mods[$id]['scale'])) $res[$id] = $mods[$id]['scale'];
    return $res;
}

/** Questionnaires shown as steps on the clip page (manifest key "questions"): module id => normalised question list. */
function platform_clip_questions(array $cfg): array {
    if (isset($cfg['_frozen_clip_questions']) && is_array($cfg['_frozen_clip_questions'])) {
        return $cfg['_frozen_clip_questions'];
    }
    $mods = platform_modules($cfg['_private_dir']);
    $res = [];
    foreach (platform_clip_steps($cfg) as $id) {
        if (!empty($mods[$id]['questions']) && !empty($mods[$id]['_survey']['valid'])) $res[$id] = $mods[$id]['_survey']['questions'];
    }
    return $res;
}

/**
 * Validate and normalize submitted answers against a question schema.
 * Shared by clip_step questionnaire modules and legacy survey_sessions.
 */
function platform_validate_questions(array $questions, array $given): array {
    $out = [];
    foreach ($questions as $q) {
        $qid = $q['id'];
        $req = $q['required'] !== false;
        $raw = $given[$qid] ?? null;

        if ($q['type'] === 'text') {
            $val = is_string($raw) ? trim(str_replace("\r\n", "\n", $raw)) : '';
            if ($val === '') {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (mb_strlen($val) > (int)($q['max_length'] ?? 500)) {
                throw new DomainException("400|answer for $qid exceeds max length " . (int)($q['max_length'] ?? 500));
            }
            $out[$qid] = $val;
        } elseif ($q['type'] === 'single') {
            if ($raw === null || $raw === '') {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (!is_string($raw) || !in_array($raw, $q['options'], true)) {
                throw new DomainException("400|invalid option for $qid");
            }
            $out[$qid] = $raw;
        } elseif ($q['type'] === 'multiple') {
            if ($raw === null || $raw === []) {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (!is_array($raw)) throw new DomainException("400|answer for $qid must be a list");
            $picked = [];
            foreach ($raw as $v) {
                if (!is_string($v) || !in_array($v, $q['options'], true)) {
                    throw new DomainException("400|invalid option for $qid");
                }
                if (!in_array($v, $picked, true)) $picked[] = $v;
            }
            if (!$picked && $req) throw new DomainException("400|answer for $qid is required");
            $out[$qid] = $picked ? json_encode($picked, JSON_UNESCAPED_UNICODE) : null;
        } elseif ($q['type'] === 'scale') {
            if ($raw === null || $raw === '') {
                if ($req) throw new DomainException("400|answer for $qid is required");
                $out[$qid] = null;
                continue;
            }
            if (!is_int($raw) || $raw < 1 || $raw > (int)$q['points']) {
                throw new DomainException("400|rating for $qid must be a whole number from 1 to {$q['points']}");
            }
            $out[$qid] = (string)$raw;
        }
    }
    return $out;
}

/** The first module a link runs (the one with the consent and the questions about the participant). Null if none is enabled. */
function platform_active_module(array $cfg): ?string {
    $on = platform_enabled_modules($cfg);
    $run = platform_run_modules($cfg);
    return $run[0] ?? null;
}

function platform_module_enabled(array $cfg, string $id): bool {
    return in_array($id, platform_enabled_modules($cfg), true);
}

// ------------------------------------------------------------------ settings store

function platform_overrides(PDO $pdo, ?string $gcode = null): array {
    try {
        if ($gcode === null) {
            $rows = $pdo->query('SELECT skey, svalue FROM settings')->fetchAll();
        } else {
            $st = $pdo->prepare('SELECT skey, svalue FROM group_settings WHERE gcode = ?');
            $st->execute([$gcode]);
            $rows = $st->fetchAll();
        }
    } catch (Throwable $e) {
        return [];                                  // table missing: setup.php has not been run yet
    }
    $out = [];
    foreach ($rows as $r) $out[$r['skey']] = json_decode($r['svalue'], true);
    return $out;
}

/** Apply overrides (key => value) to a configuration. Unknown keys are ignored. */
function platform_apply_overrides(array $cfg, array $ov, array $defs): array {
    foreach ($ov as $k => $v) {
        if ($k === 'modules.enabled') { $cfg['modules']['enabled'] = array_values(array_filter((array)$v, 'is_string')); continue; }
        if (!isset($defs[$k])) continue;
        [$sec, $key] = explode('.', $k, 2);
        $cfg[$sec][$key] = $v;
    }
    return $cfg;
}

function platform_db_terms(PDO $pdo): array {
    try {
        $rows = $pdo->query('SELECT item_key, lang, term, verified, source FROM paq_terms')->fetchAll();
    } catch (Throwable $e) {
        return [];
    }
    $t = [];
    foreach ($rows as $r) $t[$r['item_key']][$r['lang']] = ['term' => $r['term'], 'verified' => (int)$r['verified'] === 1, 'source' => (string)$r['source']];
    return $t;
}

function platform_text_overrides(PDO $pdo): array {
    try {
        $rows = $pdo->query('SELECT lang, tkey, tvalue FROM text_overrides')->fetchAll();
    } catch (Throwable $e) {
        return [];
    }
    $t = [];
    foreach ($rows as $r) $t[$r['lang']][$r['tkey']] = $r['tvalue'];
    return $t;
}

/**
 * The effective configuration: config.ini + settings, terms and texts from the database.
 * If the combination is invalid, the database settings are ignored (and logged), so that a bad value can
 * never take the site down; the admin area validates before saving.
 */
function platform_apply_db(array $cfg, PDO $pdo): array {
    $defs = platform_settings_defs($cfg['_private_dir']);
    $base = $cfg;
    $terms = platform_db_terms($pdo);
    if ($terms) $base['_terms'] = $terms;
    $base['_texts'] = platform_text_overrides($pdo);
    $new = platform_apply_overrides($base, platform_overrides($pdo), $defs);
    $errors = platform_validate($new);
    if ($errors) {
        error_log('[paq] settings from the admin area ignored: ' . implode('; ', $errors));
        return $base;
    }
    return $new;
}

/** Settings a group may change: all declared settings except those marked "per_group": false. */
function platform_group_defs(string $privateDir): array {
    return array_filter(platform_settings_defs($privateDir), fn($d) => ($d['per_group'] ?? true) !== false);
}

/**
 * Settings, texts and modules of one group (stored in the database, edited under Groups in the admin area), on top of the
 * study-wide configuration. Precedence: [group.NAME] in config.ini > group (database) > study (database) > config.ini.
 * An invalid result is ignored and logged.
 */
function platform_apply_group_db(array $cfg, PDO $pdo, ?string $code): array {
    $g = paq_normalise_code((string)$code);
    if ($g === '') return $cfg;
    $new = platform_apply_overrides($cfg, platform_overrides($pdo, $g), platform_group_defs($cfg['_private_dir']));
    try {
        $st = $pdo->prepare('SELECT lang, tkey, tvalue FROM group_texts WHERE gcode = ?');
        $st->execute([$g]);
        foreach ($st->fetchAll() as $r) $new['_texts'][$r['lang']][$r['tkey']] = $r['tvalue'];
    } catch (Throwable $e) { /* table missing before setup.php was run */ }
    $errors = platform_validate($new);
    if ($errors) {
        error_log("[paq] settings of group $g ignored: " . implode('; ', $errors));
        $cfg['_gcode'] = $g;
        return $cfg;
    }
    $new['_gcode'] = $g;
    return $new;
}

/**
 * Ids of the clips a module offers: the group's own selection if it has one, else the study-wide selection (clip_use).
 */
function platform_clip_ids(PDO $pdo, array $cfg, string $module, ?string $audioDir = null): array {
    $ids = platform_clip_ids_raw($pdo, $cfg, $module);
    if ($audioDir === null || !$ids) return $ids;
    // clips whose audio file is missing are never offered (they stay registered but cannot be played)
    $qs = implode(',', array_fill(0, count($ids), '?'));
    $st = $pdo->prepare("SELECT clip_id, filename FROM clips WHERE clip_id IN ($qs)");
    $st->execute($ids);
    $ok = [];
    foreach ($st->fetchAll() as $r) if (is_file($audioDir . '/' . $r['filename'])) $ok[] = (int)$r['clip_id'];
    sort($ok);
    return $ok;
}

function platform_clip_ids_raw(PDO $pdo, array $cfg, string $module): array {
    $g = (string)($cfg['_gcode'] ?? '');
    if ($g !== '') {
        try {
            $st = $pdo->prepare('SELECT clip_id FROM group_clips WHERE gcode = ? AND module_id = ? ORDER BY clip_id');
            $st->execute([$g, $module]);
            $own = array_map('intval', $st->fetchAll(PDO::FETCH_COLUMN));
            if ($own) return $own;
        } catch (Throwable $e) { /* table missing */ }
    }
    $st = $pdo->prepare('SELECT clip_id FROM clip_use WHERE module_id = ? ORDER BY clip_id');
    $st->execute([$module]);
    return array_map('intval', $st->fetchAll(PDO::FETCH_COLUMN));
}

/** Problems of an effective configuration (empty list = valid). */
function platform_validate(array $cfg): array {
    try {
        paq_validate_config($cfg, false);
    } catch (ConfigError $e) {
        return [$e->getMessage()];
    }
    $e = [];
    if (platform_module_enabled($cfg, 'paq')) {
        $terms = paq_terms($cfg);
        foreach ($cfg['study']['languages'] as $l) {
            foreach (PAQ_KEYS as $k) {
                if (($terms[$k][$l]['term'] ?? '') === '') $e[] = "PAQ term for $k in language $l is missing";
            }
        }
        if (!$e && $cfg['paq']['require_verified_terms'] && !in_array($cfg['study']['default_language'], paq_verified_languages($cfg), true))
            $e[] = 'the default language has unverified PAQ terms, but "offer only languages with verified terms" is on';
    }
    return $e;
}

/** Parse and check one submitted value: [value, error or null]. */
function platform_parse_value(array $d, $raw): array {
    switch ($d['type']) {
        case 'bool':
            return [$raw === '1' || $raw === 1 || $raw === true, null];
        case 'int':
            if (!is_scalar($raw) || !preg_match('/^-?\d+$/', trim((string)$raw))) return [null, 'must be a whole number'];
            $v = (int)trim((string)$raw);
            break;
        case 'float':
            if (!is_scalar($raw) || !is_numeric(trim((string)$raw))) return [null, 'must be a number'];
            $v = (float)trim((string)$raw);
            break;
        case 'string':
            if (!is_scalar($raw)) return [null, 'invalid'];
            $v = trim((string)$raw);
            if (mb_strlen($v) > ($d['max'] ?? 200)) return [null, 'too long'];
            return [$v, null];
        case 'enum':
            if (!is_scalar($raw) || !in_array((string)$raw, $d['options'], true)) return [null, 'not an allowed value'];
            return [(string)$raw, null];
        case 'enum_multi':
            $a = is_array($raw) ? array_values($raw) : [];
            if (!$a) return [null, 'choose at least one'];
            foreach ($a as $x) if (!is_string($x) || !in_array($x, $d['options'], true)) return [null, 'not an allowed value'];
            return [array_values(array_unique($a)), null];
        case 'angles':
            $parts = paq_split_list((string)(is_scalar($raw) ? $raw : ''));
            if (count($parts) !== 8 || count(array_filter($parts, 'is_numeric')) !== 8) return [null, 'needs 8 numbers separated by |'];
            return [array_map('floatval', $parts), null];
        default:
            return [null, 'unknown setting type'];
    }
    if (isset($d['min']) && $v < $d['min']) return [null, "must be at least {$d['min']}"];
    if (isset($d['max']) && $v > $d['max']) return [null, "must be at most {$d['max']}"];
    return [$v, null];
}

/** Write overrides (key => value) for the given keys; keys not in $overrides are removed (back to config.ini). */
function platform_store_overrides(PDO $pdo, array $keys, array $overrides, ?string $gcode = null): void {
    paq_begin($pdo);
    try {
        if ($gcode === null) {
            $del = $pdo->prepare('DELETE FROM settings WHERE skey = ?');
            $ins = $pdo->prepare('INSERT INTO settings (skey, svalue, updated_at) VALUES (?,?,?)');
        } else {
            $del = $pdo->prepare('DELETE FROM group_settings WHERE skey = ? AND gcode = ' . $pdo->quote($gcode));
            $ins = $pdo->prepare('INSERT INTO group_settings (skey, svalue, updated_at, gcode) VALUES (?,?,?,' . $pdo->quote($gcode) . ')');
        }
        foreach ($keys as $k) {
            $del->execute([$k]);
            if (array_key_exists($k, $overrides)) $ins->execute([$k, json_encode($overrides[$k], JSON_UNESCAPED_UNICODE), paq_now()]);
        }
        paq_commit($pdo);
    } catch (Throwable $e) {
        paq_rollback($pdo);
        throw $e;
    }
}

// ------------------------------------------------------------------ interface texts

/** Merge {lang: {key: text}} layers in order; later layers win per (lang, key). */
function platform_merge_texts(array ...$layers): array {
    $out = [];
    foreach ($layers as $layer) {
        foreach ($layer as $lang => $map) {
            if (!is_array($map)) continue;
            foreach ($map as $k => $v) $out[$lang][$k] = $v;
        }
    }
    return $out;
}

/**
 * Validated per-module, per-language text files from private/modules/<id>/texts/<lang>.json.
 * Loads 'core' first, then other modules in sorted order. Invalid files or entries are logged and skipped.
 */
function platform_module_texts(string $privateDir, ?array $modules = null, ?array $langs = null): array {
    $modDir = $privateDir . '/modules';
    if (!is_dir($modDir)) return [];
    $allMods = platform_modules($privateDir);
    $found = [];
    foreach (glob($modDir . '/*', GLOB_ONLYDIR) ?: [] as $dir) {
        $id = basename($dir);
        if (!preg_match('/^[a-z0-9_-]+$/i', $id)) continue;
        if ($modules !== null && !in_array($id, $modules, true)) continue;
        if (isset($allMods[$id]['_survey']) && !$allMods[$id]['_survey']['valid']) continue;
        $found[] = $id;
    }
    sort($found);
    if (in_array('core', $found, true)) {
        $found = array_merge(['core'], array_values(array_diff($found, ['core'])));
    }
    $out = [];
    foreach ($found as $id) {
        $tdir = "$modDir/$id/texts";
        if (!is_dir($tdir)) continue;
        $allowedLangs = $allMods[$id]['_survey']['languages'] ?? null;
        foreach (glob($tdir . '/*.json') ?: [] as $file) {
            $lang = basename($file, '.json');
            if (!preg_match('/^[a-z0-9_-]+$/i', $lang)) continue;
            if ($allowedLangs !== null && !in_array($lang, $allowedLangs, true)) continue;
            if ($langs !== null && !in_array($lang, $langs, true)) continue;
            $raw = json_decode((string)file_get_contents($file), true);
            if (!is_array($raw)) {
                error_log("[paq] invalid module text JSON ignored: $id/texts/$lang.json");
                continue;
            }
            foreach ($raw as $k => $v) {
                if (!is_string($k) || !preg_match('/^[a-z0-9_.-]+$/i', $k) || !is_string($v) || trim($v) === '' || mb_strlen($v) > 4000) {
                    error_log("[paq] invalid text entry ignored in $id/texts/$lang.json: " . (string)$k);
                    continue;
                }
                $out[$lang][$k] = $v;
            }
        }
    }
    return $out;
}

/** Default texts: {lang: {key: text}} from public/static/texts.json overlaid with module text files. */
function platform_default_texts(string $publicDir, ?string $privateDir = null): array {
    $f = $publicDir . '/static/texts.json';
    $t = is_file($f) ? json_decode((string)file_get_contents($f), true) : null;
    $base = is_array($t) ? $t : [];
    $priv = $privateDir ?? (is_dir(dirname($publicDir) . '/private') ? dirname($publicDir) . '/private' : null);
    return $priv !== null ? platform_merge_texts($base, platform_module_texts($priv)) : $base;
}

/** Placeholders like {n} that a text must keep. */
function platform_placeholders(string $s): array {
    preg_match_all('/\{(\w+)\}/', $s, $m);
    return array_values(array_unique($m[1]));
}

// ------------------------------------------------------------------ audio files

/** ['kind' => 'flac'|'wav', 'duration' => seconds, 'rate' => Hz] or null if the file cannot be read. */
function platform_audio_info(string $file): ?array {
    $h = @fopen($file, 'rb');
    if (!$h) return null;
    try {
        $head = fread($h, 64);
        if (strlen($head) >= 42 && substr($head, 0, 4) === 'fLaC') {
            $b = array_values(unpack('C*', substr($head, 18, 8)));
            $rate = ($b[0] << 12) | ($b[1] << 4) | ($b[2] >> 4);
            $total = (($b[3] & 0x0F) << 32) | ($b[4] << 24) | ($b[5] << 16) | ($b[6] << 8) | $b[7];
            return ['kind' => 'flac', 'rate' => $rate, 'duration' => $rate > 0 ? $total / $rate : 0.0];
        }
        if (strlen($head) >= 12 && substr($head, 0, 4) === 'RIFF' && substr($head, 8, 4) === 'WAVE') {
            fseek($h, 12);
            $byteRate = 0; $rate = 0;
            while (($ch = fread($h, 8)) !== false && strlen($ch) === 8) {
                $id = substr($ch, 0, 4);
                $size = unpack('V', substr($ch, 4, 4))[1];
                if ($id === 'fmt ') {
                    $fmt = fread($h, min($size, 16));
                    $u = unpack('Vrate/VbyteRate', substr($fmt, 4, 8));
                    $rate = $u['rate']; $byteRate = $u['byteRate'];
                    fseek($h, $size - strlen($fmt), SEEK_CUR);
                } elseif ($id === 'data') {
                    if ($byteRate <= 0) return null;
                    $bytes = ($size === 0 || $size === 0xFFFFFFFF) ? max(0, filesize($file) - ftell($h)) : $size;
                    return ['kind' => 'wav', 'rate' => $rate, 'duration' => $bytes / $byteRate];
                } else {
                    fseek($h, $size + ($size & 1), SEEK_CUR);
                }
            }
        }
        return null;
    } finally {
        fclose($h);
    }
}

/**
 * Check an uploaded audio file and move it to the audio folder.
 * FLAC files with a tag (e.g. ID3) in front of the data are cleaned. Returns [stored file name, error or null].
 */
function platform_store_audio(string $tmp, string $origName, string $audioDir, bool $isUpload = true): array {
    $name = preg_replace('/[^A-Za-z0-9._-]+/', '_', basename($origName));
    $ext = strtolower(pathinfo($name, PATHINFO_EXTENSION));
    if ($name === '' || $name[0] === '.' || !in_array($ext, ['flac', 'wav'], true)) return [null, "$origName: only .flac and .wav files are accepted"];
    if (strlen($name) > 100) return [null, "$origName: file name too long"];
    if ($isUpload && !is_uploaded_file($tmp)) return [null, "$origName: not an uploaded file"];
    $dest = $audioDir . '/' . $name;
    if (file_exists($dest)) return [null, "$name: a file with this name exists already"];
    $head = (string)file_get_contents($tmp, false, null, 0, 4096);
    $offset = 0;
    if ($ext === 'flac') {
        $offset = strpos($head, 'fLaC');
        if ($offset === false) return [null, "$name: not a FLAC file"];
    } elseif (substr($head, 0, 4) !== 'RIFF' || substr($head, 8, 4) !== 'WAVE') {
        return [null, "$name: not a WAV file"];
    }
    if (!is_dir($audioDir) && !@mkdir($audioDir, 0755, true)) return [null, 'the audio folder cannot be created'];
    if ($offset > 0) {
        if (file_put_contents($dest, (string)file_get_contents($tmp, false, null, $offset)) === false) return [null, "$name: cannot be written"];
    } elseif (!($isUpload ? @move_uploaded_file($tmp, $dest) : @copy($tmp, $dest))) {
        return [null, "$name: cannot be saved (is the audio folder writable?)"];
    }
    @chmod($dest, 0644);
    if (platform_audio_info($dest) === null) { @unlink($dest); return [null, "$name: the audio header cannot be read"]; }
    return [$name, null];
}
