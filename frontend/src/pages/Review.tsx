import { useQueryClient } from "@tanstack/react-query";
import { CircleCheck, Download, Image as ImageIcon, Mic, RefreshCw, Save, Upload, Video } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { DeleteStoryButton } from "../components/DeleteStory";
import { api, fileUrl } from "../api/client";
import { useRecent, useStory } from "../api/hooks";
import type { MediaFile, Scene, StoryDetail } from "../api/types";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { useHeavyAction } from "../components/HeavyConfirm";
import { Badge, Card, CopyButton, EmptyState, Field, ProgressBar, Spinner, StatusBadge, Toggle, cx } from "../components/ui";
import { StoryCard } from "./Dashboard";

function fileByName(d: StoryDetail, dir: string, name: string): MediaFile | undefined {
  return (d.files[dir] ?? []).find((f) => f.name === name);
}

function SceneReview({ d, scene, index, project, story, busy }: { d: StoryDetail; scene: Scene; index: number; project: string; story: string; busy: boolean }) {
  const toast = useToast();
  const heavy = useHeavyAction();
  const qc = useQueryClient();
  const [draft, setDraft] = useState(scene);
  useEffect(() => setDraft(scene), [scene]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(scene);
  const n = String(index + 1).padStart(2, "0");
  const img = fileByName(d, "images", `scene_${n}.png`);
  const clip = fileByName(d, "clips", `scene_${n}.mp4`);
  const wav = fileByName(d, "audio", `scene_${n}.wav`);
  const notes = d.state.stages.keyframes?.items?.[scene.id]?.notes ?? [];
  const save = async () => {
    try {
      await api(`/projects/${project}/stories/${story}/scenes/${scene.id}`, {
        method: "PATCH",
        body: {
          narration: draft.narration, caption_text: draft.caption_text, image_prompt: draft.image_prompt, motion_prompt: draft.motion_prompt,
          use_ai_motion: draft.use_ai_motion, on_screen_text: draft.on_screen_text,
        },
      });
      await qc.invalidateQueries({ queryKey: ["story", project, story] });
      toast.success(`Scene ${index + 1} saved`, "Regenerate the parts you changed, or re-run the pipeline.");
      return true;
    } catch (e) {
      toast.error(e);
      return false;
    }
  };
  const regen = async (targets: ("voice" | "image" | "motion")[]) => {
    if (dirty && !(await save())) return;
    await heavy.run(
      (confirm) => api(`/projects/${project}/stories/${story}/scenes/${scene.id}/regenerate`, { body: { targets, new_seed: true, confirm_heavy: confirm } }),
      () => {
        qc.invalidateQueries();
        toast.info(`Regenerating scene ${index + 1}`, "Follow progress in the Pipeline page.");
      },
    );
  };
  return (
    <div className="card p-3">
      <div className="flex gap-3">
        <div className="w-28 shrink-0 space-y-1 sm:w-36">
          <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-zinc-200 dark:bg-zinc-800">
            {clip ? (
              <video src={fileUrl(project, story, clip.path, clip.mtime)} className="size-full object-cover" muted loop autoPlay playsInline />
            ) : img ? (
              <img src={fileUrl(project, story, img.path, img.mtime)} alt={`Scene ${index + 1} keyframe`} className="size-full object-cover" loading="lazy" />
            ) : (
              <div className="grid size-full place-items-center text-xs text-zinc-400">no image</div>
            )}
            <span className="absolute top-1 left-1 rounded bg-black/60 px-1.5 text-[11px] text-white">{index + 1}</span>
            {clip && <span className="absolute top-1 right-1 rounded bg-violet-600 px-1 text-[10px] text-white">AI clip</span>}
          </div>
          {wav && <audio controls preload="none" src={fileUrl(project, story, wav.path, wav.mtime)} className="h-8 w-full" />}
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          <Field label="Narration">
            <textarea className="input" rows={2} disabled={busy} value={draft.narration} onChange={(e) => setDraft({ ...draft, narration: e.target.value })} />
          </Field>
          <Field label="Image prompt">
            <textarea className="input text-xs" rows={2} disabled={busy} value={draft.image_prompt} onChange={(e) => setDraft({ ...draft, image_prompt: e.target.value })} />
          </Field>
          <div className="grid gap-2 sm:grid-cols-2">
            <Field label="Motion prompt">
              <input className="input text-xs" disabled={busy} value={draft.motion_prompt} onChange={(e) => setDraft({ ...draft, motion_prompt: e.target.value })} />
            </Field>
            <Field label="Caption override">
              <input className="input text-xs" disabled={busy} placeholder="(uses narration)" value={draft.caption_text ?? ""} onChange={(e) => setDraft({ ...draft, caption_text: e.target.value || null })} />
            </Field>
          </div>
          <Toggle checked={draft.use_ai_motion} onChange={(v) => setDraft({ ...draft, use_ai_motion: v })} label="AI motion clip for this scene" disabled={busy} />
          {notes.map((n_, i) => (
            <div key={i} className="text-xs text-amber-700 dark:text-amber-300">{n_}</div>
          ))}
          <div className="flex flex-wrap gap-2 pt-1">
            <button className="btn btn-sm" disabled={busy || !dirty} onClick={save}><Save className="size-3.5" /> Save</button>
            <button className="btn btn-sm" disabled={busy} onClick={() => regen(["image"])} title="New keyframe with a new seed"><ImageIcon className="size-3.5" /> New image</button>
            <button className="btn btn-sm" disabled={busy} onClick={() => regen(["voice"])}><Mic className="size-3.5" /> Re-speak</button>
            {(draft.use_ai_motion || d.brief.motion_mode === "ai_all") && (
              <button className="btn btn-sm" disabled={busy} onClick={() => regen(["motion"])}><Video className="size-3.5" /> New clip</button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function Picker() {
  const recent = useRecent();
  if (!recent.data) return <Spinner />;
  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-bold tracking-tight">Review & Export</h1>
      {recent.data.reels.length === 0 ? (
        <EmptyState title="No finished reels yet">Produce a story first; finished videos show up here for review.</EmptyState>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">{recent.data.reels.map((s) => <StoryCard key={`${s.project}/${s.id}`} s={s} />)}</div>
      )}
    </div>
  );
}

export default function Review() {
  const { project, story } = useParams();
  const detail = useStory(project, story);
  const toast = useToast();
  const heavy = useHeavyAction();
  const qc = useQueryClient();
  const navigate = useNavigate();
  if (!project || !story) return <Picker />;
  if (detail.isLoading) return <Spinner />;
  if (detail.error) return <ErrorCallout error={detail.error} />;
  const d = detail.data!;
  const job = d.job;
  const busy = !!job && ["queued", "running", "cancelling"].includes(job.status);
  const video = fileByName(d, "final", "reel.mp4");
  const thumb = fileByName(d, "final", "thumbnail.jpg");
  const narration = fileByName(d, "audio", "narration.wav");
  const exported = !!d.state.exported_at && !!video;
  const approved = d.state.stages.final_review?.status === "approved";
  const exportNow = async () => {
    try {
      await api(`/projects/${project}/stories/${story}/export`, { method: "POST" });
      qc.invalidateQueries();
      toast.success("Exporting…", "Files are copied to the project's output folder.");
    } catch (e) {
      toast.error(e);
    }
  };
  const rerender = () =>
    heavy.run(
      (confirm) => api(`/projects/${project}/stories/${story}/run`, { body: { from_stage: "voiceover", confirm_heavy: confirm } }),
      () => qc.invalidateQueries(),
    );
  const meta = d.script?.publish;
  const exportFiles = ["reel.mp4", "captions.srt", "captions.vtt", "thumbnail.jpg", "publish.txt", "metadata.json"].map((n) => fileByName(d, "final", n)).filter(Boolean) as MediaFile[];
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <div className="muted text-xs">
            <Link className="hover:underline" to={`/projects/${project}`}>{project}</Link> / {story}
          </div>
          <h1 className="truncate text-2xl font-bold tracking-tight">{d.script?.title || d.summary.title}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <StatusBadge status={d.summary.status} />
          <Link to={`/studio/${project}/${story}`} className="btn btn-sm">Script</Link>
          <Link to={`/pipeline/${project}/${story}`} className="btn btn-sm">Pipeline</Link>
          <DeleteStoryButton project={project} story={story} title={d.script?.title || d.summary.title} onDeleted={() => navigate(`/projects/${project}`)} />
        </div>
      </div>
      {busy && (
        <Card>
          <div className="mb-2 flex items-center gap-2 text-sm">
            <StatusBadge status={job!.status} /> {job!.message}
            <Link to={`/pipeline/${project}/${story}`} className="btn btn-sm ml-auto">Watch progress</Link>
          </div>
          <ProgressBar value={job!.overall_progress} striped />
        </Card>
      )}
      <div className="grid gap-5 lg:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-5">
          <Card title="Final reel" subtitle={video ? `${(video.size / 1024 / 1024).toFixed(1)} MB` : undefined}>
            {video ? (
              <div className="mx-auto aspect-[9/16] max-h-[70vh] overflow-hidden rounded-xl bg-black">
                <video key={video.mtime} controls playsInline className="size-full" poster={thumb ? fileUrl(project, story, thumb.path, thumb.mtime) : undefined} src={fileUrl(project, story, video.path, video.mtime)} />
              </div>
            ) : (
              <EmptyState title="No video yet">Run the pipeline to assemble the reel.</EmptyState>
            )}
            {narration && (
              <div className="mt-3">
                <div className="label">Narration only</div>
                <audio controls preload="none" className="w-full" src={fileUrl(project, story, narration.path, narration.mtime)} />
              </div>
            )}
          </Card>
          {video && (
            <Card title="Export">
              {exported ? (
                <Notice tone="success" title="Exported">
                  Copied to <span className="font-mono">projects/{project}/output/</span>
                </Notice>
              ) : (
                <p className="muted mb-3 text-sm">Approving copies the MP4, captions, thumbnail and post text into the project's output folder.</p>
              )}
              <div className="mt-3 flex flex-wrap gap-2">
                <button className="btn btn-primary" disabled={busy} onClick={exportNow}>
                  <Upload className="size-4" /> {exported ? "Export again" : approved ? "Export" : "Approve & export"}
                </button>
                <button className="btn" disabled={busy} onClick={rerender} title="Re-run from voiceover; unchanged scenes are reused">
                  <RefreshCw className="size-4" /> Re-render
                </button>
              </div>
              {exportFiles.length > 0 && (
                <ul className="mt-4 space-y-1 text-sm">
                  {exportFiles.map((f) => (
                    <li key={f.name} className="flex items-center gap-2">
                      <Download className="size-3.5 text-zinc-400" />
                      <a className="hover:underline" href={fileUrl(project, story, f.path, f.mtime)} download>{f.name}</a>
                      <span className="muted ml-auto text-xs">{(f.size / 1024).toFixed(0)} KB</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
          {meta && (
            <Card title="Post text">
              <div className="space-y-3 text-sm">
                <div>
                  <div className="label flex items-center justify-between">Title <CopyButton text={meta.title || d.script!.title} /></div>
                  <div>{meta.title || d.script!.title}</div>
                </div>
                <div>
                  <div className="label flex items-center justify-between">Description <CopyButton text={meta.description} /></div>
                  <div className="whitespace-pre-wrap">{meta.description}</div>
                </div>
                <div>
                  <div className="label flex items-center justify-between">Hashtags <CopyButton text={meta.hashtags.join(" ")} /></div>
                  <div className="flex flex-wrap gap-1">{meta.hashtags.map((h) => <Badge key={h} tone="accent">{h}</Badge>)}</div>
                </div>
              </div>
            </Card>
          )}
          {d.qc_report && (
            <Card title="Quality check" actions={<StatusBadge status={d.qc_report.overall} />}>
              <ul className="space-y-1.5">
                {d.qc_report.checks.map((c) => (
                  <li key={c.id} className="flex items-start gap-2 text-sm">
                    <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", c.status === "pass" ? "bg-emerald-500" : c.status === "warn" ? "bg-amber-500" : "bg-rose-500")} />
                    <div>
                      <span className="font-medium">{c.label}</span> <span className="muted text-xs">{c.detail}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
        <div className="min-w-0 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold">Scenes</h2>
            {approved && <Badge tone="success"><CircleCheck className="size-3" /> Final approved</Badge>}
          </div>
          {d.script ? (
            d.script.scenes.map((s, i) => <SceneReview key={s.id} d={d} scene={s} index={i} project={project} story={story} busy={busy} />)
          ) : (
            <EmptyState title="No script" />
          )}
        </div>
      </div>
    </div>
  );
}
