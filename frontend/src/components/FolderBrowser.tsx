import { useQuery } from "@tanstack/react-query";
import { ArrowUp, Folder, HardDrive, Layers } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { ErrorCallout } from "./feedback";
import { Badge, Modal, Spinner, cx } from "./ui";

interface BrowseResult {
  path: string;
  parent: string | null;
  dirs: { name: string; path: string; models_hint: boolean }[];
  truncated: boolean;
  hidden: number;
  model_files_here: number;
}

export function FolderBrowser({ open, onClose, onPick, title = "Choose a folder" }: { open: boolean; onClose: () => void; onPick: (path: string) => void; title?: string }) {
  const [path, setPath] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const roots = useQuery({ queryKey: ["fs-roots"], queryFn: () => api<{ roots: { label: string; path: string }[]; models_dir: string }>("/fs/roots"), enabled: open });
  const listing = useQuery({
    queryKey: ["fs-browse", path],
    enabled: open && !!path,
    queryFn: () => api<BrowseResult>(`/fs/browse?path=${encodeURIComponent(path!)}`),
  });
  const current = listing.data?.path ?? path;
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      wide
      footer={
        <>
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" disabled={!current} onClick={() => current && (onPick(current), onClose())}>
            Use this folder
          </button>
        </>
      }
    >
      <p className="muted mb-3 text-xs">ReelForge only reads folder names here. Model files are never moved or changed.</p>
      <div className="mb-3 flex flex-wrap gap-2">
        {roots.data?.roots.map((r) => (
          <button key={r.path} className="btn btn-sm" onClick={() => setPath(r.path)}>
            <HardDrive className="size-3.5" /> {r.label}
          </button>
        ))}
      </div>
      <form
        className="mb-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (typed.trim()) setPath(typed.trim());
        }}
      >
        <input className="input font-mono text-xs" placeholder="Type a path, e.g. C:\ComfyUI\models" value={typed} onChange={(e) => setTyped(e.target.value)} />
        <button className="btn">Go</button>
      </form>
      {current && (
        <div className="mb-2 flex items-center gap-2 rounded-lg bg-zinc-100 px-3 py-2 font-mono text-xs dark:bg-zinc-800/60">
          <span className="truncate">{current}</span>
          {listing.data && listing.data.model_files_here > 0 && <Badge tone="success">{listing.data.model_files_here} model files here</Badge>}
        </div>
      )}
      {listing.isFetching && <Spinner />}
      {listing.error && <ErrorCallout error={listing.error} />}
      {listing.data && (
        <ul className="max-h-80 divide-y divide-zinc-200 overflow-y-auto rounded-lg border border-zinc-200 dark:divide-zinc-800 dark:border-zinc-800">
          {listing.data.parent && (
            <li>
              <button className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50" onClick={() => setPath(listing.data!.parent!)}>
                <ArrowUp className="size-4" /> ..
              </button>
            </li>
          )}
          {listing.data.dirs.map((d) => (
            <li key={d.path}>
              <button className={cx("flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-800/50")} onClick={() => setPath(d.path)}>
                {d.models_hint ? <Layers className="size-4 text-violet-500" /> : <Folder className="size-4 text-zinc-400" />}
                <span className="truncate">{d.name}</span>
                {d.models_hint && <Badge tone="accent">models</Badge>}
              </button>
            </li>
          ))}
          {listing.data.dirs.length === 0 && <li className="muted px-3 py-2 text-sm">No sub-folders</li>}
        </ul>
      )}
    </Modal>
  );
}
