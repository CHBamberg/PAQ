# Graph Report - PAQ  (2026-12-09)

## Corpus Check
- 100 files · ~109,514 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 13 file(s) not represented in the graph (top: .csv 6, (none) 4, .ini 2)

## Summary
- 1278 nodes · 3228 edges · 60 communities (47 shown, 13 thin omitted)
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 338 edges (avg confidence: 0.88)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `7c178b65`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- wave
- test_api.py
- app.js
- Modular soundscape survey tool – architecture (branch `modular-tool`)
- rgt_serve
- test_interview.py
- lib/admin.php
- test_iso_metadata.py
- rgt_report.php
- Feature Implementation Notes
- lib/report.php
- test_rgt.py
- security.php
- test_annex_a2.py
- test_annex_a2_browser.py
- platform.php
- test_comment.py
- test_required_marker_browser.py
- test_sql_injection.py
- test_admin.py
- core.php
- test_input_validation.py
- Feature roadmap — from the meeting notes (`notes.txt`)
- paq_report_data
- test_participant_id.py
- json
- sqlite3
- config.php
- csv
- test_circumplex.py
- survey_serve
- platform_modules
- subprocess
- rgt_report_analysis
- test_sequence.py
- Browser
- test_soundwalk_mode_browser.py
- Task 6: File-based module texts (phase 1)
- FormFields
- import_paq.php
- adminauth.php
- paqconf.py
- deploy.sh
- rgt.php
- setup.php
- argparse
- audio/README.md
- upload_server_files.sh
- i18n.js
- math
- export_module_texts.py
- urllib_request
- export.py
- 2. Other findings from this review
- paq_csv_safe

## God Nodes (most connected - your core abstractions)
1. `survey_serve()` - 35 edges
2. `new_page()` - 35 edges
3. `rgt_serve()` - 34 edges
4. `tx()` - 28 edges
5. `platform_modules()` - 27 edges
6. `set_setting()` - 26 edges
7. `paq_normalise_code()` - 24 edges
8. `render()` - 24 edges
9. `paq_report_data()` - 22 edges
10. `db()` - 21 edges

## Surprising Connections (you probably didn't know these)
- `How it works` --references--> `paq_iso_metadata()`  [INFERRED]
  FEATURE_NOTES.md → private/lib/config.php
- `5. Modules as text files, one file per language, publicly accessible` --references--> `paq_terms()`  [INFERRED]
  FEATURES.md → private/lib/config.php
- `Files changed` --references--> `paq_public_config()`  [INFERRED]
  FEATURE_NOTES.md → private/lib/config.php
- `Result` --references--> `paq_normalise_code()`  [INFERRED]
  SECURITY_REVIEW.md → private/lib/core.php
- `Known limitations` --references--> `paq_repeat_diff()`  [INFERRED]
  FEATURE_NOTES.md → private/lib/report.php

## Import Cycles
- None detected.

## Communities (60 total, 13 thin omitted)

### Community 0 - "wave"
Cohesion: 0.27
Nodes (7): main(), make(), write_wav(), main(), noise_interval(), ramp(), write_stereo()

### Community 1 - "test_api.py"
Cohesion: 0.20
Nodes (17): call(), opener(), rate(), sql(), start(), test_access_codes(), test_config_is_public_safe(), test_full_session() (+9 more)

### Community 2 - "app.js"
Cohesion: 0.11
Nodes (68): Admin & participant interface, Required-field markers, active, afterIdentifier(), api(), app, applyLanguage(), audioFailed() (+60 more)

### Community 3 - "Modular soundscape survey tool – architecture (branch `modular-tool`)"
Cohesion: 0.04
Nodes (40): Layers, Modular soundscape survey tool – architecture, Not done yet / open decisions, Settings, Tests, 1. One-time set-up, 2. Updating, 3. Before real data collection (+32 more)

### Community 4 - "rgt_serve"
Cohesion: 0.23
Nodes (12): paq_now(), rgt_earlier_constructs(), rgt_elapsed_min(), rgt_finish(), rgt_history(), rgt_interviewer_ok(), rgt_next_triad(), rgt_participant() (+4 more)

### Community 5 - "test_interview.py"
Cohesion: 0.28
Nodes (13): call(), clips(), set_modules(), sql(), start(), test_interview_events_are_logged_and_exported(), test_interview_is_no_block_of_its_own(), test_interview_route_refused_when_off() (+5 more)

### Community 6 - "lib/admin.php"
Cohesion: 0.11
Nodes (19): adm_audio_files(), adm_clip_modules(), adm_clip_step_error(), adm_clips(), adm_form(), adm_get_path(), adm_h(), adm_layout() (+11 more)

### Community 7 - "test_iso_metadata.py"
Cohesion: 0.10
Nodes (20): admin(), call(), clean(), reset_settings(), set_setting(), sql(), start(), stored() (+12 more)

### Community 8 - "rgt_report.php"
Cohesion: 0.07
Nodes (8): {closure#10}(), {closure#13}(), {closure#14}(), {closure#9}(), rgt_r_gibberish(), rgt_r_low(), rgt_r_secs(), rgt_r_ts()

### Community 9 - "Feature Implementation Notes"
Cohesion: 0.06
Nodes (31): Change history, Data model, Documentation checklist (when all tasks done), Feature Implementation Notes, Files changed, Files changed, Files changed, How it works (+23 more)

### Community 10 - "lib/report.php"
Cohesion: 0.08
Nodes (4): {closure#11}(), paq_mean(), paq_r(), paq_sd()

### Community 11 - "test_rgt.py"
Cohesion: 0.10
Nodes (32): count(), files(), run(), test_dry_run_writes_nothing(), test_import_and_report(), test_refuses_unknown_clip_code_and_bad_data(), test_second_import_is_refused(), Admin (+24 more)

### Community 12 - "security.php"
Cohesion: 0.16
Nodes (10): paq_get_int(), paq_get_json_input(), paq_get_string(), paq_post_int(), paq_post_string(), paq_random_token(), paq_sanitize_int(), paq_sanitize_string() (+2 more)

### Community 13 - "test_annex_a2.py"
Cohesion: 0.13
Nodes (15): admin(), call(), sql(), start(), stored(), test_columns_exist(), test_invalid_participant_type_is_null(), test_invalid_site_relation_is_null() (+7 more)

### Community 14 - "test_annex_a2_browser.py"
Cohesion: 0.15
Nodes (16): db(), default_setting(), new_page(), newest_participant(), pw(), set_setting(), site(), stored() (+8 more)

### Community 15 - "platform.php"
Cohesion: 0.13
Nodes (21): adm_base_config(), adm_save_settings(), adm_shown_defs(), adm_survey_clip_error(), platform_active_module(), platform_apply_db(), platform_apply_group_db(), platform_apply_overrides() (+13 more)

### Community 16 - "test_comment.py"
Cohesion: 0.16
Nodes (14): call(), clips(), set_modules(), sql(), start(), test_comment_in_csv_export(), test_comment_module_exists(), test_comment_route_allows_optional_empty() (+6 more)

### Community 17 - "test_required_marker_browser.py"
Cohesion: 0.08
Nodes (26): db(), fill_intro_and_volume(), new_page(), pw(), set_setting(), setup_clips(), test_admin_report_tab_paq_and_survey_test_groups_flow(), test_example_survey_browser_flow_and_language_switch() (+18 more)

### Community 18 - "test_sql_injection.py"
Cohesion: 0.18
Nodes (16): act(), counts(), guard(), new_session(), ok_answer(), raw(), setup(), sql() (+8 more)

### Community 19 - "test_admin.py"
Cohesion: 0.21
Nodes (19): act(), api(), codes_csv(), config_for(), csrf(), db(), group_post(), new_group() (+11 more)

### Community 20 - "core.php"
Cohesion: 0.11
Nodes (30): adm_clip_action(), adm_save_terms(), adm_save_texts(), adm_group_action(), adm_group_admin_action(), adm_group_modules_of(), adm_register_clip(), adm_study_texts() (+22 more)

### Community 21 - "test_input_validation.py"
Cohesion: 0.21
Nodes (15): php(), test_escape_html(), test_escape_js_is_safe_inside_an_inline_script(), test_escape_json_is_safe_inside_an_inline_script(), test_float_valid_and_invalid(), test_get_helpers_fall_back_to_the_default(), test_int_invalid(), test_int_valid() (+7 more)

### Community 22 - "Feature roadmap — from the meeting notes (`notes.txt`)"
Cohesion: 0.11
Nodes (17): 10. Nice to have: direct circumplex (x/y) rating as an alternative response format, 1. Resolved: "source of the quality of sound judgement" (the ISO item), 2. Standardized rating modules (PAQ, PRSS, ROS), 3. Free survey module (build your own questions), 4. Edit the questions of a module, 5. Modules as text files, one file per language, publicly accessible, 7. Soundwalk mode (no audio playback), 8. Further languages, standardized from the literature (+9 more)

### Community 23 - "paq_report_data"
Cohesion: 0.24
Nodes (11): paq_comments(), paq_export_participants(), paq_export_ratings(), paq_flags(), paq_interview_seconds(), paq_median(), paq_repeat_diff(), paq_report_html() (+3 more)

### Community 24 - "test_participant_id.py"
Cohesion: 0.29
Nodes (15): call(), clips(), reset_mode(), session(), setting(), sql(), stored(), test_a_later_module_takes_the_identifier_from_the_first_session() (+7 more)

### Community 25 - "json"
Cohesion: 0.22
Nodes (7): test_session_starts_with_used_clip(), get_json(), placeholders(), test_export_script_writes_and_merges_db_overrides(), test_loader_validates_and_ignores_malformed_files(), test_pilot_files_exist_and_match_placeholders(), test_precedence_and_fallback_in_config_api()

### Community 26 - "sqlite3"
Cohesion: 0.05
Nodes (54): Files changed, db(), new_page(), no_overflow(), pw(), run_survey(), set_setting(), site() (+46 more)

### Community 27 - "config.php"
Cohesion: 0.12
Nodes (26): Files changed, ConfigError, paq_angles(), paq_apply_group(), paq_clips(), paq_indoor_db(), paq_indoor_label(), paq_iso_metadata() (+18 more)

### Community 28 - "csv"
Cohesion: 0.06
Nodes (43): test_report_after_login(), admin(), assign_clips(), call(), _csrf(), csrf_token(), _report_codes(), set_setting() (+35 more)

### Community 29 - "test_circumplex.py"
Cohesion: 0.10
Nodes (18): admin(), call(), set_setting(), sql(), start_session(), test_circumplex_point_stored_with_null_items(), test_circumplex_rejects_missing_or_out_of_range(), test_items_mode_unchanged_and_per_group_override() (+10 more)

### Community 30 - "survey_serve"
Cohesion: 0.17
Nodes (22): Database schema & content tables, Groups & multi-module runs, survey_count_remaining(), survey_fully_played(), survey_next_item(), survey_presentation(), survey_serve(), survey_session() (+14 more)

### Community 31 - "platform_modules"
Cohesion: 0.29
Nodes (20): Modules & manifests, Data model & files changed, adm_page_groups(), paq_access_codes(), paq_code_is_test(), paq_code_status(), paq_code_uses(), paq_normalise_code() (+12 more)

### Community 32 - "subprocess"
Cohesion: 0.15
Nodes (9): env(), free_port(), pytest_addoption(), test_required_setting_defaults_to_true_and_is_listed(), test_iso_function(), test_delete_group_succeeds_when_survey_tables_missing(), terms(), test_fresh_database_has_all_bundled_terms() (+1 more)

### Community 33 - "rgt_report_analysis"
Cohesion: 0.26
Nodes (13): Report architecture, paq_csv_row(), rgt_export_constructs(), rgt_export_participants(), rgt_r_browser(), rgt_r_median(), rgt_r_rows(), rgt_r_short() (+5 more)

### Community 34 - "test_sequence.py"
Cohesion: 0.12
Nodes (15): click_through_rating_page(), heading(), leave_page(), pw(), test_fill_in_the_survey(), both_on(), call(), finish_paq() (+7 more)

### Community 35 - "Browser"
Cohesion: 0.31
Nodes (9): adm(), Browser, test_csrf_required(), test_login_required(), test_report_is_a_tab(), test_identifier_is_in_the_csv_exports(), test_admin_forms(), test_csv_exports_neutralise_spreadsheet_formulas() (+1 more)

### Community 36 - "test_soundwalk_mode_browser.py"
Cohesion: 0.18
Nodes (11): db(), set_setting(), sw_site(), test_group_soundwalk_setting_hides_player_for_paq_and_rgt_while_clip_group_keeps_player(), test_group_soundwalk_survey_with_assigned_recordings_hides_player(), test_soundwalk_clip_steps_combination_prss_ros_comment(), test_soundwalk_gps_permission_denied_proceeds_without_gps(), test_soundwalk_group_mode_transition_and_multi_module_sequence() (+3 more)

### Community 37 - "Task 6: File-based module texts (phase 1)"
Cohesion: 0.31
Nodes (10): File-based module texts, Configuration & CLI, Files changed, How it works, Known limitations (phase 1), Task 6: File-based module texts (phase 1), Tests, platform_default_texts() (+2 more)

### Community 41 - "paqconf.py"
Cohesion: 0.23
Nodes (7): main(), natural(), set_ini_value(), angles(), clips(), load_ini(), _strip()

### Community 42 - "deploy.sh"
Cohesion: 0.70
Nodes (4): inside(), relpath(), deploy.sh script, squash()

### Community 43 - "rgt.php"
Cohesion: 0.21
Nodes (12): {closure#1}(), rgt_check_repetition(), rgt_clips_fully_played(), rgt_cosine(), rgt_greedy_cover(), rgt_normalise(), rgt_plan_triads(), rgt_stop_reason() (+4 more)

### Community 45 - "argparse"
Cohesion: 0.38
Nodes (4): lower_bound(), main(), search(), main()

### Community 54 - "math"
Cohesion: 0.24
Nodes (4): _call(), test_italian_language_switcher_in_browser(), test_italian_offered_in_api_and_iso_angles_computed(), test_italian_texts_terms_and_angles_files()

### Community 55 - "export_module_texts.py"
Cohesion: 0.29
Nodes (4): classify_key(), export_module_texts(), load_db_overrides(), main()

### Community 57 - "export.py"
Cohesion: 0.38
Nodes (3): iso(), main(), read()

### Community 58 - "2. Other findings from this review"
Cohesion: 0.33
Nodes (6): paq_security_headers(), 2. Other findings from this review, Added later: participant identifier, Fixed in this branch, Seen while reading the code (not changed, not tested in depth), test_csv_safe_helper_leaves_numbers_and_normal_text_alone()

### Community 59 - "paq_csv_safe"
Cohesion: 0.40
Nodes (5): Known limitations, Researcher guide: adding a questionnaire module, Task 7: Generic JSON questionnaire modules (`kind: "survey"`), 6. Free-text comment module, paq_csv_safe()

## Knowledge Gaps
- **13 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Fixed in this branch` connect `2. Other findings from this review` to `Browser`, `paq_csv_safe`?**
  _High betweenness centrality (0.271) - this node is a cross-community bridge._
- **Are the 26 inferred relationships involving `survey_serve()` (e.g. with `Admin & participant interface` and `Data model & files changed`) actually correct?**
  _`survey_serve()` has 26 INFERRED edges - model-reasoned connections that need verification._
- **Should `app.js` be split into smaller, more focused modules?**
  _Cohesion score 0.10641627543035993 - nodes in this community are weakly interconnected._
- **Why does `paq_csv_safe()` connect `paq_csv_safe` to `rgt_report_analysis`, `lib/report.php`, `2. Other findings from this review`?**
  _High betweenness centrality (0.207) - this node is a cross-community bridge._
- **Should `Modular soundscape survey tool – architecture (branch `modular-tool`)` be split into smaller, more focused modules?**
  _Cohesion score 0.044444444444444446 - nodes in this community are weakly interconnected._
- **Why does `test_csv_safe_helper_leaves_numbers_and_normal_text_alone()` connect `2. Other findings from this review` to `json`, `test_sql_injection.py`?**
  _High betweenness centrality (0.206) - this node is a cross-community bridge._
- **Should `lib/admin.php` be split into smaller, more focused modules?**
  _Cohesion score 0.10634920634920635 - nodes in this community are weakly interconnected._