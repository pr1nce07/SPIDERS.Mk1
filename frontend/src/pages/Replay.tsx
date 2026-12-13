// Flight replay (spec §41, §66): replays recorded frames through the same engine.
import { useMemo, useRef, useState } from "react";
import { api } from "../services/api";
import { toast, useLive, setState } from "../services/store";
import { go, openDrawer } from "../lib/nav";
import MapView from "../map/MapView";
import Chart from "../charts/Chart";
import { Badge, Empty, PageTitle, Panel, Seg, State, Timeline, useAsync } from "../components/ui";
import { TelemetryStrip, useMapMarkers } from "./Dashboard";
import { Comparison } from "./IDS";
import { time } from "../lib/format";

export default function Replay() {
  const tel = useLive((s) => s.telemetry);
  const track = useLive((s) => s.track);
  const timeline = useLive((s) => s.timeline);
  const packets = useLive((s) => s.packets);
  const markers = useMapMarkers();
  const { data: datasets } = useAsync<any[]>(() => api.get("/api/replay/datasets"), []);
  const [ds, setDs] = useState("");
  const rp = tel.replay;
  const [preferred, setPreferred] = useState(1);
  const speed = rp?.speed ?? preferred;
  const [busy, setBusy] = useState("");
  const [preview, setPreview] = useState<number | null>(null);
  const dragging = useRef(false);
  const pending = useRef(false);
  const selected = ds || rp?.ref || datasets?.[0]?.ref || "";
  const run = async (label: string, request: () => Promise<any>) => {
    if (pending.current) return;
    pending.current = true;
    setBusy(label);
    try {
      const result = await request();
      if (result.missing) toast("No " + result.missing + " found in this recording", "warn");
      if (result.ref) setState(s => s.telemetry.session_id === tel.session_id
        ? {telemetry: {...s.telemetry, replay:result}} : {});
    } catch (e: any) { toast(e.message,"error"); }
    finally { pending.current = false; setBusy(""); setPreview(null); }
  };
  const start = () => run("Loading", () => api.post("/api/connection", {type:"replay", dataset:selected, speed}));
  const ctl = (action:string, value?:number|string) => run(action === "jump" ? "Finding event" : action === "seek" ? "Seeking" : "Updating",
    () => api.post("/api/replay/control", {action,value}));
  const seek = (offset:number) => {
    if (!rp || pending.current) return;
    setPreview(offset);
    ctl("seek", offset >= rp.duration_s ? rp.t_end : rp.t_start + offset);
  };
  const v = tel.vehicle || {};
  const recent = useMemo(() => packets.slice(-12).reverse(), [packets]);
  return (
    <div className="col">
      <PageTitle title="Replay" sub="recorded telemetry re-analysed — never regenerated" />
      <Panel><fieldset disabled={!!busy} aria-label="Replay controls" style={{border:0,padding:0,margin:0,minWidth:0}}><div className="row wrap">
        <select className="in" aria-label="Recording" value={selected} onChange={(e) => setDs(e.target.value)}>{(datasets || []).map((d) => <option key={d.ref} value={d.ref}>[{d.kind}] {d.label}</option>)}</select>
        <Seg<number> value={speed} onChange={(s) => { if (rp) ctl("speed", s); else setPreferred(s); }} options={[0.25, 0.5, 1, 2, 5, 10].map((x) => ({ v: x, l: `${x}×` }))} />
        <button className="btn primary" onClick={start} disabled={!datasets?.length}>Load & play</button>
        {rp && <>
          <button className="btn" onClick={() => ctl(rp.finished || rp.paused ? "play" : "pause")}>{rp.finished ? "↻ Restart" : rp.paused ? "▶ Play" : "❚❚ Pause"}</button>
          <button className="btn sm" onClick={() => ctl("jump", "anomaly")}>First anomaly</button>
          <button className="btn sm" onClick={() => ctl("jump", "incident")}>Incident</button>
          <button className="btn sm" onClick={() => ctl("jump", "command")}>Command</button>
          <Badge v={rp.finished ? "FINISHED" : rp.paused ? "PAUSED" : "PLAYING"} tone={rp.finished ? "muted" : "info"} />
          <span className="small muted">Drag to seek forward or backward.</span></>}
      </div>
      {rp && <div className="row mt">
        <span className="mono small">{(preview ?? rp.offset_s).toFixed(1)}s</span>
        <input type="range" className="grow" aria-label="Seek recording" min={0} max={rp.duration_s} step={0.01}
          style={{minWidth:0, touchAction:"pan-y",cursor:"pointer"}} value={preview ?? rp.offset_s}
          onPointerDown={e => {
            if (!e.isPrimary || e.button !== 0) return;
            dragging.current = true;
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onChange={e => {
            const offset = e.currentTarget.valueAsNumber;
            if (dragging.current) setPreview(offset); else seek(offset);
          }}
          onPointerUp={e => {
            if (!dragging.current || !e.isPrimary) return;
            dragging.current = false;
            seek(e.currentTarget.valueAsNumber);
          }}
          onLostPointerCapture={() => { if (dragging.current) {dragging.current=false;setPreview(null);} }}
          onKeyDown={e => {
            const delta = ({ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1,PageDown:-10,PageUp:10} as Record<string,number>)[e.key];
            if (!delta) return;
            e.preventDefault();
            seek(Math.max(0,Math.min(rp.duration_s,rp.offset_s+delta)));
          }} />
        <span className="mono small">{rp.duration_s.toFixed(1)}s · frame {rp.position}/{rp.total}</span>
      </div>}</fieldset><span role="status" className="small muted">{busy && busy+"…"}</span></Panel>
      {tel.kind !== "replay" ? <Empty title="NO REPLAY ACTIVE" text="Select a capture, forensic case or imported log and press Load & play." /> : (
        <>
          <div className="grid" style={{ gridTemplateColumns: "minmax(0,1fr) 360px" }}>
            <div style={{ height: 380 }}><MapView track={track} vehicle={v.lat?.value != null ? { lat: v.lat.value, lon: v.lon.value, heading: v.heading_deg?.value } : null} home={tel.home} markers={markers} /></div>
            <Panel title="Events" bodyStyle={{ maxHeight: 340, overflow: "auto" }}><Timeline events={timeline} onPick={(e) => e.ref?.result_id ? openDrawer({ kind: "result", id: e.ref.result_id }) : e.ref?.incident_id ? go(`incidents/${e.ref.incident_id}`) : rp && ctl("seek", e.type === "SESSION_START" ? rp.t_start : e.t)} /></Panel>
          </div>
          <TelemetryStrip tel={tel} />
          <div className="grid g2">
            <Panel title="Detectors (synchronised)"><Comparison /></Panel>
            <Panel title="Packet stream" flush><table className="tbl"><tbody>{recent.map((p) => <tr key={p.idx} className="click" onClick={() => openDrawer({ kind: "packet", session: tel.session_id!, idx: p.idx })}><td className="mono small">{time(p.t, true)}</td><td className="mono small">{p.sysid}/{p.compid}</td><td>{p.msg}</td><td className="mono small">seq {p.seq}</td></tr>)}</tbody></table></Panel>
          </div>
        </>
      )}
    </div>
  );
}


