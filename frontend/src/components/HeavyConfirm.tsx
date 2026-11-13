import { AlertTriangle, Cpu, Gauge, ShieldCheck } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useState } from "react";
import { ApiError } from "../api/client";
import type { Preflight } from "../api/types";
import { duration } from "../lib/format";
import { useToast } from "./feedback";
import { Badge, Modal, cx } from "./ui";

type Runner = (confirm: boolean) => Promise<unknown>;
interface Ctx {
  run: (fn: Runner, onDone?: (r: unknown) => void) => Promise<void>;
}
const HeavyCtx = createContext<Ctx>({ run: async () => {} });

export function useHeavyAction() {
  return useContext(HeavyCtx);
}

export function PreflightTable({ pf }: { pf: Preflight }) {
  return (
    <div className="space-y-2">
      {pf.stages
        .filter((s) => s.backend || s.engine === "ffmpeg" || s.note)
        .map((s) => (
          <div key={s.stage} className="rounded-lg border border-zinc-200 px-3 py-2 text-sm dark:border-zinc-800">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{s.title}</span>
              {s.backend && <Badge tone="neutral">{s.backend}</Badge>}
              {s.model && <span className="muted truncate font-mono text-xs">{s.model}</span>}
              <span className="ml-auto flex items-center gap-2">
                {s.need_gb ? <span className="muted text-xs">~{s.need_gb.toFixed(1)} GB</span> : null}
                <Badge tone={s.fit === "ok" ? "success" : s.fit === "offload" ? "warning" : "danger"}>
                  {s.fit === "ok" ? "fits" : s.fit === "offload" ? "offload (slower)" : "blocked"}
                </Badge>
                <span className="muted text-xs tabular-nums">{duration(s.est_seconds)}</span>
              </span>
            </div>
            {s.note && <div className="muted mt-1 text-xs">{s.note}</div>}
            {[...s.blocking, ...s.warnings].map((w, i) => (
              <div key={i} className={cx("mt-1 text-xs", i < s.blocking.length ? "text-rose-600 dark:text-rose-400" : "text-amber-700 dark:text-amber-300")}>
                {w}
              </div>
            ))}
          </div>
        ))}
    </div>
  );
}

export function HeavyConfirmProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [pending, setPending] = useState<{ pf: Preflight; fn: Runner; onDone?: (r: unknown) => void } | null>(null);
  const [busy, setBusy] = useState(false);
  const [ack, setAck] = useState(false);

  const run = useCallback(
    async (fn: Runner, onDone?: (r: unknown) => void) => {
      try {
        const r = await fn(false);
        onDone?.(r);
      } catch (e) {
        if (e instanceof ApiError && e.code === "confirmation_required" && e.details?.preflight) {
          setAck(false);
          setPending({ pf: e.details.preflight as Preflight, fn, onDone });
        } else {
          toast.error(e);
        }
      }
    },
    [toast],
  );

  const pf = pending?.pf;
  const blocked = !!pf && pf.blocking.length > 0;
  return (
    <HeavyCtx.Provider value={{ run }}>
      {children}
      <Modal
        open={!!pending}
        onClose={() => setPending(null)}
        wide
        title={
          <span className="flex items-center gap-2">
            <Cpu className="size-4 text-violet-500" /> This run loads AI models on your GPU
          </span>
        }
        footer={
          <>
            <button className="btn" onClick={() => setPending(null)}>
              Not now
            </button>
            <button
              className="btn btn-primary"
              disabled={busy || !ack}
              onClick={async () => {
                if (!pending) return;
                setBusy(true);
                try {
                  const r = await pending.fn(true);
                  pending.onDone?.(r);
                  setPending(null);
                } catch (e) {
                  toast.error(e);
                } finally {
                  setBusy(false);
                }
              }}
            >
              <ShieldCheck className="size-4" /> Start safely
            </button>
          </>
        }
      >
        {pf && (
          <div className="space-y-4">
            <p className="text-sm">
              ReelForge loads <b>one model at a time</b>, unloads it before the next stage, and checks free memory first. Review what will run on this
              computer:
            </p>
            <div className="grid grid-cols-3 gap-2 text-center text-xs">
              <div className="rounded-lg bg-zinc-100 p-2 dark:bg-zinc-800/60">
                <Gauge className="mx-auto mb-1 size-4" />
                {pf.system.gpu.available ? `${pf.system.gpu.free_gb.toFixed(1)} / ${pf.system.gpu.total_gb.toFixed(1)} GB VRAM free` : "No NVIDIA GPU"}
              </div>
              <div className="rounded-lg bg-zinc-100 p-2 dark:bg-zinc-800/60">{pf.system.ram_available_gb} GB RAM free</div>
              <div className="rounded-lg bg-zinc-100 p-2 dark:bg-zinc-800/60">≈ {duration(pf.est_total_seconds)} total</div>
            </div>
            <PreflightTable pf={pf} />
            {pf.warnings.map((w, i) => (
              <div key={i} className="flex gap-2 text-xs text-amber-700 dark:text-amber-300">
                <AlertTriangle className="size-3.5 shrink-0" />
                {w}
              </div>
            ))}
            {blocked && (
              <div className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
                Some stages cannot run yet (see the red notes). You can still start: the job will stop at that stage with instructions.
              </div>
            )}
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={ack} onChange={(e) => setAck(e.target.checked)} />
              <span>I closed other GPU-heavy programs (games, other AI tools) and understand generation can take a while.</span>
            </label>
          </div>
        )}
      </Modal>
    </HeavyCtx.Provider>
  );
}
