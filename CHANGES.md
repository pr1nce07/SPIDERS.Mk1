# SPIDERS.Mk1 — field baselines: normal flight and bench (2026-12-12)

Tuned on `LIVE-20261212-045245-656f` (normal flight, 61 alerts / 4 incidents → 1 / 0) and `LIVE-20261210-133953-6c69` (stationary bench, indoors, 162 / 2 → 7 / 0). Tests: `backend/tests/test_field_baselines.py`.

| Detector | Cause of the false alerts | Change (keys in `configs/default.yaml`) |
|---|---|---|
| GPS_INTEGRITY, baro/GPS altitude, Lua GPS | Indoor fix with 4–6 satellites wanders by itself | Ignored only while **disarmed** and the fix was below `min_sats`/`max_hdop` in the last `ground_settle_s`. Armed behaviour is unchanged |
| IMU_CONSISTENCY | IMU samples 250 ms apart were compared, so vehicle motion looked like divergence | Only pairs within `max_pair_skew_ms` are compared; `persistence_s` 2 → 3 because there are half as many pairs; residual limits unchanged |
| BATTERY | No battery monitor fitted (0.17 V all session) | Idle until a pack voltage ≥ `min_pack_voltage_v` has been seen |
| MAVLINK_RATE | CUSUM `k` was below the mean of its noise input; Lua bridge banner every 60 s; one alert per message when the link drops | `cusum_k` 0.5 → 1.5, `burst_floor_hz`, silent vehicle left to HEARTBEAT |
| MAVLINK_SEQUENCE | 11–13 % loss is normal on the 57600-baud radio; sequence compared across long silence | `loss_ratio_threshold` 0.10 → 0.20, `resync_after_s` |
| PUSHPAK_FC | Vehicle reports its GCS silent, but this GCS never transmits; crash-check disarm read as command attack; 1–3 lost FC_EVENT lines | `gcs_silence_expected`, a crash-check disarm is attributed to the crash, not to a command attack, `event_gap_min_missing` |
| SENSOR_HEALTH | `PREARM_CHECK` unhealthy on the bench | Reported only while armed |

* **Crash alert:** FLIGHT_MODE raises one CRITICAL alert, "CRASH detected by the autopilot", from ArduPilot's crash-check message (`CRASH` in the timeline). It opens no incident.
* **Import fix:** captures that start mid-message (`LIVE-…-6c69`, `LIVE-…-656f` and others) were rejected as "unrecognised format"; `detect_format` now accepts them.

---

# SPIDERS.Mk1 — GPS_INTEGRITY drift counter cap (2026-12-12)

`backend/app/ids/gps.py`: the slow-drift CUSUM is capped at 4 × `cusum_h` (48). A 1–2 s GPS jump used to leave "Slow GPS drift" alerts repeating for 3–6 minutes; they now stop within 15 s. `CUSUM` in `stats.py` takes an optional `cap`; its other users are unchanged. Held offsets of about 8 m reach SUSPECTED less often, and offsets below 15 m stay SUSPECTED for less time. Tests: `backend/tests/test_gps_cusum.py`. Details: `docs/GNSS_INTEGRITY.md` §3.8.

---

# SPIDERS.Mk1 — firmware attack lab, native PARAMETER fix (2026-12-02)

The GCS Attack Lab runs simulated MAVLink through the GCS; this adds the same kind of lab for the **firmware**: real ArduCopter SITL with AP_IDS, the GNSS engine and the Lua scripts, attacked and scored per layer.

| Area | Change | Tests |
|---|---|---|
| Firmware attack lab | `firmware/attack_lab/run_firmware_attack_lab.py`: 10 tests (benign flight; GNSS drag-off and jump; IMU bias; rogue commands, parameter writes, mission upload and offboard hijack from SYSID 42; RC loss; GCS link loss), N runs each with random strength and timing. Scores detection rate, latency, CONFIRMED rate, peak confidence and false alarms for native AP_IDS, Lua and the GNSS engine; cost as host CPU per simulated second, Lua heap (`SCR`) and `IDSP.Pkts`. `ids_probe.lua` is a test-only script that exposes native detector state through `ids:get_channel`. Output in `validation/firmware/` | 30 SITL flights; all 10 tests pass, 0 false alarms, 0 Lua errors. Findings: `validation/firmware/FINDINGS.md` |
| Native PARAMETER | `ParameterDetector::seed()`; `AP_IDS_Adapters.cpp` seeds the track from `AP_Param`'s current value before an untrusted `PARAM_SET` is applied, so the first write of a parameter is scored. `firmware/GNSSIntegrity_snapshot/fw14_param_seed.patch` (applies after `fw13`) | Lab FW-TC-06: native 0/3 → 3/3 CONFIRMED, 0.2 s. FW-TC-01 now includes trusted pre-flight sensitive writes and is scored from boot: 0 false alarms. All other tests unchanged. Snapshot + tracked patch + `fw01` + `fw01b` + `fw13` + `fw14` reproduces the WSL tree exactly |
| GCS flight-mode names | Live `HEARTBEAT`: the mode table now follows the vehicle type (`mavutil.mode_mapping_bynumber`: Copter/Heli, Plane/VTOL, Rover/Boat, Sub, Tracker, Blimp); PX4 uses `interpret_px4_mode`; an unknown type shows `MODE_<n>` instead of a Copter guess (`mavlink/normalizer.py`). DataFlash import: the table follows the firmware named in the log's first `MSG` (`sources/files.py`). Before this, every vehicle was decoded with Copter's table (a Plane in AUTO showed as `OF_LOITER`), which also fed wrong names to the mission, offboard and flight-mode checks | `tests/test_mode_names.py` (18 cases; 13 failed before the fix); full backend suite 191 passed, 3 skipped; a real ArduCopter SITL log decodes STABILIZE → GUIDED → AUTO → BRAKE → LOITER → LAND |
| Offboard hijack | Native: `OffboardDetector` scores an unexpected sender streaming setpoints to an armed vehicle ≥ 0.60 (≥ 0.80 in GUIDED); the adapter counts the vehicle's own SYSID (onboard companion) as expected (`fw14b_offboard_hijack.patch`, applies after `fw14`). Lua: `offboard_confirm.lua` re-checks GCS silence for the whole GUIDED period and makes GUIDED-by-command with the configured GCS silent SUSPECTED on its own while flying. ROMFS zip and the tree's `ROMFS_custom` resynced | Lab FW-TC-10: native SUSPECTED at 18 s → 3/3 CONFIRMED at 0.4 s; Lua 0/3 → 3/3 at 2.6 s. New benign FW-TC-11 (trusted GCS flies GUIDED with a setpoint stream): 0 alarms. Full lab (11 tests × 3) all pass, other tests unchanged. 2 new Lua desk tests (the hijack test gives no alarm on the old script); 29 passed |
| Cost | 9 scripts: +7% host CPU in SITL (116.8 → 125.4 ms per simulated second, back to back); Lua heap 18.6 KB → 198.5 KB, peak 200.8 KB = 98% of the default `SCR_HEAP_SIZE` | `results_no_scripts.json`, `results_cost_with_scripts.json` |

Pixhawk6C image rebuilt with `fw14` (`build_out/superseded_fw14/arducopter_fw14.apj`, APJ sha256 `a4224701…`), then again with `fw14b` and the new `offboard_confirm.lua` (see the offboard row): `firmware/build_out/arducopter_fw14b.apj` (APJ sha256 `56a04842…`, 0 errors, 0 warnings, 329,016 B flash free, all 10 embedded scripts match `firmware/scripts`). The 19 Nov image is kept in `build_out/superseded_fw13_fw01_fw01b/`. Not run on hardware yet, and not a release image (FW-00).

Still open: only the GNSS engine sees a consistent GNSS drag-off; the engine alarms on IMU faults; Lua heap margin. See FW-14 in `firmware/FIRMWARE_WORK_REQUIRED.md`.

---

# SPIDERS.Mk1 — Pixhawk 6C stack overflow fix, FW-01 IDST/IDSP timing (2026-11-19)

Found while preparing the first bench run on an STM32H743: the Pixhawk6C build warned `frame size of 8496 bytes is larger than 1300 bytes`, which SITL (megabyte stacks) never shows. The changes ship as three patches against the flat `libraries/AP_IDS/` tree (`firmware/GNSSIntegrity_snapshot/fw*.patch`); the engine fix is also in `firmware/native/`. Nothing has run on a Pixhawk yet.

| Area | Change | Tests |
|---|---|---|
| Firmware blocker | `InertialPropagator::reset()` was `*this = InertialPropagator();`: an 8.5 KB temporary on a main-thread stack of 7,168 B (`HAL_PROCESS_STACK_SIZE 0x1C00`), reached through the first `update_ids()` → `AP_IDS::init()`. It now constructs in place: frame 8,512 B → 16 B. `fw13_propagator_reset_stack.patch` | 2 new host tests (a reset propagator behaves exactly like a new one after the history ring wrapped and the gravity monitor tripped; repeatable); three deliberately broken `reset()` variants are all caught; Pixhawk6C build 0 warnings; ELF scan: `reset()` 16 B, largest AP_IDS/GNSSInt frame 700 B |
| Guard | `run_tests.sh` and `test_native_gnss_integrity.py` compile the engine with `-Wframe-larger-than=1300` (ArduPilot's limit). The old code fails it (8,496 B); every other engine file passes | confirmed failing on the old code |
| IDST timing | `AP_IDS::update()` is timed (max, 64-bin p99, overruns, worst stage) and logged as `IDST` about once a second. Portable core `native/AP_IDS/AP_IDS_Timing.h`; `fw01_idst_timing.patch`. Differences from the FW-01 text are listed in `FIRMWARE_WORK_REQUIRED.md` | `test_idst_timing.cpp` 110 checks (9 broken variants caught; includes the packet monitor) via `test_native_idst_timing.py`. SITL log: 39 `IDST` rows at 1.00 s spacing, format `QIIIIH`. Injected 200 µs / 1500 µs delays gave the right stage (`Det` 0 → 5), overrun count and p99 (SITL's clock steps in 833 µs, so values are multiples of that) |
| IDSP timing | `AP_IDS::handle_mavlink()` (per-packet MAVLink, Command, Parameter and Offboard work, which runs from `packetReceived`, not from `update_ids`) gets its own monitor and record: `IDSP QIIIIIH TimeUS, Boot, MaxUs, P99Us, Overruns, Pkts, Msg`. 4 µs bins; overrun threshold 180 µs (the declared GCS `update_receive` task budget); `Msg` is the slowest packet's message id. `fw01b_idst_packet_timing.patch` (applies on top of `fw01`) | SITL with a test GCS sending real packets: `Pkts` 505 of 505 sent. With a test-only delay on `COMMAND_LONG`: `Overruns` 33 of 33 sent, `Msg` 76. Pixhawk6C: 0 warnings, +4 B flash and +292 B RAM over fw13 + fw01 |
| Build | Pixhawk6C ArduCopter 4.7.1 with all three patches: 0 errors, 0 warnings; +588 B flash (1,636,636 vs 1,636,048 B), +580 B RAM; 329,440 B flash free. SITL boots the engine: `IDSG` INITIALIZING → NO_TRUSTED_SEED → VALID | built in a throwaway copy of the WSL tree, apt `arm-none-eabi-g++ 13.2.1` |
| Engine host suite | now 30 tests, 250 checks (was 153) | `test_native_gnss_integrity.py` |
| Image | All three patches applied to the live WSL tree (`/root/ardupilot-471`; backups of `libraries/AP_IDS` in `/root/ap_ids_backup_before_fw01_fw13` and `/root/ap_ids_backup_before_fw01b`) and Pixhawk6C built: `firmware/build_out/` holds the APJ, the ELF and `BUILD_INFO.txt` with SHA-256s; the first image (without `IDSP`) is kept in `build_out/superseded_fw13_fw01/`. The APJ is byte-identical to the one verified in the throwaway copy. The sizes of all 10 embedded Lua scripts equal `firmware/scripts`, so DISC-005 is closed for this image. Not a release image (FW-00 still open: the tree is not a clean commit) | `./waf copter`: 0 errors, 0 warnings; ELF: `reset()` 16 B; `IDST` and `IDSP` format strings present; embedded-scripts check repeated on the final build |
| Docs | FW-01 status, patch steps in `BUILD_AND_LINKING.md`, native README counts | — |

Still open (see `firmware/FIRMWARE_WORK_REQUIRED.md`): the main-thread stack high-water mark and `update_ids()` run time are still unmeasured on the H743; the `update_ids` overrun budget is 500 µs in the Copter patch but 900 µs in FW-01 (`IDSP` uses 180 µs, the declared `update_receive` budget). The snapshot tarball was not regenerated, and `firmware/native/.../GNSSIntegrity.cpp` already differs from the snapshot copy (casts at lines 248–251).

---

# SPIDERS.Mk1 — SITL autotest fixes, script binding fixes (2026-11-11)

Found by running the ArduPilot autotests and the scripts on 4.7.1 SITL instead of only the Lua mocks.

| Area | Change | Tests |
|---|---|---|
| Lua scripts | `gcs:sysid_mygcs_last_seen_time_ms()` → `gcs:last_seen()` in five scripts (the C++ name; Lua sees the `bindings.desc` rename). Every script that used it stopped on the firmware. | `test_lua_scripts.py` mock corrected; 4.7.1 SITL: no `Lua:` errors |
| Lua scripts | `parameter_confirm.lua` watches both pre-4.7 and 4.7 parameter names again; six of fifteen were missing on 4.7.1 | new `test_parameter_change_while_armed_47_names`; SITL: `[PIDS] PAR THREAT LV2` |
| ROMFS package | `ROMFS_custom_fixed.zip` rebuilt from `firmware/scripts`; the ArduPilot tree's `ROMFS_custom/` (still the 14 Oct copies) replaced with it | `romfs_drift`: MATCH |
| ArduPilot tree | `Tools/ardupilotwaf/boards.py`: SITL builds skip `ROMFS_custom/scripts/`. With them embedded, nine upstream scripting autotests ran out of Lua heap and failed "Prearm bit never went true" | FlyEachFrame, LUAConfigProfile, LuaParamLockdown, ScriptCopterPosOffsets, ScriptMountAllModes, ScriptMountDriver, ScriptMountPOI, ScriptingFlipMode, ScriptingFlyVelocity pass; FlyEachFrame also passes with the engine compiled out |
| ArduPilot tree | `libraries/AP_IDS/AP_IDS.h`: `AP_IDS_ENABLED` defaults to `APM_BUILD_COPTER_OR_HELI` where the vehicle is known. `tool/Replay` and other vehicles compiled the `ids` binding but never link AP_IDS | `./waf build --target tool/Replay` links |
| Native adapter | `firmware/native/AP_IDS/AP_IDS_GNSSIntegrity.cpp` uses `get_first_usable_gyro/accel()` (4.7.1 has no `get_primary_*`); README updated | engine host tests: 153 checks, 0 failures |
| Snapshot | `firmware/GNSSIntegrity_snapshot/` regenerated; base + patch + tarball reproduces the tree exactly | — |
| Release | `release/` manifest regenerated and re-signed (same key) | `make_release_manifest.py --verify`: VALID |

Still open (see `firmware/FIRMWARE_WORK_REQUIRED.md`): no Pixhawk image built from the fixed tree (DISC-005 open for build_v3); `IDS_GI_*` parameters not registered; GNSS engine evidence not yet fed to the GPS detector; idle `FC_EVENT` noise from a native detector; `AP_IDS_ENABLED 0` does not compile; the Replay autotest panics in this WSL environment, also on clean upstream.

---

# SPIDERS.Mk1 — GNSS integrity physics engine (2026-11-10, FW-13)

Implements *SPIDERS_Mk1_GNSS_Physics_Engine_Research_Integration.md*: an IMU-propagated, GNSS-independent integrity monitor for the native AP_IDS GPS path. See `firmware/native/README.md`.

| Area | Change | Tests |
|---|---|---|
| Native engine | `firmware/native/AP_IDS/GNSSIntegrity/`: portable C++11, fixed memory, no heap. It has five horizons (2/5/15/30/60 s), each with its own seed, frozen bias and covariance, and a shared GNSS-free integrator with fix-time history. It provides a gated non-GNSS heading, a rate-limited bias estimator with change-point detection, and position/velocity/heading-free/baro/ground tests. The joint persistence decision includes a trust gate, confirmed re-arm, a latched ALARM, sensitivity-aware WARNING clearing and horizon extension during suspicion. It cross-compiles for Cortex-M7 under `-Werror -Wdouble-promotion -fsingle-precision-constant`. | `firmware/native/tests` (25 tests, 149 checks) via `test_native_gnss_integrity.py` |
| Adapter | `firmware/native/AP_IDS/AP_IDS_GNSSIntegrity.{h,cpp}`: ArduPilot capture, seed policy, `IDS_GI_*` parameters, `IDSG`/`IDSR` logging. Was a template; since 2026-11-11 it builds and logs in 4.7.1 SITL (see the entry above). | — |
| Wire contract | New DataFlash `IDSG` (summary) and `IDSR` (per horizon), plus PIDS evidence bits 4096 `INS_PREDICTION` and 8192 `PHYS_CONSTRAINT` | `test_firmware_contract.py` (header ⇄ parser, no Lua bit collision) |
| GCS | `PushpakFCDetector` decodes IDSG/IDSR. WARNING maps to ANOMALOUS and ALARM to SUSPECTED, never CONFIRMED; DEGRADED is a health observation. It dedupes by `(Boot, Seq)`. | `test_firmware_contract.py` |
| Lineage | Physics method lineage is `(GNSS, IMU)` (+`BARO`); FC GPS events carrying `INS_PREDICTION` gain `IMU`. The result merges with GPS_INTEGRITY and IMU_CONSISTENCY into one evidence line and is not counted as independent corroboration. | `test_firmware_contract.py` |
| UI | IDS page → FC GNSS INTEGRITY panel: state, flags and per-horizon residuals, D² values, sigmas and reasons | `npm run typecheck` |
| Discovery | `discover_firmware.py` reports `ap_ids.gnss_integrity_objects` | — |

Firmware work is FW-13 in `firmware/FIRMWARE_WORK_REQUIRED.md`. Nothing has run on Pixhawk hardware yet.

---

# SPIDERS.Mk1 — gap-analysis GCS change set (2026-11-09)

Closes the GCS side of *SPIDERS_Mk1_Gap_Analysis_and_Implementation_Blueprint.md*. Firmware work is listed in `firmware/FIRMWARE_WORK_REQUIRED.md`.

| Gap | Change | Tests |
|---|---|---|
| GAP-09 / DET-02 | Evidence lineage (`ids/lineage.py`). Results sharing a sensor/data path form one line; repeats weigh × `ids.corroboration_weight`; CONFIRMED needs ≥ 2 independent lines. **Behaviour change:** GPS-only incidents now stop at CORRELATED. | `test_lineage.py` |
| GAP-07 | Bridge protocol v2 (version, STATEMAP, periodic SYNC, re-announce on GCS contact); GCS tracks reboots, missed/duplicate events. ROMFS package rebuilt. | `test_event_delivery.py` |
| GAP-08 | MAVLink signing keyring (generate/activate/rotate/revoke/export, secrets never in API), per-link `mavlink.signing_policy`, four separate trust facts. | `test_trust_controls.py`, `test_authorization.py` |
| GAP-11 | Signed approved mission/parameter baseline + `BASELINE` detector (`BASELINE_MISMATCH`, arming check). | `test_trust_controls.py` |
| GAP-12 | Ed25519-signed cases (`case.sig.json`), custody events as signed revisions, signed audit checkpoints with optional mirror. | `test_trust_controls.py` |
| GAP-13 | Route-policy and negative role tests for every mutating API route; denied attempts audited (rate-limited); WebSocket auth test. | `test_authorization.py` |
| GAP-16 | ML baseline modes: approved signed profile / gated untrusted session / collect; OOD suppression; provenance on every alert. | `test_ml_baseline.py` |
| GAP-02 | `scripts/evaluate_detectors.py` + `app/evaluation.py`: per-class/per-detector/per-run metrics, Wilson and Poisson intervals, locked-partition guard; dataset card template. | `test_evaluation.py` |
| GAP-14 | `scripts/make_release_manifest.py`: signed manifest, CycloneDX SBOM, ROMFS drift check, `--verify`. | `test_release.py` |
| GAP-15 | `models/observation.py` canonical `SecurityObservation` (ArduPilot/MAVLink adapter only). | `test_observation.py` |
| Firmware contract | GCS parses DataFlash `IDSE/IDSH/IDSF/IDSW` (not `PID*`: ArduPilot already logs `PIDS`), PIDS v2 STATUSTEXT and SYNC `boot=`/`drop=` ahead of the firmware. | `test_firmware_contract.py` |
| Firmware facts | `discover_firmware.py` now finds detector wiring from every call site in the ELF, verifies the state enum from `AP_IDS.h` (`--ap-ids-source`) and flags ROMFS script drift (DISC-005). `configs/capabilities.json` regenerated from build_v3 (APJ `223c26f8…`): DISC-001–004 resolved, DISC-005 open. README and docs corrected. | — |

UI: Settings → Security (keys, audit checkpoints, approved baseline); case view shows signature status and chain of custody; incident explanations show independent evidence lines; IDS page shows FC event delivery.

New config keys (`configs/default.yaml`): `ids.corroboration_weight`, `mavlink.signing_policy`, `security.keystore_dir`, `security.sign_evidence`, `audit.checkpoint_every`, `audit.checkpoint_mirror_dir`, `baseline.manifest_dir`.

---

# SPIDERS.Mk1 — SILKTRACE advanced change set

This is a cumulative patch against the original `SPIDERS.Mk1-main` repository archive. It contains only added or modified paths. Extract/merge it into the existing repository root; do not replace the repository.

## Added

- `backend/app/silktrace/` — evidence intake, generic and known-format inspection, DJI FlightRecord adapter, isolated parser worker, replay normalization, anomaly analysis, and vehicle knowledge catalog.
- `backend/app/silktrace/knowledge_base/catalog.json` — versioned firmware/log-format reference index.
- `backend/tests/test_silktrace.py` and `backend/tests/test_silktrace_advanced.py` — evidence, integrity, schema, replay, anomaly, profile, isolated-worker and optional Blackbox decoder tests.
- `frontend/src/pages/Silktrace.tsx` — SILKTRACE workspace with two tabs: **Native cases** (`#/silktrace`, `#/silktrace/<CASE-ID>`) and **Universal forensics** (`#/silktrace/universal`). It replaces the former separate Forensics page; old `#/forensics/...` links redirect.
- `frontend/src/pages/SilktraceCases.tsx` — native SPIDERS capture cases (formerly `Forensics.tsx`; still served by `/api/forensics/...`).
- `frontend/src/pages/SilktraceUniversal.tsx` — universal drone-log evidence intake and inspection.
- `frontend/src/pages/SilktraceReplay.tsx` — 2D GPS map replay, 3D position/altitude projection, attitude projection, scrubber, playback speeds, profile selection, analysis and isolated-inspection controls.
- `frontend/src/pages/SilktraceKnowledge.tsx` — firmware reference index and custom vehicle profile builder.
- `docs/silktrace/README.md` and `docs/silktrace/ADVANCED_CAPABILITIES.md` — API, installation, parser limitations, security and validation notes.

## Modified

- `backend/app/main.py` — REST routes for evidence, replay, isolated inspection, vehicle profiles and behavioural screening.
- `backend/requirements.txt` — adds `pydjirecord==1.3.0`; `pyulog` remains optional and the existing `pymavlink` dependency is used for DataFlash.
- `frontend/src/App.tsx` — single SILKTRACE navigation entry (Forensics merged in) and `#/forensics` redirect.
- `frontend/src/pages/Dashboard.tsx`, `frontend/src/pages/Incidents.tsx` — case links point to SILKTRACE.
- `README.md` — SILKTRACE extension overview.

## Install

From the repository root, merge/extract this ZIP, then run:

```bash
python -m pip install -r backend/requirements.txt
```

For stronger Linux parser isolation, install Bubblewrap (`bwrap`) using the OS package manager. If it is absent, SILKTRACE explicitly reports the weaker resource-limited subprocess fallback. For Betaflight frame decoding, install the upstream `blackbox_decode` executable and put it on the backend PATH; it is not bundled.

Start using the repository's existing launcher (`scripts/start.sh` or `scripts/start.ps1`) and open **SILKTRACE**.

## Validation performed in the build environment

- Python compile check: passed.
- Focused SILKTRACE tests: **12 passed**.
- Changed React/TSX files: TypeScript transpile/syntax check passed.
- Full backend test collection: blocked because `pymavlink` was not installed in this execution environment (`ModuleNotFoundError`); install `backend/requirements.txt` and rerun the full suite.
- Frontend production build: **not verified**. `npm ci` timed out repeatedly while fetching dependencies; the available `node_modules` was incomplete (`vite/client` missing). Run `npm ci && npm run build` in an environment with npm registry access.

## Important implementation boundaries

- Replay uses recorded GPS/attitude samples. It does not synthesize missing coordinates, interpolate missing samples, or claim physics-based reconstruction. The 3D aircraft mesh is illustrative and uses a selected custom profile's actuator count/positions when provided.
- DJI FlightRecord TXT v1–12 can be decoded when `pydjirecord` is installed. DJI v13–14 frame data requires per-flight DJI API keychains; this patch does not fetch/store API keys or bypass encryption. DJI aircraft DAT is only structurally triaged unless a compatible dedicated decoder is separately installed.
- The isolated parser worker uses process limits and timeout. Bubblewrap adds read-only filesystem/network/capability isolation on Linux. Without Bubblewrap, the fallback is not a complete OS sandbox.
- Behavioural ML is unsupervised per-recording screening (MAD + optional IsolationForest), not a validated general-purpose fault or intrusion classifier.

---

# Firmware builder (5 Dec 2026)

* `firmware/builder/`: `fwbuild.py` builds ArduPilot 4.7.1 + AP_IDS + fw13/fw01/fw01b/fw14/fw14b + the Lua scripts for any ArduPilot board (copter or heli); `build_firmware.ps1` runs it in WSL; `targets.json` presets; `test_matrix.py` builds a board set and reports; `compat/` holds toolchain-compatibility patches (gcc 13 vs ChibiOS `-Waddress`).
* GCS: **System → Firmware Builder** page (Engineer role) and `/api/firmware/*` (`backend/app/firmware_builder.py`). Builds files only; never flashes or contacts a vehicle. New config section `firmware_builder:`.
* Attack lab: `--frame` (quad, X, hexa, octa, octa-quad, y6, tri, dodeca-hexa, heli); the stall watchdog now only fires when simulated time stops.
* **Fix `mission_confirm.lua`:** HOME (mission item 0) is no longer fingerprinted. ArduPilot re-sets HOME at arming, which raised a false MISSION alarm on a benign helicopter flight. Regression test `test_home_reset_at_arming_is_not_tampering`. `ROMFS_custom_fixed.zip` updated. Pixhawk6C image rebuilt with it by the builder: `build_out/arducopter_fw14b_mfix.apj` (APJ SHA-256 `a3f2b38a…`, all 10 embedded scripts byte-identical to `firmware/scripts`, embedded defaults `SCR_ENABLE 1`, `SCR_HEAP_SIZE 400000`); the old image is in `build_out/superseded_fw14b/`. `build_out_pxfmini/` still embeds the old script. Bench checklist updated.
* Validation: `validation/firmware_builder/REPORT.md`: 18 board builds pass; the builder's SITL image passes the attack lab; 9 airframes pass benign + attack tests.
