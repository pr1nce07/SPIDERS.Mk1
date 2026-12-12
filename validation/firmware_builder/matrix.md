# Firmware builder board matrix (20261205-073640 UTC)

Each row is a full build by `firmware/builder/fwbuild.py` (ArduPilot dbe79216 + AP_IDS + fw13/fw01/fw01b/fw14/fw14b). **Pass** means the build succeeded and the ELF contains every IDS piece the board can have: native AP_IDS, the fw14 parameter seed, the fw01 timing records, the GNSS integrity engine and (when the board has Lua scripting) the `ids` binding.

| Board | Vehicle | What | Result | Flash used / free (B) | Lua scripts | IDS checks | Time |
|---|---|---|---|---|---|---|---|
| sitl | copter | SITL multicopter (attack lab target) | PASS | 4637386 / Not | sd | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 5.7 min |
| sitl | heli | SITL helicopter | PASS | 4625178 / Not | sd | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.8 min |
| Pixhawk6C | copter | Holybro Pixhawk 6C, STM32H743 | PASS | 1636960 / 329112 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 0.5 min |
| Pixhawk6C | heli | Pixhawk 6C, traditional helicopter | PASS | 1629644 / 336432 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.7 min |
| Pixhawk6X | copter | Holybro Pixhawk 6X, STM32H753 | FAIL: build failed; see /mnt/c/Users/princ/Downloads/SPIDERS_OFFLINE/SPIDERS.Mk1-main/firmware/build_out/matrix/20261205-073640/Pixhawk6X-copter/build.log | — | None | — | 0.3 min |
| CubeOrange | copter | CubePilot Cube Orange, STM32H743 | PASS | 1691084 / 274992 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 0.4 min |
| CubeOrangePlus | copter | CubePilot Cube Orange+, STM32H757 | PASS | 1760444 / 205632 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 4.9 min |
| Durandal | copter | Holybro Durandal, STM32H743 | PASS | 1644224 / 321848 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 4.8 min |
| Pixhawk4 | copter | Holybro Pixhawk 4, STM32F765 | PASS | 1610840 / 453504 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 14.6 min |
| CUAVv5 | copter | CUAV V5, STM32F765 | PASS | 1614404 / 449944 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.7 min |
| fmuv3 | copter | Pixhawk 2.4.8 / Pixhawk 1 2 MB, STM32F427 | PASS | 1587640 / 493120 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 9.5 min |
| MatekH743 | copter | Matek H743 FPV/racer, STM32H743 | PASS | 1598216 / 105712 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.8 min |
| KakuteH7 | copter | Holybro Kakute H7, STM32H743 | PASS | 1483112 / 220776 | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.6 min |
| SpeedyBeeF405v4 | copter | SpeedyBee F405 V4, STM32F405 1 MB | FAIL: ArduPilot has no board 'SpeedyBeeF405v4'. Run: fwbuild.py boards | — | None | — | 0.0 min |
| Pixhawk1-1M | copter | Pixhawk 1 with 1 MB flash limit, STM32F427 | PASS | 1000164 / 32000 | no scripting (≤1 MB flash) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine | 1.4 min |
| pxfmini | copter | Erle-Brain 3 / PXFmini, Linux (Raspberry Pi) | PASS | 2001749 / Not | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.8 min |
| navigator | copter | Blue Robotics Navigator, Linux (Raspberry Pi 4) | PASS | 2040626 / Not | embed (10 in ROMFS) | ✓ native AP_IDS, ✓ fw14 parameter seed, ✓ fw01 IDST timing, ✓ GNSS integrity engine, ✓ ids Lua binding | 1.8 min |

Warnings:

* Pixhawk1-1M: Pixhawk1-1M has 1024 KB flash: ArduPilot builds it without Lua scripting, so only the native AP_IDS stage runs (no *_confirm.lua, no ids binding).
