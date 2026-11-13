import { Terminal } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { JobEvent } from "../api/types";
import { CopyButton, cx } from "./ui";

const LEVEL_STYLE: Record<string, string> = {
  info: "text-zinc-300",
  warning: "text-amber-300",
  error: "text-rose-300",
  debug: "text-zinc-500",
};

export function LogViewer({ events, height = "h-80" }: { events: JobEvent[]; height?: string }) {
  const [filter, setFilter] = useState<"all" | "warning" | "error">("all");
  const [follow, setFollow] = useState(true);
  const box = useRef<HTMLDivElement>(null);
  const shown = useMemo(() => {
    const out: JobEvent[] = [];
    for (const e of events) {
      if (e.event === "progress" || !e.message) continue;
      if (filter !== "all" && !(filter === "warning" ? e.level === "warning" || e.level === "error" : e.level === "error")) continue;
      const prev = out[out.length - 1];
      if (prev && prev.message === e.message && Math.abs(prev.ts - e.ts) < 2) continue; // same message from status + event
      out.push(e);
    }
    return out;
  }, [events, filter]);
  useEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [shown.length, follow]);
  const text = shown.map((e) => `${new Date(e.ts * 1000).toLocaleTimeString()} ${e.level.toUpperCase()} [${e.stage ?? "-"}] ${e.message}`).join("\n");
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <Terminal className="size-4 text-zinc-400" />
        <span className="text-sm font-semibold">Live log</span>
        <select className="input ml-auto w-auto py-1 text-xs" value={filter} onChange={(e) => setFilter(e.target.value as any)} aria-label="Filter log level">
          <option value="all">All messages</option>
          <option value="warning">Warnings & errors</option>
          <option value="error">Errors only</option>
        </select>
        <label className="flex items-center gap-1 text-xs">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow
        </label>
        <CopyButton text={text} label="Copy log" />
      </div>
      <div ref={box} className={cx("overflow-y-auto rounded-xl bg-zinc-950 p-3 font-mono text-[12px] leading-relaxed ring-1 ring-zinc-800", height)} aria-live="polite">
        {shown.length === 0 && <div className="text-zinc-500">No messages yet.</div>}
        {shown.map((e) => (
          <div key={e.id} className={cx("whitespace-pre-wrap break-words", LEVEL_STYLE[e.level] ?? "text-zinc-300")}>
            <span className="text-zinc-600">{new Date(e.ts * 1000).toLocaleTimeString()} </span>
            {e.stage && <span className="text-violet-400">[{e.stage}] </span>}
            {e.message}
          </div>
        ))}
      </div>
    </div>
  );
}
