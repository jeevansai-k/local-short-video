import { useQueryClient } from "@tanstack/react-query";
import {
  Activity, Clapperboard, Cpu, Download, Film, FolderOpen, LayoutDashboard, Menu, Moon, Plus, Settings, Sparkles, Sun, X,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useEvents } from "../api/events";
import { useProjects, useSettings } from "../api/hooks";
import { useToast } from "./feedback";
import { Badge, cx } from "./ui";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/projects", label: "Projects", icon: FolderOpen },
  { to: "/studio", label: "Story Studio", icon: Sparkles },
  { to: "/pipeline", label: "Pipeline", icon: Activity },
  { to: "/review", label: "Review & Export", icon: Clapperboard },
  { to: "/models", label: "Models", icon: Cpu },
  { to: "/downloads", label: "Downloads", icon: Download },
  { to: "/settings", label: "Settings", icon: Settings },
];

function Meter({ label, used, total, unit = "GB", title }: { label: string; used: number; total: number; unit?: string; title?: string }) {
  const v = total > 0 ? used / total : 0;
  const color = v > 0.9 ? "bg-rose-500" : v > 0.75 ? "bg-amber-500" : "bg-emerald-500";
  return (
    <div className="min-w-[92px]" title={title}>
      <div className="flex justify-between text-[10px] text-zinc-500 dark:text-zinc-400">
        <span className="font-semibold tracking-wide uppercase">{label}</span>
        <span className="tabular-nums">
          {used.toFixed(1)}/{total.toFixed(0)}
          {unit}
        </span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
        <div className={cx("h-full rounded-full transition-[width] duration-700", color)} style={{ width: `${Math.min(100, v * 100)}%` }} />
      </div>
    </div>
  );
}

export function ResourceMeters({ compact }: { compact?: boolean }) {
  const r = useEvents((s) => s.resources);
  if (!r) return <span className="muted text-xs">measuring…</span>;
  const disk = r.disk.projects;
  return (
    <div className={cx("flex items-center gap-4", compact && "gap-3")}>
      {r.gpu.available ? (
        <Meter label="VRAM" used={r.gpu.used_gb} total={r.gpu.total_gb} title={`${r.gpu.name}${r.gpu.temp_c ? `, ${r.gpu.temp_c}°C` : ""}`} />
      ) : (
        <div className="min-w-[92px] text-[10px] text-zinc-500 dark:text-zinc-400" title="No NVIDIA GPU detected">
          <div className="flex justify-between"><span className="font-semibold tracking-wide uppercase">VRAM</span><span>no GPU</span></div>
          <div className="mt-1 h-1.5 rounded-full bg-zinc-200 dark:bg-zinc-800" />
        </div>
      )}
      <Meter label="RAM" used={r.ram.total_gb - r.ram.available_gb} total={r.ram.total_gb} />
      {disk && !compact && <Meter label="Disk" used={disk.total_gb - disk.free_gb} total={disk.total_gb} title={`${disk.free_gb} GB free`} />}
    </div>
  );
}

export function WorkerPill() {
  const w = useEvents((s) => s.worker);
  const connected = useEvents((s) => s.connected);
  if (!connected) return <Badge tone="danger">Server offline</Badge>;
  if (!w) return <Badge tone="neutral">Worker…</Badge>;
  if (!w.running) return <Badge tone="danger" title={w.message}>Worker stopped</Badge>;
  const model = w.loaded_model;
  return (
    <Badge tone={w.state === "busy" ? "info" : "success"} title={model ? `${model.loading ? "Loading" : "Loaded"}: ${model.model} (${model.backend})` : undefined}>
      <span className={cx("size-1.5 rounded-full", w.state === "busy" ? "animate-pulse bg-sky-500" : "bg-emerald-500")} />
      {w.state === "busy" ? (model ? `${model.loading ? "Loading" : "Using"} ${model.backend}` : "Working") : "Worker idle"}
    </Badge>
  );
}

function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try {
      localStorage.setItem("rf-theme", dark ? "dark" : "light");
    } catch {
      /* private mode */
    }
  }, [dark]);
  return (
    <button className="btn btn-ghost btn-sm" onClick={() => setDark(!dark)} aria-label="Toggle theme" title="Toggle light/dark">
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}

function ProjectSwitcher() {
  const projects = useProjects();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const active = projects.data?.active ?? null;
  const list = projects.data?.projects ?? [];
  const current = list.find((p) => p.slug === active);
  return (
    <div className="flex min-w-0 items-center gap-2">
      <select
        className="input w-auto max-w-[220px] py-1.5 text-sm font-medium"
        aria-label="Active project"
        value={active ?? ""}
        onChange={async (e) => {
          if (e.target.value === "__new") {
            nav("/projects?new=1");
            return;
          }
          try {
            await api(`/projects/${e.target.value}/activate`, { method: "POST" });
            qc.invalidateQueries();
          } catch (err) {
            toast.error(err);
          }
        }}
      >
        {!active && <option value="">No project selected</option>}
        {list.map((p) => (
          <option key={p.slug} value={p.slug}>
            {p.name}
          </option>
        ))}
        <option value="__new">+ New project…</option>
      </select>
      {current && (
        <span className="muted hidden truncate font-mono text-[11px] xl:inline" title={current.path}>
          {current.path}
        </span>
      )}
    </div>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  const settings = useSettings();
  const mode = settings.data?.settings.mode;
  useEffect(() => setOpen(false), [loc.pathname]);
  const sidebar = (
    <nav className="flex h-full flex-col gap-1 p-3" aria-label="Main">
      <Link to="/" className="mb-4 flex items-center gap-2 px-2 pt-1">
        <span className="grid size-8 place-items-center rounded-lg bg-gradient-to-br from-violet-600 to-fuchsia-600 text-white shadow">
          <Film className="size-4" />
        </span>
        <span>
          <span className="block text-sm leading-tight font-bold">ReelForge</span>
          <span className="muted block text-[10px] leading-tight">local AI reel studio</span>
        </span>
      </Link>
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            cx(
              "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
              isActive
                ? "bg-violet-600/10 text-violet-700 dark:bg-violet-500/15 dark:text-violet-200"
                : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800/60 dark:hover:text-zinc-100",
            )
          }
        >
          <Icon className="size-4" />
          {label}
        </NavLink>
      ))}
      <div className="mt-auto space-y-2 px-2 pb-1">
        <Link to="/studio?new=1" className="btn btn-primary w-full">
          <Plus className="size-4" /> New story
        </Link>
        <div className="flex flex-wrap items-center gap-2">
          <WorkerPill />
          {mode && (
            <Link to="/settings">
              <Badge tone={mode === "mock" ? "warning" : "success"} title="Change in Settings">
                {mode === "mock" ? "MOCK MODE" : "REAL MODELS"}
              </Badge>
            </Link>
          )}
        </div>
      </div>
    </nav>
  );
  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 border-r border-zinc-200 bg-white/70 lg:block dark:border-zinc-800/80 dark:bg-zinc-950/50">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}>
          <div className="absolute inset-0 bg-black/50" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 border-r border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-950">
            <button className="btn btn-ghost btn-sm absolute top-3 right-3" onClick={() => setOpen(false)} aria-label="Close menu">
              <X className="size-4" />
            </button>
            {sidebar}
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-zinc-200 bg-white/80 px-3 py-2 backdrop-blur sm:px-5 dark:border-zinc-800/80 dark:bg-[#0b0d12]/80">
          <button className="btn btn-ghost btn-sm lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu className="size-5" />
          </button>
          <ProjectSwitcher />
          <div className="ml-auto flex items-center gap-3">
            <div className="hidden md:block">
              <ResourceMeters />
            </div>
            <ThemeToggle />
          </div>
        </header>
        {mode === "mock" && (
          <div className="border-b border-amber-200 bg-amber-50 px-4 py-1.5 text-center text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
            Mock mode: no AI models are used. Placeholder visuals, tone "speech" and a template script let you test everything. Switch to real models in{" "}
            <Link className="underline" to="/settings">
              Settings
            </Link>
            .
          </div>
        )}
        <main className="min-w-0 flex-1 overflow-x-hidden px-3 py-4 sm:px-6 sm:py-6">{children}</main>
      </div>
    </div>
  );
}
