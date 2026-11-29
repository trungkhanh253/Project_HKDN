# Student photo sync with Group 1 — 2026-11-29

Branch: `feature/student-photo-sync-group1`, based on fetched `origin/main` at `0daffe7f`.

## Changes

- Complete explicit avatar removal on Android and backend: paired `photo_base64: null` / `photo_sha256: null` clears the avatar. Omitting both preserves it.
- Reject incomplete photo field pairs without replacing existing image bytes.
- Preserve nulls through the real Retrofit request converter and all deferred SQLite change serialization paths.
- Keep face-only recovery patches independent of local avatars, avoiding an unintended overwrite of server photos.
- Remove student device file paths from outgoing sync payloads.
- Add regression tests for removal, metadata preservation, deferred replay, HTTP serialization, corrupt-file quarantine/retry, and media recovery.
- Reset the visible student-profile avatar to its placeholder when a synchronized removal or unreadable replacement arrives; do not leave the old bitmap on screen.
- Add opt-in `StudentPhotoSyncDeviceTest` scenarios for actual HTTP and independent Android databases.
- Persist the server-owned `photo_deleted` flag so legacy recovery cannot resurrect an explicitly removed avatar; metadata edits retain it and a replacement image clears it.
- Mark legacy recovery uploads with `media_backfill`; refresh and lock the server student before filling only still-missing media. A late recovery cannot undo another device's removal/replacement, overwrite its vector/profile, or advance metadata on a no-op. Ordinary user replacement remains supported.
- Update `backend/README.md` and `backend/server/app/openapi.yml` with the protocol and cross-device acceptance checklist.

Existing JPEG limits, SHA-256 checking, authenticated scope, PostgreSQL image storage, and versioned local image paths remain in use. No new production dependency is needed. **Run `flask --app app db upgrade` before starting the updated backend**: migration `20261129_photo_deleted` adds the durable removal flag, defaulting existing records to false for legacy backfill compatibility.

## Verification

- Final unit/debug run: 324 unit tests executed, 323 passed and 1 failed, none skipped. All 85 sync tests passed, including 12 photo tests; both profile-avatar refresh tests passed. The APK task completed; the combined command exits 1 because of the test failure.
- Failure: `AccessPolicyRobolectricTest.teacherGlobalAddStudentChoosesOwnedSubject`, assertion at line 80. Reproduced independently on untouched `origin/main` using a temporary detached baseline worktree. No access-policy code changed.
- Debug, QA and QA instrumentation APK builds completed after the profile fix.
- Backend `python -m pytest -q -rN`: **147 passed, 2 subtests passed, none skipped** against isolated PostgreSQL 15 + pgvector, Redis, API and RQ worker. Includes late recovery after deletion through both grouped and outbox API formats. The first incomplete environment run failed because the worker/host environment was not ready; the fully configured run passed.
- Includes an authorized lecturer receiving identical photo bytes in both the student payload and the enrollment's embedded student, plus authentication/scope rejection checks.
- Full backend JUnit evidence: `artifacts/photo-backend-full-configured.xml`.
- `git diff --check` and OpenAPI YAML parsing passed.
- Pre-merge rerun on the unchanged source: all 87 selected Android sync/profile tests passed and debug APK assembled; the full backend rerun again passed 147 tests and 2 subtests. Logs: `photo-premerge-android.log`, `photo-premerge-backend.log`.

Red-to-green evidence: four initial Android lifecycle cases failed before their fixes; five backend contract cases failed before their fixes; the HTTP converter and deferred-replay tests both failed before null-preserving serialization was added.

Both profile-refresh tests also failed before the placeholder fix.

The legacy-removal guard test failed before respecting `photo_deleted`. Three late-recovery regression cases failed before conditional server backfill and passed afterward. A second review of that concurrency fix found no blocking issues. Both isolated databases report migration `20261129_photo_deleted (head)`.

## Device integration

Started a separate Docker network/volume and containers named `iris-photo-sync-*`, with host ports 15001 (backend suite), 15002 (device API), 15433 (PostgreSQL) and 16380 (Redis). Existing `hkdn_*` containers and their data were not used for these checks.

Independent QA AVDs: `Codex_PhotoSync_A` and `Codex_PhotoSync_B`. They run sequentially because of host RAM limits, retaining separate app databases and snapshots. These transport checks use colored JPEGs and a fixed vector; they do not claim biometric recognition accuracy or physical-camera validation.

- A `create`: passed over actual HTTP.
- A `metadata`: passed; stored SHA-256 stayed `c6472176a773bf5ea43000756695434be6fe59e70889fd1dd0a62abad731af86`.
- Restarted PostgreSQL and the device API; the 768-byte JPEG and its SHA-256 survived in the named volume.
- B `receive_red`: passed, including the renamed profile and unchanged vector. Its persisted red hash and local cache path were checked again after resuming the AVD.
- B profile UI check: passed; `photo-device-b-red-profile.png` shows the received red avatar in the actual profile.
- A `replace`: passed; server SHA-256 changed to `5bd857c1402db80ae5717474b7538816dda1fad791fa2103536286c4be6d3f3f`.
- B `receive_blue`: passed, including changed image bytes and a new thumbnail path. The profile UI check also passed; `photo-device-b-blue-profile.png` shows the new blue avatar.
- A `remove` and B `receive_removed`: passed. PostgreSQL independently confirmed `photo_data IS NULL`, all 192 original vector components, and the renamed profile were retained.
- Final audit found legacy backfill could resurrect a removed avatar. The new Android recovery test and backend flag test failed before the fix. Added the durable server flag, Android recovery guard and atomic server backfill condition; migration upgrades have run successfully on both isolated databases.
- B `recover_removed`: **passed with the final APK**, resuming its blue-avatar snapshot, verifying a stale local image was present, clearing the one-time recovery marker and forcing recovery over actual HTTP. Its local photo path was cleared. An independent PostgreSQL assertion then confirmed `photo_data IS NULL`, `photo_deleted = true`, the exact 192 vector components and the renamed profile remained unchanged. Evidence: `photo-device-b-recover-removed.log`, `photo-db-after-recovery.log`.

Final logs retained locally (ignored by Git): `artifacts/photo-final-with-recovery.log`, `artifacts/photo-final-recovery-qa-build.log`, `artifacts/photo-backend-full-configured.log`, and `artifacts/photo-device-b-recover-removed.log`. Baseline/red evidence: `artifacts/student-photo-baseline-check.log` and `artifacts/student-photo-json-red.log`. Android reports are under `app/build/reports/tests/testDebugUnitTest/`.

## Requirement coverage

| Requirement | Evidence |
| --- | --- |
| Create/receive photo on separate Android databases | A create and B receive_red HTTP instrumentation |
| Replace photo and invalidate thumbnail | A replace, B receive_blue and actual profile screenshots |
| Remove photo without losing student/vector | A remove, B receive_removed and independent PostgreSQL query |
| Preserve media during metadata/face-only changes | Metadata device scenario and Android/backend regression tests |
| Authenticate and respect lecturer scope | Backend API tests, including nested enrollment student |
| Survive restart and preserve exact image bytes | PostgreSQL/API restart, JPEG length and SHA-256 verification |
| Reject bad image/hash, retry safely | Codec, repository rollback, quarantine and retry tests |
| Retain removal through HTTP and deferred SQLite replay | Actual Retrofit-body and deferred-replay regression tests |
| Prevent stale legacy recovery undoing deletion | Durable migration, Android guard, locked backend conditional backfill and both push-format API tests |

Implementation and verification are local. Production Group 1 deployment is not performed. The original checkout's unrelated work is preserved. Integration targets GitHub branch `feature/student-photo-sync-group1` and `main` as requested.
