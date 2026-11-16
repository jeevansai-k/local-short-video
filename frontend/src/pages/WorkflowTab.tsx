import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Bookmark, CircleCheck, FlaskConical, RefreshCw, Save, Trash2, Undo2, Wand2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import { useSanitizerReport, useSettings, useWorkflow } from "../api/hooks";
import type { LlmTestResult, ModelMapKey, Workflow, WorkflowOption, WorkflowStage } from "../api/types";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { ModelPicker, type PickerOption } from "../components/ModelPicker";
import { Badge, Card, Spinner, Tabs } from "../components/ui";
import type { Tone } from "../lib/format";

const NONE = "none";
const NONE_LABEL: Partial<Record<ModelMapKey, string>> = {
  motion_model: "None — Ken Burns pan/zoom rendered by FFmpeg (0 GB VRAM)",
  caption_model: "None — word timing from the voice engine / script (0 GB VRAM)",
};
const STAGE_HELP: Record<ModelMapKey, string> = {
  script_model: "Writes the scene-by-scene script as JSON. Ollama tags and the models your LM Studio / llama.cpp server lists are selectable (a GGUF file on disk is not — load it in the server and pick it from the server list). Weights + KV cache (grows with context) must fit in free VRAM or the layers spill to system RAM.",
  voice_model: "Text-to-speech. Kokoro v1.0 (ONNX, 24 kHz, ~0.3 GB) and Piper voices (ONNX, 22.05 kHz) run on the CPU by default, so they use no VRAM. Output is resampled to 48 kHz at assembly.",
  keyframes_model: "One still image per scene through ComfyUI. FLUX.1 schnell GGUF (4 steps, CFG 1.0), SDXL / SDXL-Lightning checkpoints (4–25 steps, CFG 1–7) and SD 1.5 (20 steps, CFG 7) have built-in workflows. VAE and text encoders are picked automatically from your registry.",
  motion_model: "Optional image-to-video for selected scenes. Wan 2.2 TI2V 5B (GGUF Q4_K_M recommended on 6 GB; frame counts 4k+1, sizes in multiples of 32). Scenes without AI motion always use Ken Burns.",
  caption_model: "Forced alignment of the script words to the narration audio with faster-whisper (CTranslate2): beam size, VAD and compute type are set in Stage parameters. None = use the timing the voice engine reports.",
};

const riskTone = (r: string): Tone => (r === "safe" ? "success" : r === "tight" ? "warning" : r === "high" ? "danger" : "neutral");

function toPickerOption(o: WorkflowOption): PickerOption {
  const badges: PickerOption["badges"] = [];
  if (o.live_server || o.provider === "LM Studio" || o.provider === "Ollama") {
    badges.push(o.loaded ? { text: "Loaded", tone: "success", title: "Currently loaded in memory" } : { text: "Ready", tone: "neutral", title: "Installed and ready; loads on first use" });
  } else {
    badges.push({ text: "Ready", tone: "neutral", title: "File found on this computer" });
  }
  if (o.risk_label) badges.push({ text: o.risk_label, tone: riskTone(o.risk) });
  const fmt = o.live_server ? `served by ${o.provider}` : o.format;
  const sub = [[fmt, o.quant].filter(Boolean).join(" · "), o.size_gb ? `${o.size_gb} GB on disk` : "", o.live_server ? "" : o.family].filter(Boolean).join(" · ");
  return { id: o.id, name: o.name, group: o.provider, sub, badges, disabled: !o.compatible, reason: o.errors[0], search: `${o.family} ${o.format} ${o.quant}` };
}

function ScriptTools({ stage, value, onApplied }: { stage: WorkflowStage; value: string; onApplied: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [test, setTest] = useState<LlmTestResult | "running" | null>(null);
  const [busy, setBusy] = useState<"refresh" | "all" | null>(null);
  const [saved, setSaved] = useState(false);
  const live = value.startsWith("openai:") || value.startsWith("ollama:");
  const refresh = async () => {
    setBusy("refresh");
    try {
      await api("/models/scan", { body: {} }).catch(() => undefined); // registered local folders
      await Promise.all([qc.invalidateQueries({ queryKey: ["workflow"] }), qc.invalidateQueries({ queryKey: ["llm-models"] }), qc.invalidateQueries({ queryKey: ["models"] })]);
      toast.success("Models refreshed", "LM Studio, Ollama and your model folders were checked just now.");
    } finally {
      setBusy(null);
    }
  };
  const runTest = async () => {
    setTest("running");
    try {
      setTest(await api<LlmTestResult>("/llm/test", { body: { model_id: value } }));
    } catch (e) {
      setTest(null);
      toast.error(e);
    }
  };
  const useAll = async () => {
    setBusy("all");
    try {
      const r = await api<{ name: string; places_updated: number }>("/llm/use-for-all", { body: { model_id: value } });
      setSaved(true);
      setTimeout(() => setSaved(false), 4000);
      toast.success("Saved & Active", `${r.name} is now the text model for every project (${stage.label}).`);
      onApplied();
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className="btn btn-sm" onClick={refresh} disabled={busy === "refresh"}>
          {busy === "refresh" ? <Spinner /> : <RefreshCw className="size-3.5" />} Refresh Models
        </button>
        <button type="button" className="btn btn-sm" onClick={runTest} disabled={!live || test === "running"} title={live ? "Sends a 1-token request; 200 OK proves the model can load" : "Pick a model from LM Studio or Ollama to test it"}>
          {test === "running" ? <Spinner /> : <FlaskConical className="size-3.5" />} Test Model
        </button>
        <button type="button" className={saved ? "btn btn-sm btn-primary" : "btn btn-sm"} onClick={useAll} disabled={!live || busy === "all"} title="Make this the one text model for every project and clear older overrides">
          {busy === "all" ? <Spinner /> : saved ? <CircleCheck className="size-3.5" /> : <Wand2 className="size-3.5" />} {saved ? "Saved & Active" : "Use for All Text Stages"}
        </button>
      </div>
      {test && test !== "running" && (
        <div role="status" aria-live="polite" className={test.ok ? "text-xs text-emerald-700 dark:text-emerald-300" : "text-xs text-rose-600 dark:text-rose-400"}>
          {test.ok ? (
            <>✓ <b>200 OK</b> — {test.model} answered in {test.latency_ms} ms. It loads and runs on this PC.</>
          ) : (
            <>✗ <b>{test.status || "No answer"}</b> — {test.error}
              {test.load_failure && <> This model cannot be loaded on this PC; choose a smaller one.</>}</>
          )}
        </div>
      )}
    </div>
  );
}

function StageRow({ stage, value, onChange, onApplied }: { stage: WorkflowStage; value: string; onChange: (v: string) => void; onApplied: () => void }) {
  const selected = stage.options.find((o) => o.id === value);
  const missing = !!value && value !== NONE && !selected;
  const id = `wf-${stage.key}`;
  const options = stage.options.map(toPickerOption);
  const extras = stage.optional ? [{ id: NONE, label: NONE_LABEL[stage.key] ?? "None" }] : [];
  return (
    <div className="grid gap-2 border-b border-zinc-200 py-4 last:border-0 dark:border-zinc-800 lg:grid-cols-[230px_1fr]">
      <div>
        <label htmlFor={id} className="label">{stage.label}</label>
        <p className="muted text-xs">{STAGE_HELP[stage.key]}</p>
      </div>
      <div className="space-y-1.5">
        <div id={id}>
          <ModelPicker value={value} onChange={onChange} options={options} extras={extras} ariaLabel={stage.label} unsetLabel="— not assigned: use the Stage parameters tab —" />
        </div>
        {stage.options.length === 0 && (
          <p className="text-xs text-amber-700 dark:text-amber-300">
            No {stage.label.toLowerCase()} models found. Start LM Studio / Ollama, add a model folder or download one in Downloads, then press Refresh.
          </p>
        )}
        {selected && <div className="muted text-xs">{selected.live_server ? `Reported by your local ${selected.provider} server` : selected.path}</div>}
        {selected?.warnings.slice(0, 3).map((w, i) => <div key={i} className="text-xs text-amber-700 dark:text-amber-300">{w}</div>)}
        {selected && selected.risk === "high" && (
          <div className="text-xs text-rose-600 dark:text-rose-400">High out-of-memory risk on this PC: loading it may crash the server. Test it first or pick a smaller model.</div>
        )}
        {missing && <div className="text-xs text-rose-600 dark:text-rose-400">This model is no longer available. Refresh the list or choose another.</div>}
        {stage.problem && !missing && <div className="text-xs text-rose-600 dark:text-rose-400">{stage.problem}</div>}
        {stage.source === "project" && <div className="muted text-xs">Set by this project's override.</div>}
        {stage.key === "script_model" && <ScriptTools stage={stage} value={value} onApplied={onApplied} />}
      </div>
    </div>
  );
}

function SanitizerNotice() {
  const rep = useSanitizerReport();
  const qc = useQueryClient();
  const recent = (rep.data?.report ?? []).filter((r) => Date.now() / 1000 - r.at < 14 * 86400);
  if (recent.length === 0) return null;
  return (
    <Notice tone="warning" title="Stale model settings were fixed automatically">
      <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs">
        {recent.slice(0, 5).map((r, i) => (
          <li key={i}>
            <b>{r.scope}</b> · {r.field}: <span className="font-mono">{r.from}</span> → <span className="font-mono">{r.to}</span> — {r.reason}
          </li>
        ))}
      </ul>
      <button className="btn btn-sm mt-2" onClick={async () => { await api("/llm/sanitizer-report", { method: "DELETE" }); qc.invalidateQueries({ queryKey: ["sanitizer-report"] }); }}>
        <X className="size-3.5" /> Dismiss
      </button>
    </Notice>
  );
}

function Presets({ wf }: { wf: Workflow }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [withParams, setWithParams] = useState(true);
  const [scope, setScope] = useState<"global" | "project">("global");
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["workflow"] });
    qc.invalidateQueries({ queryKey: ["stages"] });
    qc.invalidateQueries({ queryKey: ["voices"] });
  };
  const entries = Object.entries(wf.presets);
  return (
    <Card title={<span className="flex items-center gap-2"><Bookmark className="size-4" /> Saved workflow presets</span>} subtitle="A preset stores the five model bindings (and optionally the stage parameters: steps, CFG, sampler, context, beam size…). Load one to switch the whole multi-model plan at once.">
      {entries.length === 0 ? (
        <p className="muted text-sm">No presets yet. Assign models above, save the workflow, then name a preset below.</p>
      ) : (
        <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
          {entries.map(([n, p]) => (
            <li key={n} className="flex flex-wrap items-center gap-2 py-2.5 text-sm">
              <div className="min-w-0 flex-1">
                <div className="font-medium">{n}</div>
                <div className="muted truncate text-xs">
                  {Object.keys(p.model_map).length} stage models{Object.keys(p.stage_models).length ? " + stage parameters" : ""}
                  {p.description ? ` · ${p.description}` : ""}
                </div>
              </div>
              <button
                className="btn btn-sm"
                onClick={async () => {
                  try {
                    await api(`/models/workflow/presets/${encodeURIComponent(n)}/apply`, { body: { scope, project: wf.project } });
                    toast.success(`Loaded “${n}”`, scope === "project" ? `For project ${wf.project}` : "For all projects");
                    refresh();
                  } catch (e) {
                    toast.error(e);
                  }
                }}
              >
                <ArrowRight className="size-3.5" /> Load
              </button>
              <button
                className="btn btn-ghost btn-sm"
                aria-label={`Delete preset ${n}`}
                onClick={async () => {
                  try {
                    await api(`/models/workflow/presets/${encodeURIComponent(n)}`, { method: "DELETE" });
                    refresh();
                  } catch (e) {
                    toast.error(e);
                  }
                }}
              >
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {wf.project && (
        <div className="mt-3 flex items-center gap-2 text-xs">
          <span className="muted">Load into:</span>
          <Tabs value={scope} onChange={setScope} items={[{ id: "global", label: "All projects" }, { id: "project", label: `Project ${wf.project}` }]} />
        </div>
      )}
      <form
        className="mt-4 grid gap-2 border-t border-zinc-200 pt-4 dark:border-zinc-800 sm:grid-cols-[1fr_1.5fr_auto]"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            await api("/models/workflow/presets", { body: { name, description: desc, project: wf.project, include_stage_params: withParams } });
            toast.success(`Saved preset “${name}”`);
            setName("");
            setDesc("");
            refresh();
          } catch (err) {
            toast.error(err);
          }
        }}
      >
        <input className="input" placeholder="Preset name, e.g. Draft 6 GB" value={name} onChange={(e) => setName(e.target.value)} aria-label="Preset name" maxLength={60} />
        <input className="input" placeholder="Description (optional)" value={desc} onChange={(e) => setDesc(e.target.value)} aria-label="Preset description" />
        <button className="btn btn-primary" disabled={!name.trim()}><Save className="size-4" /> Save current</button>
        <label className="flex items-center gap-2 text-xs sm:col-span-3">
          <input type="checkbox" checked={withParams} onChange={(e) => setWithParams(e.target.checked)} /> Include stage parameters (steps, CFG, sampler, context, beam size…)
        </label>
      </form>
    </Card>
  );
}

export default function WorkflowTab() {
  const wf = useWorkflow();
  const settings = useSettings();
  const toast = useToast();
  const qc = useQueryClient();
  const [scope, setScope] = useState<"global" | "project">("global");
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saveErr, setSaveErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const source = useMemo(() => {
    if (!wf.data) return {};
    const m = scope === "project" ? { ...wf.data.global_map, ...wf.data.project_map } : wf.data.global_map;
    return Object.fromEntries(Object.entries(m).map(([k, v]) => [k, v ?? ""]));
  }, [wf.data, scope]);
  useEffect(() => setDraft(source as Record<string, string>), [source]);

  if (wf.isLoading) return <Spinner />;
  if (wf.error) return <ErrorCallout error={wf.error} />;
  const data = wf.data!;
  const dirty = Object.keys({ ...draft, ...source }).some((k) => (draft[k] ?? "") !== ((source as Record<string, string>)[k] ?? ""));

  const save = async () => {
    setBusy(true);
    setSaveErr(null);
    try {
      await api<Workflow>("/models/workflow", {
        method: "PUT",
        body: { model_map: Object.fromEntries(data.stages.map((s) => [s.key, draft[s.key] || null])), scope, project: data.project },
      });
      toast.success("Workflow models saved", scope === "project" ? `Project ${data.project}` : "All projects");
      qc.invalidateQueries({ queryKey: ["workflow"] });
      qc.invalidateQueries({ queryKey: ["stages"] });
      qc.invalidateQueries({ queryKey: ["voices"] });
    } catch (e) {
      setSaveErr(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <SanitizerNotice />
      <Notice title="One model per stage, loaded one at a time">
        Stages run in order — script → voice → keyframes → AI motion → captions → FFmpeg assembly. Before each heavy stage ReelForge unloads the previous engine
        (Ollama <span className="kbd">keep_alive 0</span>, ComfyUI <span className="kbd">/free</span>, in-process models are released), checks free VRAM against the
        model's estimate (ok / offload to RAM / blocked) and loads only that stage's model. Video encoding then uses NVENC when enough VRAM is free, otherwise the CPU encoder.
      </Notice>
      <div className="flex flex-wrap items-center gap-3">
        <Tabs value={scope} onChange={setScope} items={[{ id: "global", label: "All projects" }, { id: "project", label: `Only project: ${data.project ?? "— (select one)"}` }]} />
        <span className="muted text-xs">Precedence: this run &gt; project &gt; all projects.</span>
      </div>
      <Card
        title="Workflow models"
        subtitle={settings.data ? `Detected on this computer: ${data.stages.reduce((n, s) => n + s.options.length, 0)} usable-by-kind models${data.ollama_reachable ? " (incl. live Ollama tags)" : " · Ollama is not running, so only scanned models are listed"}` : undefined}
        actions={
          <>
            <button className="btn btn-sm" disabled={!dirty || busy} onClick={() => { setDraft(source as Record<string, string>); setSaveErr(null); }}><Undo2 className="size-3.5" /> Reset</button>
            <button className="btn btn-primary btn-sm" disabled={!dirty || busy || (scope === "project" && !data.project)} onClick={save}>
              {busy ? <Spinner /> : <Save className="size-3.5" />} Save workflow
            </button>
          </>
        }
      >
        {data.stages.map((s) => (
          <StageRow key={s.key} stage={s} value={draft[s.key] ?? ""} onChange={(v) => setDraft({ ...draft, [s.key]: v })} onApplied={() => qc.invalidateQueries({ queryKey: ["workflow"] })} />
        ))}
        {saveErr ? <div className="mt-3"><ErrorCallout error={saveErr} /></div> : null}
      </Card>
      <Card title="What the next run will use" subtitle="The saved bindings resolved against your model registry (re-checked every time a job starts).">
        {data.resolved.ok ? (
          (data.resolved.bindings?.length ?? 0) === 0 ? (
            <p className="muted text-sm">No stage has a model assigned here; stages use the values in the Stage parameters tab.</p>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {data.resolved.bindings!.map((b) => (
                <li key={b.key} className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent">{b.stage}</Badge>
                  <span className="font-medium">{b.name}</span>
                  <span className="muted text-xs">via {b.backend}</span>
                </li>
              ))}
            </ul>
          )
        ) : (
          <Notice tone="warning" title="This workflow cannot run yet">
            {data.resolved.error}
            {data.resolved.advice?.length ? <ul className="mt-1 list-disc pl-4">{data.resolved.advice.map((a) => <li key={a}>{a}</li>)}</ul> : null}
          </Notice>
        )}
        {data.resolved.warnings?.map((w, i) => <div key={i} className="mt-1 text-xs text-amber-700 dark:text-amber-300">{w}</div>)}
      </Card>
      <Presets wf={data} />
    </div>
  );
}
