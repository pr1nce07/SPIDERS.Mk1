# SPIDERS custom firmware builder

Builds ArduPilot 4.7.1 (`dbe79216`) with the PUSHPAK IDS for **any ArduPilot board**:

* the native `libraries/AP_IDS` library (all 8 detectors and the GNSS integrity engine)
* the Copter integration, the `ids` Lua binding and the boards.py SITL change (`ardupilot_tracked_changes.patch`)
* the firmware patches in order: `fw13` → `fw01` → `fw01b` → `fw14` → `fw14b`
* the current Lua scripts from `firmware/scripts/` (embedded in ROMFS, or copied for the SD card)
* default parameters baked into the image (`SCR_ENABLE=1`, `SCR_HEAP_SIZE`, plus your own)

All of these come from `firmware/GNSSIntegrity_snapshot/` and `firmware/scripts/`, so when they change the next build picks them up.

## Requirements

Linux, or WSL on Windows (the `Ubuntu-24.04` distro already set up for the earlier builds works). ArduPilot's build prerequisites: `git`, `python3` with `empy==3.3.4`, `arm-none-eabi-g++` for flight-controller boards, the board's Linux cross-compiler for Linux boards. If anything is missing, add `--install-prereqs` once.

## Use

**From the GCS:** Engineer role → **System → Firmware Builder**. Pick a board (or type any ArduPilot board name), the airframe and where the Lua scripts go, then press **Build firmware**. You can follow the build live, cancel it, and download the `.apj`, the other images and the SD card scripts when it finishes. Builds keep running if you leave the page. The build host settings are under `firmware_builder:` in `configs/default.yaml`.

**From the command line:** on Windows, run from the repository root (each argument is passed to `fwbuild.py` inside WSL):

```powershell
.\firmware\builder\build_firmware.ps1 list
```

```powershell
.\firmware\builder\build_firmware.ps1 --mirror /root/ardupilot-471 build --target pixhawk6c
```

```powershell
.\firmware\builder\build_firmware.ps1 build --board CubeOrange --vehicle heli --param LOG_DISARMED=1
```

On Linux: `python3 firmware/builder/fwbuild.py <same arguments>`.

The first build clones ArduPilot into `~/spiders-fwbuild/ardupilot` (change with `--tree`). `--mirror /root/ardupilot-471` clones from a local checkout and its submodules, so no network is needed. The builder never changes a tree it did not create. Later builds reuse the tree and only reapply sources when an input changed (`--clean` forces it). Each board builds in its own `build/<board>` folder, so switching boards is incremental.

Output goes to `firmware/build_out/custom/<board>-<vehicle>_<time>/`:

| File | What |
|---|---|
| `arducopter.apj` / `.bin` / `_with_bl.hex` / `.elf` | flashable image and ELF (Linux boards: the `arducopter` executable) |
| `BUILD_INFO.txt`, `build.json` | patches, defines, defaults, SHA-256s, flash use, and symbol checks that AP_IDS, fw01, fw14, the GNSS engine and the `ids` binding are linked |
| `defaults.parm` | the parameters baked into the image |
| `APM/scripts/` | with `--scripts sd`: copy this to the SD card |
| `build.log` | full waf output |

## "Any drone": what is and isn't covered

| Choice | How |
|---|---|
| Flight controller | `--board <name>`: any of the ~400 boards `fwbuild.py boards` lists (ChibiOS, Linux, SITL). Presets in `targets.json` are shortcuts. |
| Multirotor frame (quad, hexa, octa, X8, Y6, tri, …) | Not a build option. One copter image serves every frame: set `FRAME_CLASS` / `FRAME_TYPE` after flashing (or bake them in with `--param FRAME_CLASS=2`). |
| Traditional helicopter | `--vehicle heli` |
| Plane, Rover, Sub, Blimp | **Not yet.** AP_IDS is hooked into ArduCopter only (scheduler tasks, MAVLink packet tap, wscript, and Copter mode numbers in `AP_IDS.cpp` / `AP_IDS_Adapters.cpp`). A port adds those hooks to the vehicle and maps its mode numbers; it can then be passed with `--patch`. |
| Small boards (1 MB flash, e.g. F405) | Build, but ArduPilot compiles Lua scripting out, so only the native IDS stage runs. The builder detects this from the board's `hwdef.dat` and skips the scripts. If the image doesn't fit, use `--no-gnss-integrity` and/or `--scripts sd`. |

## Options

| Option | Effect |
|---|---|
| `--scripts auto\|embed\|sd\|none` | `auto` embeds when the board has scripting (SITL: `sd`) |
| `--heap N`, `--param NAME=VALUE`, `--defaults file.parm` | default parameters baked into the image |
| `--no-gnss-integrity` | compiles out the GNSS integrity engine (`AP_IDS_GNSSINT_ENABLED=0`) |
| `--define NAME=VALUE`, `--extra-hwdef file` | ArduPilot feature switches (e.g. to free flash on small boards) |
| `--patch file` / `--overlay dir` | add your own code: patches applied after the PUSHPAK ones, or a folder (e.g. a new `libraries/AP_Foo`) copied onto the tree |
| `--static` | static link for Linux boards with old OS images |
| `--dry-run` | prepare the tree and print the waf commands |

Images from this builder are **not releases** (FW-00 is still open). Bench use, props off, and run `firmware/attack_lab/PIXHAWK6C_BENCH_CHECKLIST.md` before flight.
