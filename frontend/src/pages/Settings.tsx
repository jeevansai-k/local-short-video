import { RefreshCw, Save, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useEvents } from "../api/events";
import { useDoctor, useEncoders, useSaveSettings, useSettings, useSystemInfo } from "../api/hooks";
import type { AppSettings } from "../api/types";
import { Notice, useToast } from "../components/feedback";
import { FixAllButton, ServicesPanel, useFixAll } from "../components/ServicesPanel";
import { Badge, Card, Field, Select, Spinner, Toggle } from "../components/ui";

export default function SettingsPage() {
  const s = useSettings();
  const info = useSystemInfo();
  const doctor = useDoctor();
  const encoders = useEncoders();
  const fix = useFixAll();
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

      <Card title="Memory safety (6 GB GPU)">
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Default quality profile for new stories" hint="safe: 576×1024 keyframes, Ken Burns motion · balanced: 720×1280, ≤3 AI clips (480×832, 33 frames) · quality: 864×1536, all scenes AI (needs 8–12 GB).">
            <Select value={d.default_profile} onChange={(v) => set({ default_profile: v as any })} options={(info.data?.profiles ?? []).map((p) => ({ value: p.id, label: p.label }))} />
          </Field>
          <Field label={`Reserved VRAM (desktop / WDDM): ${d.vram_reserve_gb.toFixed(1)} GB`} hint="0–8 GB, subtracted from total VRAM before each model-fit check (ok / offload to RAM / blocked). 0.8 GB suits a laptop whose display also uses the GPU.">
            <input type="range" min={0} max={2} step={0.1} className="w-full accent-violet-600" value={d.vram_reserve_gb} onChange={(e) => set({ vram_reserve_gb: Number(e.target.value) })} />
          </Field>
          <Toggle checked={d.require_heavy_confirmation} onChange={(v) => set({ require_heavy_confirmation: v })} label="Ask before heavy jobs" hint="Shows what will load, memory fit and time estimate first." />
          <Toggle checked={d.auto_degrade_on_oom} onChange={(v) => set({ auto_degrade_on_oom: v })} label="Auto-retry smaller on CUDA out-of-memory" hint="Keyframes: 720×1280 → 576×1024 → 448×768 (multiples of 16/32 per model). Video: fewer frames (49 → 33 → 17) then smaller size. Each downgrade is logged." />
          <Toggle checked={d.free_other_engines} onChange={(v) => set({ free_other_engines: v })} label="Unload other engines before each heavy stage" hint="Ollama: keep_alive 0 · ComfyUI: POST /free {unload_models, free_memory} · in-process models: released and torch.cuda.empty_cache(). Waits up to 8 s for VRAM to drop." />
          <Toggle checked={d.recycle_worker ?? true} onChange={(v) => set({ recycle_worker: v })} label="Restart the worker process after each job" hint="Guarantees every byte of CPU and GPU memory is returned to the OS between jobs. Costs ~1–2 s of start-up." />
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

      <Card
        title="Video & audio encoding"
        subtitle="GPU-first: a hardware encoder is used whenever it works and enough VRAM is free; otherwise the CPU encoder runs. Audio is always AAC-LC on the CPU (hardware encoders have no audio path)."
        actions={<button className="btn btn-sm" onClick={() => encoders.refetch()}>{encoders.isFetching ? <Spinner /> : <RefreshCw className="size-3.5" />} Re-test hardware</button>}
      >
        {encoders.data?.plan && (
          <div className="mb-4 rounded-xl border border-zinc-200 p-3 text-sm dark:border-zinc-800" aria-live="polite">
            <div className="flex flex-wrap items-center gap-2">
              <span className="muted text-xs">Next encode would use:</span>
              {"error" in encoders.data.plan && encoders.data.plan.error ? (
                <Badge tone="danger">{encoders.data.plan.error}</Badge>
              ) : (
                <>
                  <Badge tone={encoders.data.plan.hardware ? "success" : encoders.data.plan.label.includes("VRAM") ? "warning" : "neutral"}>{encoders.data.plan.label}</Badge>
                  <span className="font-mono text-xs">{encoders.data.plan.encoder}</span>
                </>
              )}
              {encoders.data.gpu?.available && <span className="muted text-xs">· {encoders.data.gpu.name}: {encoders.data.gpu.free_mb} / {encoders.data.gpu.total_mb} MB VRAM free right now</span>}
            </div>
            {encoders.data.plan.reason && <p className="muted mt-1 text-xs">{encoders.data.plan.reason}</p>}
            {(encoders.data.detected?.length ?? 0) > 0 && (
              <ul className="mt-2 flex flex-wrap gap-1.5">
                {encoders.data.detected.map((e) => (
                  <li key={e.encoder}><Badge tone={e.working ? "success" : "neutral"} title={e.detail || "test encode succeeded"}>{e.encoder}: {e.working ? "works" : "unavailable"}</Badge></li>
                ))}
              </ul>
            )}
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Video codec" hint="H.264 (AVC, High@4.2, yuv420p) plays everywhere, incl. Instagram / TikTok / Shorts uploads. H.265 (HEVC, tagged hvc1) is ~30–40 % smaller at equal quality but some platforms re-encode it.">
            <Select value={d.video_codec} onChange={(v) => set({ video_codec: v as any })} options={[{ value: "h264", label: "H.264 / AVC (compatible)" }, { value: "hevc", label: "H.265 / HEVC (smaller)" }]} />
          </Field>
          <Field label="Encoder backend" hint="auto = NVENC → VAAPI on Linux, NVENC on Windows, VideoToolbox on macOS, each verified with a real test encode. cpu = never use the GPU.">
            <Select
              value={d.encode_backend}
              onChange={(v) => set({ encode_backend: v as any })}
              options={[
                { value: "auto", label: "Auto — GPU first, CPU fallback" },
                { value: "nvenc", label: "NVIDIA NVENC (h264_nvenc / hevc_nvenc)" },
                { value: "vaapi", label: "VAAPI (Intel / AMD, Linux)" },
                { value: "videotoolbox", label: "VideoToolbox (macOS)" },
                { value: "cpu", label: "CPU only (libx264 / libx265)" },
              ]}
            />
          </Field>
          <Field label={`NVENC needs ≥ ${d.encode_min_free_vram_mb} MB free VRAM`} hint="Checked right before every encode. Below this (a model is still resident) the CPU encoder is used and the reason is logged as “CPU Fallback [VRAM Occupied by …]”. Range 256–8192 MB.">
            <input type="range" min={256} max={4096} step={128} className="w-full accent-violet-600" value={d.encode_min_free_vram_mb} onChange={(e) => set({ encode_min_free_vram_mb: Number(e.target.value) })} />
          </Field>
          <Field label={`Quality: CRF / CQ / QP ${d.crf}`} hint="One knob for all encoders (14–32, lower = better and larger): x264 -crf N · x265 -crf N+4 · NVENC -cq N+1 (H.264) / N+5 (HEVC) · VAAPI -qp N+2. VideoToolbox uses a fixed 14 Mbit/s.">
            <input type="range" min={14} max={32} className="w-full accent-violet-600" value={d.crf} onChange={(e) => set({ crf: Number(e.target.value) })} />
          </Field>
          <Field label="CPU preset (x264 / x265)" hint="Slower presets compress better at the same CRF. medium ≈ default; veryfast ≈ 2–3× faster, ~10 % larger files. Ignored by hardware encoders (NVENC uses p5 / hq).">
            <Select value={d.x264_preset} onChange={(v) => set({ x264_preset: v })} options={["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"].map((p) => ({ value: p, label: p }))} />
          </Field>
          <Field label="CPU threads (0 = auto: cores − 2)" hint="Range 0–64. Leaves cores free so the laptop stays responsive.">
            <input className="input" type="number" min={0} max={64} value={d.ffmpeg_threads} onChange={(e) => set({ ffmpeg_threads: Number(e.target.value) })} />
          </Field>
          <Field label={`AAC bitrate: ${d.audio_bitrate_kbps} kbit/s (48 kHz stereo)`} hint="AAC-LC, 96–320 kbit/s. 192 is transparent for speech + music.">
            <input type="range" min={96} max={320} step={16} className="w-full accent-violet-600" value={d.audio_bitrate_kbps} onChange={(e) => set({ audio_bitrate_kbps: Number(e.target.value) })} />
          </Field>
          <Field label={`Loudness target: ${d.loudness_lufs.toFixed(1)} LUFS · peak ${d.true_peak_db.toFixed(1)} dBTP`} hint="EBU R128 loudnorm (LRA 11). −14 LUFS is the Instagram / YouTube / TikTok reference; true peak −1.5 dBTP avoids codec clipping.">
            <input type="range" min={-23} max={-9} step={0.5} className="w-full accent-violet-600" value={d.loudness_lufs} onChange={(e) => set({ loudness_lufs: Number(e.target.value) })} />
          </Field>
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

      <Card
        title="Local services (self-healing)"
        subtitle="Start LM Studio, Ollama, ComfyUI and the background worker from here. Each start is verified with the service's own health check for up to 20 s; if it fails you see the exact output."
        actions={<FixAllButton fix={fix} />}
      >
        <ServicesPanel fix={fix} />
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
