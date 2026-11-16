import { AlertTriangle, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../api/client";
import { useLlmModels } from "../api/hooks";
import type { Job, LlmModel } from "../api/types";
import { useToast } from "./feedback";
import { ModelPicker, type PickerOption } from "./ModelPicker";
import { Spinner } from "./ui";

/**
 * Shown when the text model could not be loaded (LM Studio SIGSEGV / 400 invalid_request_error, Ollama out of
 * memory). Pick a smaller model and retry the failed stage in one click - earlier stages are kept.
 */
export function ModelLoadRecovery({ job, onDone }: { job: Job; onDone: () => void }) {
  const models = useLlmModels();
  const toast = useToast();
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const failed = String(job.error?.details?.model ?? "");
  const options: PickerOption[] = useMemo(
    () =>
      (models.data?.models ?? [])
        .filter((m: LlmModel) => m.model !== failed)
        .sort((a, b) => (a.vram_gb ?? 99) - (b.vram_gb ?? 99))
        .map((m) => ({
          id: m.id,
          name: m.model,
          group: m.provider_label,
          sub: m.label,
          badges: [
            m.loaded ? { text: "Loaded", tone: "success" as const } : { text: "Ready", tone: "neutral" as const },
            { text: m.risk === "safe" ? "Safe" : m.risk === "tight" ? "Tight" : m.risk === "high" ? "OOM risk" : "?", tone: m.risk === "safe" ? ("success" as const) : m.risk === "tight" ? ("warning" as const) : m.risk === "high" ? ("danger" as const) : ("neutral" as const) },
          ],
          disabled: m.risk === "high",
          reason: "Too large for this PC",
        })),
    [models.data, failed],
  );
  const suggested = options.find((o) => !o.disabled)?.id ?? "";
  const pick = choice || suggested;
  const go = async () => {
    setBusy(true);
    try {
      const r = await api<{ name: string }>("/llm/use-for-all", { body: { model_id: pick, retry_job_id: job.id } });
      toast.success("Saved & Active — retrying", `${r.name} will write the script. Earlier progress is kept.`);
      onDone();
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div role="alert" className="rounded-xl border border-amber-300 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950/30">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 size-5 shrink-0 text-amber-600" />
        <div className="min-w-0 flex-1 space-y-3">
          <div>
            <div className="font-semibold">The script model could not be loaded{failed ? `: ${failed}` : ""}</div>
            <p className="muted text-xs">
              The server's exact answer is shown below. This usually means the model is too big for your GPU / RAM and the server crashed while loading it. Choose a smaller one and retry — nothing finished so far is lost.
            </p>
          </div>
          {models.isLoading ? (
            <Spinner />
          ) : options.length === 0 ? (
            <p className="text-sm">No other model was found. Start LM Studio or Ollama, load a smaller model (for example a 4B), then <button className="underline" onClick={() => models.refetch()}>check again</button>.</p>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <div className="w-full max-w-md">
                <ModelPicker value={pick} onChange={setChoice} options={options} ariaLabel="Smaller model" unsetLabel="Choose a smaller model…" />
              </div>
              <button className="btn btn-primary" disabled={!pick || busy} onClick={go}>
                {busy ? <Spinner /> : <RotateCcw className="size-4" />} Use this model & retry
              </button>
              <button className="btn btn-sm" onClick={() => models.refetch()}>Refresh models</button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
