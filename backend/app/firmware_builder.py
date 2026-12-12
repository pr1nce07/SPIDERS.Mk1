"""Firmware builder jobs for the GCS UI.

Runs firmware/builder/fwbuild.py (inside WSL on Windows) as a background process,
one build at a time, and exposes its progress. It only produces image files: nothing
here flashes a board or talks to a vehicle.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .config import PROJECT_ROOT

FIRMWARE = PROJECT_ROOT / "firmware"
FWBUILD = FIRMWARE / "builder" / "fwbuild.py"
TARGETS = FIRMWARE / "builder" / "targets.json"
OUT_ROOT = FIRMWARE / "build_out" / "custom"

BOARD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}$")
PARAM_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,15}$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
PROGRESS_RE = re.compile(r"^\[\s*(\d+)/(\d+)\]")
PHASES = ["prepare", "configure", "compile", "package"]
DOWNLOADABLE = {".apj", ".bin", ".hex", ".elf", ".abin", ".parm", ".txt", ".json", ".log", ""}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wsl_path(p: Path) -> str:
    s = str(p.resolve())
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", s)
    if not m:
        raise RuntimeError(f"cannot map {s} into WSL")
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")


class Job:
    def __init__(self, spec: dict, user: str):
        self.id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.spec = spec
        self.user = user
        self.status = "queued"          # queued | running | succeeded | failed | cancelled
        self.phase = "prepare"
        self.progress: Optional[float] = None
        self.started = _now()
        self.t0 = time.time()
        self.finished: Optional[str] = None
        self.elapsed_s = 0.0
        self.error: Optional[str] = None
        self.lines: deque[str] = deque(maxlen=4000)
        self.line_count = 0
        self.pid: Optional[int] = None
        self.proc: Optional[subprocess.Popen] = None
        self.out = OUT_ROOT / self.id

    def view(self, since: Optional[int] = None) -> dict:
        d: dict[str, Any] = {
            "id": self.id, "status": self.status, "phase": self.phase, "progress": self.progress,
            "started": self.started, "finished": self.finished, "user": self.user, "spec": self.spec,
            "elapsed_s": round(self.elapsed_s if self.finished else time.time() - self.t0, 1),
            "error": self.error, "line_count": self.line_count,
        }
        if since is not None:
            first = self.line_count - len(self.lines)
            start = max(since, first)
            d["log_from"] = start
            d["log"] = list(self.lines)[start - first:]
        if self.status == "succeeded":
            d["result"] = read_result(self.out)
        return d


def read_result(out: Path) -> Optional[dict]:
    f = out / "build.json"
    if not f.exists():
        return None
    try:
        info = json.loads(f.read_text())
    except ValueError:
        return None
    info["files"] = sorted(p.name for p in out.iterdir() if p.is_file() and p.suffix in DOWNLOADABLE)
    info["sd_scripts"] = (out / "APM" / "scripts").is_dir()
    return info


class FirmwareBuilder:
    def __init__(self, config):
        self.config = config
        self.lock = threading.Lock()
        self.current: Optional[Job] = None
        self.jobs: dict[str, Job] = {}
        self._boards: Optional[list[str]] = None

    # ------------------------------------------------------------ environment
    def _base_cmd(self) -> list[str]:
        """Command prefix that runs bash with fwbuild.py available on the build host."""
        if sys.platform.startswith("win"):
            distro = self.config.get("firmware_builder.wsl_distro", "Ubuntu-24.04")
            # -e runs the command without the login shell, so "$@" and $! reach our bash -c intact
            return ["wsl.exe", "-d", distro, "-e"]
        return []

    def _script(self) -> str:
        return _wsl_path(FWBUILD) if sys.platform.startswith("win") else str(FWBUILD)

    def _global_args(self) -> list[str]:
        args = ["--tree", self.config.get("firmware_builder.tree", "~/spiders-fwbuild/ardupilot")]
        mirror = self.config.get("firmware_builder.mirror")
        if mirror:
            args += ["--mirror", mirror]
        return args

    def available(self) -> dict:
        if sys.platform.startswith("win"):
            if shutil.which("wsl.exe") is None:
                return {"ok": False, "reason": "WSL is not installed. The builder needs WSL with an Ubuntu distro."}
            return {"ok": True, "host": f"WSL ({self.config.get('firmware_builder.wsl_distro', 'Ubuntu-24.04')})"}
        return {"ok": True, "host": "local Linux"}

    def options(self) -> dict:
        targets = json.loads(TARGETS.read_text())["targets"]
        return {
            "available": self.available(),
            "presets": [{"id": k, **v} for k, v in targets.items()],
            "vehicles": [{"id": "copter", "label": "Multicopter"}, {"id": "heli", "label": "Helicopter"}],
            "unsupported_vehicles": ["Plane", "Rover", "Sub", "Blimp"],
            "scripts": ["auto", "embed", "sd", "none"],
        }

    def boards(self) -> list[str]:
        if self._boards:
            return self._boards
        cmd = self._base_cmd() + ["python3", self._script()] + self._global_args() + ["boards"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            return []
        if r.returncode != 0:
            return []
        names = [t for line in r.stdout.splitlines() if not line.startswith("[") for t in line.split() if BOARD_RE.match(t)]
        self._boards = sorted(set(names), key=str.lower)
        return self._boards

    # ------------------------------------------------------------ jobs
    def validate(self, spec: dict) -> list[str]:
        targets = json.loads(TARGETS.read_text())["targets"]
        target = spec.get("target")
        board = spec.get("board")
        if target and target not in targets:
            raise ValueError(f"unknown preset '{target}'")
        if not target and not board:
            raise ValueError("choose a preset or a board")
        if board and not BOARD_RE.match(board):
            raise ValueError("board name has invalid characters")
        if self._boards and board and board not in self._boards and not target:
            raise ValueError(f"ArduPilot has no board named '{board}'")
        if spec.get("vehicle") not in (None, "copter", "heli"):
            raise ValueError("vehicle must be copter or heli")
        if spec.get("scripts") not in (None, "auto", "embed", "sd", "none"):
            raise ValueError("scripts must be auto, embed, sd or none")
        heap = spec.get("heap")
        if heap is not None and not (50_000 <= int(heap) <= 2_000_000):
            raise ValueError("script heap must be between 50000 and 2000000 bytes")

        args = ["build", "--out", self._out_arg(spec["_out"])]
        if target:
            args += ["--target", target]
        if board:
            args += ["--board", board]
        for k in ("vehicle", "scripts"):
            if spec.get(k):
                args += [f"--{k}", spec[k]]
        if heap is not None:
            args += ["--heap", str(int(heap))]
        for name, value in (spec.get("params") or {}).items():
            name, value = str(name).strip().upper(), str(value).strip()
            if not PARAM_RE.match(name) or not NUM_RE.match(value):
                raise ValueError(f"parameter {name}={value}: use NAME=number")
            args += ["--param", f"{name}={value}"]
        if spec.get("no_gnss_integrity"):
            args.append("--no-gnss-integrity")
        if spec.get("clean"):
            args.append("--clean")
        return args

    def _out_arg(self, out: Path) -> str:
        return _wsl_path(out) if sys.platform.startswith("win") else str(out)

    def start(self, spec: dict, user: str) -> Job:
        with self.lock:
            if self.current and self.current.status in ("queued", "running"):
                raise RuntimeError(f"build {self.current.id} is still running")
            clean_spec = {k: v for k, v in spec.items() if v not in (None, "", {}, False)}
            job = Job(clean_spec, user)
            fw_args = self.validate({**spec, "_out": job.out})
            job.out.mkdir(parents=True, exist_ok=True)
            (job.out / "job.json").write_text(json.dumps({"id": job.id, "spec": clean_spec, "user": user, "started": job.started}, indent=2))
            # setsid puts the build in its own process group, so cancel can stop waf and the compilers.
            inner = 'setsid "$@" & pid=$!; echo "[fwbuild] pid $pid"; wait $pid'
            cmd = self._base_cmd() + ["bash", "-c", inner, "fwbuild", "python3", "-u", self._script()] + self._global_args() + fw_args
            job.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        errors="replace", bufsize=1, cwd=str(PROJECT_ROOT))
            job.status = "running"
            self.current = job
            self.jobs[job.id] = job
            threading.Thread(target=self._pump, args=(job,), daemon=True, name=f"fwbuild-{job.id}").start()
            return job

    def _pump(self, job: Job) -> None:
        assert job.proc and job.proc.stdout
        for raw in job.proc.stdout:
            line = raw.rstrip("\r\n").replace("\x00", "")
            job.lines.append(line)
            job.line_count += 1
            m = PROGRESS_RE.match(line)
            if line.startswith("[fwbuild] pid "):
                job.pid = int(line.split()[-1])
            elif m:
                done, total = int(m.group(1)), int(m.group(2))
                if total > 50:   # the main build, not waf's small generator steps
                    job.phase = "compile"
                    job.progress = round(done / total, 4)
            elif "waf configure" in line or "Setting board to" in line:
                job.phase = "configure"
            elif line.startswith(("BUILD SUMMARY", "SPIDERS.Mk1 custom image")):
                job.phase = "package"
            elif line.startswith("[fwbuild] ERROR:"):
                job.error = line[len("[fwbuild] ERROR:"):].strip()
            elif job.error and line.startswith("  ") and len(job.error) < 600:
                job.error += "\n" + line.strip()
        rc = job.proc.wait()
        job.finished = _now()
        job.elapsed_s = time.time() - job.t0
        if job.status == "cancelled":
            pass
        elif rc == 0 and (job.out / "build.json").exists():
            job.status, job.progress, job.phase = "succeeded", 1.0, "package"
        else:
            job.status = "failed"
            job.error = job.error or f"build exited with code {rc}"
        self._save(job)

    @staticmethod
    def _save(job: Job) -> None:
        (job.out / "job.json").write_text(json.dumps(
            {"id": job.id, "spec": job.spec, "user": job.user, "started": job.started, "finished": job.finished,
             "status": job.status, "error": job.error, "elapsed_s": round(job.elapsed_s, 1)}, indent=2))

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.status != "running":
            raise RuntimeError("build is not running")
        job.status = "cancelled"
        if job.pid:
            # stop the whole process group (fwbuild, waf, compilers); SIGKILL whatever ignores SIGTERM
            stop = 'kill -TERM -- -"$1" 2>/dev/null; for i in 1 2 3 4 5; do sleep 1; kill -0 -- -"$1" 2>/dev/null || exit 0; done; kill -KILL -- -"$1" 2>/dev/null'
            subprocess.run(self._base_cmd() + ["bash", "-c", stop, "stop", str(job.pid)], capture_output=True, timeout=30)
        if job.proc:
            try:
                job.proc.terminate()
            except OSError:
                pass
        job.lines.append("[fwbuild] cancelled by user")
        job.line_count += 1
        job.finished = _now()
        job.elapsed_s = time.time() - job.t0
        self._save(job)
        return job

    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def history(self, limit: int = 30) -> list[dict]:
        rows = []
        if OUT_ROOT.exists():
            for d in sorted(OUT_ROOT.iterdir(), reverse=True):
                if not d.is_dir():
                    continue
                if d.name in self.jobs:
                    rows.append(self.jobs[d.name].view())
                    continue
                meta: dict[str, Any] = {}
                if (d / "job.json").exists():
                    try:
                        meta = json.loads((d / "job.json").read_text())
                    except ValueError:
                        pass
                result = read_result(d)
                status = meta.get("status") or ("succeeded" if result else "interrupted")
                if status in ("queued", "running"):
                    status = "interrupted"   # the GCS restarted while it ran
                rows.append({"id": d.name, "status": status, "spec": meta.get("spec", {}),
                             "started": meta.get("started") or (result or {}).get("built"),
                             "finished": meta.get("finished"), "elapsed_s": meta.get("elapsed_s"),
                             "error": meta.get("error"), "result": result})
                if len(rows) >= limit:
                    break
        return rows

    def file(self, job_id: str, name: str) -> Path:
        if not re.match(r"^[\w.-]+$", job_id) or not re.match(r"^[\w.+-]+$", name):
            raise FileNotFoundError(name)
        d = (OUT_ROOT / job_id).resolve()
        f = (d / name).resolve()
        if d.parent != OUT_ROOT.resolve() or f.parent != d or not f.is_file() or f.suffix not in DOWNLOADABLE:
            raise FileNotFoundError(name)
        return f

    def sd_zip(self, job_id: str) -> Path:
        d = (OUT_ROOT / job_id).resolve()
        if d.parent != OUT_ROOT.resolve() or not (d / "APM" / "scripts").is_dir():
            raise FileNotFoundError("no SD card scripts in this build")
        z = d / "sd_card_APM.zip"
        if not z.exists():
            shutil.make_archive(str(z.with_suffix("")), "zip", root_dir=d, base_dir="APM")
        return z
