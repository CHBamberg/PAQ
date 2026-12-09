<?php
// Immutable legacy definition of example_survey as it existed in 7c178b6 (before conversion
// to the fixed ISO/TS 12913-2 clip_step module). Used ONLY for historical survey_sessions
// (S-... pids) and legacy survey_answers reporting/export so underway S-... sessions and
// historical answers keep their exact original questions, options, and translations.

declare(strict_types=1);

function legacy_example_survey_info(): array {
    return [
        'valid' => true,
        'errors' => [],
        'languages' => ['en', 'de', 'it'],
        'lang_errors' => [],
        'questions' => [
            ['id' => 'visit_purpose', 'type' => 'single', 'required' => true, 'options' => ['walk', 'commute', 'rest', 'other']],
            ['id' => 'noticed_sounds', 'type' => 'multiple', 'required' => true, 'options' => ['traffic', 'voices', 'birds', 'water', 'music']],
            ['id' => 'comfort', 'type' => 'scale', 'required' => true, 'points' => 5],
            ['id' => 'notes', 'type' => 'text', 'required' => false, 'max_length' => 500, 'multiline' => true],
        ],
    ];
}

function legacy_example_survey_texts(): array {
    return [
        'en' => [
            'example_survey_title' => 'Short Context Questionnaire',
            'example_survey_intro' => 'Please answer a few brief questions about your visit and impressions.',
            'example_survey_q_visit_purpose' => 'What was the main purpose of your visit?',
            'example_survey_q_visit_purpose_walk' => 'Taking a walk',
            'example_survey_q_visit_purpose_commute' => 'Passing through / commuting',
            'example_survey_q_visit_purpose_rest' => 'Resting or relaxing',
            'example_survey_q_visit_purpose_other' => 'Other',
            'example_survey_q_noticed_sounds' => 'Which sounds did you notice?',
            'example_survey_q_noticed_sounds_traffic' => 'Road traffic',
            'example_survey_q_noticed_sounds_voices' => 'Human voices',
            'example_survey_q_noticed_sounds_birds' => 'Birds or animals',
            'example_survey_q_noticed_sounds_water' => 'Water',
            'example_survey_q_noticed_sounds_music' => 'Music',
            'example_survey_q_comfort' => 'How comfortable did you feel here overall?',
            'example_survey_q_comfort_low' => 'Not at all comfortable',
            'example_survey_q_comfort_high' => 'Very comfortable',
            'example_survey_q_notes' => 'Any additional notes? (optional)',
        ],
        'de' => [
            'example_survey_title' => 'Kurzer Kontext-Fragebogen',
            'example_survey_intro' => 'Bitte beantworten Sie ein paar kurze Fragen zu Ihrem Aufenthalt und Ihren Eindrücken.',
            'example_survey_q_visit_purpose' => 'Was war der Hauptgrund Ihres Besuchs?',
            'example_survey_q_visit_purpose_walk' => 'Spaziergang',
            'example_survey_q_visit_purpose_commute' => 'Durchgang / Arbeitsweg',
            'example_survey_q_visit_purpose_rest' => 'Ausruhen oder Entspannen',
            'example_survey_q_visit_purpose_other' => 'Sonstiges',
            'example_survey_q_noticed_sounds' => 'Welche Geräusche haben Sie wahrgenommen?',
            'example_survey_q_noticed_sounds_traffic' => 'Straßenverkehr',
            'example_survey_q_noticed_sounds_voices' => 'Menschliche Stimmen',
            'example_survey_q_noticed_sounds_birds' => 'Vögel oder Tiere',
            'example_survey_q_noticed_sounds_water' => 'Wasser',
            'example_survey_q_noticed_sounds_music' => 'Musik',
            'example_survey_q_comfort' => 'Wie wohl haben Sie sich hier insgesamt gefühlt?',
            'example_survey_q_comfort_low' => 'Überhaupt nicht wohl',
            'example_survey_q_comfort_high' => 'Sehr wohl',
            'example_survey_q_notes' => 'Weitere Anmerkungen? (optional)',
        ],
        'it' => [
            'example_survey_title' => 'Breve questionario sul contesto',
            'example_survey_intro' => 'Rispondi ad alcune brevi domande sulla tua visita e sulle tue impressioni.',
            'example_survey_q_visit_purpose' => 'Qual era lo scopo principale della tua visita?',
            'example_survey_q_visit_purpose_walk' => 'Fare una passeggiata',
            'example_survey_q_visit_purpose_commute' => 'Passaggio / spostamento',
            'example_survey_q_visit_purpose_rest' => 'Riposo o relax',
            'example_survey_q_visit_purpose_other' => 'Altro',
            'example_survey_q_noticed_sounds' => 'Quali suoni hai notato?',
            'example_survey_q_noticed_sounds_traffic' => 'Traffico stradale',
            'example_survey_q_noticed_sounds_voices' => 'Voci umane',
            'example_survey_q_noticed_sounds_birds' => 'Uccelli o animali',
            'example_survey_q_noticed_sounds_water' => 'Acqua',
            'example_survey_q_noticed_sounds_music' => 'Musica',
            'example_survey_q_comfort' => 'Quanto ti sei sentito a tuo agio qui nel complesso?',
            'example_survey_q_comfort_low' => 'Per niente a mio agio',
            'example_survey_q_comfort_high' => 'Molto a mio agio',
            'example_survey_q_notes' => 'Altre note? (opzionale)',
        ],
    ];
}
