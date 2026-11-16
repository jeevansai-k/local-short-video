import { ChevronDown, Search, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import type { Tone } from "../lib/format";
import { Badge, cx } from "./ui";

export interface PickerOption {
  id: string;
  name: string;
  group: string; // provider: "LM Studio", "Ollama", "ComfyUI", "Local files"
  sub?: string; // e.g. "gguf Q4_K_M · 2.4 GB on disk"
  badges?: { text: string; tone: Tone; title?: string }[];
  disabled?: boolean;
  reason?: string; // shown for disabled options
  search?: string;
}

export interface PickerExtra {
  id: string;
  label: string;
}

const GROUP_ORDER = ["LM Studio", "Ollama", "ComfyUI", "Local files"];

/** Searchable, provider-grouped model chooser with status + memory-risk badges. */
export function ModelPicker({
  value, onChange, options, extras = [], unsetLabel, ariaLabel, disabled,
}: {
  value: string;
  onChange: (id: string) => void;
  options: PickerOption[];
  extras?: PickerExtra[]; // special entries such as "None — Ken Burns"
  unsetLabel: string; // label for the empty value
  ariaLabel: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();

  const selected = options.find((o) => o.id === value);
  const extraSel = extras.find((e) => e.id === value);

  const entries = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const match = (o: PickerOption) => !needle || `${o.name} ${o.group} ${o.sub ?? ""} ${o.search ?? ""}`.toLowerCase().includes(needle);
    const groups = new Map<string, PickerOption[]>();
    for (const o of options.filter(match)) (groups.get(o.group) ?? groups.set(o.group, []).get(o.group)!).push(o);
    const ordered = [...groups.entries()].sort(([a], [b]) => (GROUP_ORDER.indexOf(a) + 1 || 99) - (GROUP_ORDER.indexOf(b) + 1 || 99));
    const flat: { kind: "pick"; id: string; label: string; disabled?: boolean }[] = [];
    if (!needle) {
      flat.push({ kind: "pick", id: "", label: unsetLabel });
      extras.forEach((e) => flat.push({ kind: "pick", id: e.id, label: e.label }));
    }
    ordered.forEach(([, list]) => list.forEach((o) => flat.push({ kind: "pick", id: o.id, label: o.name, disabled: o.disabled })));
    return { ordered, flat };
  }, [options, q, extras, unsetLabel]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => !root.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", onDown);
    input.current?.focus();
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);
  useEffect(() => setActive(0), [q, open]);

  const pick = (id: string) => {
    onChange(id);
    setOpen(false);
    setQ("");
  };
  const onKey = (e: React.KeyboardEvent) => {
    const enabled = entries.flat.map((x, i) => (x.disabled ? -1 : i)).filter((i) => i >= 0);
    if (e.key === "Escape") setOpen(false);
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const pos = enabled.indexOf(active);
      const next = enabled[Math.max(0, Math.min(enabled.length - 1, pos + (e.key === "ArrowDown" ? 1 : -1)))];
      setActive(next ?? 0);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const it = entries.flat[active];
      if (it && !it.disabled) pick(it.id);
    }
  };
  const idx = (id: string) => entries.flat.findIndex((x) => x.id === id);

  const summary: ReactNode = selected ? (
    <span className="flex min-w-0 flex-wrap items-center gap-1.5">
      <span className="truncate font-medium">{selected.name}</span>
      {selected.badges?.map((b) => <Badge key={b.text} tone={b.tone} title={b.title}>{b.text}</Badge>)}
    </span>
  ) : extraSel ? (
    <span className="truncate">{extraSel.label}</span>
  ) : value ? (
    <span className="truncate text-rose-600 dark:text-rose-400">{value} (no longer available)</span>
  ) : (
    <span className="muted truncate">{unsetLabel}</span>
  );

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-controls={listId}
        disabled={disabled}
        className="input flex w-full items-center justify-between gap-2 text-left"
        onClick={() => setOpen((o) => !o)}
      >
        {summary}
        <ChevronDown className="size-4 shrink-0 opacity-60" />
      </button>
      {open && (
        <div className="absolute z-30 mt-1 w-full min-w-[320px] rounded-xl border border-zinc-200 bg-white shadow-xl dark:border-zinc-700 dark:bg-zinc-900" onKeyDown={onKey}>
          <div className="relative border-b border-zinc-200 p-2 dark:border-zinc-800">
            <Search className="pointer-events-none absolute top-1/2 left-4 size-4 -translate-y-1/2 opacity-50" />
            <input
              ref={input}
              className="input pl-8 text-sm"
              placeholder="Search models, providers, families…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              aria-label="Search models"
            />
            {q && (
              <button type="button" className="absolute top-1/2 right-4 -translate-y-1/2 opacity-60 hover:opacity-100" onClick={() => setQ("")} aria-label="Clear search">
                <X className="size-4" />
              </button>
            )}
          </div>
          <ul id={listId} role="listbox" className="max-h-80 overflow-y-auto p-1">
            {!q && (
              <li>
                <button type="button" role="option" aria-selected={value === ""} className={cx("w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800", active === idx("") && "bg-zinc-100 dark:bg-zinc-800")} onClick={() => pick("")}>
                  <span className="muted">{unsetLabel}</span>
                </button>
              </li>
            )}
            {!q && extras.map((e) => (
              <li key={e.id}>
                <button type="button" role="option" aria-selected={value === e.id} className={cx("w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800", active === idx(e.id) && "bg-zinc-100 dark:bg-zinc-800")} onClick={() => pick(e.id)}>
                  {e.label}
                </button>
              </li>
            ))}
            {entries.ordered.map(([group, list]) => (
              <li key={group} role="presentation">
                <div className="muted sticky top-0 bg-white/95 px-3 pt-2 pb-1 text-[11px] font-semibold tracking-wide uppercase backdrop-blur dark:bg-zinc-900/95">
                  {group} <span className="font-normal">({list.length})</span>
                </div>
                <ul role="group" aria-label={group}>
                  {list.map((o) => (
                    <li key={o.id}>
                      <button
                        type="button"
                        role="option"
                        aria-selected={value === o.id}
                        aria-disabled={o.disabled}
                        disabled={o.disabled}
                        title={o.disabled ? o.reason : undefined}
                        className={cx(
                          "w-full rounded-lg px-3 py-2 text-left text-sm",
                          o.disabled ? "cursor-not-allowed opacity-50" : "hover:bg-zinc-100 dark:hover:bg-zinc-800",
                          active === idx(o.id) && !o.disabled && "bg-zinc-100 dark:bg-zinc-800",
                          value === o.id && "ring-1 ring-violet-500/60",
                        )}
                        onClick={() => pick(o.id)}
                      >
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="font-medium">{o.name}</span>
                          {o.badges?.map((b) => <Badge key={b.text} tone={b.tone} title={b.title}>{b.text}</Badge>)}
                        </span>
                        {(o.sub || o.disabled) && (
                          <span className={cx("mt-0.5 block text-xs", o.disabled ? "text-rose-600 dark:text-rose-400" : "muted")}>
                            {o.disabled ? o.reason : o.sub}
                          </span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
            {entries.ordered.length === 0 && <li className="muted px-3 py-4 text-center text-sm">No models match “{q}”.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
