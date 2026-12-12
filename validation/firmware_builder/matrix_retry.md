# Firmware builder board matrix (20261205-173131 UTC)

Each row is a full build by `firmware/builder/fwbuild.py` (ArduPilot dbe79216 + AP_IDS + fw13/fw01/fw01b/fw14/fw14b). **Pass** means the build succeeded and the ELF contains every IDS piece the board can have: native AP_IDS, the fw14 parameter seed, the fw01 timing records, the GNSS integrity engine and (when the board has Lua scripting) the `ids` binding.

| Board | Vehicle | What | Result | Flash used / free (B) | Lua scripts | IDS checks | Time |
|---|---|---|---|---|---|---|---|
| Pixhawk6X | copter |  | PASS | 1725704 / 240376 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.6 min |
| speedybeef4v4 | copter |  | PASS | 921588 / 77780 | no scripting (≤1 MB flash) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine | 1.1 min |
| CubeOrangePlus | copter |  | PASS | 1760444 / 205632 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 0.1 min |

Warnings:

* speedybeef4v4: speedybeef4v4 has 1024 KB flash: ArduPilot builds it without Lua scripting, so only the native AP_IDS stage runs (no *_confirm.lua, no ids binding).
