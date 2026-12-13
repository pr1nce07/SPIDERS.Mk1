// Operator dashboard: calm, flight-awareness only (spec §10/§11). Raw packets,
// feature vectors, hashes and detector internals live in other workspaces.
import { useMemo } from "react";
import { useLive } from "../services/store";
import { go, openDrawer } from "../lib/nav";
import MapView, { type MapMarker } from "../map/MapView";
import { Badge, Confidence, Empty, Panel, State } from "../components/ui";
import Chart from "../charts/Chart";
import { ago, num, time } from "../lib/format";
import type { FieldValue, Telemetry } from "../types";

const I = (d: string) => <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{d.split("|").map((x, i) => <path key={i} d={x} />)}</svg>;

const FAMILIES: [string, string][] = [["GPS", "GPS"], ["MAVLINK", "MAVLINK"], ["COMMAND", "COMMAND"], ["RC_LINK", "RC"], ["IMU", "IMU"],
  ["MISSION", "MISSION"], ["PARAMETER", "PARAM"], ["OFFBOARD", "OFFBOARD"]];

export function cell(f: FieldValue | undefined, digits = 1): { v: string; cls: string; age?: string } {
  if (!f || f.value === null || f.value === undefined) return { v: "N/A", cls: "na" };
  const v = typeof f.value === "number" ? f.value.toFixed(digits) : String(f.value);
  return { v, cls: f.availability === "STALE" ? "stale" : f.availability === "AVAILABLE" ? "" : "na", age: f.availability === "STALE" ? `stale ${ago(f.age_s)}` : undefined };
}

export function TelemetryStrip({ tel }: { tel: Telemetry }) {
  const v = tel.vehicle || {};
  const c = tel.connection;
  const alt = cell(v.relative_alt_m), spd = cell(v.groundspeed_ms ?? v.ekf_speed_ms), hdg = cell(v.heading_deg, 0), climb = cell(v.climb_ms);
  const batv = cell(v.battery_voltage_v, 2);
  const cells: [string, { v: string; cls: string; age?: string }, string, string][] = [
    ["ALT", alt, "m", alt.age || `rel. home · ${v.relative_alt_m?.source ?? "N/A"}`],
    ["SPD", spd, "m/s", spd.age || "ground speed"],
    ["HDG", hdg, "°", hdg.age || "EKF heading"],
    ["CLIMB", climb, "m/s", climb.age || "vertical speed"],
    ["BAT", batv, "V", v.battery_remaining_pct?.value != null ? `${v.battery_remaining_pct.value}% remaining` : "remaining N/A"],
    ["GPS", cell(v.gps_fix, 0), "", `${v.gps_sats?.value ?? "N/A"} sats · HDOP ${v.gps_hdop?.value ?? "N/A"}`],
    ["LINK", { v: c ? num(c.packet_rate_hz, 0) : "N/A", cls: c ? "" : "na" }, "Hz", c ? `HB ${ago(c.heartbeat_age_s)} · loss ${c.estimated_loss_pct ?? "N/A"}%` : "no link"],
  ];
  return (
    <div className="tstrip">
      {cells.map(([k, cv, unit, sub]) => (
        <div key={k} className={`tcell ${cv.cls}`}>
          <div className="k">{k}</div>
          <div className="v">{cv.v}{cv.v !== "N/A" && unit && <small>{unit}</small>}</div>
          <div className="s">{sub}</div>
        </div>
      ))}
    </div>
  );
}

export function useMapMarkers(): MapMarker[] {
  const alerts = useLive((s) => s.alerts);
  const incidents = useLive((s) => s.incidents);
  const track = useLive((s) => s.track);
  return useMemo(() => {
    if (!track.length) return [];
    const near = (t: number) => {
      let lo = 0, hi = track.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (track[mid][0] < t) lo = mid + 1; else hi = mid;
      }
      return track[lo];
    };
    const out: MapMarker[] = [];
    alerts.filter((a) => ["ANOMALOUS", "SUSPECTED", "CONFIRMED"].includes(a.state)).slice(0, 150).forEach((a) => {
      const p = near(a.t);
      if (p) out.push({ lat: p[1], lon: p[2], kind: "anomaly", label: `${time(a.t)} ${a.detector}: ${a.title}`, onClick: () => openDrawer({ kind: "result", id: a.result_id }) });
    });
    Object.values(incidents).forEach((i) => {
      const p = near(i.first_seen);
      if (p) out.push({ lat: p[1], lon: p[2], kind: "incident", label: `${i.incident_id}: ${i.title}`, onClick: () => go(`incidents/${i.incident_id}`) });
    });
    return out;
  }, [alerts, incidents, track]);
}


export default function Dashboard() {
  const tel = useLive((s) => s.telemetry);
  const track = useLive((s) => s.track);
  const ids = useLive((s) => s.ids);
  const incidents = useLive((s) => s.incidents);
  const alerts = useLive((s) => s.alerts);
  const timeline = useLive((s) => s.timeline);
  const health = useLive((s) => s.health);
  const markers = useMapMarkers();
  const status = useLive(s => s.connection?.state ?? s.health?.connection?.state);
  const ws = useLive(s => s.ws);
  const connected = !!tel.session_id && ws.telemetry === "open" && status !== "DISCONNECTED";
  const active = alerts.filter(a => a.status === "NEW");
  const open = Object.values(incidents).filter(i => i.status === "OPEN");
  const detectors = ws.ids === "open" ? ids?.detectors || [] : [];
  const online = detectors.filter(d => d.health === "ONLINE").length;
  const waiting = detectors.filter(d => d.health === "WAITING_FOR_DATA").length;
  const ratio = detectors.length ? online / detectors.length : null;
  const vehicle = tel.vehicle || {};
  const lat = vehicle.lat?.value, lon = vehicle.lon?.value;
  const field = (f?: FieldValue) => connected && f?.availability === "AVAILABLE" && typeof f.value === "number" && f.value >= 0 ? f.value : null;
  const hz = connected ? tel.connection?.packet_rate_hz : null;
  const battery = field(vehicle.battery_remaining_pct);
  const sats = field(vehicle.gps_sats);
  const history = useLive(s => s.signal);
  const series = useMemo(() => [
    {name:"Telemetry (Hz)", color:"#739aff", area:true, points:history.rate},
    {name:"Satellites", color:"#31c77e", points:history.sats}
  ], [history]);
  const recent = [...alerts].sort((a,b)=>b.t-a.t).slice(0,5);
  const events = timeline.slice(-5).reverse();
  const metrics = [
    ["Telemetry", hz == null ? "—" : num(hz,0)+" Hz","M2 8Q12 -1 22 8M5.5 12Q12 6 18.5 12M9 16Q12 13 15 16M12 20h.01"],
    ["Battery", battery == null ? "—" : battery+"%","M3 6.5h14q2 0 2 2v7q0 2-2 2H3q-2 0-2-2v-7q0-2 2-2ZM22 10v4M5 10v4m3-4v4m3-4v4m3-4v4"],
    ["Satellites",sats == null ? "—" : String(sats),"M8 10l5-5 6 6-5 5zM10 8L5 3 2 6l5 5 3-3ZM16 14l5 5-3 3-5-5 3-3ZM17 7l4-4M2 15a7 7 0 0 1 7 7M2 19a3 3 0 0 1 3 3"]
  ];
  return <div className="studio">
    <header><div><h1>Mission overview</h1><p>{connected ? "Receiving telemetry · "+tel.session_id : "No live telemetry. Connect a source to begin monitoring."}</p></div>
    <button className="btn" onClick={()=>openDrawer({kind:"connect"})}>{connected?"Manage connection":"Connect source"}</button></header>
    <div className="studio-grid">
      <section><header><h2>System health</h2><button className="btn sm" onClick={()=>go("ids")}>View details</button></header>
      <div className="readings">{metrics.map(([label,value,path])=><div key={label}>{I(path)} {value}<small>{label}</small></div>)}</div>
      <div className="readiness">
        <div><span>Detector readiness</span><strong>{ratio === null ? "Unavailable" : Math.round(ratio * 100) + "%"}</strong></div>
        <progress aria-label="Detector readiness" max={1} value={ratio ?? 0} aria-valuetext={ratio === null ? "Unavailable" : online + " of " + detectors.length + " online"} />
      </div>
      <div className="facts"><span>Online　{ratio===null?"—":online+" / "+detectors.length}</span><span>Waiting　{ratio===null?"—":waiting}</span><span>Recorder　{ws.health!=="open"||health?.recording==null?"—":health.recording?"Active":"Off"}</span><span>Link　{connected?"Connected":"Offline"}</span></div></section>
      <section><header><h2>✦　Signal history</h2><small>Last 12 min of session</small></header>
      {history.rate.length || history.sats.length ? <Chart series={series} height={252}/> : <div className="awaiting">Waiting for signal data</div>}
      <button className="insight" onClick={()=>go("alerts")}>Review alerts ↗<small>{active.length} new alerts · {open.length} open incidents {active[0] && " · "+active[0].title}</small></button></section>
    </div>
    <div className="studio-grid lower">
      <section><header><h2>Flight map</h2><button className="btn sm" onClick={()=>go("flight")}>Flight monitor ↗</button></header>
      {connected ? <MapView height={320} track={track} vehicle={lat != null && lon != null ? {lat,lon,heading:vehicle.heading_deg?.value ?? vehicle.yaw_deg?.value}:null} home={tel.home} markers={markers}/> : <div className="awaiting"><button className="btn" onClick={()=>openDrawer({kind:"connect"})}>Connect to view flight map</button></div>}</section>
      <section><header><h2>Recent activity</h2><button className="btn sm" onClick={()=>go("alerts")}>View alerts ↗</button></header>
      {recent.length ? recent.map(a=><button className="entry" key={a.alert_id} onClick={()=>openDrawer({kind:"result",id:a.result_id})}>{a.title}<small>{a.severity} · {a.detector} · {time(a.t)}</small></button>) : events.length ? events.map(e=><button className="entry" key={e.id} onClick={()=>go(e.ref?.incident_id?"incidents/"+e.ref.incident_id:"replay")}>{e.title}<small>{time(e.t)}</small></button>) : <div className="awaiting">No recent activity</div>}</section>
    </div>
  </div>;
}


