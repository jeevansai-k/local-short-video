import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import { useSystemInfo, useVoices } from "../api/hooks";
import type { Brief } from "../api/types";
import { STRUCTURE_LABEL, detectFullScript } from "../lib/fullScript";
import { Notice } from "./feedback";
import { Field, Select, Tabs, Toggle, cx } from "./ui";

const STYLE_CHIPS = [
  "cinematic photorealistic, dramatic lighting, film grain",
  "dark horror film still, low-key lighting, desaturated",
  "historical oil painting, chiaroscuro, museum quality",
  "clean futuristic 3D render, neon accents, studio lighting",
  "anime illustration, vibrant colors, detailed background",
  "watercolor storybook illustration, soft pastel palette",
];

type Patch = (p: Partial<Brief>) => void;

export function BriefForm({ value, onChange, project, showIdea = true }: { value: Partial<Brief>; onChange: Patch; project?: string | null; showIdea?: boolean }) {
  const info = useSystemInfo();
  const voices = useVoices();
  const music = useQuery({
    queryKey: ["assets", project, "music"],
    enabled: !!project,
    queryFn: () => api<{ name: string }[]>(`/projects/${project}/assets/music`),
  });
  const b = value;
  const set = (k: keyof Brief, v: any) => onChange({ [k]: v } as Partial<Brief>);
  const mode = (b.input_mode ?? "idea") as "idea" | "topic" | "full_script";
  const signal = useMemo(() => detectFullScript(b.idea ?? ""), [b.idea]);
  const [dismissed, setDismissed] = useState(false);
  const [auto, setAuto] = useState(false);
  useEffect(() => {
    // a pasted script (markers, timestamps, several paragraphs or 90+ words) switches to the fast track by itself;
    // the notice offers an Undo for a long idea that is not a finished script
    if (showIdea && mode !== "full_script" && signal.likely && !dismissed) {
      onChange({ input_mode: "full_script" } as Partial<Brief>);
      setAuto(true);
    }
  }, [signal.likely, mode, dismissed, showIdea]); // eslint-disable-line react-hooks/exhaustive-deps
  const nested = (k: "voice" | "captions" | "music", patch: Record<string, any>) => onChange({ [k]: { ...(b[k] as any), ...patch } } as Partial<Brief>);
  const presets = info.data?.presets ?? [];
  const langs = info.data?.languages ?? { en: "English" };
  const voiceOpts = (voices.data?.voices ?? []).map((v) => ({ value: v.id, label: `${v.name}${v.language ? ` (${v.language})` : ""}${v.gender ? ` · ${v.gender}` : ""}` }));
  const curVoice = b.voice?.voice_id ?? "";
  if (curVoice && !voiceOpts.find((o) => o.value === curVoice)) voiceOpts.unshift({ value: curVoice, label: `${curVoice} (used by real TTS)` });
  voiceOpts.unshift({ value: "", label: "Default voice" });
  const trackOpts = [
    ...Object.entries(info.data?.builtin_tracks ?? {}).map(([k, label]) => ({ value: `builtin:${k}`, label: `Built-in: ${label}` })),
    ...(music.data ?? []).map((m) => ({ value: m.name, label: `Project: ${m.name}` })),
  ];
  return (
    <div className="space-y-5">
      {showIdea && (
        <div className="space-y-3">
          <Tabs
            value={(b.input_mode ?? "idea") as "idea" | "topic" | "full_script"}
            onChange={(v) => {
              // choosing Idea / Topic yourself is final: never switch back to the fast track behind your back
              if (v !== "full_script") {
                setDismissed(true);
                setAuto(false);
              }
              set("input_mode", v);
            }}
            items={[
              { id: "idea", label: "Story idea" },
              { id: "topic", label: "Topic / facts" },
              { id: "full_script", label: "I already have a full script" },
            ]}
          />
          {auto && mode === "full_script" && (
            <Notice tone="info" title="Full script detected">
              {signal.reason} — your text will be used as written: the AI script writer and the script approval are skipped and production starts at the voiceover. <button className="underline" onClick={() => { setDismissed(true); setAuto(false); set("input_mode", "idea"); }}>Undo: treat it as an idea</button>
            </Notice>
          )}
          {!auto && mode !== "full_script" && signal.likely && !dismissed && (
            <Notice tone="info" title="This looks like a finished script">
              {signal.reason}. Use it exactly as written? The AI script writer and the script-approval step are skipped.
              <span className="mt-2 flex gap-2">
                <button className="btn btn-sm btn-primary" onClick={() => set("input_mode", "full_script")}>Use as my script</button>
                <button className="btn btn-sm" onClick={() => setDismissed(true)}>No, it is an idea</button>
              </span>
            </Notice>
          )}
          {mode === "full_script" && (
            <div className="muted rounded-lg border border-zinc-200 px-3 py-2 text-xs dark:border-zinc-800">
              <b>Fast track.</b> Your words are never rewritten and no AI model is called for the script. It is {STRUCTURE_LABEL[signal.structure]}.
              <i> Script &amp; Scene Plan</i> and <i>Script Approval</i> are marked <b>Skipped (User Script Provided)</b>, and production starts at the <b>Voiceover</b>.
              Recognised layouts: <span className="kbd">[Scene 2]</span>, <span className="kbd">0:05 text</span>, blank-line paragraphs, or plain prose.
            </div>
          )}
          <textarea
            className="input min-h-[120px] font-normal"
            rows={b.input_mode === "full_script" ? 12 : 5}
            placeholder={
              b.input_mode === "full_script"
                ? "Paste your finished script, e.g.\n[Scene 1]\nThe museum was silent…\n\n[Scene 2]\nThen a statue moved…"
                : b.input_mode === "topic"
                  ? "e.g. How lighthouses warned ships before electricity"
                  : "e.g. A night guard notices the museum statues have moved every morning…"
            }
            value={b.idea ?? ""}
            onChange={(e) => set("idea", e.target.value)}
            aria-label="Story idea"
          />
          <Field label="Working title (optional)">
            <input className="input" value={b.title ?? ""} onChange={(e) => set("title", e.target.value)} placeholder={mode === "full_script" ? "Leave empty to use a “Title:” line or the first sentence" : "Leave empty to let the writer choose"} />
          </Field>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Story type">
          <Select
            value={b.story_type ?? "custom"}
            onChange={(v) => set("story_type", v)}
            options={[...presets.map((p) => ({ value: p.id, label: p.name })), ...(presets.find((p) => p.id === b.story_type) || !b.story_type ? [] : [{ value: b.story_type, label: b.story_type }])]}
          />
        </Field>
        <Field label="Language">
          <Select value={b.language ?? "en"} onChange={(v) => set("language", v)} options={Object.entries(langs).map(([k, v]) => ({ value: k, label: v }))} />
        </Field>
        <Field label="Tone">
          <input className="input" value={b.tone ?? ""} onChange={(e) => set("tone", e.target.value)} placeholder="eerie, uplifting, curious…" />
        </Field>
        <Field label={`Target narration length: ${b.target_duration_s ?? 45} s (15–90)`} hint={`The script is written for ≈ 2.4 words/s (≈ ${Math.round((b.target_duration_s ?? 45) * 2.4)} words). The real length is measured from the generated audio. Reels / Shorts / TikTok: keep ≤ 90 s.`}>
          <input type="range" min={15} max={90} step={5} className="w-full accent-violet-600" value={b.target_duration_s ?? 45} onChange={(e) => set("target_duration_s", Number(e.target.value))} />
        </Field>
        <Field label="Voice">
          <Select value={curVoice} onChange={(v) => nested("voice", { voice_id: v })} options={voiceOpts} />
        </Field>
        <Field label={`Speaking rate: ${(b.voice?.speed ?? 1).toFixed(2)}× (0.70–1.30)`} hint="Rate multiplier passed to the TTS engine; 1.00 = the model's native pace.">
          <input type="range" min={0.7} max={1.3} step={0.05} className="w-full accent-violet-600" value={b.voice?.speed ?? 1} onChange={(e) => nested("voice", { speed: Number(e.target.value) })} />
        </Field>
      </div>

      <Field label="Visual style" hint="Appended to every image prompt so the reel looks consistent.">
        <textarea className="input" rows={2} value={b.visual_style ?? ""} onChange={(e) => set("visual_style", e.target.value)} />
        <div className="mt-2 flex flex-wrap gap-1.5">
          {STYLE_CHIPS.map((s) => (
            <button key={s} type="button" className="btn btn-sm btn-ghost border border-dashed border-zinc-300 dark:border-zinc-700" onClick={() => set("visual_style", s)}>
              {s.split(",")[0]}
            </button>
          ))}
        </div>
      </Field>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Aspect ratio">
          <Select
            value={b.aspect_ratio ?? "9:16"}
            onChange={(v) => set("aspect_ratio", v)}
            options={[
              { value: "9:16", label: "9:16 vertical (1080×1920) – Reels, Shorts, TikTok" },
              { value: "4:5", label: "4:5 portrait (1080×1350)" },
              { value: "1:1", label: "1:1 square (1080×1080)" },
              { value: "16:9", label: "16:9 landscape (1920×1080)" },
            ]}
          />
        </Field>
        <Field label="Scene motion" hint="Ken Burns = FFmpeg zoompan with eased pan/zoom (0 GB VRAM). AI motion = image-to-video clips through the model assigned in Models → Workflow models; clips are stretched ≤ 1.25× or ping-pong looped to fill the scene.">
          <Select
            value={b.motion_mode ?? "kenburns"}
            onChange={(v) => set("motion_mode", v)}
            options={[
              { value: "kenburns", label: "Ken Burns zoompan (no model)" },
              { value: "ai_selected", label: "AI image-to-video, flagged scenes only" },
              { value: "ai_all", label: "AI image-to-video, every scene (slow)" },
              { value: "static", label: "Static keyframes (no motion)" },
            ]}
          />
        </Field>
        <Field label="Quality profile">
          <Select
            value={b.quality_profile ?? "safe"}
            onChange={(v) => set("quality_profile", v)}
            options={(info.data?.profiles ?? []).map((p) => ({ value: p.id, label: `${p.label} — keyframes ${p.keyframe[0]}×${p.keyframe[1]}, clips ${p.video[0]}×${p.video[1]} · ${p.frames} frames` }))}
          />
        </Field>
      </div>
      {info.data && (
        <p className="muted -mt-2 text-xs">{info.data.profiles.find((p) => p.id === (b.quality_profile ?? "safe"))?.description}</p>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
          <Toggle checked={b.captions?.enabled ?? true} onChange={(v) => nested("captions", { enabled: v })} label="Burn in captions" hint="An SRT file is exported either way." />
          <div className={cx("grid gap-3 sm:grid-cols-2", !(b.captions?.enabled ?? true) && "opacity-50")}>
            <Field label="Caption style">
              <Select value={b.captions?.style ?? "bold_pop"} onChange={(v) => nested("captions", { style: v })} options={(info.data?.caption_styles ?? ["bold_pop"]).map((s) => ({ value: s, label: s.replace("_", " ") }))} />
            </Field>
            <Field label="Position">
              <Select
                value={b.captions?.position ?? "lower_third"}
                onChange={(v) => nested("captions", { position: v })}
                options={[
                  { value: "lower_third", label: "Lower third (safe zone)" },
                  { value: "center", label: "Center" },
                  { value: "upper_third", label: "Upper third" },
                ]}
              />
            </Field>
            <Field label={`Max words per caption block: ${b.captions?.max_words ?? 4} (1–8)`} hint="Blocks also stop at ≈ 18 characters per line, 2 lines and 0.6–2.5 s on screen.">
              <input type="range" min={1} max={8} className="w-full accent-violet-600" value={b.captions?.max_words ?? 4} onChange={(e) => nested("captions", { max_words: Number(e.target.value) })} />
            </Field>
            <div className="space-y-2 pt-5">
              <Toggle checked={b.captions?.highlight_words ?? true} onChange={(v) => nested("captions", { highlight_words: v })} label="Highlight spoken word" />
              <Toggle checked={b.captions?.uppercase ?? false} onChange={(v) => nested("captions", { uppercase: v })} label="UPPERCASE" />
            </div>
          </div>
        </div>
        <div className="space-y-3 rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
          <Toggle checked={b.music?.enabled ?? false} onChange={(v) => nested("music", { enabled: v })} label="Background music" hint="Looped, faded and mixed with the narration, then normalised to the loudness target in Settings." />
          <div className={cx("grid gap-3 sm:grid-cols-2", !(b.music?.enabled ?? false) && "opacity-50")}>
            <Field label="Track" hint={project ? "Upload your own tracks in Projects → Assets." : undefined} className="sm:col-span-2">
              <Select value={b.music?.track ?? "builtin:ambient_pad"} onChange={(v) => nested("music", { track: v })} options={trackOpts} />
            </Field>
            <Field label={`Music gain: ${b.music?.volume_db ?? -20} dB (−40…−6)`} hint="Applied to the track before ducking and the final loudnorm pass.">
              <input type="range" min={-40} max={-6} className="w-full accent-violet-600" value={b.music?.volume_db ?? -20} onChange={(e) => nested("music", { volume_db: Number(e.target.value) })} />
            </Field>
            <div className="pt-5">
              <Toggle checked={b.music?.ducking ?? true} onChange={(v) => nested("music", { ducking: v })} label="Sidechain-duck under voice" hint="sidechaincompress: threshold 0.03, ratio 8:1, attack 20 ms, release 400 ms." />
            </div>
          </div>
        </div>
      </div>

      <details className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
        <summary className="cursor-pointer text-sm font-medium">Advanced</summary>
        <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Toggle checked={b.auto_approve ?? false} onChange={(v) => set("auto_approve", v)} label="Skip approval steps" hint="Run straight through script and final review (good for batches)." />
          <Toggle checked={b.fit_to_duration ?? false} onChange={(v) => set("fit_to_duration", v)} label="Fit voice to target length" hint="If the narration is > 15 % off the target, re-synthesises once with the speaking rate clamped to 0.85–1.20×." />
          <Field label={`Silence between scenes: ${(b.scene_gap_s ?? 0.25).toFixed(2)} s (0–1)`}>
            <input type="range" min={0} max={1} step={0.05} className="w-full accent-violet-600" value={b.scene_gap_s ?? 0.25} onChange={(e) => set("scene_gap_s", Number(e.target.value))} />
          </Field>
          <Field label="Base RNG seed (integer, optional)" hint="Per-scene seeds are derived from it. Same seed + prompts + model + sampler settings = same keyframes.">
            <input className="input" type="number" value={b.seed ?? ""} onChange={(e) => set("seed", e.target.value === "" ? null : Number(e.target.value))} />
          </Field>
          <Field label="Notes" className="sm:col-span-2">
            <input className="input" value={b.notes ?? ""} onChange={(e) => set("notes", e.target.value)} />
          </Field>
        </div>
      </details>
    </div>
  );
}
