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
        'demographics' => false, 'listening_situation' => false];
    $raw['paq'] = ($raw['paq'] ?? []) + ['terms_file' => 'data/paq_terms.csv', 'item_order' => 'participant',
        'require_verified_terms' => false];
    $raw['attention'] = ($raw['attention'] ?? []) + ['enabled' => false, 'n_repeats' => 1, 'min_gap' => 3,
        'max_mean_abs_diff' => 1.5];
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
        'stimuli' => ['clips_file', 'n_clips', 'clip_duration_s', 'clips_per_participant', 'volume_clip',
                      'randomise_order', 'require_full_play'],
        'headphone_check' => ['enabled', 'n_trials', 'pass_min_correct'],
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
    if (!is_int($c['stimuli']['n_clips']) || $c['stimuli']['n_clips'] < 1) $e[] = '[stimuli] n_clips must be a positive whole number';
    if (!is_numeric($c['stimuli']['clip_duration_s']) || $c['stimuli']['clip_duration_s'] <= 0) $e[] = '[stimuli] clip_duration_s must be positive';
    $cpp = $c['stimuli']['clips_per_participant'];
    if (!is_int($cpp) || $cpp < 0 || $cpp > $c['stimuli']['n_clips']) $e[] = '[stimuli] clips_per_participant must be 0 (all) or between 1 and n_clips';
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
    $hp = $c['headphone_check'];
    if ($hp['enabled'] && ($hp['pass_min_correct'] < 1 || $hp['pass_min_correct'] > $hp['n_trials']))
        $e[] = 'pass_min_correct must be between 1 and n_trials';
    $ac = $c['access'];
    if (!is_numeric($ac['min_play_fraction']) || $ac['min_play_fraction'] < 0 || $ac['min_play_fraction'] > 1)
        $e[] = '[access] min_play_fraction must be between 0 and 1';
    if (!is_int($ac['max_sessions_per_ip_hour']) || $ac['max_sessions_per_ip_hour'] < 0)
        $e[] = '[access] max_sessions_per_ip_hour must be 0 or a positive whole number';

    $drv = $c['server']['db_driver'];
    if (!in_array($drv, ['mysql', 'sqlite'], true)) $e[] = '[server] db_driver must be "mysql" or "sqlite"';
    if ($drv === 'sqlite' && empty($c['server']['db_path'])) $e[] = '[server] db_path missing';
    if ($drv === 'mysql' && empty($c['server']['db_credentials'])) $e[] = '[server] db_credentials missing';

    if ($checkFiles && !$e) {
        foreach (['clips_file' => $c['stimuli']['clips_file'], 'terms_file' => $c['paq']['terms_file']] as $p) {
            if (!is_file(paq_path($c, $p))) $e[] = "file not found: $p";
        }
        if (!$e) {
            $clips = paq_clips($c);
            if (count($clips) !== (int)$c['stimuli']['n_clips'])
                $e[] = 'clips_file has ' . count($clips) . ' clips, n_clips is ' . $c['stimuli']['n_clips'];
            $ids = array_column($clips, 'clip_id');
            if (count(array_unique($ids)) !== count($ids) || min($ids ?: [1]) < 1 || max($ids ?: [1]) >= 1000)
                $e[] = 'clip_id values must be unique whole numbers between 1 and 999';
            if (count(array_unique(array_column($clips, 'filename'))) !== count($clips)) $e[] = 'clips_file lists a file name twice';
            $terms = paq_terms($c);
            foreach ($c['study']['languages'] as $l) {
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
    return [
        'languages' => $langs,
        'default_language' => in_array($c['study']['default_language'], $langs, true) ? $c['study']['default_language'] : $langs[0],
        'clip_duration_s' => $c['stimuli']['clip_duration_s'],
        'require_full_play' => (bool)$c['stimuli']['require_full_play'],
        'allow_replay' => (bool)($c['stimuli']['allow_replay'] ?? true),
        'items' => $items,
        'headphone_check' => ['enabled' => (bool)$c['headphone_check']['enabled'],
                              'n_trials' => $c['headphone_check']['n_trials']],
        'block_mobile' => (bool)$c['device']['block_mobile'],
        'require_code' => (bool)$c['access']['require_code'],
        'interface' => ['pause_when_hidden' => (bool)$c['interface']['pause_when_hidden'],
                        'pause_on_blur' => (bool)$c['interface']['pause_on_blur'],
                        'demographics' => (bool)$c['interface']['demographics'],
                        'listening_situation' => (bool)$c['interface']['listening_situation']],
        'group' => $c['_group'] ?? null,
        // the volume clip is played on the volume-setting page
        'calibration_url' => 'audio/' . rawurlencode((string)$c['stimuli']['volume_clip']),
    ];
}

/** Keys that a [group.NAME] section may change. */
const PAQ_GROUP_KEYS = ['interface.pause_when_hidden', 'interface.pause_on_blur', 'access.min_play_fraction',
    'access.max_sessions_per_ip_hour', 'stimuli.clips_per_participant'];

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
