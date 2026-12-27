# Roblox QA suite build notes (RP-31)

- Started. Copied check8 harness to selftest/ref_harness for reference.
- Runtime double + generic bundle loader work: boot of CrateCrew.rbxlx reproduces PortalMatchMenu:275 error.
- scanner.py: strip_code, freshness, readonly, syntax, config-key analysis (Install() extensions, dynamic subtables, dictionary heuristic, guarded reads -> warning).
- NOTE: Crate Crew bot is editing /workspace/crate-crew/src live (TeamModes/JumpPower fixes appeared ~11:2x). Self-test uses frozen check8 v59 snapshot (selftest/snapshot_check8) which still has both bugs.
- Fixed catastrophic regex in Install() detection; cached strip_code.
- scanner: remotes/assets/stale tests/owner detection added. Snapshot check8 static: config blockers = TeamModes x2, TeamColors x2, JumpPower x1; badge 0 (Kicks25); stale admin test paths x2.
- harness stages written: common, fuzzer, ui_audit, leak_watch, chaos (with remote delay via W.deliver), squad_playtest, qa_run driver. Smoke driver run works.
- Scope expansion (chaos, perf linter, live asset verify, QATelemetry, studio checklist) to be added.
- Phase 1 full3 done (FAIL 7 blockers, 348s). Phase 2 added: monetization_audit.py, harness/datastore_test.luau (separate luau process in work/ds_harness, parallel with main harness), changelog.py -> WHATS_NEW.md; wired in run_qa.py/report.py; README.md written. Backups: selftest/run_qa.phase1.bak, selftest/report.phase1.bak.
- Phase 2 smoke (phase2_smoke, baseline full3): 36s, FAIL 7 blockers / 20 warnings (5 new monetization placeholder-id warnings). Monetization WARN, DataStore PASS 9/9. Wipe detection verified on a deliberately broken copy (/tmp/dsbad).
- datastore_test: client scripts destroyed in StarterPlayerScripts/StarterGui for speed (destroying the StarterPlayerScripts container itself hangs the runtime).
