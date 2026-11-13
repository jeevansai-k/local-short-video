import { AlertTriangle, CircleCheck, CircleX, Info, X } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useState } from "react";
import { ApiError } from "../api/client";
import { cx } from "./ui";

// ------------------------------------------------------------------ toasts
type ToastKind = "success" | "error" | "info";
interface Toast { id: number; kind: ToastKind; title: string; body?: string }
const ToastCtx = createContext<(kind: ToastKind, title: string, body?: string) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: ToastKind, title: string, body?: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, kind, title, body }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 9000 : 4000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed right-3 bottom-3 z-[60] flex w-[min(380px,calc(100vw-24px))] flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className="card pointer-events-auto flex items-start gap-3 px-4 py-3 shadow-lg">
            {t.kind === "success" ? <CircleCheck className="mt-0.5 size-4 text-emerald-500" /> : t.kind === "error" ? <CircleX className="mt-0.5 size-4 text-rose-500" /> : <Info className="mt-0.5 size-4 text-sky-500" />}
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium">{t.title}</div>
              {t.body && <div className="muted mt-0.5 text-xs break-words">{t.body}</div>}
            </div>
            <button className="text-zinc-400 hover:text-zinc-600" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))} aria-label="Dismiss">
              <X className="size-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  const push = useContext(ToastCtx);
  return {
    success: (t: string, b?: string) => push("success", t, b),
    info: (t: string, b?: string) => push("info", t, b),
    error: (e: unknown, fallback = "Something went wrong") => {
      if (e instanceof ApiError) push("error", e.message, e.advice[0]);
      else push("error", fallback, e instanceof Error ? e.message : String(e));
    },
  };
}

// ------------------------------------------------------------ error callout
export function ErrorCallout({ error, title, onRetry, className }: { error: unknown; title?: string; onRetry?: () => void; className?: string }) {
  if (!error) return null;
  const e = error as any;
  const message: string = e?.message ?? String(error);
  const advice: string[] = e instanceof ApiError ? e.advice : Array.isArray(e?.advice) ? e.advice : [];
  const code: string | undefined = e?.code;
  const tail: string | undefined = e?.details?.stderr_tail;
  return (
    <div role="alert" className={cx("rounded-xl border border-rose-300 bg-rose-50 p-4 text-sm dark:border-rose-900/70 dark:bg-rose-950/30", className)}>
      <div className="flex items-start gap-3">
        <CircleX className="mt-0.5 size-5 shrink-0 text-rose-500" />
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-rose-800 dark:text-rose-200">{title ?? "Error"}</div>
          <div className="mt-1 break-words text-rose-900 dark:text-rose-100">{message}</div>
          {advice.length > 0 && (
            <div className="mt-3">
              <div className="text-xs font-semibold tracking-wide text-rose-700 uppercase dark:text-rose-300">How to fix</div>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-rose-900 dark:text-rose-100">
                {advice.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </div>
          )}
          {tail && (
            <details className="mt-2">
              <summary className="cursor-pointer text-xs text-rose-700 dark:text-rose-300">Technical details</summary>
              <pre className="mt-1 max-h-48 overflow-auto rounded bg-black/80 p-2 text-[11px] text-zinc-200">{tail}</pre>
            </details>
          )}
          <div className="mt-3 flex items-center gap-2">
            {onRetry && (
              <button className="btn btn-sm" onClick={onRetry}>
                Retry
              </button>
            )}
            {code && <span className="font-mono text-[11px] text-rose-500/80">{code}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}

export function Notice({ tone = "info", title, children, className, icon }: { tone?: "info" | "warning" | "success"; title?: ReactNode; children?: ReactNode; className?: string; icon?: ReactNode }) {
  const styles = {
    info: "border-sky-300 bg-sky-50 text-sky-900 dark:border-sky-900/70 dark:bg-sky-950/30 dark:text-sky-100",
    warning: "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/30 dark:text-amber-100",
    success: "border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-900/70 dark:bg-emerald-950/30 dark:text-emerald-100",
  }[tone];
  const Icon = tone === "warning" ? AlertTriangle : tone === "success" ? CircleCheck : Info;
  return (
    <div className={cx("flex items-start gap-3 rounded-xl border p-3 text-sm", styles, className)}>
      <span className="mt-0.5 shrink-0">{icon ?? <Icon className="size-4" />}</span>
      <div className="min-w-0 flex-1">
        {title && <div className="font-semibold">{title}</div>}
        {children && <div className={cx(title && "mt-0.5", "opacity-90")}>{children}</div>}
      </div>
    </div>
  );
}
