# ReelForge HTTP API

Base URL: `http://127.0.0.1:8000/api` (local only). The OpenAPI schema is at `/api/openapi.json`
(Swagger UI is disabled because it loads assets from a CDN).

**Conventions**

* Request bodies are JSON (`Content-Type: application/json`); only asset uploads use `multipart/form-data`.
* Errors: `{"error": {"code", "message", "advice": [...], "details": {...}}}` with a matching HTTP status
  (404 not found, 409 conflict / confirmation needed, 422 validation, 503 engine unavailable…).
* `409 confirmation_required` means the action would load real models on the GPU and the
  *Ask before heavy jobs* setting is on: `details.preflight` contains the report; repeat the request
  with `"confirm_heavy": true`.
* Browsers must call from the ReelForge page itself (Origin check); the `Host` header must be
  `127.0.0.1` or `localhost`.

## System

| Method | Path | Description |
|---|---|---|
| GET | `/health` | `{ok, version, mode}` |
| GET | `/system/info` | versions, paths, bind address, FFmpeg capabilities, GPU, presets, languages, profiles, stage list |
| GET | `/system/encoders` | working hardware encoders (test-encoded), the encoder the next encode would use given live VRAM (`GPU [NVENC]` / `CPU Fallback [VRAM Occupied by …]`), GPU free/total MB |
| GET | `/system/resources` | GPU (VRAM, util, temperature, GPU processes), RAM, CPU, disk |
| GET | `/system/doctor` | environment checks with status and advice |
| GET | `/events` | **SSE** stream: `resources` (2 s), `worker` (2 s), `job_event`, `download`, `scan`, `settings` |

## Settings

| Method | Path | Description |
|---|---|---|
| GET | `/settings` | `{settings: AppSettings, env: startup info}` |
| PUT | `/settings` | deep-merge patch of `AppSettings` (mode, profile, VRAM reserve, engine URLs, managed ComfyUI, encoder, download switches, stage models…). Engine URLs must be local. |

## Projects (story-type folders)

| Method | Path | Description |
|---|---|---|
| GET | `/presets` | horror, motivation, history, ai_facts, custom |
| GET | `/projects` | list + active project |
| POST | `/projects` | `{name, preset, slug?, description?, activate?}` → creates `projects/<slug>/` |
| GET | `/projects/{p}` | summary, `config.json`, stories |
| PUT | `/projects/{p}/config` | update name, description, brief defaults, stage-model overrides, brand |
| POST | `/projects/{p}/activate` | make active |
| GET | `/projects/{p}/prompts` | all prompt templates |
| PUT / DELETE | `/projects/{p}/prompts/{name}` | save `{content}` / reset to default |
| GET / POST | `/projects/{p}/brief-templates` | list / save `{name, brief}` reusable briefs |
| DELETE | `/projects/{p}/brief-templates/{name}` | delete a template |
| GET | `/projects/{p}/assets/{kind}` | kind = `music`, `fonts`, `logo`, `workflows` |
| POST | `/projects/{p}/assets/{kind}` | upload (multipart field `file`; extension + size checked) |
| DELETE | `/projects/{p}/assets/{kind}/{name}` | delete an asset |
| GET | `/projects/{p}/outputs` | exported reels grouped by name |
| GET | `/projects/{p}/files/{path}` | serve a file from `output/` or `assets/` |
| GET | `/recent` | recent stories and finished reels across projects |

## Stories

| Method | Path | Description |
|---|---|---|
| GET | `/projects/{p}/stories` | list summaries |
| POST | `/projects/{p}/stories` | create from a (partial) brief; project defaults fill the rest |
| GET | `/projects/{p}/stories/{s}` | brief, script, state, timeline, active/last job, media files, QC report, metadata |
| POST | `/projects/{p}/stories/{s}/duplicate` | new story with the same brief |
| PUT | `/projects/{p}/stories/{s}/brief` | update the brief (409 while a job runs) |
| PUT | `/projects/{p}/stories/{s}/script` | `{script, renumber}` — save an edited script (add/remove/reorder scenes) |
| PATCH | `/projects/{p}/stories/{s}/scenes/{scene}` | edit one scene's narration, caption, prompts, camera move, AI-motion flag, seed |
| POST | `/projects/{p}/stories/{s}/preflight` | `{from_stage?, until_stage?, regenerate_script?, model_map?}` → per-stage backend + model, memory fit, planned video encoder, resolved model bindings, warnings, blocking issues, time estimate |
| POST | `/projects/{p}/stories/{s}/run` | queue a run `{from_stage?, until_stage?, confirm_heavy?, regenerate_script?, force_assembly?, model_map?}` — `model_map` overrides the saved global/project models for this run only |
| POST | `/projects/{p}/stories/{s}/generate-script` | `{overwrite?, confirm_heavy?}` — run brief → script |
| POST | `/projects/{p}/stories/{s}/approve` | `{gate: "script"|"final", continue: true, confirm_heavy?}` — approve and continue the job |
| POST | `/projects/{p}/stories/{s}/scenes/{scene}/regenerate` | `{targets: ["image","voice","motion"], new_seed, confirm_heavy?}` |
| POST | `/projects/{p}/stories/{s}/export` | approve the final video and export it |
| DELETE | `/projects/{p}/stories/{s}/temp` | delete cached segments (frees disk) |
| GET | `/projects/{p}/stories/{s}/files/{path}` | serve media (HTTP Range supported for audio/video seeking) |
| GET | `/projects/{p}/stories/{s}/log?tail=400` | tail of `logs/pipeline.log` |

Stage ids: `brief, script, script_review, voiceover, timing, keyframes, motion, captions, assembly,
quality_check, final_review, export`.

## Jobs and worker

| Method | Path | Description |
|---|---|---|
| GET | `/jobs?status=&project=&story=&limit=` | list (`status=active` for unfinished jobs) |
| GET | `/jobs/{id}` | job row incl. progress, ETA, error, queue position |
| GET | `/jobs/{id}/events?after=&limit=` | event backlog (REST) |
| GET | `/jobs/{id}/stream` | **SSE** for one job (supports `Last-Event-ID`) |
| POST | `/jobs/{id}/pause` · `/resume` · `/cancel` · `/retry` | control (pause after current step; cancel immediately; retry from failed stage) |
| GET | `/worker` | running, state, pid, current job, loaded model, crashes |
| POST | `/worker/restart` | restart the worker process |
| POST | `/worker/unload` | ask Ollama/ComfyUI to unload all models (refused while a job runs) |

Event types in `job_event`: `job.status`, `job.started`, `job.completed`, `job.failed`, `job.blocked`,
`job.awaiting_approval`, `stage.started`, `stage.completed`, `stage.failed`, `stage.paused`,
`stage.cancelled`, `stage.blocked`, `model.loading`, `model.loaded`, `model.unloading`, `model.unloaded`,
`resources.preflight`, `models.plan` (the model bound to each stage for this run), `encode.backend` (GPU or CPU-fallback encoder and the reason), `progress` (`stage_progress`, `overall_progress`, `eta_seconds`, `elapsed_seconds`), `log`.

## Models

| Method | Path | Description |
|---|---|---|
| GET / POST | `/models/folders` | list / add `{path, label?, scan?}` (absolute folder **or model file** path) |
| DELETE | `/models/folders/{id}` | remove from the list (files untouched) |
| GET | `/models/folders/suggestions` | existing well-known folders (Ollama, HF cache, ComfyUI, LM Studio) |
| GET / POST | `/models/scan` | scan status / start a read-only rescan `{folder_ids?}` |
| GET | `/models?kind=` | detected models + hardware budget |
| GET | `/models/{id}` | one detected model |
| POST | `/models/{id}/link-comfyui` | symlink a model that lives outside ComfyUI into the right `models/` sub-folder |
| POST | `/models/{id}/use` | bind a detected model to the stage it fits (global model map); VAE / text encoders fill ComfyUI companion slots |
| GET | `/models/workflow?project=` | per-stage options (compatible flag + reasons, fit, size, VRAM), selected models, resolved bindings, presets |
| PUT | `/models/workflow` | `{model_map: {script_model, voice_model, keyframes_model, motion_model, caption_model}, scope: global\|project, project?, replace?, dry_run?}` → `422` with the reason when a model does not fit its stage; `"none"` disables motion / caption models |
| POST | `/models/workflow/presets` | `{name, description?, project?, include_stage_params?}` save the effective map (+ stage parameters) |
| POST | `/models/workflow/presets/{name}/apply` | `{scope, project?, apply_stage_params?}` load a preset |
| DELETE | `/models/workflow/presets/{name}` | delete a preset |
| GET | `/models/stages?project=` | global stage parameters, model map, project overrides, effective (resolved) config |
| PUT | `/models/stages/{llm|tts|image|video|align}` | `{config, scope: global|project, project?, replace?}` |
| GET | `/models/backends` | Ollama (version, installed, loaded + VRAM), ComfyUI (version, device, VRAM, GGUF nodes), OpenAI-compatible, optional packages |
| GET | `/models/comfyui/templates` | workflow templates (+ model options & problems when ComfyUI runs) |
| GET | `/models/tts/voices` | voices of the configured TTS backend |
| GET | `/models/recommendations` | low-VRAM catalog with fit for this hardware and "found" markers |

## Downloads (approval required)

| Method | Path | Description |
|---|---|---|
| GET | `/downloads/catalog` | recommended entries + policy switches |
| POST | `/downloads/inspect` | `{catalog_id | hf_repo+hf_file | url | ollama_model}` → URL(s), publisher, tier, license, gated, size, sha256, destinations, policy verdict |
| POST | `/downloads` | same source + `{dest_folder, approve: true, acknowledge_third_party?}` |
| GET | `/downloads` | list with progress |
| POST | `/downloads/{id}/pause` · `/resume` · `/cancel` (`{delete_partial}`) · `/verify` | control |
| DELETE | `/downloads/{id}` | remove the record |
| GET | `/llm/models` | live LM Studio + Ollama models: provider, loaded, quantisation, size estimate, `safe`/`tight`/`high` memory risk |
| POST | `/llm/test` | `{model_id}` 1-token ping; `{ok, status, latency_ms, error, load_failure}` |
| POST | `/llm/use-for-all` | `{model_id, retry_job_id?}` one text model everywhere; optionally retry a failed job from its stage |
| POST | `/llm/sanitize` · GET/DELETE `/llm/sanitizer-report` | migrate saved models the server no longer offers; what was changed |
| DELETE | `/projects/{p}/stories/{s}?delete_exports=true` | abort its job, delete job rows + story folder (+ exports) |
| GET | `/system/services` · POST `/system/services/{id}/start` · POST `/system/services/fix-all` · PUT `/system/services/{id}/path` | self-healing service launcher |
| GET | `/system/resources/detail` | dashboard hub: GPU/RAM/CPU, disks, storage breakdown, loaded models, per-stage assignments, services |
| POST | `/system/cache/clear` | delete story temp folders + data/cache (skips running stories) |
| POST | `/downloads/check-destination` | `{path, size_bytes?}` → exists / will_create / writable / free space / registered / problems (any folder is allowed) |

## File system (folder picker)

| Method | Path | Description |
|---|---|---|
| GET | `/fs/roots` | home, Documents, Downloads, drives |
| GET | `/fs/browse?path=` | sub-folder names only (read-only) |
