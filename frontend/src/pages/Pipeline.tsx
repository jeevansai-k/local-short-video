import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, CircleCheck, CircleDashed, CircleX, Clapperboard, Clock, Cpu, Loader2, Pause, Play, RotateCcw, Square,
  Thermometer,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, fileUrl } from "../api/client";
import { useEvents, useJobEvents } from "../api/events";
import { fetchJobEvents, useJobs, useStory, useSystemInfo } from "../api/hooks";
import type { Job, JobEvent, StageState, StoryDetail } from "../api/types";
import { DeleteStoryButton } from "../components/DeleteStory";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { ModelLoadRecovery } from "../components/ModelLoadRecovery";
import { useHeavyAction } from "../components/HeavyConfirm";
import { LogViewer } from "../components/LogViewer";
import { Badge, Card, EmptyState, ProgressBar, Spinner, StatusBadge, cx } from "../components/ui";
import { duration, pct, timeAgo } from "../lib/format";

function StageIcon({ status, active }: { status: string; active: boolean }) {
  if (active && status === "running") return <Loader2 className="size-4 animate-spin text-sky-500" />;
  if (status === "done" || status === "approved") return <CircleCheck className="size-4 text-emerald-500" />;
  if (status === "skipped") return <CircleCheck className="size-4 text-zinc-400" />;
  if (status === "failed" || status === "cancelled") return <CircleX className="size-4 text-rose-500" />;
  if (status === "awaiting_approval") return <Clock className="size-4 text-violet-500" />;
  if (status === "blocked" || status === "paused") return <AlertTriangle className="size-4 text-amber-500" />;
  return <CircleDashed className="size-4 text-zinc-400" />;
}

function StageTimeline({ stages, current, info }: { stages: Record<string, StageState>; current: string | null; info: { id: string; title: string; kind: string }[] }) {
  return (
    <ol className="space-y-1">
      {info.map((s, i) => {
        const st = stages[s.id];
        const status = st?.status ?? "pending";
        const active = s.id === current;
        return (
          <li key={s.id} className={cx("rounded-lg px-3 py-2", active && "bg-violet-500/10 ring-1 ring-violet-500/30")}>
            <div className="flex items-center gap-2 text-sm">
              <StageIcon status={status} active={active} />
              <span className="muted w-5 text-xs tabular-nums">{i + 1}</span>
              <span className={cx("font-medium", status === "pending" && "text-zinc-500")}>{s.title}</span>
              {s.kind === "gate" && <Badge tone="accent">you</Badge>}
              <span className="muted ml-auto text-xs tabular-nums">{st?.duration_s ? duration(st.duration_s) : ""}</span>
            </div>
            {st?.message && status !== "pending" && <div className="muted mt-0.5 pl-11 text-xs">{st.message}</div>}
            {st?.warnings?.length ? (
              <div className="mt-0.5 pl-11 text-xs text-amber-700 dark:text-amber-300">
                {st.warnings.length} warning{st.warnings.length > 1 ? "s" : ""}: {st.warnings[0]}
              </div>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const max = Math.max(...values, 1);
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 100},${30 - (v / max) * 28}`).join(" ");
  return (
    <svg viewBox="0 0 100 30" className="h-8 w-full" preserveAspectRatio="none" aria-hidden>
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="1.5" className="text-violet-500" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function ResourcesCard() {
  const r = useEvents((s) => s.resources);
  const hist = useEvents((s) => s.vramHistory);
  if (!r) return null;
  return (
    <Card title="Resources">
      <div className="space-y-3 text-sm">
        <div>
          <div className="flex justify-between text-xs">
            <span className="font-medium">{r.gpu.available ? `GPU · ${r.gpu.name}` : "GPU · not detected"}</span>
            {r.gpu.available && <span className="tabular-nums">{r.gpu.used_gb.toFixed(1)} / {r.gpu.total_gb.toFixed(1)} GB</span>}
          </div>
          {r.gpu.available && <ProgressBar size="sm" tone={r.gpu.used_gb / r.gpu.total_gb > 0.9 ? "danger" : "info"} value={r.gpu.used_gb / r.gpu.total_gb} className="mt-1" />}
          <Sparkline values={hist} />
          <div className="muted flex gap-3 text-[11px]">
            {r.gpu.util_pct !== null && <span>util {r.gpu.util_pct}%</span>}
            {r.gpu.temp_c !== null && (
              <span className={cx(r.gpu.temp_c >= 85 && "text-rose-500")}>
                <Thermometer className="inline size-3" /> {r.gpu.temp_c}°C
              </span>
            )}
            <span>CPU {r.cpu.pct.toFixed(0)}%</span>
          </div>
        </div>
        <div>
          <div className="flex justify-between text-xs">
            <span className="font-medium">RAM</span>
            <span className="tabular-nums">{(r.ram.total_gb - r.ram.available_gb).toFixed(1)} / {r.ram.total_gb.toFixed(1)} GB</span>
          </div>
          <ProgressBar size="sm" tone="success" value={r.ram.used_pct / 100} className="mt-1" />
        </div>
        {r.disk.projects && (
          <div className="flex justify-between text-xs">
            <span className="font-medium">Disk free</span>
            <span className="tabular-nums">{r.disk.projects.free_gb.toFixed(0)} GB</span>
          </div>
        )}
      </div>
    </Card>
  );
}

function ModelCard({ events }: { events: JobEvent[] }) {
  const w = useEvents((s) => s.worker);
  const last = [...events].reverse().find((e) => e.event.startsWith("model."));
  const history = events.filter((e) => e.event === "model.loaded" || e.event === "model.unloaded").slice(-6);
  const state = last?.event === "model.loading" ? "Loading" : last?.event === "model.loaded" ? "Loaded" : last?.event === "model.unloading" ? "Unloading" : "Idle";
  return (
    <Card title={<span className="flex items-center gap-2"><Cpu className="size-4" /> Current model</span>}>
      <div className="flex items-center gap-2">
        <Badge tone={state === "Loaded" ? "success" : state === "Idle" ? "neutral" : "info"}>
          {(state === "Loading" || state === "Unloading") && <Loader2 className="size-3 animate-spin" />}
          {state}
        </Badge>
        <span className="truncate font-mono text-xs">{state === "Idle" ? "no model loaded" : last?.data?.model}</span>
      </div>
      {last && state !== "Idle" && (
        <div className="muted mt-1 text-xs">
          {last.data?.backend} · stage {last.data?.stage}
          {last.data?.vram_used_gb != null && ` · VRAM ${Number(last.data.vram_used_gb).toFixed(1)} GB`}
        </div>
      )}
      <p className="muted mt-2 text-[11px]">Only one heavy model is loaded at a time; each is unloaded before the next stage.</p>
      {history.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-[11px]">
          {history.map((e) => (
            <li key={e.id} className="muted">
              {new Date(e.ts * 1000).toLocaleTimeString()} {e.message}
            </li>
          ))}
        </ul>
      )}
      {w && !w.running && <div className="mt-2 text-xs text-rose-600">Worker not running: {w.message}</div>}
    </Card>
  );
}

/** Which encoder the assembly stage used / will use: GPU [NVENC] or CPU Fallback [VRAM Occupied by <model>]. */
function EncoderCard({ events }: { events: JobEvent[] }) {
  const last = [...events].reverse().find((e) => e.event === "encode.backend");
  const d = last?.data as { label?: string; encoder?: string; reason?: string; fallback?: boolean; hardware?: boolean } | undefined;
  return (
    <Card title={<span className="flex items-center gap-2"><Cpu className="size-4" /> Video encoder</span>}>
      {d ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={d.hardware ? "success" : d.fallback && String(d.label).includes("VRAM") ? "warning" : "neutral"}>{d.label}</Badge>
            <span className="font-mono text-xs">{d.encoder}</span>
          </div>
          <p className="muted mt-1 text-xs">{d.reason}</p>
        </>
      ) : (
        <p className="muted text-xs">Decided when the assembly stage starts: NVENC / VAAPI / VideoToolbox when the GPU has enough free VRAM, otherwise libx264 / libx265 on the CPU.</p>
      )}
    </Card>
  );
}

function SceneGrid({ d, project, story }: { d: StoryDetail; project: string; story: string }) {
  if (!d.script) return null;
  const imgs = Object.fromEntries((d.files.images ?? []).map((f) => [f.name, f]));
  const st = d.state.stages;
  const chip = (stage: string, sid: string, label: string) => {
    const s = st[stage]?.items?.[sid]?.status;
    return <span className={cx("rounded px-1 text-[10px]", s === "done" ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300" : "bg-zinc-500/10 text-zinc-500")}>{label}</span>;
  };
  return (
    <Card title="Scenes">
      <div className="grid grid-cols-3 gap-2 sm:grid-cols-4 md:grid-cols-6 xl:grid-cols-8">
        {d.script.scenes.map((s, i) => {
          const f = imgs[`scene_${String(i + 1).padStart(2, "0")}.png`];
          return (
            <div key={s.id} className="space-y-1">
              <div className="relative aspect-[9/16] overflow-hidden rounded-lg bg-zinc-200 dark:bg-zinc-800">
                {f ? <img src={fileUrl(project, story, f.path, f.mtime)} alt={`Scene ${i + 1}`} className="size-full object-cover" loading="lazy" /> : <div className="grid size-full place-items-center text-xs text-zinc-400">{i + 1}</div>}
                <span className="absolute top-1 left-1 rounded bg-black/60 px-1 text-[10px] text-white">{i + 1}</span>
              </div>
              <div className="flex flex-wrap gap-0.5">
                {chip("voiceover", s.id, "voice")}
                {chip("keyframes", s.id, "image")}
                {s.use_ai_motion && chip("motion", s.id, "clip")}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function JobPicker() {
  const jobs = useJobs();
  if (jobs.isLoading) return <Spinner />;
  const list = jobs.data ?? [];
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <h1 className="text-2xl font-bold tracking-tight">Pipeline</h1>
      {list.length === 0 ? (
        <EmptyState title="No jobs yet" action={<Link className="btn btn-primary" to="/studio?new=1">Create a story</Link>}>Jobs appear here when a story is being generated.</EmptyState>
      ) : (
        <Card title="Recent jobs">
          <ul className="divide-y divide-zinc-200 dark:divide-zinc-800">
            {list.map((j) => (
              <li key={j.id}>
                <Link to={`/pipeline/${j.project}/${j.story}`} className="flex flex-wrap items-center gap-3 py-2.5 text-sm hover:text-violet-600">
                  <span className="font-medium">{j.project}/{j.story}</span>
                  <StatusBadge status={j.status} />
                  <span className="muted truncate text-xs">{j.message}</span>
                  <span className="muted ml-auto text-xs">{timeAgo(j.created_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

export default function Pipeline() {
  const { project, story } = useParams();
  const detail = useStory(project, story);
  const info = useSystemInfo();
  const toast = useToast();
  const heavy = useHeavyAction();
  const qc = useQueryClient();
  const nav = useNavigate();
  const job: Job | null = detail.data?.job ?? null;
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [live, setLive] = useState<{ stage?: string; sp?: number; op?: number; eta?: number | null; el?: number; msg?: string }>({});

  useEffect(() => {
    setEvents([]);
    setLive({});
    if (!job?.id) return;
    let cancelled = false;
    fetchJobEvents(job.id).then((evs) => !cancelled && setEvents(evs)).catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [job?.id]);

  useJobEvents(job?.id, (e) => {
    if (e.event === "progress") {
      setLive({ stage: e.stage ?? undefined, sp: e.data.stage_progress, op: e.data.overall_progress, eta: e.data.eta_seconds, el: e.data.elapsed_seconds, msg: e.message });
      return;
    }
    setEvents((prev) => (prev.some((x) => x.id === e.id) ? prev : [...prev, e].slice(-2000)));
  });

  const stageInfo = info.data?.stages ?? [];
  const running = !!job && ["running", "queued", "cancelling"].includes(job.status);
  const current = (running && live.stage) || job?.current_stage || null;
  const overall = running ? (live.op ?? job!.overall_progress) : job?.status === "completed" ? 1 : (job?.overall_progress ?? 0);
  const stageProg = running ? (live.sp ?? job!.stage_progress) : job?.stage_progress ?? 0;
  const startedAt = job?.started_at;
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);
  const elapsed = startedAt ? ((job?.finished_at ? job.finished_at * 1000 : now) - startedAt * 1000) / 1000 : null;
  const stageTitle = useMemo(() => stageInfo.find((s) => s.id === current)?.title ?? current ?? "—", [stageInfo, current]);

  if (!project || !story) return <JobPicker />;
  if (detail.isLoading) return <Spinner />;
  if (detail.error) return <ErrorCallout error={detail.error} />;
  const d = detail.data!;

  const act = async (action: string) => {
    if (!job) return;
    try {
      await api(`/jobs/${job.id}/${action}`, { method: "POST" });
      qc.invalidateQueries();
      toast.info(action === "pause" ? "Pausing after the current step…" : action === "cancel" ? "Cancelling…" : action === "retry" ? "Retrying from the failed step" : "Resumed");
    } catch (e) {
      toast.error(e);
    }
  };
  const runAll = () =>
    heavy.run(
      (confirm) => api(`/projects/${project}/stories/${story}/run`, { body: { confirm_heavy: confirm } }),
      () => qc.invalidateQueries(),
    );
  const awaitingGate = job?.status === "awaiting_approval" ? (job.current_stage === "script_review" ? "script" : "final") : null;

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
          {job && <StatusBadge status={job.status} />}
          {job?.status === "running" && (
            <button className="btn btn-sm" onClick={() => act("pause")}><Pause className="size-3.5" /> Pause</button>
          )}
          {job && ["paused", "blocked", "interrupted"].includes(job.status) && (
            <button className="btn btn-sm btn-primary" onClick={() => act("resume")}><Play className="size-3.5" /> Resume</button>
          )}
          {job && ["running", "queued", "paused", "blocked", "awaiting_approval", "interrupted"].includes(job.status) && (
            <button className="btn btn-sm btn-danger" onClick={() => window.confirm("Cancel this job? Finished scenes are kept.") && act("cancel")}>
              <Square className="size-3.5" /> Cancel
            </button>
          )}
          {job && ["failed", "cancelled"].includes(job.status) && (
            <button className="btn btn-sm btn-primary" onClick={() => act("retry")}><RotateCcw className="size-3.5" /> Retry failed step</button>
          )}
          {(!job || ["completed", "cancelled", "failed"].includes(job.status)) && d.script && (
            <button className="btn btn-sm" onClick={runAll}><Play className="size-3.5" /> Run pipeline</button>
          )}
          <Link to={`/studio/${project}/${story}`} className="btn btn-sm">Script</Link>
          <DeleteStoryButton project={project} story={story} title={d.script?.title || d.summary.title} onDeleted={() => nav(`/projects/${project}`)} />
          {d.summary.has_final && <Link to={`/review/${project}/${story}`} className="btn btn-sm"><Clapperboard className="size-3.5" /> Review</Link>}
        </div>
      </div>

      {!job && (
        <EmptyState title="Nothing has run for this story yet" action={d.script ? <button className="btn btn-primary" onClick={runAll}>Run pipeline</button> : <Link className="btn btn-primary" to={`/studio/${project}/${story}`}>Write the script first</Link>} />
      )}

      {job && (
        <Card>
          <div className="space-y-4">
            <div>
              <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm font-semibold">Overall progress</span>
                <span className="muted text-xs tabular-nums">
                  {pct(overall)} · elapsed {duration(elapsed)} {running && `· ETA ${duration(live.eta ?? job.eta_seconds)}`}
                  {job.queue_position ? ` · position ${job.queue_position} in queue` : ""}
                </span>
              </div>
              <ProgressBar value={overall} size="lg" striped={job.status === "running"} label="Overall progress" />
            </div>
            <div>
              <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm font-medium">Current step: {stageTitle}</span>
                <span className="muted truncate text-xs">{(running && live.msg) || job.message}</span>
              </div>
              <ProgressBar value={stageProg} tone="info" striped={job.status === "running"} label="Current step progress" />
            </div>
          </div>
        </Card>
      )}

      {awaitingGate === "script" && (
        <Notice tone="info" title="Your turn: review the script">
          Read and edit the scenes, then approve to start voiceover and images.{" "}
          <Link to={`/studio/${project}/${story}`} className="font-semibold underline">Open the script editor →</Link>
        </Notice>
      )}
      {awaitingGate === "final" && (
        <Notice tone="success" title="The reel is ready for your review">
          Watch it, fix scenes if needed, then export. <Link to={`/review/${project}/${story}`} className="font-semibold underline">Open Review & Export →</Link>
        </Notice>
      )}
      {job?.status === "blocked" && job.error && <ErrorCallout title="Paused to protect your computer" error={job.error} onRetry={() => act("resume")} />}
      {job && job.status === "failed" && job.error && ["llm_load_failed", "out_of_memory"].includes(job.error.code) && job.current_stage === "script" && (
        <ModelLoadRecovery job={job} onDone={() => qc.invalidateQueries()} />
      )}
      {job && ["failed", "interrupted"].includes(job.status) && job.error && <ErrorCallout title={`Failed at: ${stageTitle}`} error={job.error} onRetry={() => act("retry")} />}
      {job?.status === "interrupted" && !job.error && <Notice tone="warning" title="Interrupted">{job.message} <button className="underline" onClick={() => act("resume")}>Resume</button></Notice>}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-5">
          <SceneGrid d={d} project={project} story={story} />
          <Card>
            <LogViewer events={events} height="h-96" />
          </Card>
        </div>
        <div className="space-y-5">
          <Card title="Stages">
            <StageTimeline stages={d.state.stages} current={running ? current : job?.current_stage ?? null} info={stageInfo} />
          </Card>
          <ModelCard events={events} />
          <EncoderCard events={events} />
          <ResourcesCard />
        </div>
      </div>
    </div>
  );
}
