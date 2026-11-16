import { useQueryClient } from "@tanstack/react-query";
import { Activity, Clapperboard, FolderPlus, Play, Plus, Sparkles, Stethoscope } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, fileUrl } from "../api/client";
import { useDoctor, useJobs, usePresets, useProject, useProjects, useRecent, useSettings } from "../api/hooks";
import type { StorySummary } from "../api/types";
import { useToast } from "../components/feedback";
import { Badge, Card, EmptyState, ProgressBar, Spinner, Stat, StatusBadge, cx } from "../components/ui";
import { duration, pct, timeAgo } from "../lib/format";

export function StoryCard({ s }: { s: StorySummary }) {
  const go = s.has_final ? "review" : s.status === "running" ? "pipeline" : "studio";
  return (
    <Link to={`/${go}/${s.project}/${s.id}`} className="card group flex gap-3 p-3 transition hover:border-violet-400/60">
      <div className="relative aspect-[9/16] w-16 shrink-0 overflow-hidden rounded-lg bg-zinc-200 dark:bg-zinc-800">
        {s.poster ? (
          <img src={fileUrl(s.project, s.id, s.poster, Math.round(s.updated_at))} alt="" className="size-full object-cover" loading="lazy" />
        ) : (
          <div className="grid size-full place-items-center text-zinc-400">
            <Sparkles className="size-5" />
          </div>
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2">
          <div className="truncate text-sm font-semibold group-hover:text-violet-600 dark:group-hover:text-violet-300">{s.title || s.id}</div>
          <StatusBadge status={s.status} />
        </div>
        <div className="muted mt-0.5 line-clamp-2 text-xs">{s.idea}</div>
        <div className="muted mt-1 flex flex-wrap gap-x-3 text-[11px]">
          <span>{s.project_name ?? s.project}</span>
          <span>{s.id}</span>
          {s.scene_count > 0 && <span>{s.scene_count} scenes</span>}
          <span>{timeAgo(s.updated_at)}</span>
        </div>
      </div>
    </Link>
  );
}

function Onboarding() {
  const presets = usePresets();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  return (
    <Card title="Create your first story-type folder" subtitle="Each story type (series) gets its own folder with all prompts, assets, stories and finished reels.">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {presets.data?.map((p) => (
          <button
            key={p.id}
            className="card p-4 text-left transition hover:border-violet-400"
            disabled={!!busy}
            onClick={async () => {
              setBusy(p.id);
              try {
                await api("/projects", { body: { name: p.name, preset: p.id } });
                await qc.invalidateQueries();
                toast.success(`Created projects/${p.id === "custom" ? "custom" : p.name.toLowerCase().replace(/\s+/g, "_")}`);
                nav("/studio?new=1");
              } catch (e) {
                toast.error(e);
              } finally {
                setBusy(null);
              }
            }}
          >
            <div className="flex items-center gap-2 text-sm font-semibold">
              {busy === p.id ? <Spinner /> : <FolderPlus className="size-4 text-violet-500" />}
              {p.name}
            </div>
            <div className="muted mt-1 text-xs">{p.description}</div>
          </button>
        ))}
      </div>
    </Card>
  );
}

export default function Dashboard() {
  const projects = useProjects();
  const settings = useSettings();
  const active = projects.data?.active;
  const project = useProject(active);
  const recent = useRecent();
  const jobs = useJobs("active");
  const doctor = useDoctor();
  if (projects.isLoading) return <Spinner />;
  const hasProjects = (projects.data?.projects.length ?? 0) > 0;
  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
          <p className="muted text-sm">Turn one idea into a finished vertical reel — fully on this computer.</p>
        </div>
        <div className="flex gap-2">
          <Link to="/studio?new=1" className="btn btn-primary">
            <Plus className="size-4" /> New story
          </Link>
        </div>
      </div>

      {!hasProjects && <Onboarding />}

      {hasProjects && project.data && (
        <Card
          title={
            <span className="flex items-center gap-2">
              Active project: {project.data.project.name} <Badge tone="accent">{project.data.project.preset}</Badge>
            </span>
          }
          subtitle={<span className="font-mono break-all">{project.data.project.path}</span>}
          actions={
            <Link to={`/projects/${project.data.project.slug}`} className="btn btn-sm">
              Open project
            </Link>
          }
        >
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Stat label="Stories" value={project.data.project.story_count} />
            <Stat label="Exported reels" value={project.data.project.reel_count} />
            <Stat label="Quality profile" value={settings.data?.settings.default_profile ?? "—"} sub={`${settings.data?.settings.video_codec === "hevc" ? "H.265" : "H.264"} · ${settings.data?.settings.encode_backend ?? "auto"} encoder`} />
            <Stat label="Default length" value={`${project.data.config.defaults.target_duration_s ?? 45}s`} sub={project.data.config.defaults.tone} />
          </div>
        </Card>
      )}

      {(jobs.data?.length ?? 0) > 0 && (
        <Card title={<span className="flex items-center gap-2"><Activity className="size-4" /> Active jobs</span>}>
          <div className="space-y-3">
            {jobs.data!.map((j) => (
              <Link key={j.id} to={`/pipeline/${j.project}/${j.story}`} className="block rounded-xl border border-zinc-200 p-3 hover:border-violet-400/60 dark:border-zinc-800">
                <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
                  <span className="font-medium">
                    {j.project}/{j.story}
                  </span>
                  <StatusBadge status={j.status} />
                  <span className="muted truncate text-xs">{j.message}</span>
                  <span className="muted ml-auto text-xs tabular-nums">
                    {pct(j.overall_progress)} · ETA {duration(j.eta_seconds)}
                  </span>
                </div>
                <ProgressBar value={j.overall_progress} striped={j.status === "running"} />
              </Link>
            ))}
          </div>
        </Card>
      )}

      <div className="grid gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Card title="Recent stories" actions={<Link className="btn btn-sm" to="/studio?new=1"><Plus className="size-3.5" /> New</Link>}>
            {recent.data && recent.data.stories.length === 0 ? (
              <EmptyState icon={<Sparkles className="size-8" />} title="No stories yet" action={<Link to="/studio?new=1" className="btn btn-primary">Write a story idea</Link>}>
                Start with an idea, a topic or a finished script.
              </EmptyState>
            ) : (
              <div className="grid gap-3 md:grid-cols-2">{recent.data?.stories.map((s) => <StoryCard key={`${s.project}/${s.id}`} s={s} />)}</div>
            )}
          </Card>
          <Card title={<span className="flex items-center gap-2"><Clapperboard className="size-4" /> Finished reels</span>}>
            {recent.data && recent.data.reels.length === 0 ? (
              <p className="muted text-sm">Finished videos appear here.</p>
            ) : (
              <div className="grid grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-6">
                {recent.data?.reels.map((s) => (
                  <Link key={`${s.project}/${s.id}`} to={`/review/${s.project}/${s.id}`} className="group relative aspect-[9/16] overflow-hidden rounded-xl bg-zinc-200 dark:bg-zinc-800">
                    {s.poster && <img src={fileUrl(s.project, s.id, s.poster, Math.round(s.updated_at))} alt={s.title} className="size-full object-cover transition group-hover:scale-105" loading="lazy" />}
                    <div className="absolute inset-0 grid place-items-center bg-black/0 transition group-hover:bg-black/30">
                      <Play className="size-8 text-white opacity-0 drop-shadow transition group-hover:opacity-100" />
                    </div>
                    <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent p-2 text-[11px] font-medium text-white">{s.title}</div>
                  </Link>
                ))}
              </div>
            )}
          </Card>
        </div>
        <Card
          title={<span className="flex items-center gap-2"><Stethoscope className="size-4" /> System check</span>}
          actions={<button className="btn btn-sm" onClick={() => doctor.refetch()}>{doctor.isFetching ? <Spinner /> : "Re-check"}</button>}
        >
          {doctor.data ? (
            <ul className="space-y-2">
              {doctor.data.checks.map((c) => (
                <li key={c.id} className="flex items-start gap-2 text-sm">
                  <span
                    className={cx(
                      "mt-1.5 size-2 shrink-0 rounded-full",
                      c.status === "ok" ? "bg-emerald-500" : c.status === "warn" ? "bg-amber-500" : c.status === "error" ? "bg-rose-500" : "bg-zinc-400",
                    )}
                  />
                  <div className="min-w-0">
                    <div className="font-medium">{c.label}</div>
                    <div className="muted text-xs break-words">{c.detail}</div>
                    {c.status !== "ok" && c.advice[0] && <div className="text-xs text-amber-700 dark:text-amber-300">{c.advice[0]}</div>}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <Spinner />
          )}
        </Card>
      </div>
    </div>
  );
}
