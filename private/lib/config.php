<?php
// Load and validate config.ini (plus the optional config.local.ini). If a value is impossible,
// the API refuses to run and names the problem, so that a typo cannot silently change sessions.

declare(strict_types=1);

final class ConfigError extends RuntimeException {}

/** The eight PAQ attributes of ISO/TS 12913-2 Method A, in the order of the circumplex (counterclockwise from "pleasant"). */
const PAQ_KEYS = ['pleasant', 'vibrant', 'eventful', 'chaotic', 'annoying', 'monotonous', 'uneventful', 'calm'];
const PAQ_DEFAULT_ANGLES = [0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0];
/** Item pairs on opposite sides of the circumplex (180 degrees apart). */
const PAQ_OPPOSITES = [['pleasant', 'annoying'], ['vibrant', 'monotonous'], ['eventful', 'uneventful'], ['calm', 'chaotic']];

/** Defaults of the [rgt] section (repertory grid module), so that older config files stay valid. */
const RGT_DEFAULTS = [
    'clip_duration_s' => 15, 'volume_seconds' => 15, 'require_full_play' => true, 'allow_replay' => true,
    'max_triads' => 19, 'randomise_clip_mapping' => true, 'randomise_order' => true, 'randomise_positions' => true,
    'min_words' => 1, 'max_words' => 0, 'max_chars' => 60, 'thinking_prompts' => true, 'no_difference_delay_s' => 120,
    'min_triads' => 6, 'consecutive_not_new' => 3, 'time_limit_min' => 50, 'no_difference_counts_as_not_new' => true,
    'similarity_backend' => 'embedding', 'threshold_embedding' => 0.85, 'threshold_text' => 0.85,
    'compare_both_orientations' => true, 'embedding_wait_s' => 20,
    'embedding_model' => 'Xenova/paraphrase-multilingual-MiniLM-L12-v2', 'interviewer_enabled' => true,
];

/**
 * ISO/TS 12913-2:2018 clause 5 b) and Annex A.3: source of the judged environment, indoor/outdoor and study type.
 * Stored on every session (participants.environment_source, environment_indoor, study_type). Invalid values in
 * the configuration fall back to the defaults (see paq_iso_metadata), they never stop the site.
 */
const ISO_META_OPTIONS = [
    'environment_source' => ['real', 'recorded', 'virtual'],
    'environment_indoor' => ['unspecified', 'indoor', 'outdoor'],
    'study_type' => ['field', 'laboratory'],
];
const ISO_META_DEFAULTS = ['environment_source' => 'recorded', 'environment_indoor' => 'unspecified', 'study_type' => 'laboratory'];

/** Active session mode: 'clip' (default) or 'soundwalk'. */
function paq_soundwalk_mode(array $cfg): string {
    return ($cfg['soundwalk']['mode'] ?? 'clip') === 'soundwalk' ? 'soundwalk' : 'clip';
}

/** Validate optional GPS payload against soundwalk settings; returns [lat, lng, acc, ts] or [null, null, null, null]. */
function paq_validate_gps(array $cfg, $rawGps, string $fallbackTs): array {
    if (paq_soundwalk_mode($cfg) !== 'soundwalk' || empty($cfg['soundwalk']['gps_enabled']) || !is_array($rawGps)) {
        return [null, null, null, null];
    }
    $lat = $rawGps['latitude'] ?? null;
    $lng = $rawGps['longitude'] ?? null;
    $acc = $rawGps['accuracy_m'] ?? null;
    $minAcc = (float)($cfg['soundwalk']['gps_accuracy_min_m'] ?? 50);
    if ((!is_int($lat) && !is_float($lat)) || !is_finite((float)$lat) || (float)$lat < -90.0 || (float)$lat > 90.0) {
        return [null, null, null, null];
    }
    if ((!is_int($lng) && !is_float($lng)) || !is_finite((float)$lng) || (float)$lng < -180.0 || (float)$lng > 180.0) {
        return [null, null, null, null];
    }
    if ($acc !== null) {
        if ((!is_int($acc) && !is_float($acc)) || !is_finite((float)$acc) || (float)$acc < 0.0) {
            return [null, null, null, null];
        }
        if ($minAcc > 0.0 && (float)$acc > $minAcc) {
            return [null, null, null, null];
        }
    }
    $ts = isset($rawGps['timestamp']) && is_string($rawGps['timestamp']) ? trim($rawGps['timestamp']) : '';
    $ts = $ts !== '' ? mb_substr($ts, 0, 40) : $fallbackTs;
    return [(float)$lat, (float)$lng, $acc !== null ? (float)$acc : null, $ts];
}

/** The three ISO metadata settings of the effective configuration, invalid values replaced by the defaults.
 *  In soundwalk mode, environment_source is forced to 'real' and study_type is forced to 'field'. */
function paq_iso_metadata(array $cfg): array {
    $out = [];
    foreach (ISO_META_DEFAULTS as $k => $def) {
        $v = $cfg['study'][$k] ?? null;
        $out[$k] = in_array($v, ISO_META_OPTIONS[$k], true) ? $v : $def;
    }
    if (paq_soundwalk_mode($cfg) === 'soundwalk') {
        $out['environment_source'] = 'real';
        $out['study_type'] = 'field';
    }
    return $out;
}

/** Database value of environment_indoor: 1 indoor, 0 outdoor, null unspecified. */
function paq_indoor_db(string $v): ?int {
    return $v === 'indoor' ? 1 : ($v === 'outdoor' ? 0 : null);
}

/** Setting value of an environment_indoor database value (for reports and exports). */
function paq_indoor_label($v): string {
    return $v === null || $v === '' ? 'unspecified' : ((int)$v === 1 ? 'indoor' : 'outdoor');
}

const PAQ_RESPONSE_FORMATS = ['items', 'circumplex'];

/** Response format for the PAQ step: 'items' (default) or 'circumplex'; invalid values fall back to 'items'. */
function paq_response_format(array $cfg): string {
    $v = $cfg['paq']['response_format'] ?? 'items';
    return in_array($v, PAQ_RESPONSE_FORMATS, true) ? $v : 'items';
}

function paq_split_list(string $v): array {
    return array_values(array_filter(array_map('trim', explode('|', $v)), fn($x) => $x !== ''));
}

function paq_load_config(string $privateDir, bool $checkFiles = true): array {
    $file = $privateDir . '/config.ini';
    if (!is_file($file)) {
        throw new ConfigError("configuration file not found: $file");
    }
    $raw = parse_ini_file($file, true, INI_SCANNER_TYPED);
    if ($raw === false) {
        throw new ConfigError('config.ini could not be parsed (check quotes and brackets)');
    }
    // local overrides for testing (private/config.local.ini, not in git)
    $local = $privateDir . '/config.local.ini';
    if (is_file($local)) {
        $over = parse_ini_file($local, true, INI_SCANNER_TYPED);
        if ($over === false) throw new ConfigError('config.local.ini could not be parsed (check quotes and brackets)');
        foreach ($over as $section => $values) {
            if (is_array($values)) foreach ($values as $k => $v) $raw[$section][$k] = $v;
        }
    }
    if (isset($raw['study']['languages'])) $raw['study']['languages'] = paq_split_list((string)$raw['study']['languages']);
    foreach (($raw['iso_angles'] ?? []) as $lang => $v) {
        $parts = paq_split_list((string)$v);
        if (count($parts) !== 8 || count(array_filter($parts, 'is_numeric')) !== 8)
            throw new ConfigError("[iso_angles] $lang must list 8 numbers separated by |");
        $raw['iso_angles'][$lang] = array_map('floatval', $parts);
    }
    // optional sections and keys: defaults keep older config files valid
    $raw['access'] = ($raw['access'] ?? []) + ['require_code' => false, 'codes_file' => 'access_codes.csv',
        'max_sessions_per_ip_hour' => 0, 'min_play_fraction' => 0.0, 'site_url' => ''];
    $raw['interface'] = ($raw['interface'] ?? []) + ['pause_when_hidden' => false, 'pause_on_blur' => false,
        'demographics' => false, 'annex_a2_required' => true, 'listening_situation' => false, 'show_credits' => true,
        'participant_id' => 'off', 'participant_id_param' => 'pid'];
    $raw['paq'] = ($raw['paq'] ?? []) + ['terms_file' => 'data/paq_terms.csv', 'item_order' => 'participant',
        'response_format' => 'items', 'require_verified_terms' => false];
    $raw['attention'] = ($raw['attention'] ?? []) + ['enabled' => false, 'n_repeats' => 1, 'min_gap' => 3,
        'max_mean_abs_diff' => 1.5];
    $raw['stimuli'] = ($raw['stimuli'] ?? []) + ['volume_seconds' => 15];
    $raw['rgt'] = ($raw['rgt'] ?? []) + RGT_DEFAULTS;
    $raw['comment'] = ($raw['comment'] ?? []) + ['max_length' => 500, 'optional' => true, 'per_clip' => true];
    $raw['soundwalk'] = ($raw['soundwalk'] ?? []) + ['mode' => 'clip', 'gps_enabled' => false, 'gps_accuracy_min_m' => 50.0];
    $raw['study'] = ($raw['study'] ?? []) + ISO_META_DEFAULTS;
    $raw['iso_angles'] = $raw['iso_angles'] ?? [];
    $raw['_private_dir'] = $privateDir;
    paq_validate_config($raw, $checkFiles);
    return $raw;
}

function paq_path(array $cfg, string $rel): string {
    return ($rel !== '' && $rel[0] === '/') ? $rel : $cfg['_private_dir'] . '/' . $rel;
}

function paq_read_csv(string $file): array {
    $rows = [];
    if (($h = fopen($file, 'r')) === false) {
        throw new ConfigError("cannot read $file");
    }
    $head = fgetcsv($h, null, ',', '"', '');
    while (($r = fgetcsv($h, null, ',', '"', '')) !== false) {
        if ($r === [null]) continue;
        if (count($r) !== count($head)) throw new ConfigError("$file: a row has " . count($r) . ' columns, expected ' . count($head));
        $rows[] = array_combine($head, $r);
    }
    fclose($h);
    return $rows;
}

/** The clips of the study: list of ['clip_id' => int, 'filename' => string, 'label' => ?string]. */
function paq_clips(array $cfg): array {
    return array_map(fn($r) => [
        'clip_id' => (int)$r['clip_id'],
        'filename' => $r['filename'],
        'label' => ($r['label'] ?? '') !== '' ? $r['label'] : null,
    ], paq_read_csv(paq_path($cfg, $cfg['stimuli']['clips_file'])));
}

/** Wording of the PAQ items: [key][lang] => ['term' => string, 'verified' => bool, 'source' => string]. */
function paq_terms(array $cfg): array {
    if (isset($cfg['_terms'])) return $cfg['_terms'];        // loaded from the database (admin area)
    $terms = [];
    foreach (paq_read_csv(paq_path($cfg, $cfg['paq']['terms_file'])) as $r) {
        $terms[$r['key']][$r['lang']] = ['term' => $r['term'], 'verified' => (string)$r['verified'] === '1',
                                         'source' => $r['source'] ?? ''];
    }
    return $terms;
}

/** Languages whose eight terms are all marked verified (source: private/data/paq_terms.csv). */
function paq_verified_languages(array $cfg): array {
    $terms = paq_terms($cfg);
    return array_values(array_filter($cfg['study']['languages'], function ($l) use ($terms) {
        foreach (PAQ_KEYS as $k) if (!($terms[$k][$l]['verified'] ?? false)) return false;
        return true;
    }));
}

/** Languages offered to participants. */
function paq_offered_languages(array $cfg): array {
    return $cfg['paq']['require_verified_terms'] ? paq_verified_languages($cfg) : $cfg['study']['languages'];
}

/** The eight angles (degrees) for a language, in PAQ_KEYS order. */
function paq_angles(array $cfg, ?string $lang): array {
    return $cfg['iso_angles'][$lang ?? ''] ?? PAQ_DEFAULT_ANGLES;
}

function paq_validate_config(array $c, bool $checkFiles): void {
    $required = [
        'study' => ['config_version', 'languages', 'default_language'],
        'stimuli' => ['clips_file', 'clip_duration_s', 'clips_per_participant',
                      'randomise_order', 'require_full_play'],
        'device' => ['block_mobile'],
        'server' => ['db_driver'],
    ];
    $e = [];
    foreach ($required as $s => $keys) {
        if (!isset($c[$s])) { $e[] = "missing section [$s]"; continue; }
        foreach ($keys as $k) {
            if (!array_key_exists($k, $c[$s])) $e[] = "missing value [$s] $k";
        }
    }
    if ($e) throw new ConfigError(implode('; ', $e));

    if (!$c['study']['languages']) $e[] = '[study] languages is empty';
    if (!in_array($c['study']['default_language'], $c['study']['languages'], true))
        $e[] = 'default_language must be one of languages';
    if (!is_numeric($c['stimuli']['clip_duration_s']) || $c['stimuli']['clip_duration_s'] <= 0) $e[] = '[stimuli] clip_duration_s must be positive';
    if (!is_numeric($c['stimuli']['volume_seconds']) || $c['stimuli']['volume_seconds'] <= 0) $e[] = '[stimuli] volume_seconds must be positive';
    $cpp = $c['stimuli']['clips_per_participant'];
    if (!is_int($cpp) || $cpp < 0) $e[] = '[stimuli] clips_per_participant must be 0 (all) or a positive whole number';
    if (!in_array($c['paq']['item_order'], ['participant', 'clip', 'none'], true))
        $e[] = '[paq] item_order must be "participant", "clip" or "none"';
    foreach ($c['iso_angles'] as $lang => $angles) {
        if (!in_array($lang, $c['study']['languages'], true)) $e[] = "[iso_angles] $lang is not a study language";
    }
    $at = $c['attention'];
    if ($at['enabled']) {
        if (!is_int($at['n_repeats']) || $at['n_repeats'] < 1) $e[] = '[attention] n_repeats must be at least 1';
        if (!is_int($at['min_gap']) || $at['min_gap'] < 1) $e[] = '[attention] min_gap must be at least 1';
        if (!is_numeric($at['max_mean_abs_diff']) || $at['max_mean_abs_diff'] <= 0) $e[] = '[attention] max_mean_abs_diff must be positive';
    }
    $ac = $c['access'];
    if (!is_numeric($ac['min_play_fraction']) || $ac['min_play_fraction'] < 0 || $ac['min_play_fraction'] > 1)
        $e[] = '[access] min_play_fraction must be between 0 and 1';
    if (!is_int($ac['max_sessions_per_ip_hour']) || $ac['max_sessions_per_ip_hour'] < 0)
        $e[] = '[access] max_sessions_per_ip_hour must be 0 or a positive whole number';

    if (!in_array($c['interface']['participant_id'], ['off', 'ask', 'url'], true))
        $e[] = '[interface] participant_id must be "off", "ask" or "url"';
    if (!preg_match('/^[A-Za-z][A-Za-z0-9_]{0,29}$/', (string)$c['interface']['participant_id_param']))
        $e[] = '[interface] participant_id_param must be a short name (letters, digits, underscore)';

    $r = $c['rgt'];
    foreach (['clip_duration_s', 'volume_seconds', 'time_limit_min', 'embedding_wait_s'] as $k)
        if (!is_numeric($r[$k]) || $r[$k] <= 0) $e[] = "[rgt] $k must be positive";
    foreach (['max_triads', 'min_triads', 'consecutive_not_new', 'min_words', 'max_chars'] as $k)
        if (!is_int($r[$k]) || $r[$k] < 1) $e[] = "[rgt] $k must be a whole number of at least 1";
    foreach (['max_words', 'no_difference_delay_s'] as $k)
        if (!is_int($r[$k]) || $r[$k] < 0) $e[] = "[rgt] $k must be 0 or a positive whole number";
    foreach (['threshold_embedding', 'threshold_text'] as $k)
        if (!is_numeric($r[$k]) || $r[$k] < 0 || $r[$k] > 1) $e[] = "[rgt] $k must be between 0 and 1";
    if (!in_array($r['similarity_backend'], ['embedding', 'text'], true)) $e[] = '[rgt] similarity_backend must be "embedding" or "text"';
    if (!preg_match('~^[A-Za-z0-9._/-]+$~', (string)$r['embedding_model'])) $e[] = '[rgt] embedding_model contains invalid characters';

    $cm = $c['comment'];
    if (!is_int($cm['max_length']) || $cm['max_length'] < 100 || $cm['max_length'] > 5000)
        $e[] = '[comment] max_length must be between 100 and 5000';
    if (!is_bool($cm['optional'])) $e[] = '[comment] optional must be true or false';
    if (!is_bool($cm['per_clip'])) $e[] = '[comment] per_clip must be true or false';

    $sw = $c['soundwalk'];
    if (!in_array($sw['mode'], ['clip', 'soundwalk'], true)) $e[] = '[soundwalk] mode must be "clip" or "soundwalk"';
    if (!is_bool($sw['gps_enabled'])) $e[] = '[soundwalk] gps_enabled must be true or false';
    if (!is_numeric($sw['gps_accuracy_min_m']) || $sw['gps_accuracy_min_m'] < 0)
        $e[] = '[soundwalk] gps_accuracy_min_m must be 0 or positive';

    $drv = $c['server']['db_driver'];
    if (!in_array($drv, ['mysql', 'sqlite'], true)) $e[] = '[server] db_driver must be "mysql" or "sqlite"';
    if ($drv === 'sqlite' && empty($c['server']['db_path'])) $e[] = '[server] db_path missing';
    if ($drv === 'mysql' && empty($c['server']['db_credentials'])) $e[] = '[server] db_credentials missing';

    if ($checkFiles && !$e) {
        foreach (['clips_file' => $c['stimuli']['clips_file'], 'terms_file' => $c['paq']['terms_file']] as $p) {
            if (!is_file(paq_path($c, $p))) $e[] = "file not found: $p";
        }
        if (!$e) {
            // the clips file only seeds an empty database; the clips themselves are managed in the admin area
            $clips = paq_clips($c);
            $ids = array_column($clips, 'clip_id');
            if (count(array_unique($ids)) !== count($ids) || ($ids && (min($ids) < 1 || max($ids) >= 1000)))
                $e[] = 'clip_id values must be unique whole numbers between 1 and 999';
            if (count(array_unique(array_column($clips, 'filename'))) !== count($clips)) $e[] = 'clips_file lists a file name twice';
            $terms = paq_terms($c);
            foreach ($c['study']['languages'] as $l) {
                if (!in_array($l, ['de', 'en'], true)) continue;
                foreach (PAQ_KEYS as $k) {
                    if (($terms[$k][$l]['term'] ?? '') === '') $e[] = "paq_terms.csv: term for $k in language $l missing";
                }
            }
            if ($c['paq']['require_verified_terms'] && !in_array($c['study']['default_language'], paq_verified_languages($c), true))
                $e[] = 'require_verified_terms is on, but the default language has unverified terms (paq_terms.csv)';
        }
    }
    if ($e) throw new ConfigError(implode('; ', $e));
}

/** The settings the browser needs (no secrets, no clip labels). */
function paq_public_config(array $c): array {
    $langs = paq_offered_languages($c);
    $terms = paq_terms($c);
    $items = [];
    foreach (PAQ_KEYS as $k) {
        $items[] = ['key' => $k, 'terms' => array_map(fn($l) => $terms[$k][$l]['term'], array_combine($langs, $langs))];
    }
    $mods = platform_modules($c['_private_dir']);
    $kinds = [];
    foreach ($c['_run_modules'] ?? [] as $id) $kinds[$id] = $mods[$id]['kind'] ?? 'block';
    return [
        'module' => 'paq',
        'languages' => $langs,
        'default_language' => in_array($c['study']['default_language'], $langs, true) ? $c['study']['default_language'] : $langs[0],
        'clip_duration_s' => $c['stimuli']['clip_duration_s'],
        'require_full_play' => (bool)$c['stimuli']['require_full_play'],
        'allow_replay' => (bool)($c['stimuli']['allow_replay'] ?? true),
        'stimuli' => ['clips_per_participant' => (int)$c['stimuli']['clips_per_participant']],
        'response_format' => paq_response_format($c),
        'items' => $items,
        'block_mobile' => (bool)$c['device']['block_mobile'],
        'require_code' => (bool)$c['access']['require_code'],
        'interface' => ['pause_when_hidden' => (bool)$c['interface']['pause_when_hidden'],
                        'pause_on_blur' => (bool)$c['interface']['pause_on_blur'],
                        'demographics' => (bool)$c['interface']['demographics'],
                        'annex_a2_required' => (bool)$c['interface']['annex_a2_required'],
                        'listening_situation' => (bool)$c['interface']['listening_situation'],
                        'show_credits' => (bool)$c['interface']['show_credits'],
                        'participant_id' => (string)$c['interface']['participant_id'],
                        'participant_id_param' => (string)$c['interface']['participant_id_param']],
        'group' => $c['_group'] ?? null,
        'test_group' => !empty($c['_test_group']),
        'modules' => $c['_run_modules'] ?? [],
        'module_kinds' => $kinds,
        'interviewer_enabled' => in_array('rgt', $c['_run_modules'] ?? [], true) && !empty($c['rgt']['interviewer_enabled']),
        'module_enabled' => platform_module_enabled($c, 'paq'),
        'texts' => $c['_texts'] ?? new stdClass(),
        'volume_seconds' => (float)$c['stimuli']['volume_seconds'],
        'soundwalk_mode' => paq_soundwalk_mode($c),
        'gps_enabled' => (paq_soundwalk_mode($c) === 'soundwalk' && !empty($c['soundwalk']['gps_enabled'])),
        'gps_accuracy_min_m' => (float)($c['soundwalk']['gps_accuracy_min_m'] ?? 50),
    ];
}

/** Keys that a [group.NAME] section may change. */
const PAQ_GROUP_KEYS = ['interface.pause_when_hidden', 'interface.pause_on_blur', 'access.min_play_fraction',
    'access.max_sessions_per_ip_hour', 'stimuli.clips_per_participant', 'paq.response_format',
    'soundwalk.mode', 'soundwalk.gps_enabled', 'soundwalk.gps_accuracy_min_m',
    'rgt.max_triads', 'rgt.min_triads', 'rgt.consecutive_not_new', 'rgt.time_limit_min', 'rgt.no_difference_delay_s', 'rgt.thinking_prompts',
    'study.environment_source', 'study.environment_indoor', 'study.study_type'];

/**
 * Settings for one group: [group.NAME] in config.ini, where NAME is the note of the
 * participant's code in access_codes.csv (e.g. [group.test]). Lines have the form
 * "section.key = value"; only the keys in PAQ_GROUP_KEYS are used. If the result is not
 * a valid configuration, the group settings are ignored (and logged).
 */
function paq_apply_group(array $cfg, ?string $code): array {
    if ($code === null || $code === '') return $cfg;
    $row = paq_access_codes($cfg)[paq_normalise_code($code)] ?? null;
    $name = trim((string)($row['note'] ?? ''));
    if ($name === '' || !isset($cfg["group.$name"]) || !is_array($cfg["group.$name"])) return $cfg;
    $new = $cfg;
    foreach ($cfg["group.$name"] as $k => $v) {
        if (!in_array($k, PAQ_GROUP_KEYS, true)) { error_log("[paq] [group.$name] $k cannot be set per group"); continue; }
        [$sec, $key] = explode('.', $k, 2);
        $new[$sec][$key] = $v;
    }
    try { paq_validate_config($new, false); }
    catch (ConfigError $e) { error_log("[paq] [group.$name] ignored: " . $e->getMessage()); return $cfg; }
    $new['_group'] = $name;
    return $new;
}
