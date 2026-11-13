import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, FolderPlus, HardDrive, PlugZap, RefreshCw, Search, Server, Trash2, Zap } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useEvents } from "../api/events";
import { useBackends, useFolders, useModels, useRecommendations, useSettings, useStages, useTemplates } from "../api/hooks";
import type { DetectedModel, StageModels, Template } from "../api/types";
import { FolderBrowser } from "../components/FolderBrowser";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { Badge, Card, EmptyState, Field, Select, Spinner, Tabs, Toggle, cx } from "../components/ui";
import { bytes } from "../lib/format";

const KIND_LABEL: Record<string, string> = {
  llm: "LLM", tts: "TTS", image: "Image", video: "Video", stt: "Speech-to-text", vae: "VAE", text_encoder: "Text encoder",
  lora: "LoRA", upscaler: "Upscaler", controlnet: "ControlNet", unknown: "Unknown",
};

function CompatBadge({ m }: { m: DetectedModel }) {
  const tone = m.compat.status === "ok" ? "success" : m.compat.status === "offload" ? "warning" : m.compat.status === "too_large" ? "danger" : "neutral";
  return <Badge tone={tone} title={m.compat.notes.join(" ")}>{m.compat.label}</Badge>;
}

function FoldersCard() {
  const folders = useFolders();
  const scan = useEvents((s) => s.scan);
  const toast = useToast();
  const qc = useQueryClient();
  const [path, setPath] = useState("");
  const [browse, setBrowse] = useState(false);
  const sugg = useQuery({ queryKey: ["folder-suggestions"], queryFn: () => api<{ label: string; path: string }[]>("/models/folders/suggestions") });
  const add = async (p: string) => {
    try {
      await api("/models/folders", { body: { path: p, scan: true } });
      setPath("");
      qc.invalidateQueries({ queryKey: ["folders"] });
      qc.invalidateQueries({ queryKey: ["folder-suggestions"] });
      toast.success("Folder added", "Scanning (read-only)…");
    } catch (e) {
      toast.error(e);
    }
  };
  return (
    <Card
      title={<span className="flex items-center gap-2"><HardDrive className="size-4" /> Model folders</span>}
      subtitle="ReelForge only reads file headers here. It never moves, changes or deletes your model files."
      actions={
        <button className="btn btn-sm" disabled={scan?.running} onClick={async () => { try { await api("/models/scan", { body: {} }); } catch (e) { toast.error(e); } }}>
          {scan?.running ? <Spinner /> : <RefreshCw className="size-3.5" />} Rescan all
        </button>
      }
    >
      <FolderBrowser open={browse} onClose={() => setBrowse(false)} onPick={add} title="Choose a model folder" />
      <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (path.trim()) add(path.trim()); }}>
        <input className="input min-w-[240px] flex-1 font-mono text-xs" placeholder="C:\ComfyUI\models   or   /home/me/.ollama/models" value={path} onChange={(e) => setPath(e.target.value)} />
        <button className="btn" type="button" onClick={() => setBrowse(true)}><Search className="size-4" /> Browse…</button>
        <button className="btn btn-primary" disabled={!path.trim()}><FolderPlus className="size-4" /> Add</button>
      </form>
      {sugg.data && sugg.data.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="muted text-xs">Found on this computer:</span>
          {sugg.data.map((s) => (
            <button key={s.path} className="btn btn-sm" title={s.path} onClick={() => add(s.path)}>+ {s.label}</button>
          ))}
        </div>
      )}
      {scan?.running && (
        <div className="muted mt-3 text-xs">
          <Spinner className="mr-1 inline size-3" /> Scanning {scan.folder} — {scan.files_seen} files checked
        </div>
      )}
      {scan && !scan.running && scan.message && <div className="muted mt-3 text-xs">{scan.message}</div>}
      {scan?.errors?.length ? <div className="mt-1 text-xs text-amber-600">{scan.errors.slice(0, 3).join(" · ")}</div> : null}
      <ul className="mt-4 divide-y divide-zinc-200 dark:divide-zinc-800">
        {folders.data?.map((f) => (
          <li key={f.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
            <span className="font-medium">{f.label}</span>
            {f.builtin ? <Badge>built-in</Badge> : null}
            {!f.exists && <Badge tone="danger">missing</Badge>}
            <span className="muted min-w-0 flex-1 truncate font-mono text-xs" title={f.path}>{f.path}</span>
            <Badge tone="neutral">{f.model_count} {f.model_count === 1 ? "model" : "models"}</Badge>
            {!f.builtin && (
              <button
                className="btn btn-ghost btn-sm"
                aria-label="Remove folder"
                title="Remove from the list (files are not touched)"
                onClick={async () => {
                  try {
                    await api(`/models/folders/${f.id}`, { method: "DELETE" });
                    qc.invalidateQueries({ queryKey: ["folders"] });
                    qc.invalidateQueries({ queryKey: ["models"] });
                  } catch (e) {
                    toast.error(e);
                  }
                }}
              >
                <Trash2 className="size-3.5" />
              </button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function DetectedTab() {
  const models = useModels();
  const toast = useToast();
  const qc = useQueryClient();
  const [kind, setKind] = useState("all");
  const [q, setQ] = useState("");
  const list = useMemo(
    () => (models.data?.models ?? []).filter((m) => (kind === "all" || m.kind === kind) && (!q || `${m.name} ${m.family} ${m.path}`.toLowerCase().includes(q.toLowerCase()))),
    [models.data, kind, q],
  );
  const hw = models.data?.hardware;
  return (
    <div className="space-y-5">
      <FoldersCard />
      <Card
        title={`Detected models (${models.data?.models.length ?? 0})`}
        subtitle={hw && `Compatibility for ${hw.gpu_name} · ${hw.vram_total_gb} GB VRAM (${hw.vram_budget_gb} GB usable) · ${hw.ram_total_gb} GB RAM`}
        actions={
          <>
            <input className="input w-40 py-1 text-xs" placeholder="Filter…" value={q} onChange={(e) => setQ(e.target.value)} />
            <Select
              className="w-auto py-1 text-xs"
              value={kind}
              onChange={setKind}
              options={[{ value: "all", label: "All types" }, ...Object.entries(KIND_LABEL).map(([k, v]) => ({ value: k, label: v }))]}
            />
          </>
        }
        pad={false}
      >
        {models.isLoading ? (
          <div className="p-5"><Spinner /></div>
        ) : list.length === 0 ? (
          <div className="p-5">
            <EmptyState title="No models found" icon={<Cpu className="size-8" />}>
              Add the folders where your models live (ComfyUI models, Ollama models, Kokoro/Piper voices…). Without models, Mock mode keeps everything testable.
              Tip: run <span className="kbd">python scripts/make_fake_model_library.py</span> to create a tiny fake library for testing this page.
            </EmptyState>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="muted text-xs">
                <tr className="border-b border-zinc-200 dark:border-zinc-800">
                  <th className="px-4 py-2 font-medium">Model</th>
                  <th className="px-2 py-2 font-medium">Type</th>
                  <th className="px-2 py-2 font-medium">Format</th>
                  <th className="px-2 py-2 text-right font-medium">Size</th>
                  <th className="px-2 py-2 text-right font-medium">VRAM est.</th>
                  <th className="px-2 py-2 font-medium">6 GB fit</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody>
                {list.map((m) => {
                  const usable = m.stages.length > 0 || ["vae", "text_encoder"].includes(m.kind);
                  return (
                    <tr key={m.id} className="border-b border-zinc-100 align-top last:border-0 dark:border-zinc-800/60">
                      <td className="max-w-[340px] px-4 py-2">
                        <div className="flex flex-wrap items-center gap-1.5 font-medium">
                          <span className="truncate">{m.name}</span>
                          {m.demo && <Badge tone="warning">demo file</Badge>}
                        </div>
                        <div className="muted truncate font-mono text-[11px]" title={m.path}>{m.comfy ? `ComfyUI/${m.comfy.folder}/${m.comfy.name}` : m.path}</div>
                        {m.missing.map((x, i) => <div key={i} className="text-xs text-rose-600 dark:text-rose-400">Missing: {x.replace("companion: ", "")}</div>)}
                        {m.warnings.slice(0, 2).map((x, i) => <div key={i} className="text-xs text-amber-700 dark:text-amber-300">{x}</div>)}
                      </td>
                      <td className="px-2 py-2">
                        <Badge tone="accent">{KIND_LABEL[m.kind] ?? m.kind}</Badge>
                        {m.family && <div className="muted mt-0.5 text-[11px]">{m.family}</div>}
                      </td>
                      <td className="px-2 py-2 text-xs">{m.format}{m.quant ? ` · ${m.quant}` : ""}</td>
                      <td className="px-2 py-2 text-right text-xs tabular-nums">{bytes(m.size_bytes)}</td>
                      <td className="px-2 py-2 text-right text-xs tabular-nums">{m.vram_gb != null ? `${m.vram_gb.toFixed(1)} GB` : "—"}</td>
                      <td className="px-2 py-2"><CompatBadge m={m} /></td>
                      <td className="px-4 py-2 text-right">
                        {usable && (
                          <button
                            className="btn btn-sm"
                            onClick={async () => {
                              try {
                                const r = await api<{ note: string }>(`/models/${m.id}/use`, { body: {} });
                                qc.invalidateQueries({ queryKey: ["stages"] });
                                qc.invalidateQueries({ queryKey: ["voices"] });
                                toast.success(`Assigned ${m.name}`, r.note || "See the Stage assignment tab.");
                              } catch (e) {
                                toast.error(e);
                              }
                            }}
                          >
                            Use
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function SlotInput({ value, onChange, options, placeholder }: { value: string; onChange: (v: string) => void; options: string[] | null | undefined; placeholder?: string }) {
  const id = useMemo(() => `dl-${Math.random().toString(36).slice(2)}`, []);
  return (
    <>
      <input className="input font-mono text-xs" list={id} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} />
      <datalist id={id}>{(options ?? []).map((o) => <option key={o} value={o} />)}</datalist>
    </>
  );
}

function StagesTab() {
  const stages = useStages();
  const templates = useTemplates();
  const models = useModels();
  const backends = useBackends();
  const settings = useSettings();
  const toast = useToast();
  const qc = useQueryClient();
  const [scope, setScope] = useState<"global" | "project">("global");
  const [draft, setDraft] = useState<StageModels | null>(null);
  useEffect(() => {
    if (stages.data) setDraft(scope === "global" ? stages.data.global : stages.data.effective);
  }, [stages.data, scope]);
  if (!draft || !stages.data) return <Spinner />;
  const save = async (stage: keyof StageModels) => {
    try {
      await api(`/models/stages/${stage}`, { method: "PUT", body: { config: draft[stage], scope, project: stages.data!.project, replace: scope === "global" } });
      qc.invalidateQueries({ queryKey: ["stages"] });
      qc.invalidateQueries({ queryKey: ["voices"] });
      toast.success(`${stage.toUpperCase()} settings saved`, scope === "project" ? `Override for project ${stages.data!.project}` : undefined);
    } catch (e) {
      toast.error(e);
    }
  };
  const set = <K extends keyof StageModels>(k: K, patch: Partial<StageModels[K]>) => setDraft({ ...draft, [k]: { ...draft[k], ...patch } });
  const detected = models.data?.models ?? [];
  const byFamily = (fam: string) => detected.filter((m) => m.family === fam).map((m) => m.path);
  const ollamaModels: string[] = (backends.data?.ollama?.models ?? []).map((m: any) => m.name);
  const detectedOllama = detected.filter((m) => m.format === "ollama").map((m) => m.name);
  const tpls = templates.data?.templates ?? [];
  const tplFor = (id: string): Template | undefined => tpls.find((t) => t.id === id);
  const saveBtn = (stage: keyof StageModels) => (
    <button className="btn btn-primary btn-sm" onClick={() => save(stage)}>Save</button>
  );
  const templateSlots = (which: "image" | "video") => {
    const t = tplFor(draft[which].template);
    if (!t) return <Notice tone="warning">Template not found.</Notice>;
    return (
      <div className="space-y-3">
        <p className="muted text-xs">{t.description}</p>
        {t.requires_custom_nodes.length > 0 && <Notice>Needs ComfyUI custom nodes: <b>{t.requires_custom_nodes.join(", ")}</b> (install with ComfyUI-Manager).</Notice>}
        {t.problems && t.problems.length > 0 && (
          <div className="space-y-1">{t.problems.map((p, i) => <div key={i} className="text-xs text-rose-600 dark:text-rose-400">{p}</div>)}</div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {Object.entries(t.required_models).map(([slot, meta]) => (
            <Field key={slot} label={meta.label ?? slot} hint={`ComfyUI/models/${meta.folder}`}>
              <SlotInput
                value={draft[which].models[slot] ?? ""}
                placeholder={meta.default}
                options={t.model_options?.[slot] ?? detected.filter((m) => m.comfy).map((m) => m.comfy!.name)}
                onChange={(v) => set(which, { models: { ...draft[which].models, [slot]: v } } as any)}
              />
            </Field>
          ))}
        </div>
      </div>
    );
  };
  const mode = settings.data?.settings.mode;
  return (
    <div className="space-y-5">
      {mode === "mock" && (
        <Notice tone="warning" title="Mock mode is on">
          These selections are saved now and used once you switch to real models in <Link className="underline" to="/settings">Settings</Link>.
        </Notice>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Tabs value={scope} onChange={setScope} items={[{ id: "global", label: "All projects" }, { id: "project", label: `Only project: ${stages.data.project ?? "—"}` }]} />
        <span className="muted text-xs">Project overrides win over the global choice.</span>
      </div>
      {!templates.data?.comfyui_reachable && <Notice>ComfyUI is not running, so model lists come from your scanned folders. Start ComfyUI to see exactly which files it can load.</Notice>}

      <Card title="1 · Script writer (LLM)" actions={saveBtn("llm")}>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Backend">
            <Select value={draft.llm.backend} onChange={(v) => set("llm", { backend: v as any })} options={[{ value: "mock", label: "Mock (no model)" }, { value: "ollama", label: "Ollama" }, { value: "openai_compat", label: "OpenAI-compatible server (LM Studio, llama.cpp)" }]} />
          </Field>
          <Field label="Model" hint={draft.llm.backend === "ollama" ? "6 GB tip: qwen3:4b or llama3.2:3b" : "Leave empty to use the server's loaded model"}>
            <SlotInput value={draft.llm.model} onChange={(v) => set("llm", { model: v })} options={[...new Set([...ollamaModels, ...detectedOllama])]} placeholder="qwen3:4b" />
          </Field>
          <Field label={`Context: ${draft.llm.num_ctx}`}>
            <input type="range" min={2048} max={16384} step={1024} className="w-full accent-violet-600" value={draft.llm.num_ctx} onChange={(e) => set("llm", { num_ctx: Number(e.target.value) })} />
          </Field>
          <Field label={`Creativity: ${draft.llm.temperature.toFixed(1)}`}>
            <input type="range" min={0} max={1.5} step={0.1} className="w-full accent-violet-600" value={draft.llm.temperature} onChange={(e) => set("llm", { temperature: Number(e.target.value) })} />
          </Field>
        </div>
      </Card>

      <Card title="2 · Voiceover (TTS)" actions={saveBtn("tts")}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Backend">
            <Select value={draft.tts.backend} onChange={(v) => set("tts", { backend: v as any })} options={[{ value: "mock", label: "Mock (tone speech)" }, { value: "kokoro_onnx", label: "Kokoro (ONNX, CPU, 0 VRAM)" }, { value: "piper", label: "Piper (CPU)" }]} />
          </Field>
          <Field label="Default voice" hint="Each story's brief can pick its own voice.">
            <input className="input" value={draft.tts.default_voice} onChange={(e) => set("tts", { default_voice: e.target.value })} placeholder="af_heart" />
          </Field>
          <Field label={draft.tts.backend === "piper" ? "Piper voice (.onnx)" : "Kokoro model (kokoro-v1.0.onnx)"} className="sm:col-span-2">
            <SlotInput value={draft.tts.model_path} onChange={(v) => set("tts", { model_path: v })} options={[...byFamily("kokoro"), ...byFamily("piper")]} placeholder="C:\models\tts\kokoro\kokoro-v1.0.onnx" />
          </Field>
          {draft.tts.backend !== "piper" && (
            <Field label="Kokoro voices file (voices-v1.0.bin)" className="sm:col-span-2">
              <SlotInput value={draft.tts.voices_path} onChange={(v) => set("tts", { voices_path: v })} options={detected.filter((m) => m.details?.voices_file).map((m) => m.details.voices_file)} />
            </Field>
          )}
          <Toggle checked={draft.tts.use_gpu} onChange={(v) => set("tts", { use_gpu: v })} label="Use GPU" hint="Off is recommended: CPU is fast enough and keeps VRAM free." />
        </div>
      </Card>

      <Card title="3 · Keyframe images" actions={saveBtn("image")}>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Backend">
            <Select value={draft.image.backend} onChange={(v) => set("image", { backend: v as any })} options={[{ value: "mock", label: "Mock (placeholders)" }, { value: "comfyui", label: "ComfyUI" }]} />
          </Field>
          <Field label="Workflow template" className="sm:col-span-3">
            <Select value={draft.image.template} onChange={(v) => set("image", { template: v })} options={tpls.filter((t) => t.kind === "image").map((t) => ({ value: t.id, label: `${t.title}${t.vram_gb ? ` (~${t.vram_gb} GB)` : ""}` }))} />
          </Field>
        </div>
        {draft.image.backend === "comfyui" && (
          <div className="mt-4 space-y-3">
            {templateSlots("image")}
            <div className="grid gap-3 sm:grid-cols-4">
              <Field label="Steps (empty = template)"><input className="input" type="number" value={draft.image.steps ?? ""} onChange={(e) => set("image", { steps: e.target.value ? Number(e.target.value) : null })} /></Field>
              <Field label="CFG"><input className="input" type="number" step="0.1" value={draft.image.cfg ?? ""} onChange={(e) => set("image", { cfg: e.target.value ? Number(e.target.value) : null })} /></Field>
              <Field label="Sampler"><input className="input" value={draft.image.sampler ?? ""} onChange={(e) => set("image", { sampler: e.target.value || null })} /></Field>
              <Field label="Scheduler"><input className="input" value={draft.image.scheduler ?? ""} onChange={(e) => set("image", { scheduler: e.target.value || null })} /></Field>
            </div>
          </div>
        )}
      </Card>

      <Card title="4 · AI motion clips (optional)" actions={saveBtn("video")} subtitle="Scenes without AI motion use Ken Burns pan & zoom (no model).">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Backend">
            <Select value={draft.video.backend} onChange={(v) => set("video", { backend: v as any })} options={[{ value: "none", label: "None (Ken Burns only)" }, { value: "mock", label: "Mock clips" }, { value: "comfyui", label: "ComfyUI" }]} />
          </Field>
          <Field label="Workflow template" className="sm:col-span-2">
            <Select value={draft.video.template} onChange={(v) => set("video", { template: v })} options={tpls.filter((t) => t.kind === "video").map((t) => ({ value: t.id, label: `${t.title}${t.vram_gb ? ` (~${t.vram_gb} GB)` : ""}` }))} />
          </Field>
          <Field label={`Max AI scenes per reel: ${draft.video.max_ai_scenes}`}>
            <input type="range" min={0} max={10} className="w-full accent-violet-600" value={draft.video.max_ai_scenes} onChange={(e) => set("video", { max_ai_scenes: Number(e.target.value) })} />
          </Field>
        </div>
        {draft.video.backend === "comfyui" && <div className="mt-4">{templateSlots("video")}</div>}
      </Card>

      <Card title="5 · Caption timing" actions={saveBtn("align")}>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Method">
            <Select value={draft.align.backend} onChange={(v) => set("align", { backend: v as any })} options={[{ value: "script", label: "Script timing (no model)" }, { value: "faster_whisper", label: "faster-whisper alignment" }]} />
          </Field>
          {draft.align.backend === "faster_whisper" && (
            <>
              <Field label="Model folder" className="sm:col-span-2">
                <SlotInput value={draft.align.model_path} onChange={(v) => set("align", { model_path: v })} options={byFamily("faster_whisper")} />
              </Field>
              <Field label="Device">
                <Select value={draft.align.device} onChange={(v) => set("align", { device: v as any })} options={[{ value: "cpu", label: "CPU (recommended)" }, { value: "cuda", label: "GPU" }]} />
              </Field>
            </>
          )}
        </div>
      </Card>
    </div>
  );
}

function EnginesTab() {
  const b = useBackends();
  const toast = useToast();
  if (b.isLoading) return <Spinner />;
  if (b.error) return <ErrorCallout error={b.error} />;
  const d = b.data!;
  const Status = ({ ok }: { ok: boolean }) => <Badge tone={ok ? "success" : "neutral"}>{ok ? "running" : "not reachable"}</Badge>;
  return (
    <div className="space-y-5">
      <div className="flex gap-2">
        <button className="btn btn-sm" onClick={() => b.refetch()}><RefreshCw className="size-3.5" /> Refresh</button>
        <button
          className="btn btn-sm"
          onClick={async () => {
            try {
              const r = await api<{ notes: string[] }>("/worker/unload", { method: "POST" });
              toast.success("Unload requested", r.notes.join(" · "));
              b.refetch();
            } catch (e) {
              toast.error(e);
            }
          }}
        >
          <Zap className="size-3.5" /> Unload all models now
        </button>
      </div>
      <div className="grid gap-5 lg:grid-cols-3">
        <Card title={<span className="flex items-center gap-2"><Server className="size-4" /> Ollama</span>} actions={<Status ok={d.ollama?.reachable} />}>
          <div className="muted font-mono text-xs">{d.ollama?.url}</div>
          {d.ollama?.reachable ? (
            <>
              <div className="mt-2 text-sm">Version {d.ollama.version}</div>
              <div className="label mt-3">Installed</div>
              <ul className="space-y-0.5 text-xs">{(d.ollama.models ?? []).map((m: any) => <li key={m.name}>{m.name} · {m.size_gb} GB {m.quant && `· ${m.quant}`}</li>)}</ul>
              <div className="label mt-3">Loaded now</div>
              <ul className="text-xs">{(d.ollama.loaded ?? []).length === 0 ? <li className="muted">none</li> : d.ollama.loaded.map((m: any) => <li key={m.name}>{m.name} · {m.vram_gb} GB VRAM</li>)}</ul>
            </>
          ) : (
            <p className="muted mt-2 text-xs">Start the Ollama app (or `ollama serve`). Only needed for real script writing.</p>
          )}
        </Card>
        <Card title={<span className="flex items-center gap-2"><PlugZap className="size-4" /> ComfyUI</span>} actions={<Status ok={d.comfyui?.reachable} />}>
          <div className="muted font-mono text-xs">{d.comfyui?.url}</div>
          {d.comfyui?.reachable ? (
            <div className="mt-2 space-y-1 text-sm">
              <div>Version {d.comfyui.version ?? "?"}</div>
              <div className="text-xs">{d.comfyui.device} · {d.comfyui.vram_free_gb}/{d.comfyui.vram_total_gb} GB free</div>
              <div className="text-xs">ComfyUI-GGUF nodes: {d.comfyui.gguf_nodes ? <Badge tone="success">installed</Badge> : <Badge tone="warning">missing</Badge>}</div>
            </div>
          ) : (
            <p className="muted mt-2 text-xs">Start ComfyUI with <span className="kbd">--listen 127.0.0.1 --reserve-vram 0.8 --disable-smart-memory</span>, or enable “Managed ComfyUI” in Settings.</p>
          )}
        </Card>
        <Card title={<span className="flex items-center gap-2"><Server className="size-4" /> OpenAI-compatible</span>} actions={<Status ok={d.openai_compat?.reachable} />}>
          <div className="muted font-mono text-xs">{d.openai_compat?.url}</div>
          {d.openai_compat?.reachable ? <ul className="mt-2 text-xs">{d.openai_compat.models.map((m: string) => <li key={m}>{m}</li>)}</ul> : <p className="muted mt-2 text-xs">LM Studio server / llama.cpp server. Optional.</p>}
        </Card>
      </div>
      <Card title="Optional Python packages">
        <div className="flex flex-wrap gap-2">
          {Object.entries(d.packages ?? {}).map(([k, v]) => <Badge key={k} tone={v ? "success" : "neutral"}>{k}: {v ? "installed" : "not installed"}</Badge>)}
        </div>
        <p className="muted mt-2 text-xs">Install with <span className="kbd">pip install -r requirements-optional.txt</span> (Kokoro, Piper, faster-whisper).</p>
      </Card>
    </div>
  );
}

function RecommendedTab() {
  const r = useRecommendations();
  if (!r.data) return <Spinner />;
  const groups = ["llm", "tts", "image", "video", "captions"];
  const titles: Record<string, string> = { llm: "Script writer", tts: "Voice", image: "Keyframes", video: "AI motion", captions: "Caption alignment" };
  return (
    <div className="space-y-5">
      <Notice>
        Recommended for {r.data.hardware.gpu_name} ({r.data.hardware.vram_total_gb} GB VRAM, {r.data.hardware.ram_total_gb} GB RAM). Nothing downloads automatically —
        use the <Link className="underline" to="/downloads">Downloads</Link> page to approve each file, or install models yourself.
      </Notice>
      {groups.map((g) => (
        <Card key={g} title={titles[g]}>
          <div className="grid gap-3 md:grid-cols-2">
            {r.data.entries.filter((e) => e.stage === g).map((e) => (
              <div key={e.id} className={cx("rounded-xl border p-3 text-sm", e.recommended ? "border-violet-400/60" : "border-zinc-200 dark:border-zinc-800")}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{e.title}</span>
                  {e.recommended && <Badge tone="accent">recommended</Badge>}
                  {e.installed && <Badge tone="success">found</Badge>}
                  <Badge tone={e.fit === "ok" ? "success" : e.fit === "offload" ? "warning" : "danger"}>{e.fit === "ok" ? "fits" : e.fit === "offload" ? "offload" : "too large"}</Badge>
                </div>
                <p className="muted mt-1 text-xs">{e.description}</p>
                <div className="muted mt-1 text-[11px]">
                  {e.size_bytes ? bytes(e.size_bytes) : "size on inspection"} · {e.license} · {e.tier}
                </div>
                <Link to={`/downloads?entry=${e.id}`} className="btn btn-sm mt-2">Download…</Link>
              </div>
            ))}
          </div>
        </Card>
      ))}
    </div>
  );
}

export default function Models() {
  const [search, setSearch] = useSearchParams();
  const tab = (search.get("tab") as "detected" | "stages" | "engines" | "recommended") ?? "detected";
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Models</h1>
        <p className="muted text-sm">Find the models already on your computer, pick one per stage, and check the engines.</p>
      </div>
      <Tabs
        value={tab}
        onChange={(v) => setSearch({ tab: v })}
        items={[
          { id: "detected", label: "Detected models" },
          { id: "stages", label: "Stage assignment" },
          { id: "engines", label: "Engines" },
          { id: "recommended", label: "Recommended for 6 GB" },
        ]}
      />
      {tab === "detected" && <DetectedTab />}
      {tab === "stages" && <StagesTab />}
      {tab === "engines" && <EnginesTab />}
      {tab === "recommended" && <RecommendedTab />}
    </div>
  );
}
