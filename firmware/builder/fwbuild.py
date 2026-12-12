#!/usr/bin/env python3
"""SPIDERS / PUSHPAK custom ArduPilot firmware builder.

Builds ArduPilot 4.7.1 (dbe79216) with the AP_IDS library, the PUSHPAK firmware
patches and the IDS Lua scripts for any ArduPilot board.

Runs on Linux (WSL on Windows: use build_firmware.ps1). Python 3.8+, stdlib only.

    fwbuild.py list                               presets and supported vehicles
    fwbuild.py boards                             every board name ArduPilot knows
    fwbuild.py build --target pixhawk6c           build a preset
    fwbuild.py build --board CubeOrange           build any board
    fwbuild.py build --board MatekH743 --vehicle heli --scripts sd --param LOG_DISARMED=1

The builder works in its own ArduPilot tree (default ~/spiders-fwbuild/ardupilot) and
never modifies a tree it did not create.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parent
SNAPSHOT = FIRMWARE / "GNSSIntegrity_snapshot"
SCRIPTS = FIRMWARE / "scripts"
TARGETS = HERE / "targets.json"
# Toolchain-compatibility patches (not IDS code): let the pinned ArduPilot build with the
# newer compilers Ubuntu ships. See compat/README.md.
COMPAT = sorted((HERE / "compat").glob("*.patch"))

UPSTREAM = "https://github.com/ArduPilot/ardupilot.git"
BASE_COMMIT = (SNAPSHOT / "ardupilot_base_commit.txt").read_text().strip() if (SNAPSHOT / "ardupilot_base_commit.txt").exists() else "dbe792162d06cab66c3475fd5556bf7a120f119e"
STAMP = ".spiders_fwbuild.json"

# Applied in this order on top of base commit + tracked patch + tarball (BUILD_INFO.txt).
FW_PATCHES = [
    "fw13_propagator_reset_stack.patch",
    "fw01_idst_timing.patch",
    "fw01b_idst_packet_timing.patch",   # needs fw01
    "fw14_param_seed.patch",            # after fw13
    "fw14b_offboard_hijack.patch",      # after fw14
]

# AP_IDS is wired into ArduCopter only (Copter.cpp scheduler, GCS_MAVLink_Copter,
# ArduCopter/wscript, and Copter mode numbers in AP_IDS_Adapters.cpp).
VEHICLES = {"copter": ("copter", "arducopter"), "heli": ("heli", "arducopter-heli")}
UNSUPPORTED = {
    "plane": "ArduPlane", "rover": "Rover", "sub": "ArduSub", "blimp": "Blimp", "antennatracker": "AntennaTracker",
}

# Symbols that prove the IDS pieces are linked (checked with nm -C on the ELF).
SYMBOLS = {
    "AP_IDS::update": "native AP_IDS",
    "ParameterDetector::seed": "fw14 parameter seed",
    "AP_IDS::log_timing": "fw01 IDST timing",
    "AP_IDS_GNSSIntegrity": "GNSS integrity engine",
}
LUA_BINDING = "AP_IDS_report_confirmed"   # generated Lua glue name fragment


class BuildError(Exception):
    pass


def log(msg):
    print(f"[fwbuild] {msg}", flush=True)


def run(cmd, cwd=None, check=True, capture=False, logfile=None, env=None):
    shown = " ".join(str(c) for c in cmd)
    log(f"$ {shown}" + (f"   (in {cwd})" if cwd else ""))
    if logfile is None:
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, text=True, env=env,
                           stdout=subprocess.PIPE if capture else None,
                           stderr=subprocess.STDOUT if capture else None)
        if check and r.returncode != 0:
            raise BuildError(f"command failed ({r.returncode}): {shown}" + (f"\n{r.stdout[-3000:]}" if capture else ""))
        return r
    # tee to logfile, keep the tail for error reporting
    tail = []
    with open(logfile, "a", encoding="utf-8") as lf:
        lf.write(f"\n$ {shown}\n")
        p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, text=True, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
        for line in p.stdout:
            sys.stdout.write(line)
            lf.write(line)
            tail.append(line)
            if len(tail) > 400:
                tail.pop(0)
        p.wait()
    r = subprocess.CompletedProcess(cmd, p.returncode, "".join(tail))
    if check and r.returncode != 0:
        raise BuildError(f"command failed ({r.returncode}): {shown}")
    return r


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_targets():
    return json.loads(TARGETS.read_text())["targets"]


# ---------------------------------------------------------------- tree management

def inputs_fingerprint(extra_patches, overlays):
    """Hash of everything that goes into the source tree, so an unchanged tree is reused."""
    h = hashlib.sha256(BASE_COMMIT.encode())
    files = [SNAPSHOT / "ardupilot_tracked_changes.patch",
             SNAPSHOT / "ardupilot_untracked_AP_IDS_and_ROMFS.tar.gz"]
    files += [SNAPSHOT / p for p in FW_PATCHES] + COMPAT + [Path(p) for p in extra_patches]
    for f in files:
        h.update(f.name.encode()); h.update(sha256(f).encode())
    for d in overlays:
        for f in sorted(Path(d).rglob("*")):
            if f.is_file():
                h.update(str(f.relative_to(d)).encode()); h.update(sha256(f).encode())
    return h.hexdigest()


def link_local_submodules(tree, mirror, sub=""):
    """Point submodule URLs at a local ArduPilot checkout so no network is needed."""
    gm = tree / sub / ".gitmodules"
    if not gm.exists():
        return
    r = run(["git", "config", "--file", ".gitmodules", "--get-regexp", r"submodule\..*\.path"],
            cwd=tree / sub, capture=True, check=False)
    for line in r.stdout.splitlines():
        key, path = line.split(None, 1)
        name = key[len("submodule."):-len(".path")]
        src = Path(mirror) / sub / path
        if (src / ".git").exists():
            run(["git", "config", f"submodule.{name}.url", str(src)], cwd=tree / sub)


def init_submodules(tree, mirror):
    if mirror:
        run(["git", "submodule", "init"], cwd=tree)
        link_local_submodules(tree, mirror)
        run(["git", "-c", "protocol.file.allow=always", "submodule", "update"], cwd=tree)
        r = run(["git", "submodule", "status"], cwd=tree, capture=True)
        for line in r.stdout.splitlines():
            path = line.split()[1]
            if (tree / path / ".gitmodules").exists():
                run(["git", "submodule", "init"], cwd=tree / path)
                link_local_submodules(tree, mirror, path)
                run(["git", "-c", "protocol.file.allow=always", "submodule", "update"], cwd=tree / path)
    else:
        run(["git", "submodule", "update", "--init", "--recursive", "--depth", "1"], cwd=tree)


def ensure_tree(tree, mirror):
    stamp = tree / STAMP
    if tree.exists() and any(tree.iterdir()):
        if not stamp.exists():
            raise BuildError(
                f"{tree} exists but was not created by fwbuild.py; refusing to touch it.\n"
                f"  To build offline from it, use:  --mirror {tree}  (the builder clones it into its own tree)")
        return json.loads(stamp.read_text())
    tree.parent.mkdir(parents=True, exist_ok=True)
    src = mirror or UPSTREAM
    log(f"cloning ArduPilot from {src} into {tree}")
    run(["git", "clone", "--no-checkout", src, str(tree)])
    run(["git", "checkout", "--detach", BASE_COMMIT], cwd=tree)
    init_submodules(tree, mirror)
    state = {"base": BASE_COMMIT, "fingerprint": None}
    stamp.write_text(json.dumps(state, indent=2))
    return state


def prepare_sources(tree, state, extra_patches, overlays, force):
    fp = inputs_fingerprint(extra_patches, overlays)
    if state.get("fingerprint") == fp and not force:
        log("source tree already has the current AP_IDS sources and patches (use --clean to redo)")
        return
    log("resetting tree to the base commit and applying AP_IDS")
    run(["git", "reset", "--hard", "--quiet", BASE_COMMIT], cwd=tree)
    for d in ("libraries/AP_IDS", "ROMFS_custom"):
        shutil.rmtree(tree / d, ignore_errors=True)
    with tarfile.open(SNAPSHOT / "ardupilot_untracked_AP_IDS_and_ROMFS.tar.gz") as tf:
        for m in tf.getmembers():
            if m.name.startswith("/") or ".." in Path(m.name).parts:
                raise BuildError(f"unsafe path in snapshot tarball: {m.name}")
        if hasattr(tarfile, "data_filter"):
            tf.extractall(tree, filter="data")
        else:
            tf.extractall(tree)
    patches = [SNAPSHOT / "ardupilot_tracked_changes.patch"] + [SNAPSHOT / p for p in FW_PATCHES] + COMPAT
    patches += [Path(p).resolve() for p in extra_patches]
    for p in patches:
        r = run(["git", "apply", "--check", str(p)], cwd=tree, check=False, capture=True)
        if r.returncode != 0:
            raise BuildError(f"patch does not apply: {p.name}\n{r.stdout}")
        run(["git", "apply", str(p)], cwd=tree)
    for d in overlays:
        log(f"overlay {d} -> tree root")
        shutil.copytree(d, tree, dirs_exist_ok=True)
    state["fingerprint"] = fp
    state["patches"] = [p.name for p in patches]
    (tree / STAMP).write_text(json.dumps(state, indent=2))


def install_scripts(tree, mode):
    """ROMFS_custom/scripts gets the repository's current scripts (embed) or nothing."""
    dst = tree / "ROMFS_custom" / "scripts"
    shutil.rmtree(dst, ignore_errors=True)
    if mode == "embed":
        shutil.copytree(SCRIPTS, dst)
    romfs = tree / "ROMFS_custom"
    if romfs.exists() and not any(romfs.iterdir()):
        romfs.rmdir()


# ---------------------------------------------------------------- board facts

def board_kind(tree, board):
    if board == "sitl":
        return "sitl"
    if (tree / "libraries/AP_HAL_ChibiOS/hwdef" / board).is_dir():
        return "chibios"
    return "other"   # Linux / ESP32 / etc.: waf knows; toolchain checked by configure


def chibios_flash_kb(tree, board):
    """FLASH_SIZE_KB from the board's hwdef.dat, following include lines."""
    base = tree / "libraries/AP_HAL_ChibiOS/hwdef"
    seen = set()

    def scan(path):
        if path in seen or not path.exists():
            return None
        seen.add(path)
        found = None
        for line in path.read_text(errors="replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if line.startswith("include "):
                v = scan((path.parent / line.split(None, 1)[1]).resolve())
                found = v if v is not None else found
            m = re.match(r"FLASH_SIZE_KB\s+(\d+)", line)
            if m:
                found = int(m.group(1))
        return found

    return scan(base / board / "hwdef.dat")


def list_boards(tree):
    r = run([sys.executable, "./waf", "list_boards"], cwd=tree, capture=True)
    lines = [l for l in r.stdout.splitlines() if l and not l.startswith(("Waf:", "'list_boards'", "$"))]
    return " ".join(lines).split()


def preflight(kind):
    need = ["git"] + {"chibios": ["arm-none-eabi-g++"], "sitl": ["g++"]}.get(kind, [])
    missing = [t for t in need if shutil.which(t) is None]
    try:
        import em  # noqa: F401  (waf needs empy 3.x for the MAVLink generator)
    except ImportError:
        missing.append("python3 module 'empy' (pip install empy==3.3.4)")
    if missing:
        raise BuildError("missing build prerequisites: " + ", ".join(missing) +
                         "\n  Install them with ArduPilot's Tools/environment_install/install-prereqs-ubuntu.sh -y"
                         " (run inside the builder tree), or pass --install-prereqs.")


# ---------------------------------------------------------------- build

def build(args):
    targets = load_targets()
    preset = {}
    if args.target:
        if args.target not in targets:
            raise BuildError(f"unknown target '{args.target}'. Run: fwbuild.py list")
        preset = targets[args.target]
    board = args.board or preset.get("board")
    if not board:
        raise BuildError("give --target <preset> or --board <ArduPilot board name>")
    vehicle = (args.vehicle or preset.get("vehicle") or "copter").lower()
    if vehicle in UNSUPPORTED:
        raise BuildError(
            f"{UNSUPPORTED[vehicle]} is not supported yet: AP_IDS is hooked into ArduCopter only "
            "(scheduler tasks in Copter.cpp, packet tap in GCS_MAVLink_Copter.cpp, ArduCopter/wscript, "
            "Copter mode numbers in AP_IDS.cpp and AP_IDS_Adapters.cpp). Porting it means adding the same "
            "hooks to that vehicle and mapping its mode numbers; pass the result with --patch.")
    if vehicle not in VEHICLES:
        raise BuildError(f"unknown vehicle '{vehicle}'; supported: {', '.join(VEHICLES)}")
    waf_target, binary = VEHICLES[vehicle]

    for p in args.patch:
        if not Path(p).is_file():
            raise BuildError(f"--patch {p}: no such file")
    for d in args.overlay:
        if not Path(d).is_dir():
            raise BuildError(f"--overlay {d}: no such directory")

    tree = Path(args.tree).expanduser().resolve()
    state = ensure_tree(tree, args.mirror)
    if args.install_prereqs:
        run(["bash", "Tools/environment_install/install-prereqs-ubuntu.sh", "-y"], cwd=tree)
    kind = board_kind(tree, board)
    if kind == "other" and board not in list_boards(tree):
        raise BuildError(f"ArduPilot has no board '{board}'. Run: fwbuild.py boards")
    preflight(kind)
    prepare_sources(tree, state, args.patch, args.overlay, args.clean)

    # Lua stage: scripting is compiled out on boards with <= 1 MB flash.
    flash_kb = chibios_flash_kb(tree, board) if kind == "chibios" else None
    scripting = not (flash_kb is not None and flash_kb <= 1024)
    scripts = args.scripts or preset.get("scripts", "auto")
    if scripts == "auto":
        scripts = "embed" if scripting and kind != "sitl" else ("sd" if scripting else "none")
    warnings = []
    if not scripting:
        warnings.append(f"{board} has {flash_kb} KB flash: ArduPilot builds it without Lua scripting, "
                        "so only the native AP_IDS stage runs (no *_confirm.lua, no ids binding).")
        if scripts != "none":
            warnings.append(f"--scripts {scripts} ignored (no scripting on this board)")
            scripts = "none"
    if kind == "sitl" and scripts == "embed":
        warnings.append("SITL never embeds ROMFS_custom/scripts (boards.py patch); copying them to the output for ./scripts instead")
        scripts = "sd"
    install_scripts(tree, scripts)

    # Default parameters baked into the image.
    params = {}
    if scripting:
        params["SCR_ENABLE"] = "1"
        heap = args.heap if args.heap is not None else preset.get("heap")
        if heap:
            params["SCR_HEAP_SIZE"] = str(heap)
    if args.defaults:
        for line in Path(args.defaults).read_text().splitlines():
            parts = re.split(r"[\s,]+", line.split("#", 1)[0].strip())
            if len(parts) >= 2:
                params[parts[0]] = parts[1]
    for kv in args.param:
        k, _, v = kv.partition("=")
        if not v:
            raise BuildError(f"--param {kv}: use NAME=VALUE")
        params[k.strip()] = v.strip()

    stamp_now = dt.datetime.now(dt.timezone.utc)
    label = args.name or f"{board}-{vehicle}"
    out = Path(args.out).resolve() if args.out else FIRMWARE / "build_out" / "custom" / f"{label}_{stamp_now:%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    logfile = out / "build.log"
    defaults_file = out / "defaults.parm"
    defaults_file.write_text("".join(f"{k} {v}\n" for k, v in params.items()))

    defines = list(args.define)
    if args.no_gnss_integrity:
        defines.append("AP_IDS_GNSSINT_ENABLED=0")

    conf = [sys.executable, "./waf", "configure", f"--board={board}"]
    if params and kind != "sitl":
        conf.append(f"--default-parameters={defaults_file}")
    if args.extra_hwdef:
        conf.append(f"--extra-hwdef={Path(args.extra_hwdef).resolve()}")
    if args.static or preset.get("static"):
        conf.append("--static")
    conf += [f"--define={d}" for d in defines]
    conf += args.waf_configure_arg

    if args.dry_run:
        log("dry run: would run")
        print("   ", " ".join(conf)); print("   ", f"./waf {waf_target}")
        return

    try:
        run(conf, cwd=tree, logfile=logfile)
        r = run([sys.executable, "./waf", waf_target, f"-j{args.jobs}"], cwd=tree, logfile=logfile, check=False)
    except BuildError:
        raise BuildError(f"configure failed; see {logfile}")
    if r.returncode != 0:
        hint = ""
        if re.search(r"region .?flash.? overflowed|will not fit in region", r.stdout):
            hint = "\n  The image does not fit in flash. Try --scripts sd (SD card scripts) and/or --no-gnss-integrity."
        raise BuildError(f"build failed; see {logfile}{hint}")

    collect(tree, board, kind, binary, out, r.stdout, dict(
        board=board, vehicle=vehicle, target=args.target, scripts=scripts, params=params,
        defines=defines, flash_kb=flash_kb, scripting=scripting, warnings=warnings,
        extra_patches=[str(p) for p in args.patch], overlays=[str(d) for d in args.overlay],
        built=stamp_now.isoformat(timespec="seconds")))
    for w in warnings:
        log("WARNING: " + w)
    log(f"done -> {out}")


def collect(tree, board, kind, binary, out, build_output, info):
    bdir = tree / "build" / board
    bindir = bdir / "bin"
    artifacts = []
    for name in (f"{binary}.apj", f"{binary}.bin", f"{binary}_with_bl.hex", f"{binary}.abin", binary):
        src = bindir / name
        if src.is_file():
            dst = out / (name if name != binary else (binary + (".elf" if kind == "chibios" else "")))
            shutil.copy2(src, dst)
            artifacts.append({"file": dst.name, "sha256": sha256(dst), "bytes": dst.stat().st_size})
    if not artifacts:
        raise BuildError(f"build finished but no binaries in {bindir}")

    elf = bindir / binary
    nm = "arm-none-eabi-nm" if kind == "chibios" else "nm"
    checks = {}
    if shutil.which(nm) and elf.exists():
        syms = subprocess.run([nm, "-C", str(elf)], capture_output=True, text=True, errors="replace").stdout
        gnss_off = "AP_IDS_GNSSINT_ENABLED=0" in info["defines"]
        for sym, what in SYMBOLS.items():
            if sym == "AP_IDS_GNSSIntegrity" and gnss_off:
                continue   # compiled out on request
            checks[what] = sym in syms
        if info["scripting"]:   # boards without Lua scripting cannot have the binding
            checks["ids Lua binding"] = LUA_BINDING in syms or "AP_IDS_event_sequence" in syms
    romfs_h = bdir / "ap_romfs_embedded.h"
    embedded = sorted(set(re.findall(r"scripts/[\w/]+\.lua", romfs_h.read_text(errors="replace")))) if romfs_h.exists() else []
    info["embedded_scripts"] = embedded

    if info["scripts"] == "sd":
        sd = out / "APM" / "scripts"
        shutil.copytree(SCRIPTS, sd, dirs_exist_ok=True)

    summary = [l for l in build_output.splitlines() if l.startswith(("Target ", "bin/"))]
    info.update(artifacts=artifacts, symbol_checks=checks, size_summary=summary,
                base_commit=BASE_COMMIT, patches=json.loads((tree / STAMP).read_text()).get("patches", []),
                toolchain=toolchain_version(kind))
    (out / "build.json").write_text(json.dumps(info, indent=2))

    lines = [
        f"SPIDERS.Mk1 custom image: {info['board']} / {info['vehicle']}",
        f"built:        {info['built']}",
        f"base:         ArduPilot {BASE_COMMIT[:8]} + AP_IDS",
        f"toolchain:    {info['toolchain']}",
        "patches:      " + "\n              ".join(info["patches"] + info["extra_patches"]),
        f"defines:      {' '.join(info['defines']) or '(none)'}",
        f"scripts:      {info['scripts']}" + (f" ({len(embedded)} embedded in ROMFS)" if embedded else ""),
        "defaults:     " + (" ".join(f"{k}={v}" for k, v in info["params"].items()) or "(none)"),
    ]
    for a in artifacts:
        lines.append(f"{a['file']:<28}{a['sha256']}  {a['bytes']} B")
    lines += ["size:"] + [f"  {l}" for l in summary]
    lines += ["checks:"] + [f"  {'OK  ' if ok else 'MISS'} {k}" for k, ok in checks.items()]
    lines += [f"WARNING: {w}" for w in info["warnings"]]
    lines.append("NOT A RELEASE (FW-00 open). Bench use only, props off, until it passes the bench checklist.")
    (out / "BUILD_INFO.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def toolchain_version(kind):
    cc = {"chibios": "arm-none-eabi-g++", "sitl": "g++"}.get(kind)
    if cc and shutil.which(cc):
        return subprocess.run([cc, "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    return "(selected by waf for this board)"


# ---------------------------------------------------------------- CLI

def cmd_list(_args):
    print("Vehicles: " + ", ".join(VEHICLES) + "   (frame type, e.g. quad/hexa/octa/X8/Y6/tri, is the FRAME_CLASS/FRAME_TYPE parameter, not a build option)")
    print("Not yet:  " + ", ".join(UNSUPPORTED) + "   (AP_IDS has no hooks in those vehicles)\n")
    print(f"{'preset':<16}{'board':<18}{'vehicle':<8}notes")
    for name, t in load_targets().items():
        print(f"{name:<16}{t['board']:<18}{t['vehicle']:<8}{t.get('notes', '')}")
    print("\nAny other board: fwbuild.py build --board <name>   (fwbuild.py boards lists them)")


def cmd_boards(args):
    tree = Path(args.tree).expanduser().resolve()
    if not (tree / STAMP).exists():
        sys.exit("no builder tree yet: run one build first (it clones ArduPilot)")
    print("\n".join(list_boards(tree)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", default="~/spiders-fwbuild/ardupilot", help="builder-owned ArduPilot tree")
    ap.add_argument("--mirror", help="local ArduPilot checkout to clone from (offline), e.g. /root/ardupilot-471")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="presets and vehicles")
    sub.add_parser("boards", help="all ArduPilot board names")
    b = sub.add_parser("build", help="build an image")
    b.add_argument("--target", help="preset from targets.json")
    b.add_argument("--board", help="any ArduPilot board name (overrides the preset)")
    b.add_argument("--vehicle", help="copter (default) or heli")
    b.add_argument("--scripts", choices=["auto", "embed", "sd", "none"],
                   help="Lua IDS scripts: embed in ROMFS, sd = put them in the output APM/scripts, none")
    b.add_argument("--heap", type=int, help="SCR_HEAP_SIZE default in bytes")
    b.add_argument("--param", action="append", default=[], metavar="NAME=VALUE", help="extra default parameter (repeatable)")
    b.add_argument("--defaults", help="parameter file merged into the image defaults")
    b.add_argument("--no-gnss-integrity", action="store_true", help="compile out the GNSS integrity engine (saves flash/RAM)")
    b.add_argument("--define", action="append", default=[], metavar="NAME=VALUE", help="extra C++ define")
    b.add_argument("--extra-hwdef", help="extra hwdef file (ChibiOS) to enable/disable features")
    b.add_argument("--patch", action="append", default=[], help="your own patch, applied after the PUSHPAK patches")
    b.add_argument("--overlay", action="append", default=[], help="directory copied onto the tree root (e.g. your own libraries/)")
    b.add_argument("--static", action="store_true", help="static link (Linux boards)")
    b.add_argument("--waf-configure-arg", action="append", default=[], help="pass-through waf configure argument")
    b.add_argument("--name", help="output folder label")
    b.add_argument("--out", help="output folder (default firmware/build_out/custom/<label>_<time>)")
    b.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    b.add_argument("--clean", action="store_true", help="re-apply sources and patches even if unchanged")
    b.add_argument("--install-prereqs", action="store_true", help="run ArduPilot's install-prereqs-ubuntu.sh first")
    b.add_argument("--dry-run", action="store_true", help="prepare the tree and print the waf commands only")
    args = ap.parse_args()
    if sys.platform.startswith("win"):
        sys.exit("fwbuild.py runs on Linux. On Windows use firmware\\builder\\build_firmware.ps1 (it runs this in WSL).")
    try:
        {"list": cmd_list, "boards": cmd_boards, "build": build}[args.cmd](args)
    except BuildError as e:
        log(f"ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
