// One EventSource for the whole app (/api/events): resources, worker status,
// job events, downloads and scans. Components subscribe through small hooks.
import { useEffect, useSyncExternalStore } from "react";
import type { QueryClient } from "@tanstack/react-query";
import type { JobEvent, Resources, ScanStatus, WorkerStatus } from "./types";

type Listener = () => void;

interface EventState {
  connected: boolean;
  resources: Resources | null;
  vramHistory: number[];
  worker: WorkerStatus | null;
  scan: ScanStatus | null;
  downloadsTick: number;
}

let state: EventState = {
  connected: false,
  resources: null,
  vramHistory: [],
  worker: null,
  scan: null,
  downloadsTick: 0,
};
const listeners = new Set<Listener>();
const jobListeners = new Set<(e: JobEvent) => void>();

function set(patch: Partial<EventState>) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

export function subscribeJobEvents(fn: (e: JobEvent) => void): () => void {
  jobListeners.add(fn);
  return () => jobListeners.delete(fn);
}

let source: EventSource | null = null;

export function startEventStream(qc: QueryClient) {
  if (source) return;
  const connect = () => {
    source = new EventSource("/api/events");
    source.onopen = () => set({ connected: true });
    source.onerror = () => {
      set({ connected: false });
      // EventSource reconnects automatically; nothing else to do.
    };
    source.addEventListener("resources", (ev) => {
      const r = JSON.parse((ev as MessageEvent).data) as Resources;
      const hist = [...state.vramHistory, r.gpu.available ? r.gpu.used_gb : r.ram.used_pct].slice(-60);
      set({ resources: r, vramHistory: hist });
    });
    source.addEventListener("worker", (ev) => set({ worker: JSON.parse((ev as MessageEvent).data) }));
    source.addEventListener("scan", (ev) => {
      const s = JSON.parse((ev as MessageEvent).data) as ScanStatus;
      set({ scan: s });
      if (!s.running) {
        qc.invalidateQueries({ queryKey: ["workflow"] });
        qc.invalidateQueries({ queryKey: ["models"] });
        qc.invalidateQueries({ queryKey: ["folders"] });
      }
    });
    source.addEventListener("download", () => {
      set({ downloadsTick: state.downloadsTick + 1 });
    });
    source.addEventListener("settings", () => {
      qc.invalidateQueries({ queryKey: ["settings"] });
      qc.invalidateQueries({ queryKey: ["workflow"] });
      qc.invalidateQueries({ queryKey: ["stages"] });
    });
    source.addEventListener("story_deleted", () => {
      qc.invalidateQueries({ queryKey: ["recent"] });
      qc.invalidateQueries({ queryKey: ["projects"] });
      qc.invalidateQueries({ queryKey: ["project"] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["resources-detail"] });
    });
    source.addEventListener("job_event", (ev) => {
      const e = JSON.parse((ev as MessageEvent).data) as JobEvent;
      jobListeners.forEach((fn) => fn(e));
      if (e.event !== "progress" && e.event !== "log") {
        qc.invalidateQueries({ queryKey: ["job", e.job_id] });
        qc.invalidateQueries({ queryKey: ["jobs"] });
        if (e.event.startsWith("stage.") || e.event.startsWith("job.")) {
          qc.invalidateQueries({ queryKey: ["story"] });
          qc.invalidateQueries({ queryKey: ["recent"] });
        }
      }
    });
  };
  connect();
}

export function useEvents<T>(selector: (s: EventState) => T): T {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => selector(state),
  );
}

export function useJobEvents(jobId: string | undefined | null, fn: (e: JobEvent) => void) {
  useEffect(() => {
    if (!jobId) return;
    return subscribeJobEvents((e) => {
      if (e.job_id === jobId) fn(e);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);
}
