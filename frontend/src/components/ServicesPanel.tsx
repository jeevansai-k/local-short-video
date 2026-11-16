import { useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, Play, RefreshCw, Wrench } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { useServices } from "../api/hooks";
import type { FixAllResult, ServiceStartResult, ServiceStatus } from "../api/types";
import { useToast } from "./feedback";
import { Badge, Spinner } from "./ui";

const TONE = { ok: "success", offline: "danger", missing: "danger", warn: "warning", info: "neutral" } as const;
const WORD = { ok: "Running / Healthy", offline: "Offline", missing: "Not installed / not found", warn: "Needs attention", info: "Built in" } as const;

/** Runs "Fix & Re-Check All" and keeps the services list live while it works. */
export function useFixAll() {
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<FixAllResult | null>(null);
  const run = async () => {
    setBusy(true);
    try {
      const r = await api<FixAllResult>("/system/services/fix-all", { method: "POST" });
      setLast(r);
      const ok = r.results.filter((x) => x.healthy).length;
      const bad = r.results.filter((x) => !x.healthy);
      if (r.results.length === 0) toast.info("Nothing to start", r.all_healthy ? "Every service you use is already healthy." : "The offline services cannot be started automatically — see the details below.");
      else if (bad.length === 0) toast.success(`${ok} service${ok > 1 ? "s" : ""} started and healthy`);
      else toast.error(new Error(`${bad.map((b) => b.service).join(", ")} did not come up: ${bad[0].detail}`));
      await Promise.all([qc.invalidateQueries({ queryKey: ["services"] }), qc.invalidateQueries({ queryKey: ["doctor"] }), qc.invalidateQueries({ queryKey: ["resources-detail"] }), qc.invalidateQueries({ queryKey: ["backends"] })]);
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  return { busy, last, run };
}

export function FixAllButton({ fix, className }: { fix: ReturnType<typeof useFixAll>; className?: string }) {
  return (
    <button className={className ?? "btn btn-sm btn-primary"} onClick={fix.run} disabled={fix.busy}>
      {fix.busy ? <Spinner /> : <Wrench className="size-3.5" />} Fix & Re-Check All
    </button>
  );
}

function PathFallback({ s, onSaved }: { s: ServiceStatus; onSaved: () => void }) {
  const toast = useToast();
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const label = s.id === "lmstudio" ? "the lms file (e.g. ~/.lmstudio/bin/lms) or its folder" : "the ollama file (e.g. /usr/local/bin/ollama) or its folder";
  return (
    <form
      className="mt-2 flex flex-wrap gap-2"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await api(`/system/services/${s.id}/path`, { method: "PUT", body: { path } });
          toast.success("Path saved", "Press Start Service to launch it.");
          setPath("");
          onSaved();
        } catch (err) {
          toast.error(err);
        } finally {
          setBusy(false);
        }
      }}
    >
      <input className="input min-w-[260px] flex-1 font-mono text-xs" placeholder={`Path to ${label}`} value={path} onChange={(e) => setPath(e.target.value)} aria-label={`Path to the ${s.label} executable`} />
      <button className="btn btn-sm" disabled={!path.trim() || busy}>{busy ? <Spinner /> : "Save path"}</button>
    </form>
  );
}

function Row({ s, working, result, onStart, onSaved }: { s: ServiceStatus; working: boolean; result?: ServiceStartResult; onStart: () => void; onSaved: () => void }) {
  const bad = result && !result.healthy;
  const tail = (result?.log_tail?.length ? result.log_tail : s.log_tail) ?? [];
  return (
    <li className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
      <div className="flex flex-wrap items-center gap-2">
        {s.status === "ok" ? <CircleCheck className="size-4 text-emerald-500" /> : <CircleAlert className={s.status === "info" ? "size-4 text-zinc-400" : "size-4 text-rose-500"} />}
        <span className="font-medium">{s.label}</span>
        {working ? <Badge tone="info"><Spinner className="size-3" /> Starting…</Badge> : <Badge tone={TONE[s.status]}>{WORD[s.status]}</Badge>}
        {!s.used && s.status !== "ok" && <span className="muted text-xs">not used by your current settings</span>}
        {s.status !== "ok" && s.can_start && (
          <button className="btn btn-sm ml-auto" onClick={onStart} disabled={working}>
            <Play className="size-3.5" /> Start Service
          </button>
        )}
      </div>
      <div className="muted mt-1 text-xs break-words">{s.detail}</div>
      {s.url && s.status !== "ok" && <div className="muted font-mono text-[11px]">{s.url}</div>}
      {s.advice.map((a, i) => <div key={i} className="mt-0.5 text-xs text-amber-700 dark:text-amber-300">{a}</div>)}
      {bad && <div className="mt-1 text-xs text-rose-600 dark:text-rose-400">{result!.detail}</div>}
      {(s.needs_path || result?.needs_path) && ["lmstudio", "ollama"].includes(s.id) && <PathFallback s={s} onSaved={onSaved} />}
      {tail.length > 0 && s.status !== "ok" && (
        <details className="mt-2" open={!!bad}>
          <summary className="muted cursor-pointer text-xs">Last output of the start command</summary>
          <pre className="mt-1 max-h-40 overflow-auto rounded-lg bg-zinc-100 p-2 font-mono text-[11px] whitespace-pre-wrap dark:bg-zinc-900">{tail.join("\n")}</pre>
        </details>
      )}
    </li>
  );
}

export function ServicesPanel({ fix, compact = false }: { fix: ReturnType<typeof useFixAll>; compact?: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [starting, setStarting] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, ServiceStartResult>>({});
  const svcs = useServices(fix.busy || !!starting); // poll every 1.5 s while something is starting -> live badges
  const start = async (id: string) => {
    setStarting(id);
    try {
      const r = await api<ServiceStartResult>(`/system/services/${id}/start`, { method: "POST" });
      setResults((m) => ({ ...m, [id]: r }));
      if (r.healthy) toast.success(`${r.status?.label ?? id} is running`, r.seconds ? `Healthy after ${r.seconds}s.` : undefined);
      else toast.error(new Error(r.detail));
      qc.invalidateQueries({ queryKey: ["services"] });
      qc.invalidateQueries({ queryKey: ["resources-detail"] });
    } catch (e) {
      toast.error(e);
    } finally {
      setStarting(null);
    }
  };
  const merged = { ...results, ...Object.fromEntries((fix.last?.results ?? []).map((r) => [r.service, r])) };
  const shown = (svcs.data?.services ?? []).filter((s) => (compact ? ["lmstudio", "ollama", "comfyui", "worker"].includes(s.id) : true));
  if (!svcs.data) return <Spinner />;
  return (
    <div className="space-y-3">
      {fix.last && !fix.busy && (
        <div className="muted text-xs" aria-live="polite">
          Last Fix & Re-Check: {fix.last.results.length ? `${fix.last.results.filter((r) => r.healthy).length}/${fix.last.results.length} started` : "nothing needed starting"}
          {fix.last.skipped.length > 0 && ` · skipped: ${fix.last.skipped.map((s) => `${s.service} (${s.reason})`).join("; ")}`}
        </div>
      )}
      <ul className="space-y-2">
        {shown.map((s) => (
          <Row key={s.id} s={s} working={starting === s.id || (fix.busy && s.status !== "ok" && s.can_start && s.used)} result={merged[s.id]} onStart={() => start(s.id)} onSaved={() => qc.invalidateQueries({ queryKey: ["services"] })} />
        ))}
      </ul>
      <button className="btn btn-sm" onClick={() => svcs.refetch()}>{svcs.isFetching ? <Spinner /> : <RefreshCw className="size-3.5" />} Re-check only</button>
    </div>
  );
}
