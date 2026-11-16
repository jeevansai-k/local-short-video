import { useQueryClient } from "@tanstack/react-query";
import { CircleCheck, Download, FolderOpen, Pause, Play, ShieldAlert, ShieldCheck, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useEvents } from "../api/events";
import { useCatalog, useDownloads, useSaveSettings } from "../api/hooks";
import type { CatalogEntry, DestinationCheck, InspectResult } from "../api/types";
import { ErrorCallout, Notice, useToast } from "../components/feedback";
import { FolderBrowser } from "../components/FolderBrowser";
import { Badge, Card, Field, Modal, ProgressBar, Spinner, Toggle, cx } from "../components/ui";
import { bytes } from "../lib/format";

type Source = { catalog_id?: string; hf_repo?: string; hf_file?: string; url?: string; ollama_model?: string };

function TierBadge({ tier }: { tier: string }) {
  if (tier === "official") return <Badge tone="success"><ShieldCheck className="size-3" /> Official source</Badge>;
  if (tier === "community") return <Badge tone="warning"><ShieldAlert className="size-3" /> Community upload</Badge>;
  return <Badge tone="danger"><ShieldAlert className="size-3" /> Third-party</Badge>;
}

/** Any folder on this computer. Missing folders are created, write access and free space are checked live. */
function DestinationPicker({ dest, setDest, suggestions, totalBytes, onCheck }: {
  dest: string; setDest: (p: string) => void; suggestions: { label: string; path: string }[]; totalBytes: number | null;
  onCheck: (c: DestinationCheck | null) => void;
}) {
  const [browse, setBrowse] = useState(false);
  const [check, setCheck] = useState<DestinationCheck | null>(null);
  useEffect(() => {
    if (!dest.trim()) {
      setCheck(null);
      onCheck(null);
      return;
    }
    const t = setTimeout(() => {
      api<DestinationCheck>("/downloads/check-destination", { body: { path: dest, size_bytes: totalBytes } })
        .then((c) => { setCheck(c); onCheck(c); })
        .catch(() => { setCheck(null); onCheck(null); });
    }, 350);
    return () => clearTimeout(t);
  }, [dest, totalBytes]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Field
      label="Save to (any folder)"
      hint="Type or browse to any folder you can write to. Missing folders are created (mkdir -p), write permission and free disk space (size + 5 % + 1 GiB) are verified, and the finished file is registered and indexed automatically. Existing files are never overwritten."
    >
      <div className="space-y-1.5">
        {suggestions.map((d) => (
          <label key={d.path} className="flex items-start gap-2 text-xs">
            <input type="radio" name="dest" className="mt-0.5" checked={dest === d.path} onChange={() => setDest(d.path)} />
            <span>
              {d.label}
              <span className="muted block font-mono">{d.path}</span>
            </span>
          </label>
        ))}
        <div className="flex gap-2">
          <input className="input font-mono text-xs" value={dest} onChange={(e) => setDest(e.target.value)} placeholder="e.g. D:\AI\models\unet  or  /mnt/data/models/unet" spellCheck={false} aria-label="Destination folder" />
          <button type="button" className="btn shrink-0" onClick={() => setBrowse(true)}><FolderOpen className="size-4" /> Browse…</button>
        </div>
        <FolderBrowser open={browse} onClose={() => setBrowse(false)} onPick={setDest} title="Choose the download folder" />
        {check && (
          <div className={cx("rounded-lg border px-3 py-2 text-xs", check.ok ? "border-emerald-300 bg-emerald-50 dark:border-emerald-900 dark:bg-emerald-950/30" : "border-rose-300 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/30")} role="status" aria-live="polite">
            {check.ok ? (
              <span>
                <b>OK</b> · {check.will_create ? "folder will be created" : "folder exists"} · writable · {check.free_bytes != null ? `${bytes(check.free_bytes)} free` : "free space unknown"}
                {check.needed_bytes ? ` (needs ${bytes(check.needed_bytes)})` : ""}
                {check.registered === false ? " · will be added to your model folders and indexed" : " · inside a registered model folder"}
              </span>
            ) : (
              <ul className="list-disc pl-4">{check.problems.map((p) => <li key={p}>{p}</li>)}</ul>
            )}
          </div>
        )}
      </div>
    </Field>
  );
}

function ApproveDialog({ source, onClose }: { source: Source | null; onClose: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [info, setInfo] = useState<InspectResult | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [dest, setDest] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [destCheck, setDestCheck] = useState<DestinationCheck | null>(null);
  useEffect(() => {
    setInfo(null);
    setErr(null);
    setAck(false);
    if (!source) return;
    api<InspectResult>("/downloads/inspect", { body: source })
      .then((r) => {
        setInfo(r);
        setDest(r.destinations[0]?.path ?? r.default_folder ?? "");
      })
      .catch(setErr);
  }, [source]);
  const needAck = !!info?.policy.needs_third_party_ack;
  return (
    <Modal
      open={!!source}
      onClose={onClose}
      wide
      title="Approve download"
      footer={
        <>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button
            className="btn btn-primary"
            disabled={!info || busy || !info.policy.allowed || (needAck && !ack) || (!info.ollama_model && (!dest.trim() || (destCheck !== null && !destCheck.ok))) || info.needs_token}
            onClick={async () => {
              setBusy(true);
              try {
                await api("/downloads", { body: { ...source, dest_folder: dest, approve: true, acknowledge_third_party: ack } });
                qc.invalidateQueries({ queryKey: ["downloads"] });
                qc.invalidateQueries({ queryKey: ["folders"] });
                toast.success("Download started");
                onClose();
              } catch (e) {
                toast.error(e);
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy ? <Spinner /> : <Download className="size-4" />} Approve & download
          </button>
        </>
      }
    >
      {err ? <ErrorCallout error={err} /> : null}
      {!info && !err && <div className="flex items-center gap-2 text-sm"><Spinner /> Checking the source (size, license, checksum)…</div>}
      {info && (
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{info.entry?.title ?? info.ollama_model ?? info.files[0]?.file}</span>
            <TierBadge tier={info.tier} />
          </div>
          <dl className="grid grid-cols-[120px_1fr] gap-x-3 gap-y-1.5 text-xs">
            <dt className="muted">Publisher</dt>
            <dd>{info.publisher}</dd>
            <dt className="muted">License</dt>
            <dd>{info.license}</dd>
            <dt className="muted">Total size</dt>
            <dd>{bytes(info.total_bytes)}</dd>
            {info.repo_url && (<><dt className="muted">Repository</dt><dd className="font-mono break-all">{info.repo_url}</dd></>)}
            {info.page_url && (<><dt className="muted">Model page</dt><dd className="font-mono break-all">{info.page_url}</dd></>)}
            {info.gated && (<><dt className="muted">Access</dt><dd>Gated repository {info.needs_token ? "– needs HF_TOKEN in .env" : "(token found)"}</dd></>)}
          </dl>
          {info.files.length > 0 && (
            <div className="space-y-2">
              {info.files.map((f) => (
                <div key={f.url} className="rounded-lg border border-zinc-200 p-2 text-xs dark:border-zinc-800">
                  <div className="font-medium">{f.file} <span className="muted">· {bytes(f.size_bytes)}</span></div>
                  <div className="muted font-mono break-all">{f.url}</div>
                  <div className="font-mono text-[11px]">{f.sha256 ? `sha256 ${f.sha256}` : "No published checksum (size check only)"}</div>
                </div>
              ))}
            </div>
          )}
          {info.note && <Notice>{info.note}</Notice>}
          {!info.ollama_model && (
            <DestinationPicker dest={dest} setDest={setDest} suggestions={info.destinations} totalBytes={info.total_bytes} onCheck={setDestCheck} />
          )}
          {!info.policy.allowed && <Notice tone="warning" title="Blocked by your settings">{info.policy.reason}</Notice>}
          {needAck && info.policy.allowed && (
            <label className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs dark:border-amber-900 dark:bg-amber-950/30">
              <input type="checkbox" className="mt-0.5" checked={ack} onChange={(e) => setAck(e.target.checked)} />
              <span>
                This file is published by <b>{info.publisher}</b>, not by the model's original author. I checked the source and want to download it anyway.
              </span>
            </label>
          )}
        </div>
      )}
    </Modal>
  );
}

function DownloadList() {
  const tick = useEvents((s) => s.downloadsTick);
  const list = useDownloads(tick);
  const toast = useToast();
  const act = async (id: string, action: string, body: object = {}) => {
    try {
      const r = await api<any>(`/downloads/${id}/${action}`, { body });
      if (action === "verify") toast.info(r.ok === false ? "Checksum mismatch!" : r.ok ? "Checksum verified" : r.message ?? "Checked");
      list.refetch();
    } catch (e) {
      toast.error(e);
    }
  };
  if (!list.data || list.data.length === 0) return <p className="muted text-sm">No downloads yet.</p>;
  return (
    <ul className="space-y-3">
      {list.data.map((d) => {
        const frac = d.total ? d.downloaded / d.total : 0;
        return (
          <li key={d.id} className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-medium">{d.data.title ?? d.dest}</span>
              <Badge tone={d.status === "completed" ? "success" : d.status === "failed" ? "danger" : d.status === "downloading" ? "info" : "neutral"}>{d.status}</Badge>
              {d.data.tier && <TierBadge tier={d.data.tier} />}
              <span className="muted ml-auto text-xs tabular-nums">
                {bytes(d.downloaded)} / {bytes(d.total)} {d.status === "downloading" && d.data.speed ? `· ${bytes(d.data.speed)}/s` : ""}
              </span>
            </div>
            {d.dest && <div className="muted mt-0.5 truncate font-mono text-[11px]">{d.dest}</div>}
            {d.data.phase && d.kind === "ollama" && <div className="muted text-xs">{d.data.phase}</div>}
            {["downloading", "paused", "queued", "verifying"].includes(d.status) && <ProgressBar className="mt-2" value={frac} striped={d.status === "downloading"} />}
            {d.error && <div className="mt-1 text-xs text-rose-600">{d.error}</div>}
            <div className="mt-2 flex flex-wrap gap-2">
              {d.status === "downloading" && <button className="btn btn-sm" onClick={() => act(d.id, "pause")}><Pause className="size-3.5" /> Pause</button>}
              {["paused", "failed"].includes(d.status) && <button className="btn btn-sm" onClick={() => act(d.id, "resume")}><Play className="size-3.5" /> Resume</button>}
              {["downloading", "paused", "queued", "failed"].includes(d.status) && (
                <button className="btn btn-sm btn-danger" onClick={() => act(d.id, "cancel", { delete_partial: true })}><X className="size-3.5" /> Cancel</button>
              )}
              {d.status === "completed" && d.kind !== "ollama" && <button className="btn btn-sm" onClick={() => act(d.id, "verify")}><CircleCheck className="size-3.5" /> Verify checksum</button>}
              {["completed", "cancelled", "failed"].includes(d.status) && (
                <button
                  className="btn btn-ghost btn-sm"
                  onClick={async () => {
                    try {
                      await api(`/downloads/${d.id}`, { method: "DELETE" });
                      list.refetch();
                    } catch (e) {
                      toast.error(e);
                    }
                  }}
                >
                  <Trash2 className="size-3.5" /> Remove from list
                </button>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export default function Downloads() {
  const cat = useCatalog();
  const save = useSaveSettings();
  const toast = useToast();
  const [search] = useSearchParams();
  const [source, setSource] = useState<Source | null>(null);
  const [custom, setCustom] = useState<{ kind: "hf" | "url" | "ollama"; a: string; b: string }>({ kind: "hf", a: "", b: "" });
  useEffect(() => {
    const e = search.get("entry");
    if (e) setSource({ catalog_id: e });
  }, [search]);
  if (!cat.data) return <Spinner />;
  const c = cat.data;
  const groups: Record<string, CatalogEntry[]> = {};
  for (const e of c.entries) (groups[e.stage] ??= []).push(e);
  const toggle = async (key: "allow_downloads" | "allow_third_party_downloads", v: boolean) => {
    if (v && !window.confirm(key === "allow_downloads" ? "Allow ReelForge to download models when you approve each file?" : "Allow community / third-party sources? Only approve files you trust.")) return;
    try {
      await save.mutateAsync({ [key]: v });
      cat.refetch();
    } catch (e) {
      toast.error(e);
    }
  };
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Downloads</h1>
        <p className="muted text-sm">Nothing is ever downloaded automatically. Each file needs your approval, with its source, license, size and checksum shown first.</p>
      </div>
      <ApproveDialog source={source} onClose={() => setSource(null)} />
      <Card title="Download policy">
        {c.offline && <Notice tone="warning" className="mb-3" title="Offline mode">RF_OFFLINE=true in .env: downloads and source checks are disabled.</Notice>}
        <div className="grid gap-4 sm:grid-cols-2">
          <Toggle checked={c.allow_downloads} onChange={(v) => toggle("allow_downloads", v)} label="Allow model downloads" hint="Off by default. Each file still needs your approval." disabled={c.offline} />
          <Toggle checked={c.allow_third_party} onChange={(v) => toggle("allow_third_party_downloads", v)} label="Allow community / third-party sources" hint="E.g. GGUF quantizations uploaded by community members. Requires a per-file confirmation." disabled={c.offline} />
        </div>
        <p className="muted mt-3 text-xs">Hugging Face token for gated repos: {c.hf_token_set ? "found in .env" : "not set (only needed for gated repositories)"}.</p>
      </Card>
      <Card title="Active & finished downloads">
        <DownloadList />
      </Card>
      {Object.entries(groups).map(([stage, entries]) => (
        <Card key={stage} title={{ llm: "Script writer (Ollama)", tts: "Voice (TTS)", image: "Keyframe images (ComfyUI)", video: "AI motion (ComfyUI)", captions: "Caption alignment", test: "Test" }[stage] ?? stage}>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {entries.map((e) => (
              <div key={e.id} className={cx("flex flex-col rounded-xl border p-3 text-sm", e.recommended ? "border-violet-400/60" : "border-zinc-200 dark:border-zinc-800")}>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-semibold">{e.title}</span>
                  {e.recommended && <Badge tone="accent">recommended</Badge>}
                </div>
                <div className="mt-1"><TierBadge tier={e.tier} /></div>
                <p className="muted mt-1 flex-1 text-xs">{e.description}</p>
                <div className="muted mt-1 text-[11px]">{e.size_bytes ? bytes(e.size_bytes) : "size shown on approval"} · {e.license}</div>
                <button className="btn btn-sm mt-2 self-start" onClick={() => setSource({ catalog_id: e.id })}><Download className="size-3.5" /> Download…</button>
              </div>
            ))}
          </div>
        </Card>
      ))}
      <Card title="Other source" subtitle="Any Hugging Face file, HTTPS URL or Ollama model. Same approval and checks apply.">
        <div className="grid gap-3 md:grid-cols-[180px_1fr_1fr_auto]">
          <select className="input" value={custom.kind} onChange={(e) => setCustom({ kind: e.target.value as any, a: "", b: "" })} aria-label="Source type">
            <option value="hf">Hugging Face file</option>
            <option value="url">HTTPS URL</option>
            <option value="ollama">Ollama model</option>
          </select>
          <input className="input font-mono text-xs" placeholder={custom.kind === "hf" ? "owner/repo" : custom.kind === "url" ? "https://…" : "qwen3:4b"} value={custom.a} onChange={(e) => setCustom({ ...custom, a: e.target.value })} />
          {custom.kind === "hf" ? <input className="input font-mono text-xs" placeholder="path/in/repo.safetensors" value={custom.b} onChange={(e) => setCustom({ ...custom, b: e.target.value })} /> : <span />}
          <button
            className="btn"
            disabled={!custom.a || (custom.kind === "hf" && !custom.b)}
            onClick={() => setSource(custom.kind === "hf" ? { hf_repo: custom.a, hf_file: custom.b } : custom.kind === "url" ? { url: custom.a } : { ollama_model: custom.a })}
          >
            Check source
          </button>
        </div>
      </Card>
    </div>
  );
}
