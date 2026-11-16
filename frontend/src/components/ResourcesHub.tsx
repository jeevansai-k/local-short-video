import { useQueryClient } from "@tanstack/react-query";
import { Brush, Cpu, HardDrive, MemoryStick, Server, Thermometer } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api } from "../api/client";
import { useEvents } from "../api/events";
import { useResourcesDetail } from "../api/hooks";
import type { Resources } from "../api/types";
import { bytes } from "../lib/format";
import { useToast } from "./feedback";
import { FixAllButton, useFixAll } from "./ServicesPanel";
import { Badge, Card, ProgressBar, Spinner, cx } from "./ui";

const gb = (n: number) => `${n.toFixed(n >= 100 ? 0 : 1)} GB`;
const mb = (n: number) => `${Math.round(n * 1024).toLocaleString()} MB`;
const tone = (frac: number) => (frac > 0.9 ? "text-rose-600 dark:text-rose-400" : frac > 0.75 ? "text-amber-600 dark:text-amber-400" : "");

function Meter({ label, used, total, right, sub }: { label: string; used: number; total: number; right: ReactNode; sub?: ReactNode }) {
  const frac = total > 0 ? Math.min(1, used / total) : 0;
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{label}</span>
        <span className={cx("text-xs tabular-nums", tone(frac))}>{right}</span>
      </div>
      <ProgressBar value={frac} className="mt-1" />
      {sub && <div className="muted mt-1 text-[11px]">{sub}</div>}
    </div>
  );
}

function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
      <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold">{icon} {title}</h3>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

export function ResourcesHub() {
  const detail = useResourcesDetail();
  const live = useEvents((s) => s.resources) as Resources | null; // refreshed every 2 s by the server
  const qc = useQueryClient();
  const toast = useToast();
  const fix = useFixAll();
  const [clearing, setClearing] = useState(false);
  const d = detail.data;
  if (!d) return <Card title="System & AI resources"><Spinner /></Card>;
  const gpu = live?.gpu ?? d.gpu;
  const ram = live?.ram ?? d.ram;
  const cpu = live?.cpu ?? d.cpu;
  const modelsDrive = d.disk.models ?? Object.values(d.disk)[0];
  const projectsDrive = d.disk.projects;
  const st = d.storage;
  const clear = async () => {
    if (!window.confirm(`Delete cached segments and temporary renders (${bytes(st.temp_bytes)})? Your audio, images, clips, final videos and exports are not touched. Stories with a running job are skipped.`)) return;
    setClearing(true);
    try {
      const r = await api<{ freed_bytes: number; stories_cleaned: number; skipped_active: number }>("/system/cache/clear", { method: "POST" });
      toast.success(`${bytes(r.freed_bytes)} freed`, `${r.stories_cleaned} stories cleaned${r.skipped_active ? `, ${r.skipped_active} skipped (running)` : ""}.`);
      await qc.invalidateQueries({ queryKey: ["resources-detail"] });
    } catch (e) {
      toast.error(e);
    } finally {
      setClearing(false);
    }
  };
  return (
    <Card
      title={<span className="flex items-center gap-2"><Server className="size-4" /> System & AI resources</span>}
      subtitle="Live GPU, memory and disk figures, what is loaded right now, and which model runs each stage."
      actions={<FixAllButton fix={fix} />}
    >
      <div className="grid gap-4 lg:grid-cols-2">
        <Section icon={<Cpu className="size-4 text-violet-500" />} title={gpu.available ? gpu.name : "GPU"}>
          {gpu.available ? (
            <>
              <Meter label="VRAM" used={gpu.used_gb} total={gpu.total_gb} right={`${mb(gpu.used_gb)} / ${gb(gpu.total_gb)} used · ${mb(gpu.free_gb)} free`} />
              <Meter label="GPU utilisation" used={gpu.util_pct ?? 0} total={100} right={gpu.util_pct != null ? `${Math.round(gpu.util_pct)} %` : "n/a"} />
              <div className="flex items-center gap-2 text-sm">
                <Thermometer className="size-4 opacity-60" />
                <span className="font-medium">Temperature</span>
                <span className={cx("ml-auto text-xs tabular-nums", gpu.temp_c != null && gpu.temp_c >= 85 && "text-rose-600", gpu.temp_c != null && gpu.temp_c >= 75 && gpu.temp_c < 85 && "text-amber-600")}>
                  {gpu.temp_c != null ? `${Math.round(gpu.temp_c)} °C` : "n/a"}
                </span>
              </div>
              {gpu.processes?.length > 0 && (
                <div className="muted text-[11px]">GPU processes: {gpu.processes.slice(0, 4).map((p) => `${p.name}${p.used_gb ? ` (${p.used_gb} GB)` : ""}`).join(", ")}</div>
              )}
            </>
          ) : (
            <p className="muted text-sm">No NVIDIA GPU detected (<span className="kbd">nvidia-smi</span> did not answer). Models will run on the CPU and video encoding falls back to libx264.</p>
          )}
        </Section>

        <Section icon={<MemoryStick className="size-4 text-violet-500" />} title="System memory, CPU & worker">
          <Meter label="RAM" used={ram.total_gb - ram.available_gb} total={ram.total_gb} right={`${gb(ram.total_gb - ram.available_gb)} used · ${gb(ram.available_gb)} available of ${gb(ram.total_gb)}`} />
          <Meter label="CPU load" used={cpu.pct} total={100} right={`${Math.round(cpu.pct)} % · ${cpu.cores} threads`} />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium">ReelForge worker</span>
            <Badge tone={d.worker.running ? "success" : "danger"}>{d.worker.running ? (d.worker.state ?? "running") : "stopped"}</Badge>
            {d.worker.pid && <span className="muted text-xs">pid {d.worker.pid}</span>}
            {d.worker.current_job && <span className="muted truncate text-xs">job {d.worker.current_job}</span>}
          </div>
        </Section>

        <Section icon={<HardDrive className="size-4 text-violet-500" />} title="Disk storage">
          {modelsDrive && <Meter label="Models drive" used={modelsDrive.total_gb - modelsDrive.free_gb} total={modelsDrive.total_gb} right={`${gb(modelsDrive.free_gb)} free of ${gb(modelsDrive.total_gb)}`} sub={<span className="font-mono">{modelsDrive.path}</span>} />}
          {projectsDrive && projectsDrive.path !== modelsDrive?.path && <Meter label="Output drive" used={projectsDrive.total_gb - projectsDrive.free_gb} total={projectsDrive.total_gb} right={`${gb(projectsDrive.free_gb)} free of ${gb(projectsDrive.total_gb)}`} sub={<span className="font-mono">{projectsDrive.path}</span>} />}
          <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 text-xs">
            <dt>AI models <span className="muted">({st.models_count} files found)</span></dt><dd className="tabular-nums">{bytes(st.models_bytes)}</dd>
            <dt>Generated stories <span className="muted">({st.stories_count})</span></dt><dd className="tabular-nums">{bytes(st.stories_bytes)}</dd>
            <dt>Exported reels</dt><dd className="tabular-nums">{bytes(st.exports_bytes)}</dd>
            <dt>Temp cache <span className="muted">(segments, renders)</span></dt><dd className="tabular-nums">{bytes(st.temp_bytes)}</dd>
          </dl>
          <button className="btn btn-sm" onClick={clear} disabled={clearing || st.temp_bytes === 0}>
            {clearing ? <Spinner /> : <Brush className="size-3.5" />} Clear Temp Cache {st.temp_bytes > 0 && `(${bytes(st.temp_bytes)})`}
          </button>
        </Section>

        <Section icon={<Server className="size-4 text-violet-500" />} title="Loaded models & engines">
          <div>
            <div className="label">Loaded in memory now</div>
            {d.loaded_models.length === 0 ? (
              <p className="muted text-xs">Nothing is loaded in LM Studio or Ollama right now.</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {d.loaded_models.map((m) => (
                  <li key={`${m.provider}:${m.model}`} className="flex flex-wrap items-center gap-2">
                    <Badge tone="success">{m.provider}</Badge>
                    <span className="font-medium">{m.model}</span>
                    {m.vram_gb != null && <span className="muted text-xs">≈ {m.vram_gb} GB VRAM</span>}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <div className="label">Active model per stage{d.assignments.project ? ` · project ${d.assignments.project}` : ""}</div>
            {d.assignments.error ? (
              <p className="text-xs text-rose-600 dark:text-rose-400">{d.assignments.error}</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {d.assignments.stages.map((a) => (
                  <li key={a.key} className="flex flex-wrap items-baseline gap-x-2">
                    <span className="muted w-16 text-xs">{a.label}</span>
                    <span className="font-medium">{a.name}</span>
                    <span className="muted text-xs">{a.backend}{a.from_workflow ? "" : " · stage settings"}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <div className="label">Services</div>
            <div className="flex flex-wrap gap-1.5">
              {d.services.filter((s) => ["lmstudio", "ollama", "comfyui", "worker", "ffmpeg"].includes(s.id)).map((s) => (
                <Badge key={s.id} tone={s.status === "ok" ? "success" : s.used ? "danger" : "neutral"} title={s.detail}>
                  {s.label}: {s.status === "ok" ? "Running" : s.used ? "Offline" : "not used"}
                </Badge>
              ))}
            </div>
          </div>
        </Section>
      </div>
    </Card>
  );
}
