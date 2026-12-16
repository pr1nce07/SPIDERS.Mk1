// Minimal external store + reconnecting WebSocket channels. Components subscribe
// with selectors so 10 Hz telemetry does not re-render the whole workspace.
import { useSyncExternalStore, useRef } from "react";
import type { Alert, Health, IdsSnapshot, Incident, Packet, Telemetry, TimelineEvent } from "../types";

export interface LiveState {
  signal: {rate: [number,number][]; sats: [number,number][]; last:number};
  telemetry: Telemetry;
  track: [number, number, number, number][];
  ids: IdsSnapshot | null;
  health: Health | null;
  alerts: Alert[];
  incidents: Record<string, Incident>;
  timeline: TimelineEvent[];
  packets: Packet[];
  packetsPaused: boolean;
  connection: any;
  ws: Record<string, "open" | "closed" | "connecting">;
  cases: Record<string, any>;
  results: any[];
  builder: { nodes?: any; traces: any[] };
  sessionId: string | null;
  toasts: { id: number; group?: string; incident?: {ref:string; score:number | null; sample:boolean}; text: string; kind: string }[];
}

const initial: LiveState = {
  signal:{rate:[],sats:[],last:-Infinity}, telemetry: {}, track: [], ids: null, health: null, alerts: [], incidents: {}, timeline: [], packets: [], packetsPaused: false,
  connection: null, ws: {}, cases: {}, results: [], builder: { traces: [] }, sessionId: null, toasts: [],
};

let state: LiveState = initial;
const listeners = new Set<() => void>();
let scheduled = false;

export function getState() {
  return state;
}

export function setState(patch: Partial<LiveState> | ((s: LiveState) => Partial<LiveState>)) {
  const p = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...p };
  if (!scheduled) {
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      listeners.forEach((l) => l());
    });
  }
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useLive<T>(selector: (s: LiveState) => T): T {
  const sel = useRef(selector);
  sel.current = selector;
  return useSyncExternalStore(subscribe, () => sel.current(state));
}

let toastId = 1;
export function toast(text: string, kind: "info" | "error" | "ok" | "warn" = "info", group?: string, incident?: {ref:string; score:number | null; sample:boolean}) {
  const id = toastId++;
  setState((s) => ({ toasts: [...s.toasts.filter(t => !group || t.group !== group).slice(-4), { id, text, kind, group, incident }] }));
  setTimeout(() => setState((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), incident ? 2000 : kind === "error" ? 7000 : 4000);
}

// ------------------------------------------------------------------ websockets
const notified = new Set<string>();
const chime = new Audio("/confidence-alert.mp3");
chime.preload = "auto";

// Keep one follow-up chime for bursts so playback never overlaps or falls far behind.
let pending = false;
let blocked = false;
let playing = false;
function requestChime() {
  pending = true;
  if (!blocked) playPending();
}

function playPending() {
  if (!pending || playing) return;
  playing = true;
  pending = false;
  chime.currentTime = 0;
  void chime.play().then(() => {
    blocked = false;
    setState(s => ({toasts: s.toasts.filter(t => t.group !== "audio-feedback")}));
  }).catch(error => {
    playing = false;
    blocked = error.name === "NotAllowedError";
    pending = blocked;
    toast(blocked ? "Click or press a key to play the pending alert and enable sound."
      : "Unable to play the alert sound.", "info", "audio-feedback");
  });
}
chime.onended = () => {
  playing = false;
  playPending();
};
function retryBlocked() {
  if (blocked) playPending();
}
window.addEventListener("click", retryBlocked);
window.addEventListener("keydown", retryBlocked);

function announceIncident(ref: string, title: string, confidence: number, sample = false, sound = true) {
  const score = Number.isFinite(confidence) && confidence >= 0 && confidence <= 1
    ? Math.round(confidence * 1000) / 10 : null;
  toast(title, "warn", sample ? "incident-preview" : undefined, {ref, score, sample});
  if (sound) requestChime();
}

export function testConfidenceSound(sound = true) {
  announceIncident("INC-DEMO-001", "GPS position discrepancy", 0.87, true, sound);
}

function notifyIncident(data: Incident) {
  const {confidence, incident_id, session_id, title} = data;
  if (firstNotification(session_id + ":incident:" + incident_id))
    announceIncident(incident_id, title, confidence);
}

function firstNotification(key: string) {
  if (notified.has(key)) return false;
  notified.add(key);
  if (notified.size > 5000) notified.delete(notified.values().next().value!);
  return true;
}
const MAX_PACKETS = 5000;

function onMessage(channel: string, msg: { type: string; data: any }) {
  const { type, data } = msg;
  if (channel === "telemetry" && type === "state") {
    setState((s) => {
      const sid = data?.session_id ?? null;
      let track = s.track;
      if (sid !== s.sessionId) track = [];
      const tp = data?.track_point;
      if (tp && (!track.length || track[track.length - 1][0] !== tp[0])) {
        track = track.length > 20000 ? [...track.slice(-15000), tp] : [...track, tp];
      }
      const reset = sid !== s.sessionId;
      const t = data?.t;
      let signal: LiveState["signal"] = reset || t < s.signal.last
        ? {rate:[], sats:[], last:-Infinity} : s.signal;
      if (sid && Number.isFinite(t) && t - signal.last >= 1) {
        const sample = (points:[number,number][], value:number) => {
          const next = points.filter(([at])=>at >= t - 720);
          if (Number.isFinite(value) && value >= 0) next.push([t,value]);
          return next;
        };
        const gps = data.vehicle?.gps_sats;
        signal = {last:t, rate:sample(signal.rate,data.connection?.packet_rate_hz),
          sats:sample(signal.sats,gps?.availability === "AVAILABLE" ? gps.value : NaN)};
      }
      return {
        telemetry: data, track, sessionId: sid, signal,
        ...(reset ? { alerts: [], incidents: {}, timeline: [], packets: [], results: [] } : {}),
      };
    });
  } else if (type === "detectors") {
    setState({ ids: data });
  } else if (type === "health") {
    setState({ health: data });
  } else if (type === "alert") {
    if (data.alert_id && firstNotification(data.session_id + ":alert:" + data.alert_id)) {
      requestChime();
    }
    setState((s) => {
      const others = s.alerts.filter((a) => a.alert_id !== data.alert_id);
      return { alerts: [data, ...others].slice(0, 1000) };
    });
  } else if (type === "incident") {

    setState((s) => ({ incidents: { ...s.incidents, [data.incident_id]: data } }));
    if (data.status === "OPEN") notifyIncident(data);

  } else if (type === "case") {
    setState((s) => ({ cases: { ...s.cases, [data.case_id]: { ...(s.cases[data.case_id] || {}), ...data } } }));
  } else if (type === "timeline") {
    setState((s) => ({ timeline: [...s.timeline.slice(-2999), data] }));
  } else if (type === "packets") {
    if (getState().packetsPaused) return;
    setState((s) => {
      const merged = s.packets.concat(data as Packet[]);
      return { packets: merged.length > MAX_PACKETS ? merged.slice(merged.length - MAX_PACKETS) : merged };
    });
  } else if (type === "connection") {
    setState({ connection: data });
  } else if (type === "result") {
    setState((s) => ({ results: [...s.results.slice(-1999), data] }));
  } else if (type === "system") {
    toast(data.message, data.severity === "HIGH" ? "error" : "info");
  } else if (type === "resync") {
    if (data.session_id !== getState().sessionId) return;
    setState({ signal:{rate:[],sats:[],last:-Infinity}, track: data.track ?? [], alerts: data.alerts ?? [],
      timeline: data.timeline ?? [], packets: data.packets ?? [], results: [], incidents: data.incidents ?? {} });
  } else if (type === "trace") {
    setState((s) => ({ builder: { ...s.builder, traces: [data, ...s.builder.traces].slice(0, 50) } }));
  } else if (type === "nodes") {
    setState((s) => ({ builder: { ...s.builder, nodes: data } }));
  }
}

const sockets: Record<string, WebSocket | null> = {};

export function connectChannel(channel: string) {
  let delay = 500;
  const open = () => {
    setState((s) => ({ ws: { ...s.ws, [channel]: "connecting" } }));
    const proto = location.protocol === "https:" ? "wss" : "ws";
    let tk: string | null = null;
    try {
      tk = localStorage.getItem("pushpak.token");
    } catch {
      /* private mode */
    }
    const ws = new WebSocket(`${proto}://${location.host}/ws/${channel}${tk ? `?token=${encodeURIComponent(tk)}` : ""}`);
    sockets[channel] = ws;
    ws.onopen = () => {
      delay = 500;
      setState((s) => ({ ws: { ...s.ws, [channel]: "open" } }));
    };
    ws.onmessage = (e) => {
      try {
        onMessage(channel, JSON.parse(e.data));
      } catch {
        /* ignore malformed */
      }
    };
    ws.onclose = () => {
      setState((s) => ({ ws: { ...s.ws, [channel]: "closed" } }));
      setTimeout(open, delay);
      delay = Math.min(delay * 2, 8000);
    };
    ws.onerror = () => ws.close();
  };
  open();
}

export function startRealtime() {
  ["telemetry", "ids", "incidents", "events", "health", "builder"].forEach(connectChannel);
}





