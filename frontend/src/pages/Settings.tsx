import { RefreshCw, Save, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useEvents } from "../api/events";
import { useDoctor, useSaveSettings, useSettings, useSystemInfo } from "../api/hooks";
import type { AppSettings } from "../api/types";
import { Notice, useToast } from "../components/feedback";
import { Badge, Card, Field, Select, Spinner, Toggle, cx } from "../components/ui";

export default function SettingsPage() {
  const s = useSettings();
  const info = useSystemInfo();
  const doctor = useDoctor();
  const save = useSaveSettings();
  const toast = useToast();
  const worker = useEvents((x) => x.worker);
  const [d, setD] = useState<AppSettings | null>(null);
  useEffect(() => {
    if (s.data) setD(s.data.settings);
  }, [s.data]);
  if (!d || !s.data) return <Spinner />;
  const env = s.data.env;
  const dirty = JSON.stringify(d) !== JSON.stringify(s.data.settings);
  const set = (patch: Partial<AppSettings>) => setD({ ...d, ...patch });
  const persist = async (patch?: Partial<AppSettings>) => {
    try {
      await save.mutateAsync(patch ?? d);
      toast.success("Settings saved");
    } catch (e) {
      toast.error(e);
    }
  };
  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
          <p className="muted text-sm">Stored locally in data/reelforge.db. Startup options (port, folders, offline mode) live in .env.</p>
        </div>
        <button className="btn btn-primary" disabled={!dirty || save.isPending} onClick={() => persist()}>
          {save.isPending ? <Spinner /> : <Save className="size-4" />} Save changes
        </button>
      </div>

      <Card title="Mode">
        <div className="grid gap-3 sm:grid-cols-2">
          {(["mock", "real"] as const).map((m) => (
            <button
              key={m}
              className={cx("rounded-xl border p-4 text-left transition", d.mode === m ? "border-violet-500 bg-violet-500/10" : "border-zinc-200 hover:border-zinc-400 dark:border-zinc-700")}
              onClick={() => persist({ ...d, mode: m })}
            >
              <div className="flex items-center gap-2 font-semibold">
                {m === "mock" ? "Mock mode" : "Real models"} {d.mode === m && <Badge tone="accent">active</Badge>}
              </div>
              <p className="muted mt-1 text-xs">
                {m === "mock"
                  ? "No AI models. Template script, tone 'speech', placeholder images. FFmpeg still renders a real MP4 — perfect for testing the workflow."
                  : "Uses the models selected in Models → Stage assignment (stages left on Mock stay mock)."}
              </p>
            </button>
          ))}
        </div>
      </Card>

      <Card title="Memory safety (6 GB GPU)">
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Default quality profile for new stories">
            <Select value={d.default_profile} onChange={(v) => set({ default_profile: v as any })} options={(info.data?.profiles ?? []).map((p) => ({ value: p.id, label: p.label }))} />
          </Field>
          <Field label={`Reserve VRAM for Windows/desktop: ${d.vram_reserve_gb.toFixed(1)} GB`} hint="Kept free when deciding whether a model fits.">
            <input type="range" min={0} max={2} step={0.1} className="w-full accent-violet-600" value={d.vram_reserve_gb} onChange={(e) => set({ vram_reserve_gb: Number(e.target.value) })} />
          </Field>
          <Toggle checked={d.require_heavy_confirmation} onChange={(v) => set({ require_heavy_confirmation: v })} label="Ask before heavy jobs" hint="Shows what will load, memory fit and time estimate first." />
          <Toggle checked={d.auto_degrade_on_oom} onChange={(v) => set({ auto_degrade_on_oom: v })} label="Auto-lower resolution on out-of-memory" hint="Retries once one step smaller instead of failing." />
          <Toggle checked={d.free_other_engines} onChange={(v) => set({ free_other_engines: v })} label="Unload other engines before each heavy stage" hint="Ollama models are unloaded before images, ComfyUI is freed before the LLM, etc." />
          <Toggle checked={d.recycle_worker ?? d.mode === "real"} onChange={(v) => set({ recycle_worker: v })} label="Restart the worker after each job" hint="Returns all memory to the OS between jobs (recommended with real models)." />
        </div>
      </Card>

      <Card title="Engines (must be on this computer)">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Ollama URL"><input className="input font-mono text-xs" value={d.ollama_url} onChange={(e) => set({ ollama_url: e.target.value })} /></Field>
          <Field label="OpenAI-compatible server URL" hint="LM Studio: http://127.0.0.1:1234/v1"><input className="input font-mono text-xs" value={d.openai_compat_url} onChange={(e) => set({ openai_compat_url: e.target.value })} /></Field>
          <Field label="ComfyUI URL"><input className="input font-mono text-xs" value={d.comfyui.url} onChange={(e) => set({ comfyui: { ...d.comfyui, url: e.target.value } })} /></Field>
          <div />
          <div className="space-y-3 sm:col-span-2 rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
            <Toggle checked={d.comfyui.managed} onChange={(v) => set({ comfyui: { ...d.comfyui, managed: v } })} label="Managed ComfyUI" hint="ReelForge starts ComfyUI when a stage needs it and stops it afterwards, so its VRAM is fully released." />
            {d.comfyui.managed && (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Launch command" className="sm:col-span-2" hint="Windows portable example: python_embeded\python.exe -s ComfyUI\main.py --windows-standalone-build --listen 127.0.0.1 --reserve-vram 0.8 --disable-smart-memory">
                  <input className="input font-mono text-xs" value={d.comfyui.command} onChange={(e) => set({ comfyui: { ...d.comfyui, command: e.target.value } })} />
                </Field>
                <Field label="ComfyUI folder (working directory)"><input className="input font-mono text-xs" value={d.comfyui.cwd} onChange={(e) => set({ comfyui: { ...d.comfyui, cwd: e.target.value } })} /></Field>
                <Field label={`Start-up timeout: ${d.comfyui.start_timeout_s}s`}><input type="range" min={30} max={600} step={10} className="w-full accent-violet-600" value={d.comfyui.start_timeout_s} onChange={(e) => set({ comfyui: { ...d.comfyui, start_timeout_s: Number(e.target.value) } })} /></Field>
                <Toggle checked={d.comfyui.stop_after_use} onChange={(v) => set({ comfyui: { ...d.comfyui, stop_after_use: v } })} label="Stop ComfyUI after each stage" />
              </div>
            )}
          </div>
        </div>
      </Card>

      <Card title="Video encoding">
        <div className="grid gap-4 sm:grid-cols-4">
          <Field label="Encoder">
            <Select value={d.encoder} onChange={(v) => set({ encoder: v as any })} options={[{ value: "libx264", label: "libx264 (CPU, best compatibility)" }, { value: "h264_nvenc", label: "NVENC (NVIDIA GPU)" }]} />
          </Field>
          <Field label="x264 preset">
            <Select value={d.x264_preset} onChange={(v) => set({ x264_preset: v })} options={["veryfast", "faster", "fast", "medium", "slow"].map((p) => ({ value: p, label: p }))} />
          </Field>
          <Field label={`Quality (CRF ${d.crf})`} hint="Lower = better & bigger.">
            <input type="range" min={16} max={28} className="w-full accent-violet-600" value={d.crf} onChange={(e) => set({ crf: Number(e.target.value) })} />
          </Field>
          <Field label="FFmpeg threads (0 = auto)"><input className="input" type="number" min={0} max={64} value={d.ffmpeg_threads} onChange={(e) => set({ ffmpeg_threads: Number(e.target.value) })} /></Field>
        </div>
      </Card>

      <Card
        title="Worker"
        actions={
          <>
            <button className="btn btn-sm" onClick={async () => { try { await api("/worker/restart", { method: "POST" }); toast.success("Worker restarted"); } catch (e) { toast.error(e); } }}>
              <RefreshCw className="size-3.5" /> Restart worker
            </button>
            <button className="btn btn-sm" onClick={async () => { try { const r = await api<{ notes: string[] }>("/worker/unload", { method: "POST" }); toast.info("Unload", r.notes.join(" · ")); } catch (e) { toast.error(e); } }}>
              <Zap className="size-3.5" /> Unload all models
            </button>
          </>
        }
      >
        {worker ? (
          <div className="flex flex-wrap gap-2 text-sm">
            <Badge tone={worker.running ? "success" : "danger"}>{worker.running ? "running" : "stopped"}</Badge>
            <span className="muted">state {worker.state} · pid {worker.pid ?? "—"} · crashes {worker.crashes}</span>
            {worker.message && <span className="text-amber-600">{worker.message}</span>}
          </div>
        ) : (
          <Spinner />
        )}
      </Card>

      <Card title="Startup configuration (.env)">
        <dl className="grid grid-cols-[180px_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="muted">Address</dt><dd className="font-mono">http://{env.host}:{env.port}</dd>
          <dt className="muted">Projects folder</dt><dd className="font-mono break-all">{env.projects_dir}</dd>
          <dt className="muted">Data folder</dt><dd className="font-mono break-all">{env.data_dir}</dd>
          <dt className="muted">Models folder</dt><dd className="font-mono break-all">{env.models_dir}</dd>
          <dt className="muted">Offline mode</dt><dd>{env.offline ? "on" : "off"}</dd>
          <dt className="muted">Remote engines allowed</dt><dd>{env.allow_remote_backends ? "yes" : "no (local only)"}</dd>
          <dt className="muted">HF token</dt><dd>{env.hf_token_set ? "set" : "not set"}</dd>
        </dl>
      </Card>

      <Card title="System check" actions={<button className="btn btn-sm" onClick={() => doctor.refetch()}>{doctor.isFetching ? <Spinner /> : "Re-check"}</button>}>
        {doctor.data ? (
          <ul className="grid gap-2 sm:grid-cols-2">
            {doctor.data.checks.map((c) => (
              <li key={c.id} className="rounded-lg border border-zinc-200 p-2 text-sm dark:border-zinc-800">
                <div className="flex items-center gap-2">
                  <Badge tone={c.status === "ok" ? "success" : c.status === "warn" ? "warning" : c.status === "error" ? "danger" : "neutral"}>{c.status}</Badge>
                  <span className="font-medium">{c.label}</span>
                </div>
                <div className="muted mt-1 text-xs break-words">{c.detail}</div>
                {c.advice.map((a, i) => <div key={i} className="mt-0.5 text-xs text-amber-700 dark:text-amber-300">{a}</div>)}
              </li>
            ))}
          </ul>
        ) : (
          <Spinner />
        )}
        {info.data && !info.data.bind.loopback && <Notice tone="warning" className="mt-3">The server is reachable from your network. There is no login — prefer 127.0.0.1.</Notice>}
      </Card>
    </div>
  );
}
