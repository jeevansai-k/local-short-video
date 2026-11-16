# Web UI

React 19 + TypeScript + Vite 7 + Tailwind CSS 4, TanStack Query for server state, react-router, lucide icons.
The compiled UI (`frontend/dist/`) is committed, so running ReelForge needs only Python and FFmpeg.

## Pages

| Route | Page | What it does |
|---|---|---|
| `/` | Dashboard | active project, active jobs with progress, recent stories, finished reels, system check; onboarding tiles (create a preset project) when there are no projects |
| `/projects`, `/projects/:p` | Projects | list/create story-type folders; tabs: Stories (open, duplicate), Defaults (brief defaults), Prompts (edit/reset templates), Assets (music, fonts, logo + brand position/opacity, custom ComfyUI workflows), Outputs (exported files) |
| `/studio?new=1` | Story Studio — new | brief form (idea / topic / full script, type, language, tone, length, voice, speed, style chips, aspect ratio, motion, quality profile, captions, music, advanced), load brief template, *Create & write script* |
| `/studio/:p/:s` | Story Studio — edit | brief summary/editor, save as template, script editor: title, hook, visual bible, scene cards (narration with word count/seconds, image prompt, motion prompt, camera move, on-screen text, AI-motion toggle, caption override; add/delete/reorder), publishing text; *Approve & produce video* |
| `/pipeline`, `/pipeline/:p/:s` | Pipeline | overall + current-step progress bars, elapsed/ETA, queue position; 12-stage timeline with durations/messages/warnings; scene grid (keyframes + per-scene voice/image/clip status); current-model card (loading/loaded/unloading, VRAM); video-encoder card (`GPU [NVENC]` / `CPU Fallback [VRAM Occupied by …]` and why); resources (VRAM sparkline, temperature, RAM, disk); live log (filter, follow, copy); pause / resume / cancel / retry; error panel with fixes; approval prompts |
| `/review`, `/review/:p/:s` | Review & Export | 9:16 player, narration player, per-scene cards (keyframe or clip preview, scene audio, edit narration/prompts/caption, *New image* / *Re-speak* / *New clip*), QC report, post text with copy buttons, *Approve & export*, download links |
| `/models` | Models | tabs: Detected models (folders with browser/suggestions, scan status, table with type/format/size/VRAM/6 GB fit/missing files, *Use*), **Workflow models** (one selector per stage — script, voice, keyframes, AI motion, caption alignment — fed by the registry and live Ollama tags, incompatible models disabled with the reason, global / project scope, resolved-bindings card, saved presets), Stage parameters (LLM context/temperature/tokens, TTS provider, diffusion steps/CFG/sampler/scheduler, video steps/CFG/fps, ASR device/compute type/beam/VAD; model identity is locked when a stage model is assigned), Engines (Ollama, ComfyUI, OpenAI-compatible, packages, *Unload all*), Recommended for 6 GB |
| `/downloads` | Downloads | policy switches, active/finished downloads (pause/resume/cancel/verify), catalog by stage with tier badges, custom source; approval dialog with URL, license, size, sha256, third-party acknowledgement and a destination picker for **any folder** (type or Browse…, live check: will be created / writable / free space / will be registered) |
| `/` | Dashboard (resources hub) | the **System & AI resources** panel replaces *Recent stories*: live VRAM / utilisation / temperature, RAM and CPU, worker, free disk and the AI-models / stories / exports / temp breakdown with **Clear Temp Cache**, models loaded now, active model per stage and service pills with **Fix & Re-Check All** |
| `/settings` | Settings | memory safety options, engine URLs, managed ComfyUI, **video & audio encoding** (codec, GPU/CPU backend, NVENC VRAM threshold, CRF, preset, threads, AAC bitrate, loudness; live "next encode would use…" with hardware test results), worker controls, startup info, system check |

## Components

`src/components/`:

* `Layout` — sidebar (drawer on small screens), top bar with project switcher + folder path, VRAM/RAM/disk
  meters, theme toggle, worker status.
* `ui.tsx` — Card, Badge/StatusBadge, ProgressBar (striped while running), Modal (focus + Esc),
  Toggle (switch role), Tabs, Select, Field, CopyButton, EmptyState, Stat, Spinner.
* `feedback.tsx` — toasts, `ErrorCallout` (message + "How to fix" advice + technical details), `Notice`.
* `HeavyConfirm.tsx` — `useHeavyAction().run(fn)`: retries an action with `confirm_heavy` after showing the
  preflight report (per-stage model, fit, warnings, blocking issues, time estimate).
* `BriefForm.tsx`, `FolderBrowser.tsx` (server-side read-only folder picker), `LogViewer.tsx`.

`src/api/`: typed `api()` client with `ApiError`, TanStack Query hooks, one shared `EventSource`
(`/api/events`) feeding resources/worker/scan/download state and job events to the pages.

## Develop the UI

```bash
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173, proxies /api to http://127.0.0.1:8000
```

Run the backend with `RF_DEV=true` in `.env` so it accepts the Vite origin. Before committing:

```bash
npm run build      # type-checks (tsc --noEmit) and writes frontend/dist
```

Accessibility: labelled form fields, visible focus rings, `aria-live` logs/toasts, `role="progressbar"` with
values, keyboard-closable dialogs, light and dark themes, layouts from 360 px wide upwards.
