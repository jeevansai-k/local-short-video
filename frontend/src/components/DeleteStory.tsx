import { useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api } from "../api/client";
import { useToast } from "./feedback";
import { Modal, Spinner, cx } from "./ui";
import { bytes } from "../lib/format";

interface DeleteResult { deleted: boolean; freed_bytes: number; jobs_removed: number; removed_exports: string[] }

/** Trash button + confirmation. Works for failed, stalled, running and finished stories. */
export function DeleteStoryButton({
  project, story, title, onDeleted, className, label, iconOnly = false,
}: {
  project: string; story: string; title?: string; onDeleted?: () => void; className?: string; label?: ReactNode; iconOnly?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [exports, setExports] = useState(true);
  const toast = useToast();
  const qc = useQueryClient();
  const confirm = async () => {
    setBusy(true);
    try {
      const r = await api<DeleteResult>(`/projects/${encodeURIComponent(project)}/stories/${encodeURIComponent(story)}?delete_exports=${exports}`, { method: "DELETE" });
      toast.success("Story deleted", `${bytes(r.freed_bytes)} freed${r.removed_exports.length ? ` · ${r.removed_exports.length} exported files removed` : ""}.`);
      setOpen(false);
      await qc.invalidateQueries();
      onDeleted?.();
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button
        type="button"
        className={cx(iconOnly ? "btn btn-ghost btn-sm" : "btn btn-sm btn-danger", className)}
        aria-label={`Delete story ${title ?? story}`}
        title="Delete this story and its files"
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen(true);
        }}
      >
        <Trash2 className="size-3.5" /> {!iconOnly && (label ?? "Delete")}
      </button>
      <Modal
        open={open}
        onClose={() => !busy && setOpen(false)}
        title="Delete this story?"
        footer={
          <>
            <button className="btn" disabled={busy} onClick={() => setOpen(false)}>Cancel</button>
            <button className="btn btn-danger" disabled={busy} onClick={confirm}>
              {busy ? <Spinner /> : <Trash2 className="size-4" />} Delete permanently
            </button>
          </>
        }
      >
        <div className="space-y-3 text-sm" onClick={(e) => e.stopPropagation()}>
          <p>
            <b>{title || story}</b> <span className="muted">({project}/{story})</span> will be removed for good:
          </p>
          <ul className="list-disc space-y-0.5 pl-5 text-xs">
            <li>a running or queued job for it is stopped first;</li>
            <li>its script, voice audio, keyframes, motion clips, temporary renders, final video and logs are deleted from disk;</li>
            <li>its job history is removed.</li>
          </ul>
          <label className="flex items-start gap-2 text-xs">
            <input type="checkbox" className="mt-0.5" checked={exports} onChange={(e) => setExports(e.target.checked)} />
            <span>Also delete its exported copies in the project's <span className="kbd">output/</span> folder (MP4, captions, thumbnail, post text).</span>
          </label>
          <p className="text-xs text-rose-600 dark:text-rose-400">This cannot be undone.</p>
        </div>
      </Modal>
    </>
  );
}
