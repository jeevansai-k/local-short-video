import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown, ArrowUp, CircleCheck, Clapperboard, Loader2, Pencil, Plus, Save, Sparkles, Trash2, Wand2,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import { useProject, useProjects, useStory, useSystemInfo, useTemplatesForBrief } from "../api/hooks";
import type { Brief, CameraMove, Scene, Script, StoryDetail } from "../api/types";
import { BriefForm } from "../components/BriefForm";
import { DeleteStoryButton } from "../components/DeleteStory";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { useHeavyAction } from "../components/HeavyConfirm";
import { Badge, Card, EmptyState, Field, ProgressBar, Select, Spinner, StatusBadge, Toggle, cx } from "../components/ui";
import { duration, pct, wordCount } from "../lib/format";

const WPS = 2.4;

function emptyScene(i: number): Scene {
  return {
    id: `s${String(i).padStart(2, "0")}`, narration: "", caption_text: null, on_screen_text: null, image_prompt: "",
    negative_prompt: null, motion_prompt: "", camera_move: "zoom_in", use_ai_motion: false, duration_hint_s: null, seed: null,
  };
}

function scriptFromText(brief: Brief): Script {
  const sentences = brief.idea.replace(/\s+/g, " ").match(/[^.!?]+[.!?]+["']?|[^.!?]+$/g) ?? [brief.idea];
  const n = Math.max(3, Math.min(16, Math.round(brief.target_duration_s / 5)));
  const per = Math.max(1, Math.ceil(sentences.length / n));
  const scenes: Scene[] = [];
  for (let i = 0; i < sentences.length; i += per) {
    const text = sentences.slice(i, i + per).join(" ").trim();
    scenes.push({ ...emptyScene(scenes.length + 1), narration: text, image_prompt: `${text.slice(0, 180)}, ${brief.visual_style}`.replace(/, $/, "") });
  }
  return {
    title: brief.title || brief.idea.split(" ").slice(0, 6).join(" "), hook: scenes[0]?.narration ?? "", language: brief.language,
    visual_bible: "", scenes, publish: { title: brief.title, description: "", hashtags: [], thumbnail_text: "", thumbnail_scene: null },
    generated_by: { backend: "manual" }, edited_by_user: true,
  };
}

function SceneEditor({ scene, index, count, moves, onChange, onMove, onDelete }: {
  scene: Scene; index: number; count: number; moves: CameraMove[]; onChange: (s: Scene) => void; onMove: (d: -1 | 1) => void; onDelete: () => void;
}) {
  const words = wordCount(scene.narration);
  const set = (patch: Partial<Scene>) => onChange({ ...scene, ...patch });
  return (
    <div className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
      <div className="mb-2 flex items-center gap-2">
        <span className="grid size-7 place-items-center rounded-lg bg-violet-600/10 text-xs font-bold text-violet-700 dark:text-violet-300">{index + 1}</span>
        <span className="muted text-xs">
          {words} words · ~{(words / WPS).toFixed(1)}s
        </span>
        <div className="ml-auto flex gap-1">
          <button className="btn btn-ghost btn-sm" disabled={index === 0} onClick={() => onMove(-1)} aria-label="Move up"><ArrowUp className="size-3.5" /></button>
          <button className="btn btn-ghost btn-sm" disabled={index === count - 1} onClick={() => onMove(1)} aria-label="Move down"><ArrowDown className="size-3.5" /></button>
          <button className="btn btn-ghost btn-sm text-rose-600" disabled={count <= 1} onClick={onDelete} aria-label="Delete scene"><Trash2 className="size-3.5" /></button>
        </div>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <Field label="Narration (spoken)">
          <textarea className="input" rows={3} value={scene.narration} onChange={(e) => set({ narration: e.target.value })} />
        </Field>
        <Field label="Image prompt (what the keyframe shows)">
          <textarea className="input" rows={3} value={scene.image_prompt} onChange={(e) => set({ image_prompt: e.target.value })} />
        </Field>
        <Field label="Motion prompt (for AI motion)">
          <input className="input" value={scene.motion_prompt} onChange={(e) => set({ motion_prompt: e.target.value })} placeholder="slow push-in, fog drifting" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Camera move">
            <Select value={scene.camera_move} onChange={(v) => set({ camera_move: v as CameraMove })} options={moves.map((m) => ({ value: m, label: m.replace("_", " ") }))} />
          </Field>
          <Field label="On-screen text">
            <input className="input" value={scene.on_screen_text ?? ""} onChange={(e) => set({ on_screen_text: e.target.value || null })} />
          </Field>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <Toggle checked={scene.use_ai_motion} onChange={(v) => set({ use_ai_motion: v })} label="AI motion" hint="Used when the brief's motion is 'AI for selected scenes'." />
        <Toggle checked={scene.caption_text !== null} onChange={(v) => set({ caption_text: v ? scene.narration : null })} label="Different caption text" />
      </div>
      {scene.caption_text !== null && (
        <Field label="Caption text (shown instead of the narration)" className="mt-2">
          <textarea className="input" rows={2} value={scene.caption_text} onChange={(e) => set({ caption_text: e.target.value })} />
        </Field>
      )}
    </div>
  );
}

function ScriptEditor({ detail, project, story }: { detail: StoryDetail; project: string; story: string }) {
  const info = useSystemInfo();
  const toast = useToast();
  const heavy = useHeavyAction();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [draft, setDraft] = useState<Script>(detail.script!);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (!dirty) setDraft(detail.script!);
  }, [detail.script, dirty]);
  const update = (s: Script) => {
    setDraft(s);
    setDirty(true);
  };
  const totalWords = useMemo(() => draft.scenes.reduce((a, s) => a + wordCount(s.narration), 0), [draft.scenes]);
  const userScript = detail.state.approvals.script?.by === "user_script";
  const approved = !!detail.state.approvals.script?.approved && ["approved", "skipped"].includes(detail.state.stages.script_review?.status ?? "");
  const save = async () => {
    setSaving(true);
    try {
      await api(`/projects/${project}/stories/${story}/script`, { method: "PUT", body: { script: draft, renumber: true } });
      setDirty(false);
      await qc.invalidateQueries({ queryKey: ["story", project, story] });
      toast.success("Script saved");
      return true;
    } catch (e) {
      toast.error(e);
      return false;
    } finally {
      setSaving(false);
    }
  };
  const approveAndRun = async () => {
    if (dirty && !(await save())) return;
    await heavy.run(
      (confirm) => api(`/projects/${project}/stories/${story}/approve`, { body: { gate: "script", continue: true, confirm_heavy: confirm } }),
      () => {
        qc.invalidateQueries();
        nav(`/pipeline/${project}/${story}`);
      },
    );
  };
  const moves = info.data?.camera_moves ?? ["zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "static"];
  const target = detail.brief.target_duration_s;
  const est = totalWords / WPS + draft.scenes.length * detail.brief.scene_gap_s;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {userScript ? <Badge tone="success"><CircleCheck className="size-3" /> Your script · AI writing & approval skipped</Badge>
          : approved ? <Badge tone="success"><CircleCheck className="size-3" /> Approved</Badge> : <Badge tone="accent">Waiting for your approval</Badge>}
        {dirty && <Badge tone="warning">Unsaved changes</Badge>}
        <span className={cx("muted text-xs", Math.abs(est - target) / target > 0.25 && "text-amber-600 dark:text-amber-400")}>
          {draft.scenes.length} scenes · {totalWords} words · ≈{duration(est)} spoken (target {target}s)
        </span>
        <div className="ml-auto flex flex-wrap gap-2">
          <button className="btn" disabled={!dirty || saving} onClick={save}>
            {saving ? <Spinner /> : <Save className="size-4" />} Save
          </button>
          <button className="btn btn-primary" onClick={approveAndRun}>
            <Clapperboard className="size-4" /> {approved ? "Save & produce video" : "Approve & produce video"}
          </button>
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title">
          <input className="input" value={draft.title} onChange={(e) => update({ ...draft, title: e.target.value })} />
        </Field>
        <Field label="Hook (first line)">
          <input className="input" value={draft.hook} onChange={(e) => update({ ...draft, hook: e.target.value })} />
        </Field>
      </div>
      <Field label="Visual bible" hint="Recurring characters / places, reused in image prompts for consistency.">
        <textarea className="input" rows={2} value={draft.visual_bible} onChange={(e) => update({ ...draft, visual_bible: e.target.value })} />
      </Field>
      <div className="space-y-3">
        {draft.scenes.map((s, i) => (
          <SceneEditor
            key={`${i}-${draft.scenes.length}`}
            scene={s}
            index={i}
            count={draft.scenes.length}
            moves={moves}
            onChange={(ns) => update({ ...draft, scenes: draft.scenes.map((x, j) => (j === i ? ns : x)) })}
            onMove={(d) => {
              const arr = [...draft.scenes];
              const [it] = arr.splice(i, 1);
              arr.splice(i + d, 0, it);
              update({ ...draft, scenes: arr });
            }}
            onDelete={() => update({ ...draft, scenes: draft.scenes.filter((_, j) => j !== i) })}
          />
        ))}
        <button className="btn w-full border-dashed" onClick={() => update({ ...draft, scenes: [...draft.scenes, { ...emptyScene(draft.scenes.length + 1), narration: "New scene.", image_prompt: "describe the image" }] })}>
          <Plus className="size-4" /> Add scene
        </button>
      </div>
      <Card title="Publishing text" subtitle="Exported with the video (title, description, hashtags).">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Post title">
            <input className="input" value={draft.publish.title} onChange={(e) => update({ ...draft, publish: { ...draft.publish, title: e.target.value } })} />
          </Field>
          <Field label="Thumbnail text">
            <input className="input" value={draft.publish.thumbnail_text} onChange={(e) => update({ ...draft, publish: { ...draft.publish, thumbnail_text: e.target.value } })} />
          </Field>
          <Field label="Description" className="sm:col-span-2">
            <textarea className="input" rows={2} value={draft.publish.description} onChange={(e) => update({ ...draft, publish: { ...draft.publish, description: e.target.value } })} />
          </Field>
          <Field label="Hashtags" hint="Separate with spaces or commas.">
            <input
              className="input"
              value={draft.publish.hashtags.join(" ")}
              onChange={(e) => update({ ...draft, publish: { ...draft.publish, hashtags: e.target.value.split(/[\s,]+/).filter(Boolean) } })}
            />
          </Field>
          <Field label="Thumbnail scene">
            <Select
              value={draft.publish.thumbnail_scene ?? ""}
              onChange={(v) => update({ ...draft, publish: { ...draft.publish, thumbnail_scene: v || null } })}
              options={[{ value: "", label: "Scene 1 (default)" }, ...draft.scenes.map((s, i) => ({ value: s.id, label: `Scene ${i + 1}` }))]}
            />
          </Field>
        </div>
      </Card>
    </div>
  );
}

function JobBanner({ detail, project, story }: { detail: StoryDetail; project: string; story: string }) {
  const j = detail.job;
  if (!j || !["queued", "running", "cancelling", "paused", "blocked", "failed", "interrupted"].includes(j.status)) return null;
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge status={j.status} />
        <span className="text-sm">{j.message}</span>
        <Link to={`/pipeline/${project}/${story}`} className="btn btn-sm ml-auto">
          Open pipeline
        </Link>
      </div>
      {["queued", "running", "cancelling"].includes(j.status) && <ProgressBar className="mt-3" value={j.overall_progress} striped label={`Progress ${pct(j.overall_progress)}`} />}
      {j.status === "failed" && j.error && <ErrorCallout className="mt-3" error={j.error} title="The last run failed" />}
    </Card>
  );
}

function NewStory() {
  const [search] = useSearchParams();
  const projects = useProjects();
  const [project, setProject] = useState<string | null>(search.get("project"));
  const slug = project ?? projects.data?.active ?? projects.data?.projects[0]?.slug ?? null;
  const proj = useProject(slug);
  const templates = useTemplatesForBrief(slug);
  const [draft, setDraft] = useState<Partial<Brief>>({ idea: "", input_mode: "idea" });
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const heavy = useHeavyAction();
  const qc = useQueryClient();
  const nav = useNavigate();
  useEffect(() => {
    if (proj.data) setDraft((d) => ({ ...proj.data!.config.defaults, idea: d.idea ?? "", input_mode: d.input_mode ?? "idea", title: d.title ?? "" }));
  }, [proj.data]);
  if (projects.data && projects.data.projects.length === 0)
    return <EmptyState title="Create a project first" action={<Link className="btn btn-primary" to="/projects?new=1">New project</Link>}>Stories live inside a story-type project folder.</EmptyState>;
  const create = async (generate: boolean) => {
    if (!slug) return;
    setBusy(true);
    try {
      const d = await api<StoryDetail>(`/projects/${slug}/stories`, { body: draft });
      await qc.invalidateQueries();
      const sid = d.summary.id;
      if (generate && draft.input_mode === "full_script") {
        // fast track: the script is already split, script + approval are skipped -> straight to the voiceover
        // navigate only once the job really is queued (the confirmation dialog may still be waiting for the user)
        await heavy.run(
          (confirm) => api(`/projects/${slug}/stories/${sid}/run`, { body: { from_stage: "voiceover", confirm_heavy: confirm } }),
          () => nav(`/pipeline/${slug}/${sid}`),
        );
        return;
      }
      if (generate) {
        await heavy.run((confirm) => api(`/projects/${slug}/stories/${sid}/generate-script`, { body: { confirm_heavy: confirm } }));
      }
      nav(`/studio/${slug}/${sid}`);
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">New story</h1>
          <p className="muted text-sm">Describe the story. Defaults come from the project and can be changed per story.</p>
        </div>
        <div className="flex items-center gap-2">
          <Select
            ariaLabel="Project"
            value={slug ?? ""}
            onChange={(v) => setProject(v)}
            options={(projects.data?.projects ?? []).map((p) => ({ value: p.slug, label: `Project: ${p.name}` }))}
          />
          {templates.data && templates.data.length > 0 && (
            <Select
              ariaLabel="Load template"
              value=""
              onChange={(v) => {
                const t = templates.data!.find((x) => x.name === v);
                if (t) setDraft({ ...draft, ...t.brief });
              }}
              options={[{ value: "", label: "Load brief template…" }, ...templates.data.map((t) => ({ value: t.name, label: t.name }))]}
            />
          )}
        </div>
      </div>
      <Card>
        <BriefForm value={draft} onChange={(p) => setDraft({ ...draft, ...p })} project={slug} />
      </Card>
      <div className="flex flex-wrap justify-end gap-2">
        <button className="btn" disabled={busy || (draft.idea ?? "").trim().length < 3} onClick={() => create(false)}>
          <Save className="size-4" /> Save brief only
        </button>
        <button className="btn btn-primary" disabled={busy || (draft.idea ?? "").trim().length < 3} onClick={() => create(true)}>
          {busy ? <Spinner /> : draft.input_mode === "full_script" ? <Clapperboard className="size-4" /> : <Wand2 className="size-4" />}{" "}
          {draft.input_mode === "full_script" ? "Create & produce video" : "Create & write script"}
        </button>
      </div>
    </div>
  );
}

export default function StoryStudio() {
  const { project, story } = useParams();
  const [search] = useSearchParams();
  const detail = useStory(project, story);
  const toast = useToast();
  const heavy = useHeavyAction();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [brief, setBrief] = useState<Partial<Brief> | null>(null);
  const [briefOpen, setBriefOpen] = useState(false);
  useEffect(() => {
    if (detail.data) setBrief(detail.data.brief);
  }, [detail.data?.brief.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!project || !story || search.get("new")) return <NewStory />;
  if (detail.isLoading) return <Spinner />;
  if (detail.error) return <ErrorCallout error={detail.error} />;
  const d = detail.data!;
  const job = d.job;
  const busy = !!job && ["queued", "running", "cancelling"].includes(job.status);
  const generating = busy && (job?.current_stage === "script" || job?.current_stage === "brief" || !job?.current_stage);
  const generate = (overwrite: boolean) =>
    heavy.run(
      (confirm) => api(`/projects/${project}/stories/${story}/generate-script`, { body: { confirm_heavy: confirm, overwrite } }),
      () => qc.invalidateQueries({ queryKey: ["story", project, story] }),
    );
  const applyTextAsScript = () =>
    heavy.run(
      (confirm) => api(`/projects/${project}/stories/${story}/use-text-as-script`, { body: { run: true, confirm_heavy: confirm } }),
      () => {
        qc.invalidateQueries();
        navigate(`/pipeline/${project}/${story}`);
      },
    );
  const saveBrief = async () => {
    try {
      await api(`/projects/${project}/stories/${story}/brief`, { method: "PUT", body: brief });
      await qc.invalidateQueries({ queryKey: ["story", project, story] });
      toast.success("Brief saved");
    } catch (e) {
      toast.error(e);
    }
  };
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <div className="muted text-xs">
            <Link to={`/projects/${project}`} className="hover:underline">{project}</Link> / {story}
          </div>
          <h1 className="truncate text-2xl font-bold tracking-tight">{d.script?.title || d.summary.title || "Untitled story"}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <StatusBadge status={d.summary.status} />
          <Link to={`/pipeline/${project}/${story}`} className="btn btn-sm">Pipeline</Link>
          {d.summary.has_final && <Link to={`/review/${project}/${story}`} className="btn btn-sm">Review</Link>}
          <DeleteStoryButton project={project} story={story} title={d.script?.title || d.summary.title} onDeleted={() => navigate(`/projects/${project}`)} />
        </div>
      </div>
      <JobBanner detail={d} project={project} story={story} />
      <Card
        title={<span className="flex items-center gap-2"><Pencil className="size-4" /> Story brief</span>}
        subtitle={<span className="line-clamp-1">{d.brief.idea}</span>}
        actions={
          <>
            <button
              className="btn btn-sm"
              onClick={async () => {
                const name = window.prompt("Template name (reusable brief for this project):", d.brief.story_type);
                if (!name) return;
                try {
                  await api(`/projects/${project}/brief-templates`, { body: { name, brief } });
                  toast.success("Brief template saved");
                } catch (e) {
                  toast.error(e);
                }
              }}
            >
              Save as template
            </button>
            {d.brief.input_mode !== "full_script" && (d.brief.idea ?? "").trim() && (
              <button
                className="btn btn-sm"
                disabled={busy}
                title="Skip the AI script writer and the script approval: your text is used word for word and production starts at the voiceover."
                onClick={() => {
                  if (d.script && !window.confirm("Replace the current script with your brief text, used word for word?")) return;
                  applyTextAsScript();
                }}
              >
                Use my text as the script (skip AI)
              </button>
            )}
            <button className="btn btn-sm" onClick={() => setBriefOpen(!briefOpen)}>{briefOpen ? "Hide" : "Edit brief"}</button>
          </>
        }
      >
        {briefOpen && brief ? (
          <div className="space-y-4">
            <BriefForm value={brief} onChange={(p) => setBrief({ ...brief, ...p })} project={project} />
            <button className="btn btn-primary" disabled={busy} onClick={saveBrief}>
              <Save className="size-4" /> Save brief
            </button>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2 text-xs">
            <Badge>{d.brief.story_type}</Badge>
            <Badge>{d.brief.language}</Badge>
            <Badge>{d.brief.target_duration_s}s</Badge>
            <Badge>{d.brief.aspect_ratio}</Badge>
            <Badge>{d.brief.motion_mode}</Badge>
            <Badge>{d.brief.quality_profile} profile</Badge>
            {d.brief.voice.voice_id && <Badge>voice {d.brief.voice.voice_id}</Badge>}
            {d.brief.music.enabled && <Badge>music</Badge>}
          </div>
        )}
      </Card>
      {d.brief_changed_since_script && d.script && (
        <Notice tone="warning" title="The brief changed after the script was written">
          Regenerate the script to apply the new brief, or keep editing the current script.
        </Notice>
      )}
      <Card
        title={<span className="flex items-center gap-2"><Sparkles className="size-4" /> Script & scene plan</span>}
        actions={
          d.script && (
            <button
              className="btn btn-sm"
              disabled={busy}
              onClick={() => {
                if (window.confirm("Replace the current script with a newly generated one? Your edits will be lost.")) generate(true);
              }}
            >
              <Wand2 className="size-3.5" /> Regenerate
            </button>
          )
        }
      >
        {generating ? (
          <div className="flex flex-col items-center gap-3 py-10">
            <Loader2 className="size-8 animate-spin text-violet-500" />
            <div className="text-sm font-medium">{job?.message || "Writing the script…"}</div>
            <ProgressBar className="max-w-md" value={job?.stage_progress ?? 0} striped />
          </div>
        ) : d.script ? (
          <ScriptEditor detail={d} project={project} story={story} />
        ) : (
          <EmptyState
            icon={<Sparkles className="size-8" />}
            title="No script yet"
            action={
              <div className="flex flex-wrap justify-center gap-2">
                <button className="btn btn-primary" disabled={busy} onClick={() => generate(false)}>
                  <Wand2 className="size-4" /> Write script with AI
                </button>
                <button
                  className="btn"
                  disabled={busy}
                  onClick={async () => {
                    try {
                      await api(`/projects/${project}/stories/${story}/script`, { method: "PUT", body: { script: scriptFromText(d.brief), renumber: true } });
                      qc.invalidateQueries({ queryKey: ["story", project, story] });
                    } catch (e) {
                      if (e instanceof ApiError) toast.error(e);
                    }
                  }}
                >
                  <Pencil className="size-4" /> Write it myself
                </button>
              </div>
            }
          >
            The writer creates narration, scene image prompts, camera moves and publishing text. You review everything before any video is produced.
          </EmptyState>
        )}
      </Card>
    </div>
  );
}
