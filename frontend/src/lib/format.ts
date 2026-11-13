export function bytes(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : digits)} ${units[i]}`;
}

export function duration(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || !Number.isFinite(sec)) return "—";
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

export function timeAgo(ts: number | string | null | undefined): string {
  if (!ts) return "—";
  const t = typeof ts === "number" ? ts * 1000 : Date.parse(ts);
  if (!Number.isFinite(t)) return "—";
  const d = (Date.now() - t) / 1000;
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  return new Date(t).toLocaleDateString();
}

export function pct(v: number | null | undefined): string {
  return `${Math.round((v ?? 0) * 100)}%`;
}

export function wordCount(text: string): number {
  return (text || "").trim().split(/\s+/).filter(Boolean).length;
}

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  scripted: "Script ready",
  running: "Generating",
  awaiting_script_approval: "Needs script approval",
  awaiting_final_review: "Ready for review",
  failed: "Failed",
  blocked: "Blocked",
  ready: "Video ready",
  exported: "Exported",
  queued: "Queued",
  paused: "Paused",
  cancelling: "Cancelling",
  cancelled: "Cancelled",
  completed: "Completed",
  interrupted: "Interrupted",
  awaiting_approval: "Waiting for you",
  done: "Done",
  skipped: "Skipped",
  approved: "Approved",
  pending: "Pending",
};

export type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "accent";

export function statusTone(status: string): Tone {
  switch (status) {
    case "completed":
    case "done":
    case "approved":
    case "exported":
    case "ready":
    case "ok":
    case "pass":
      return "success";
    case "running":
    case "queued":
    case "cancelling":
    case "scripted":
      return "info";
    case "awaiting_approval":
    case "awaiting_script_approval":
    case "awaiting_final_review":
      return "accent";
    case "paused":
    case "blocked":
    case "interrupted":
    case "warn":
    case "offload":
    case "stale":
      return "warning";
    case "failed":
    case "cancelled":
    case "error":
    case "fail":
    case "too_large":
      return "danger";
    default:
      return "neutral";
  }
}
