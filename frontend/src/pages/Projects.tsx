import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, FileText, FolderOpen, Music, Plus, RotateCcw, Save, Trash2, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, projectFileUrl } from "../api/client";
import { usePresets, useProject, useProjects } from "../api/hooks";
import type { Brief, ProjectConfig } from "../api/types";
import { BriefForm } from "../components/BriefForm";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { Badge, Card, CopyButton, EmptyState, Field, Modal, Select, Spinner, Tabs, Toggle, cx } from "../components/ui";
import { StoryCard } from "./Dashboard";

function CreateProjectModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const presets = usePresets();
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [preset, setPreset] = useState("custom");
  const [busy, setBusy] = useState(false);
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="New story-type project"
      footer={
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button
            className="btn btn-primary"
            disabled={busy || !name.trim()}
            onClick={async () => {
              setBusy(true);
              try {
                const r = await api<{ project: { slug: string } }>("/projects", { body: { name, preset } });
                await qc.invalidateQueries();
                toast.success("Project folder created", `projects/${r.project.slug}`);
                onClose();
                nav(`/projects/${r.project.slug}`);
              } catch (e) {
                toast.error(e);
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy ? <Spinner /> : <Plus className="size-4" />} Create folder
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Name" hint="Used for the folder name, e.g. 'Horror Stories' → projects/horror_stories">
          <input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Horror Stories" />
        </Field>
        <Field label="Start from preset">
          <div className="grid gap-2 sm:grid-cols-2">
            {presets.data?.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setPreset(p.id);
                  if (!name) setName(p.id === "custom" ? "" : p.name);
                }}
                className={cx("rounded-xl border p-3 text-left text-sm transition", preset === p.id ? "border-violet-500 bg-violet-500/10" : "border-zinc-200 hover:border-zinc-400 dark:border-zinc-700")}
              >
                <div className="font-semibold">{p.name}</div>
                <div className="muted text-xs">{p.description}</div>
              </button>
            ))}
          </div>
        </Field>
      </div>
    </Modal>
  );
}

function PromptsTab({ project }: { project: string }) {
  const toast = useToast();
  const prompts = useQuery({ queryKey: ["prompts", project], queryFn: () => api<Record<string, string>>(`/projects/${project}/prompts`) });
  const [name, setName] = useState("script_system.md");
  const [text, setText] = useState("");
  useEffect(() => {
    if (prompts.data) setText(prompts.data[name] ?? "");
  }, [prompts.data, name]);
  if (!prompts.data) return <Spinner />;
  return (
    <div className="space-y-3">
      <Notice>
        These templates are used for every story in this project. Placeholders like <code>{"{{duration}}"}</code>, <code>{"{{scene_count}}"}</code>, <code>{"{{tone}}"}</code> are filled in automatically.
      </Notice>
      <div className="flex flex-wrap gap-2">
        {Object.keys(prompts.data).map((n) => (
          <button key={n} className={cx("btn btn-sm", n === name && "border-violet-500")} onClick={() => setName(n)}>
            <FileText className="size-3.5" /> {n}
          </button>
        ))}
      </div>
      <textarea className="input min-h-[320px] font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} aria-label={name} />
      <div className="flex gap-2">
        <button
          className="btn btn-primary"
          onClick={async () => {
            try {
              await api(`/projects/${project}/prompts/${name}`, { method: "PUT", body: { content: text } });
              await prompts.refetch();
              toast.success("Prompt saved");
            } catch (e) {
              toast.error(e);
            }
          }}
        >
          <Save className="size-4" /> Save
        </button>
        <button
          className="btn"
          onClick={async () => {
            try {
              await api(`/projects/${project}/prompts/${name}`, { method: "DELETE" });
              await prompts.refetch();
              toast.info("Reset to the built-in default");
            } catch (e) {
              toast.error(e);
            }
          }}
        >
          <RotateCcw className="size-4" /> Reset to default
        </button>
      </div>
    </div>
  );
}

function AssetsTab({ project, config, onSaved }: { project: string; config: ProjectConfig; onSaved: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const kinds = ["music", "fonts", "logo", "workflows"] as const;
  const lists = useQuery({
    queryKey: ["assets", project, "all"],
    queryFn: async () => Object.fromEntries(await Promise.all(kinds.map(async (k) => [k, await api<{ name: string; size: number; path: string }[]>(`/projects/${project}/assets/${k}`)]))),
  });
  const upload = async (kind: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api(`/projects/${project}/assets/${kind}`, { method: "POST", form: fd });
      await lists.refetch();
      qc.invalidateQueries({ queryKey: ["assets", project, "music"] });
      toast.success(`${file.name} uploaded`);
      if (kind === "logo") onSaved();
    } catch (e) {
      toast.error(e);
    }
  };
  const brand = config.brand;
  const saveBrand = async (patch: Partial<typeof brand>) => {
    try {
      await api(`/projects/${project}/config`, { method: "PUT", body: { brand: { ...brand, ...patch } } });
      onSaved();
    } catch (e) {
      toast.error(e);
    }
  };
  const labels: Record<string, [string, string]> = {
    music: ["Background music", ".mp3 .wav .m4a .ogg .flac"],
    fonts: ["Caption fonts", ".ttf .otf — use the font family name in the caption settings"],
    logo: ["Logo / watermark", ".png with transparency works best"],
    workflows: ["Custom ComfyUI workflows", "API-format .json exported from ComfyUI"],
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {kinds.map((k) => (
        <Card
          key={k}
          title={labels[k][0]}
          subtitle={labels[k][1]}
          actions={
            <label className="btn btn-sm cursor-pointer">
              <Upload className="size-3.5" /> Upload
              <input type="file" className="hidden" onChange={(e) => e.target.files?.[0] && upload(k, e.target.files[0])} />
            </label>
          }
        >
          {(lists.data?.[k] ?? []).length === 0 ? (
            <p className="muted text-sm">Nothing yet.</p>
          ) : (
            <ul className="space-y-1">
              {lists.data![k].map((f: any) => (
                <li key={f.name} className="flex items-center gap-2 text-sm">
                  {k === "music" ? <Music className="size-3.5 text-zinc-400" /> : <FileText className="size-3.5 text-zinc-400" />}
                  <span className="truncate">{f.name}</span>
                  {k === "music" && <audio controls preload="none" src={projectFileUrl(project, f.path)} className="ml-auto h-7 max-w-[180px]" />}
                  <button
                    className="btn btn-ghost btn-sm ml-auto"
                    aria-label={`Delete ${f.name}`}
                    onClick={async () => {
                      try {
                        await api(`/projects/${project}/assets/${k}/${encodeURIComponent(f.name)}`, { method: "DELETE" });
                        lists.refetch();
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
          {k === "logo" && (
            <div className="mt-3 space-y-3 border-t border-zinc-200 pt-3 dark:border-zinc-800">
              <Toggle checked={brand.logo_enabled} onChange={(v) => saveBrand({ logo_enabled: v })} label="Show logo on videos" />
              <div className="grid grid-cols-2 gap-3">
                <Field label="Position">
                  <Select
                    value={brand.position}
                    onChange={(v) => saveBrand({ position: v })}
                    options={["top_right", "top_left", "bottom_right", "bottom_left"].map((p) => ({ value: p, label: p.replace("_", " ") }))}
                  />
                </Field>
                <Field label={`Opacity ${Math.round(brand.opacity * 100)}%`}>
                  <input type="range" min={0.1} max={1} step={0.05} className="w-full accent-violet-600" defaultValue={brand.opacity} onMouseUp={(e) => saveBrand({ opacity: Number((e.target as HTMLInputElement).value) })} />
                </Field>
              </div>
            </div>
          )}
        </Card>
      ))}
    </div>
  );
}

function OutputsTab({ project }: { project: string }) {
  const outs = useQuery({ queryKey: ["outputs", project], queryFn: () => api<{ name: string; files: Record<string, string> }[]>(`/projects/${project}/outputs`) });
  if (!outs.data) return <Spinner />;
  if (outs.data.length === 0) return <EmptyState title="No exported reels yet">Approve a finished reel in Review & Export to copy it into this project's output/ folder.</EmptyState>;
  return (
    <ul className="space-y-2">
      {outs.data.map((o) => (
        <li key={o.name} className="card flex flex-wrap items-center gap-2 p-3 text-sm">
          <span className="font-mono text-xs">{o.name}</span>
          <span className="ml-auto flex flex-wrap gap-2">
            {Object.entries(o.files).map(([ext, path]) => (
              <a key={ext} className="btn btn-sm" href={projectFileUrl(project, path)} download>
                {ext.toUpperCase()}
              </a>
            ))}
          </span>
        </li>
      ))}
    </ul>
  );
}

function DefaultsTab({ project, config, onSaved }: { project: string; config: ProjectConfig; onSaved: () => void }) {
  const toast = useToast();
  const [draft, setDraft] = useState<Partial<Brief>>(config.defaults);
  const [name, setName] = useState(config.name);
  const [desc, setDesc] = useState(config.description);
  useEffect(() => setDraft(config.defaults), [config]);
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Project name">
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Description">
          <input className="input" value={desc} onChange={(e) => setDesc(e.target.value)} />
        </Field>
      </div>
      <Notice>Defaults for new stories in this project. Every story can still change them.</Notice>
      <BriefForm value={draft} onChange={(p) => setDraft({ ...draft, ...p })} project={project} showIdea={false} />
      <button
        className="btn btn-primary"
        onClick={async () => {
          try {
            await api(`/projects/${project}/config`, { method: "PUT", body: { name, description: desc, defaults: draft } });
            onSaved();
            toast.success("Project defaults saved");
          } catch (e) {
            toast.error(e);
          }
        }}
      >
        <Save className="size-4" /> Save defaults
      </button>
    </div>
  );
}

export default function Projects() {
  const params = useParams();
  const [search, setSearch] = useSearchParams();
  const projects = useProjects();
  const selected = params.project ?? projects.data?.active ?? projects.data?.projects[0]?.slug ?? null;
  const project = useProject(selected);
  const [tab, setTab] = useState<"stories" | "defaults" | "prompts" | "assets" | "outputs">("stories");
  const [creating, setCreating] = useState(search.get("new") === "1");
  const qc = useQueryClient();
  const toast = useToast();
  const nav = useNavigate();
  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Projects</h1>
          <p className="muted text-sm">One folder per story type or series. Everything for that series stays inside it.</p>
        </div>
        <button className="btn btn-primary" onClick={() => setCreating(true)}>
          <Plus className="size-4" /> New project
        </button>
      </div>
      <CreateProjectModal
        open={creating}
        onClose={() => {
          setCreating(false);
          if (search.get("new")) setSearch({});
        }}
      />
      <div className="grid gap-6 lg:grid-cols-[280px_1fr]">
        <div className="space-y-2">
          {projects.data?.projects.map((p) => (
            <Link
              key={p.slug}
              to={`/projects/${p.slug}`}
              className={cx("card block p-3 transition hover:border-violet-400/60", p.slug === selected && "border-violet-500 ring-1 ring-violet-500/40")}
            >
              <div className="flex items-center gap-2">
                <FolderOpen className="size-4 text-violet-500" />
                <span className="truncate font-semibold">{p.name}</span>
                {p.slug === projects.data?.active && <Badge tone="accent">active</Badge>}
              </div>
              <div className="muted mt-1 font-mono text-[11px]">projects/{p.slug}</div>
              <div className="muted mt-1 text-xs">
                {p.story_count} stories · {p.reel_count} reels
              </div>
            </Link>
          ))}
          {projects.data && projects.data.projects.length === 0 && <EmptyState title="No projects yet" action={<button className="btn btn-primary" onClick={() => setCreating(true)}>Create one</button>} />}
        </div>
        <div className="min-w-0 space-y-4">
          {project.error && <ErrorCallout error={project.error} />}
          {project.data && (
            <>
              <Card
                title={project.data.project.name}
                subtitle={
                  <span className="flex items-center gap-2 font-mono">
                    {project.data.project.path} <CopyButton text={project.data.project.path} label="Copy path" />
                  </span>
                }
                actions={
                  <>
                    {project.data.project.slug !== projects.data?.active && (
                      <button
                        className="btn btn-sm"
                        onClick={async () => {
                          try {
                            await api(`/projects/${project.data!.project.slug}/activate`, { method: "POST" });
                            qc.invalidateQueries();
                          } catch (e) {
                            toast.error(e);
                          }
                        }}
                      >
                        Make active
                      </button>
                    )}
                    <Link to={`/studio?new=1&project=${project.data.project.slug}`} className="btn btn-primary btn-sm">
                      <Plus className="size-3.5" /> New story
                    </Link>
                  </>
                }
              >
                <Tabs
                  value={tab}
                  onChange={setTab}
                  items={[
                    { id: "stories", label: `Stories (${project.data.stories.length})` },
                    { id: "defaults", label: "Defaults" },
                    { id: "prompts", label: "Prompts" },
                    { id: "assets", label: "Assets" },
                    { id: "outputs", label: "Outputs" },
                  ]}
                />
              </Card>
              {tab === "stories" &&
                (project.data.stories.length === 0 ? (
                  <EmptyState title="No stories in this project" action={<Link to={`/studio?new=1&project=${project.data.project.slug}`} className="btn btn-primary">New story</Link>} />
                ) : (
                  <div className="grid gap-3 md:grid-cols-2">
                    {[...project.data.stories].reverse().map((s) => (
                      <div key={s.id} className="relative">
                        <StoryCard s={{ ...s, project_name: project.data!.project.name }} />
                        <button
                          className="btn btn-ghost btn-sm absolute right-2 bottom-2"
                          title="Duplicate brief into a new story"
                          onClick={async () => {
                            try {
                              const d = await api<{ summary: { id: string } }>(`/projects/${s.project}/stories/${s.id}/duplicate`, { method: "POST" });
                              qc.invalidateQueries();
                              nav(`/studio/${s.project}/${d.summary.id}`);
                            } catch (e) {
                              toast.error(e);
                            }
                          }}
                        >
                          <Copy className="size-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                ))}
              {tab === "defaults" && <Card><DefaultsTab project={project.data.project.slug} config={project.data.config} onSaved={() => project.refetch()} /></Card>}
              {tab === "prompts" && <Card><PromptsTab project={project.data.project.slug} /></Card>}
              {tab === "assets" && <AssetsTab project={project.data.project.slug} config={project.data.config} onSaved={() => project.refetch()} />}
              {tab === "outputs" && <Card><OutputsTab project={project.data.project.slug} /></Card>}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
