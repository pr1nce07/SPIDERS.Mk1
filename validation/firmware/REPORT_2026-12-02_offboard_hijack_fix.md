# Offboard hijack detection fix — report (2 Dec 2026)

**Result:** an offboard hijack (an untrusted sender switches the vehicle to GUIDED and streams position
targets while the trusted GCS is silent) is now caught by both firmware layers while it is happening.
Before, native AP_IDS only reached SUSPECTED after the hijack had ended, and the Lua script missed it
entirely. Normal operator offboard control raises nothing. Verified in SITL; not yet run on hardware.

| Layer | Before | After |
|---|---|---|
| Native AP_IDS OFFBOARD | SUSPECTED at 18 s, **after** the 16.7 s hijack ended; never CONFIRMED (peak 0.59) | **CONFIRMED in 3/3 runs, 0.4 s** after the hijack starts (peak 0.80) |
| Lua `offboard_confirm.lua` | **0/3** | **3/3 SUSPECTED, 2.6 s** |
| Trusted GCS flying GUIDED with a setpoint stream (new benign test FW-TC-11) | not tested | **0 alarms** on every layer |

## Why it was missed

**Native.** `OffboardDetector` combines six scores in a weighted sum. The adapter supplies no tracking
error, so the divergence terms stay 0, and "untrusted source" counted only as 0.15 × source score. During
the hijack confidence sat at 0.17–0.37, below the 0.45 SUSPECTED threshold. Only when the stream stopped
did the staleness term push it over.

**Lua.** The "configured GCS is silent" check ran once, at the moment GUIDED was entered, and needed more
than 3 s of silence at that instant. A hijacker switches mode immediately, while the GCS was still heard
under a second earlier. Even when set, the source flag alone (0.30) was below SUSPECTED (0.45), and the
hijacked vehicle flies **towards** its new target, so the "not converging" check never fires either.

## What changed

| Where | Change |
|---|---|
| `libraries/AP_IDS/OffboardDetector.cpp` | An unexpected sender actively streaming setpoints to an armed vehicle now scores **≥ 0.60** (SUSPECTED), and **≥ 0.80** (CONFIRMED) when the vehicle is in GUIDED and therefore following it |
| `libraries/AP_IDS/AP_IDS_Adapters.cpp` | Expected senders = the configured GCS **or the vehicle's own SYSID** (an onboard companion computer normally shares it) |
| `firmware/scripts/offboard_confirm.lua` | GCS silence is re-checked for the whole GUIDED period; GUIDED entered by a GCS command while the configured GCS is silent (> 3 s) is SUSPECTED on its own while flying (source weight 0.30 → 0.45). It is never CONFIRMED on that alone |
| Patch | `firmware/GNSSIntegrity_snapshot/fw14b_offboard_hijack.patch` (45 lines, applies after `fw14`). Snapshot + tracked patch + `fw01` + `fw01b` + `fw13` + `fw14` + `fw14b` reproduces the live `libraries/AP_IDS` exactly |
| Script copies | `ROMFS_custom_fixed.zip` rebuilt and the ArduPilot tree's `ROMFS_custom/scripts` resynced: all copies identical |
| Attack lab | New benign test FW-TC-11 (trusted GCS, heartbeat on, GUIDED, 5 Hz position targets for 20 s, scored from boot) |
| Desk tests | 2 new Lua tests: the hijack case (no alarm on the old script, SUSPECTED on the new) and trusted GUIDED with the GCS present (quiet) |

## Verification

* **Full firmware attack lab**, 11 tests × 3 runs, real ArduCopter 4.7.1 SITL with AP_IDS, the GNSS
  engine and the 9 Lua scripts: **all 11 pass**, 0 false alarms, 0 Lua errors, no native detector state
  changes while nothing was attacked. Tests 1–9 kept their detection rates.
* **One borderline, not caused by this change:** Lua RC_LINK (FW-TC-08) reached CONFIRMED in 2/3 runs (3/3
  before). It only holds CONFIRMED for ~0.3 s at the very end of the third RC loss, and in one run RC came
  back one cycle early. Detection was 3/3 either way; `jamming_confirm.lua` was not touched.
* **Backend tests:** 193 passed, 3 skipped. Lua desk tests: 29 passed.
* **Pixhawk6C image rebuilt** with fw14 + fw14b and the new script:
  `firmware/build_out/arducopter_fw14b.apj` — 0 errors, 0 warnings, 1,637,056 B flash used, 329,016 B free;
  both patched files recompiled; all 10 embedded scripts match `firmware/scripts`.
  APJ SHA-256 `56a04842a9502220313bde81b62177b7719368fe2c848974ea1f307ca6115df1`. Previous image kept in
  `build_out/superseded_fw14/`.
* **Release manifest** regenerated and re-signed with the same key; `--verify` reports VALID.

## Trade-offs to know

* A **companion computer on a different SYSID** than the vehicle now raises native OFFBOARD when it streams
  setpoints. There is no parameter for extra trusted senders yet; until there is, give the companion the
  vehicle's SYSID.
* A **genuine GCS link loss during operator GUIDED flight** now raises Lua OFFBOARD SUSPECTED. That is a
  real "vehicle under external control, configured GCS gone" situation, but it is not always an attack.

## Still open (FW-14)

* Only the GNSS engine sees a consistent GNSS drag-off during the drag.
* The GNSS engine goes to ALARM on IMU faults.
* Lua heap at 98% of the default `SCR_HEAP_SIZE` with all nine scripts.
* Lua RC_LINK confirmation is borderline (see above).
* Nothing has run on hardware; the image is a bench image, not a release (FW-00).

## Files

| File | What |
|---|---|
| `validation/firmware/results.json`, `summary.md` | this lab run (11 tests × 3) |
| `validation/firmware/results_before_offboard_fix.json`, `summary_before_offboard_fix.md` | the run before this fix |
| `validation/firmware/FINDINGS.md` | running findings, with this update at the top |
| `firmware/GNSSIntegrity_snapshot/fw14b_offboard_hijack.patch` | native change |
| `firmware/scripts/offboard_confirm.lua` | Lua change |
| `firmware/build_out/arducopter_fw14b.apj`, `.elf`, `BUILD_INFO.txt` | Pixhawk6C bench image |
| `firmware/FIRMWARE_WORK_REQUIRED.md` (FW-14), `CHANGES.md` | updated |
