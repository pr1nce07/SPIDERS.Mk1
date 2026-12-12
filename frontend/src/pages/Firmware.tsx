// Firmware builder: ArduPilot + PUSHPAK IDS images for any board.
// Builds files only; nothing here flashes a board or talks to a vehicle.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../services/api";
import { toast } from "../services/store";
import { Badge, Empty, PageTitle, Panel, Seg, useAsync } from "../components/ui";

type Preset = { id: string; board: string; vehicle: string; heap?: number | null; scripts?: string; notes?: string };
type Options = { available: { ok: boolean; reason?: string; host?: string }; presets: Preset[]; unsupported_vehicles: string[] };
type Build = {
  id: string; status: string; phase?: string; progress?: number | null; started?: string; finished?: string | null;
  elapsed_s?: number | null; error?: string | null; spec: any; result?: any; log?: string[]; log_from?: number; line_count?: number;
};

const PHASES = [["prepare", "Prepare sources"], ["configure", "Configure"], ["compile", "Compile"], ["package", "Package"]] as const;
const SCRIPT_HELP: Record<string, string> = {
  auto: "Embedded when the board supports Lua scripting, skipped when it does not.",
  embed: "The IDS Lua scripts are built into the image. Nothing to copy to the SD card.",
  sd: "Not in the image. You get an APM/scripts folder to copy to the SD card.",
  none: "Native IDS only, no Lua confirmation stage.",
};
const fmtTime = (s?: number | null) => (s == null ? "" : s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
const fmtBytes = (b: number) => (b > 1e6 ? `${(b / 1048576).toFixed(2)} MB` : `${(b / 1024).toFixed(0)} KB`);
const fileUrl = (id: string, name: string) => `/api/firmware/builds/${encodeURIComponent(id)}/files/${encodeURIComponent(name)}`;
const PRESET_BOARD: Record<string, { board: string; vehicle: string }> = {};
const label = (b: Build) => {
  const p = PRESET_BOARD[b.spec?.target];
  const v = b.result?.vehicle || b.spec?.vehicle || p?.vehicle || "copter";
  return `${b.result?.board || b.spec?.board || p?.board || "?"} · ${v === "heli" ? "helicopter" : "multicopter"}`;
};

export default function Firmware() {
  const opts = useAsync<Options>(() => api.get("/api/firmware/options"), []);
  const builds = useAsync<{ current: Build | null; history: Build[] }>(() => api.get("/api/firmware/builds"), []);
  const [boards, setBoards] = useState<string[]>([]);
  useEffect(() => { api.get("/api/firmware/boards").then((r) => setBoards(r.boards)).catch(() => {}); }, []);

  // form
  const [preset, setPreset] = useState<string | null>("pixhawk6c");
  const [board, setBoard] = useState("");
  const [vehicle, setVehicle] = useState<"copter" | "heli">("copter");
  const [scripts, setScripts] = useState("auto");
  const [heap, setHeap] = useState("");
  const [paramText, setParamText] = useState("");
  const [noGnss, setNoGnss] = useState(false);
  const [clean, setClean] = useState(false);
  const [busy, setBusy] = useState(false);

  const presets = opts.data?.presets || [];
  presets.forEach((p) => { PRESET_BOARD[p.id] = { board: p.board, vehicle: p.vehicle }; });
  const chosen = presets.find((p) => p.id === preset);
  useEffect(() => {
    if (chosen) { setVehicle(chosen.vehicle as any); setScripts(chosen.scripts || "auto"); setHeap(chosen.heap ? String(chosen.heap) : ""); }
  }, [preset, opts.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const params = useMemo(() => {
    const out: Record<string, string> = {}; const bad: string[] = [];
    paramText.split(/\n|,/).map((l) => l.trim()).filter(Boolean).forEach((l) => {
      const m = l.match(/^([A-Za-z][A-Za-z0-9_]{0,15})\s*[=\s]\s*(-?\d+(?:\.\d+)?)$/);
      if (m) out[m[1].toUpperCase()] = m[2]; else bad.push(l);
    });
    return { out, bad };
  }, [paramText]);
  const boardName = chosen ? chosen.board : board.trim();
  const boardUnknown = !chosen && !!board.trim() && boards.length > 0 && !boards.includes(board.trim());
  const canBuild = !!boardName && !boardUnknown && params.bad.length === 0 && !busy && opts.data?.available.ok;

  // live job
  const [job, setJob] = useState<Build | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const logFrom = useRef(0);
  useEffect(() => {
    const cur = builds.data?.current;
    if (!cur || job) return;
    setJob(cur); logFrom.current = 0;
    // show the running build's choices in the form
    if (cur.spec?.target) setPreset(cur.spec.target); else { setPreset(null); setBoard(cur.spec?.board || ""); }
  }, [builds.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const running = job?.status === "running";
  useEffect(() => {
    if (!job || !running) return;
    let stop = false;
    const tick = async () => {
      try {
        const j: Build = await api.get(`/api/firmware/builds/${job.id}?since=${logFrom.current}`);
        if (stop) return;
        if (j.log?.length) {
          setLog((l) => (j.log_from === logFrom.current ? [...l, ...j.log!] : j.log!).slice(-1500));
          logFrom.current = (j.log_from || 0) + j.log.length;
        }
        setJob(j);
        if (j.status !== "running") {
          builds.reload();
          if (j.status === "succeeded") toast(`Firmware ready: ${label(j)}`, "ok");
          else if (j.status === "failed") toast("Firmware build failed", "error");
          return;
        }
      } catch { /* transient: retry */ }
      if (!stop) setTimeout(tick, 900);
    };
    tick();
    return () => { stop = true; };
  }, [job?.id, running]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setBusy(true);
    try {
      const body: any = { vehicle, scripts, params: params.out, no_gnss_integrity: noGnss, clean };
      if (chosen) body.target = chosen.id; else body.board = boardName;
      if (heap.trim()) body.heap = Number(heap);
      const j: Build = await api.post("/api/firmware/builds", body);
      setLog(j.log || []); logFrom.current = (j.log_from || 0) + (j.log?.length || 0);
      setJob(j);
    } catch (e: any) { toast(e.message, "error"); }
    setBusy(false);
  };
  const cancel = async () => {
    if (!job) return;
    try { setJob(await api.post(`/api/firmware/builds/${job.id}/cancel`)); builds.reload(); } catch (e: any) { toast(e.message, "error"); }
  };

  if (opts.error) return <Empty title="FIRMWARE BUILDER UNAVAILABLE" text={opts.error.message} />;
  if (!opts.data) return <Empty title="LOADING" />;
  const avail = opts.data.available;

  return (
    <div className="col fw">
      <PageTitle title="Firmware Builder" sub="ArduPilot 4.7.1 + PUSHPAK IDS for any flight controller. Builds image files only; it never flashes or contacts a vehicle."
        right={<Badge v={avail.ok ? `BUILD HOST · ${avail.host}` : "NO BUILD HOST"} tone={avail.ok ? "ok" : "crit"} />} />
      {!avail.ok && <div className="notice warn">{avail.reason}</div>}

      <div className={`fw-grid ${job ? "has-job" : ""}`}>
        <div className="col">
          <Panel title={<><span className="fw-step">1</span>Flight controller</>}>
            <div className="fw-presets">
              {presets.map((p) => (
                <button key={p.id} className={`fw-preset ${preset === p.id ? "on" : ""}`} onClick={() => setPreset(p.id)} disabled={running} title={p.notes || ""}>
                  <strong>{p.board}</strong>
                  <span className="small dim">{p.vehicle === "heli" ? "Helicopter" : "Multicopter"}{p.scripts === "none" ? " · native IDS only" : ""}</span>
                </button>
              ))}
              <button className={`fw-preset other ${preset === null ? "on" : ""}`} onClick={() => setPreset(null)} disabled={running}>
                <strong>Other board…</strong><span className="small dim">{boards.length ? `${boards.length} ArduPilot boards` : "any ArduPilot board"}</span>
              </button>
            </div>
            {preset === null && (
              <div className="mt">
                <input className="in fw-board" list="fw-boards" autoFocus placeholder="Type a board name, e.g. CubeOrange, MatekH743, KakuteH7" value={board}
                  onChange={(e) => setBoard(e.target.value)} disabled={running} spellCheck={false} autoCapitalize="none" />
                <datalist id="fw-boards">{boards.map((b) => <option key={b} value={b} />)}</datalist>
                {boardUnknown && <div className="small t-warn mt">ArduPilot has no board called “{board.trim()}”. Pick one from the list.</div>}
              </div>
            )}
            {chosen?.notes && <div className="small dim mt">{chosen.notes}</div>}
          </Panel>

          <Panel title={<><span className="fw-step">2</span>Airframe</>}>
            <Seg options={[{ v: "copter", l: "Multicopter" }, { v: "heli", l: "Helicopter" }]} value={vehicle} onChange={(v) => setVehicle(v as any)} />
            <p className="small dim fw-help">One multicopter image covers quad, hexa, octa, X8, Y6 and tri frames: set FRAME_CLASS and FRAME_TYPE after flashing, or add them below. {opts.data.unsupported_vehicles.join(", ")} are not supported yet (the IDS is wired into ArduCopter only).</p>
          </Panel>

          <Panel title={<><span className="fw-step">3</span>IDS Lua scripts</>}>
            <Seg options={[{ v: "auto", l: "Auto" }, { v: "embed", l: "In firmware" }, { v: "sd", l: "SD card" }, { v: "none", l: "None" }]} value={scripts} onChange={setScripts} />
            <p className="small dim fw-help">{SCRIPT_HELP[scripts]}</p>
          </Panel>

          <details className="panel fw-adv">
            <summary>Advanced options</summary>
            <div className="fw-adv-body">
              <label className="fw-field"><span className="small">Script heap (SCR_HEAP_SIZE, bytes)</span>
                <input className="in" inputMode="numeric" placeholder="firmware default" value={heap} onChange={(e) => setHeap(e.target.value.replace(/\D/g, ""))} /></label>
              <label className="fw-field"><span className="small">Default parameters baked into the image, one per line</span>
                <textarea className="in mono" rows={3} placeholder={"FRAME_CLASS=2\nLOG_DISARMED=1"} value={paramText} onChange={(e) => setParamText(e.target.value)} spellCheck={false} />
                {params.bad.length > 0 && <span className="small t-warn">Not understood: {params.bad.join(", ")} (use NAME=number)</span>}</label>
              <label className="fw-check"><input type="checkbox" checked={noGnss} onChange={(e) => setNoGnss(e.target.checked)} /> Leave out the GNSS integrity engine (frees flash and RAM on small boards)</label>
              <label className="fw-check"><input type="checkbox" checked={clean} onChange={(e) => setClean(e.target.checked)} /> Re-apply all sources and patches before building</label>
            </div>
          </details>

          <div className="fw-go">
            <div className="small dim">{boardName ? <>Builds <strong className="t-text">{boardName}</strong> · {vehicle === "heli" ? "helicopter" : "multicopter"} · scripts {scripts}{Object.keys(params.out).length ? ` · ${Object.keys(params.out).length} parameters` : ""}</> : "Choose a flight controller"}</div>
            <button className="btn primary fw-build" disabled={!canBuild || running} onClick={start}>{running ? "Building…" : busy ? "Starting…" : "Build firmware"}</button>
          </div>
        </div>

        <div className="col">
          {job ? <JobView job={job} log={log} onCancel={cancel} /> : (
            <Panel title="Build"><div className="fw-idle"><div className="fw-chip" aria-hidden="true" /><p className="small dim">Pick a board and press Build firmware. The first build sets up the ArduPilot source tree and takes a few minutes; later builds are incremental.</p></div></Panel>
          )}
          <History rows={builds.data?.history || []} activeId={job?.id} onOpen={(b) => { setJob(b); setLog([]); logFrom.current = 0; }} />
        </div>
      </div>
    </div>
  );
}

function JobView({ job, log, onCancel }: { job: Build; log: string[]; onCancel: () => void }) {
  const running = job.status === "running";
  const phaseIdx = Math.max(0, PHASES.findIndex(([p]) => p === job.phase));
  const pct = job.status === "succeeded" ? 100 : job.progress != null ? Math.round(job.progress * 100) : null;
  const logRef = useRef<HTMLPreElement>(null);
  const [follow, setFollow] = useState(true);
  const [showLog, setShowLog] = useState(true);
  useEffect(() => { if (follow && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight; }, [log, follow]);
  const tone = { running: "info", succeeded: "ok", failed: "crit", cancelled: "muted", interrupted: "warn" }[job.status] || "muted";
  const r = job.result;
  const apj = r?.files?.find((f: string) => f.endsWith(".apj")) || r?.files?.find((f: string) => !f.includes(".") );

  return (
    <Panel title={<>Build <span className="mono small dim">{job.id}</span></>} right={<><Badge v={job.status.toUpperCase()} tone={tone} />{running && <button className="btn sm danger" onClick={onCancel}>Cancel</button>}</>}>
      <div className="fw-phases">
        {PHASES.map(([p, l], i) => {
          const st = job.status === "succeeded" || i < phaseIdx ? "done" : i === phaseIdx ? (running ? "now" : job.status === "failed" ? "fail" : "now") : "";
          return <div key={p} className={`fw-phase ${st}`}><span className="fw-dot" />{l}</div>;
        })}
      </div>
      <div className={`fw-bar ${running && pct == null ? "indet" : ""} ${job.status}`}><div style={{ width: `${pct ?? (running ? 30 : 100)}%` }} /></div>
      <div className="row small dim fw-meta"><span>{label(job)}</span><div className="grow" />{pct != null && <span className="mono">{pct}%</span>}<span className="mono">{fmtTime(job.elapsed_s)}</span></div>

      {job.status === "failed" && <div className="notice crit fw-err"><strong>Build failed.</strong> <span className="mono small">{job.error}</span></div>}
      {job.status === "succeeded" && r && (
        <div className="fw-result">
          {apj && <a className="btn primary" href={fileUrl(job.id, apj)} download>Download {apj}</a>}
          {r.sd_scripts && <a className="btn" href={fileUrl(job.id, "sd_card_APM.zip")} download>SD card scripts (.zip)</a>}
          <div className="fw-files">
            {(r.artifacts || []).map((a: any) => (
              <a key={a.file} className="fw-file" href={fileUrl(job.id, a.file)} download title={`SHA-256 ${a.sha256}`}>
                <span className="mono">{a.file}</span><span className="small dim">{fmtBytes(a.bytes)}</span></a>
            ))}
            {["BUILD_INFO.txt", "defaults.parm", "build.log"].filter((f) => r.files?.includes(f)).map((f) => (
              <a key={f} className="fw-file" href={fileUrl(job.id, f)} download><span className="mono">{f}</span><span className="small dim">info</span></a>
            ))}
          </div>
          <div className="fw-checks">
            {Object.entries(r.symbol_checks || {}).map(([k, ok]) => <Badge key={k} v={`${ok ? "✓" : "✗"} ${k}`} tone={ok ? "ok" : "crit"} />)}
          </div>
          {(r.warnings || []).map((w: string, i: number) => <div key={i} className="notice warn small">{w}</div>)}
          <p className="small dim">Not a release image. Flash it with Mission Planner or QGroundControl and run the bench checklist with props off before flight.</p>
        </div>
      )}

      {(running || log.length > 0) && (
        <div className="fw-logwrap">
          <div className="row small"><button className="btn ghost sm" onClick={() => setShowLog((s) => !s)}>{showLog ? "Hide" : "Show"} build output</button><div className="grow" />
            {showLog && <label className="fw-check small"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow</label>}</div>
          {showLog && <pre ref={logRef} className="code fw-log">{log.slice(-600).join("\n") || "Starting…"}</pre>}
        </div>
      )}
    </Panel>
  );
}

function History({ rows, activeId, onOpen }: { rows: Build[]; activeId?: string; onOpen: (b: Build) => void }) {
  if (!rows.length) return null;
  return (
    <Panel title="Recent builds" flush>
      <table className="tbl"><thead><tr><th>Board</th><th>Status</th><th>Built</th><th className="right">Image</th></tr></thead><tbody>
        {rows.slice(0, 12).map((b) => {
          const apj = b.result?.files?.find((f: string) => f.endsWith(".apj"));
          return (
            <tr key={b.id} className={`click ${b.id === activeId ? "sel" : ""}`} onClick={() => onOpen(b)}>
              <td>{label(b)}</td>
              <td><Badge v={b.status.toUpperCase()} tone={{ succeeded: "ok", failed: "crit", running: "info", interrupted: "warn" }[b.status] || "muted"} /></td>
              <td className="mono small">{(b.started || "").replace("T", " ").substring(0, 16)}</td>
              <td className="right">{apj && <a className="btn sm" href={fileUrl(b.id, apj)} download onClick={(e) => e.stopPropagation()}>.apj</a>}</td>
            </tr>
          );
        })}
      </tbody></table>
    </Panel>
  );
}
