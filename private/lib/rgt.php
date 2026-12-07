<?php
// Repertory grid module (RGT): triad design, stopping rule, repetition check, public configuration.
// Ported from the standalone rtg_create_labels site. Sessions, triads and answers live in the rgt_* tables;
// the recordings are the platform's clips (admin > Clips, column RGT).

declare(strict_types=1);

// ------------------------------------------------------------------ triad design

/**
 * A set of triads over the numbers 1..n in which every pair appears at least once.
 * Precomputed minimal sets for 3..24 come from private/data/triad_sets.json (scripts/make_triad_sets_json.py);
 * for more clips a valid, not minimal, set is built greedily.
 * Returns a list of [set_number, a, b, c].
 */
function rgt_triad_design(array $cfg, int $n): array {
    if ($n < 3) throw new RuntimeException('the repertory grid needs at least 3 recordings');
    $file = $cfg['_private_dir'] . '/data/triad_sets.json';
    $known = is_file($file) ? json_decode((string)file_get_contents($file), true) : null;
    $triads = $known[(string)$n] ?? null;
    if (!$triads) $triads = rgt_greedy_cover($n);
    $out = [];
    foreach ($triads as $i => $t) $out[] = [$i + 1, (int)$t[0], (int)$t[1], (int)$t[2]];
    return $out;
}

function rgt_greedy_cover(int $n): array {
    $uncovered = [];
    for ($a = 1; $a < $n; $a++) for ($b = $a + 1; $b <= $n; $b++) $uncovered["$a-$b"] = true;
    $use = array_fill(1, $n, 0);
    $triads = [];
    while ($uncovered) {
        $best = null; $bestKey = null;
        for ($a = 1; $a <= $n - 2; $a++) for ($b = $a + 1; $b <= $n - 1; $b++) for ($c = $b + 1; $c <= $n; $c++) {
            $gain = (int)isset($uncovered["$a-$b"]) + (int)isset($uncovered["$a-$c"]) + (int)isset($uncovered["$b-$c"]);
            if ($gain === 0) continue;
            $key = [$gain, -($use[$a] + $use[$b] + $use[$c])];          // most new pairs, then the least used clips
            if ($bestKey === null || $key > $bestKey) { $best = [$a, $b, $c]; $bestKey = $key; }
        }
        [$a, $b, $c] = $best;
        unset($uncovered["$a-$b"], $uncovered["$a-$c"], $uncovered["$b-$c"]);
        $use[$a]++; $use[$b]++; $use[$c]++;
        $triads[] = $best;
    }
    return $triads;
}

/**
 * Plan the triads for one participant. The real clips are randomly assigned to the numbers 1..n of the design,
 * then the triad order and the positions within each triad are shuffled.
 * Returns [mapping (design number => clip_id), plan (list of order_index, set_number, clips)].
 */
function rgt_plan_triads(array $design, array $clipIds, int $maxTriads, bool $randMapping, bool $randOrder, bool $randPositions): array {
    sort($clipIds);
    if ($randMapping) shuffle($clipIds);
    $mapping = [];
    foreach ($clipIds as $i => $id) $mapping[$i + 1] = $id;
    if ($randOrder) shuffle($design);
    $design = array_slice($design, 0, $maxTriads);
    $plan = [];
    foreach ($design as $i => [$setNo, $a, $b, $c]) {
        $els = [$mapping[$a], $mapping[$b], $mapping[$c]];
        if ($randPositions) shuffle($els);
        $plan[] = ['order_index' => $i + 1, 'set_number' => $setNo, 'clips' => $els];
    }
    return [$mapping, $plan];
}

// ------------------------------------------------------------------ stopping rule

function rgt_trailing_not_new(array $history): int {
    $n = 0;
    for ($i = count($history) - 1; $i >= 0; $i--) {
        if ($history[$i]) break;
        $n++;
    }
    return $n;
}

/** $history: one bool per completed triad (true = new construct). Returns a reason or null. */
function rgt_stop_reason(array $history, float $elapsedMin, int $minTriads, int $consecutive, int $maxTriads, float $timeLimitMin): ?string {
    $n = count($history);
    if ($n >= $maxTriads) return 'max_triads';
    if ($elapsedMin >= $timeLimitMin) return 'time_limit';
    if ($n >= $minTriads && rgt_trailing_not_new($history) >= $consecutive) return 'saturation';
    return null;
}

// ------------------------------------------------------------------ repetition check

function rgt_normalise(string $s): string {
    if (class_exists('Normalizer')) {           // intl extension, if installed
        $s = Normalizer::normalize($s, Normalizer::FORM_KC) ?: $s;
    }
    $s = mb_strtolower($s, 'UTF-8');
    $s = preg_replace('/[^\p{L}\p{N}\s]/u', ' ', $s);
    return trim(preg_replace('/\s+/u', ' ', $s));
}

function rgt_text_sim(string $a, string $b): float {
    if ($a === '' && $b === '') return 1.0;
    similar_text($a, $b, $pct);
    return $pct / 100;
}

function rgt_cosine(array $a, array $b): float {
    $dot = $na = $nb = 0.0;
    $n = min(count($a), count($b));
    for ($i = 0; $i < $n; $i++) {
        $dot += $a[$i] * $b[$i];
        $na += $a[$i] * $a[$i];
        $nb += $b[$i] * $b[$i];
    }
    return ($na > 0 && $nb > 0) ? $dot / (sqrt($na) * sqrt($nb)) : 0.0;
}

/**
 * Compare a new construct with the participant's earlier constructs. Poles are compared pairwise, in both
 * orientations if configured:  same = mean(sim(s1, s2), sim(c1, c2)),  swapped = mean(sim(s1, c2), sim(c1, s2)).
 * Embeddings are used when both constructs have them; otherwise text similarity.
 * $new: ['s' => string, 'c' => string, 'es' => ?array, 'ec' => ?array]; $earlier: the same plus 'id'.
 * Returns ['is_new' => bool, 'nearest' => ?int, 'score' => ?float, 'backend' => ?string].
 */
function rgt_check_repetition(array $new, array $earlier, array $cfg): array {
    if (!$earlier) return ['is_new' => true, 'nearest' => null, 'score' => null, 'backend' => null];
    $r = $cfg['rgt'];
    $both = (bool)$r['compare_both_orientations'];
    $s1 = rgt_normalise($new['s']);
    $c1 = rgt_normalise($new['c']);
    $useEmb = $r['similarity_backend'] === 'embedding';
    $best = null;
    foreach ($earlier as $old) {
        $s2 = rgt_normalise($old['s']);
        $c2 = rgt_normalise($old['c']);
        if (($s1 === $s2 && $c1 === $c2) || ($both && $s1 === $c2 && $c1 === $s2)) {
            return ['is_new' => false, 'nearest' => $old['id'], 'score' => 1.0, 'backend' => 'identical_text'];
        }
        if ($useEmb && $new['es'] && $new['ec'] && $old['es'] && $old['ec']) {
            $backend = 'embedding';
            $same = (rgt_cosine($new['es'], $old['es']) + rgt_cosine($new['ec'], $old['ec'])) / 2;
            $swap = (rgt_cosine($new['es'], $old['ec']) + rgt_cosine($new['ec'], $old['es'])) / 2;
        } else {
            $backend = 'text';
            $same = (rgt_text_sim($s1, $s2) + rgt_text_sim($c1, $c2)) / 2;
            $swap = (rgt_text_sim($s1, $c2) + rgt_text_sim($c1, $s2)) / 2;
        }
        $score = $both ? max($same, $swap) : $same;
        $threshold = $backend === 'embedding' ? $r['threshold_embedding'] : $r['threshold_text'];
        $margin = $score - $threshold;            // relative to the threshold, so text and embedding scores can be mixed
        if ($best === null || $margin > $best['margin']) {
            $best = ['margin' => $margin, 'nearest' => $old['id'], 'score' => round($score, 4), 'backend' => $backend];
        }
    }
    return ['is_new' => $best['margin'] < 0, 'nearest' => $best['nearest'], 'score' => $best['score'], 'backend' => $best['backend']];
}

// ------------------------------------------------------------------ listening check

/** Seconds since the epoch of a timestamp written by paq_now(). */
function rgt_ts(string $ts): float {
    return (float)(new DateTimeImmutable($ts))->format('U.u');
}

/**
 * Was every clip of the triad played to the end? With min_play_fraction > 0, "ended" counts only if it arrived at
 * least that share of the clip duration after the first "play" of the clip (server time), so a script cannot skip
 * the listening.
 */
function rgt_clips_fully_played(PDO $pdo, array $cfg, int $triadId, array $clipIds): bool {
    $min = (float)$cfg['access']['min_play_fraction'] * (float)$cfg['rgt']['clip_duration_s'];
    $st = $pdo->prepare('SELECT clip_id, event, logged_at FROM rgt_play_events WHERE triad_id = ? ORDER BY event_id');
    $st->execute([$triadId]);
    $first = $ended = [];
    foreach ($st->fetchAll() as $r) {
        $id = (int)$r['clip_id'];
        if ($r['event'] === 'play' && !isset($first[$id])) $first[$id] = rgt_ts($r['logged_at']);
        if ($r['event'] === 'ended') $ended[$id] = rgt_ts($r['logged_at']);
    }
    foreach ($clipIds as $id) {
        $id = (int)$id;
        if (!isset($ended[$id])) return false;
        if ($min > 0 && (!isset($first[$id]) || $ended[$id] - $first[$id] < $min)) return false;
    }
    return true;
}

// ------------------------------------------------------------------ public configuration

/** The settings the browser needs (no secrets, no clip labels). */
function rgt_public_config(array $c): array {
    $r = $c['rgt'];
    $langs = $c['study']['languages'];
    return [
        'module' => 'rgt',
        'languages' => $langs,
        'default_language' => $c['study']['default_language'],
        'clip_duration_s' => (float)$r['clip_duration_s'],
        'volume_seconds' => (float)$r['volume_seconds'],
        'require_full_play' => (bool)$r['require_full_play'],
        'allow_replay' => (bool)$r['allow_replay'],
        'labels' => ['min_words' => (int)$r['min_words'], 'max_words' => (int)$r['max_words'], 'max_chars' => (int)$r['max_chars']],
        'block_mobile' => (bool)$c['device']['block_mobile'],
        'require_code' => (bool)$c['access']['require_code'],
        'interface' => ['pause_when_hidden' => (bool)$c['interface']['pause_when_hidden'],
                        'pause_on_blur' => (bool)$c['interface']['pause_on_blur'],
                        'demographics' => (bool)$c['interface']['demographics'],
                        'listening_situation' => (bool)$c['interface']['listening_situation'],
                        'show_credits' => (bool)$c['interface']['show_credits'],
                        'participant_id' => (string)$c['interface']['participant_id'],
                        'participant_id_param' => (string)$c['interface']['participant_id_param'],
                        'thinking_prompts' => (bool)$r['thinking_prompts'],
                        'no_difference_delay_s' => (int)$r['no_difference_delay_s']],
        'group' => $c['_group'] ?? null,
        'test_group' => !empty($c['_test_group']),
        'modules' => $c['_run_modules'] ?? [],
        'module_kinds' => array_map(fn($id) => (platform_modules($c['_private_dir'])[$id]['kind'] ?? 'block'), array_combine($c['_run_modules'] ?? [], $c['_run_modules'] ?? [])),
        'module_enabled' => true,
        'texts' => $c['_texts'] ?? new stdClass(),
        'similarity' => ['backend' => $r['similarity_backend'], 'model' => $r['embedding_model'], 'wait_s' => (float)$r['embedding_wait_s']],
        'interviewer_enabled' => (bool)$r['interviewer_enabled'],
        'soundwalk_mode' => paq_soundwalk_mode($c),
        'gps_enabled' => (paq_soundwalk_mode($c) === 'soundwalk' && !empty($c['soundwalk']['gps_enabled'])),
        'gps_accuracy_min_m' => (float)($c['soundwalk']['gps_accuracy_min_m'] ?? 50),
    ];
}
