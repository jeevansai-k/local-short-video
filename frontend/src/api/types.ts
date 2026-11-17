// Types mirroring the ReelForge backend (reelforge/schemas/*).

export type AspectRatio = "9:16" | "4:5" | "1:1" | "16:9";
export type CameraMove = "zoom_in" | "zoom_out" | "pan_left" | "pan_right" | "pan_up" | "pan_down" | "static";
export type MotionMode = "kenburns" | "ai_selected" | "ai_all" | "static";
export type Profile = "safe" | "balanced" | "quality";

export interface VoiceSettings { voice_id: string; speed: number }
export interface CaptionSettings {
  enabled: boolean; style: "bold_pop" | "clean" | "minimal" | "horror"; highlight_words: boolean;
  uppercase: boolean; position: "lower_third" | "center" | "upper_third"; max_words: number;
  font: string | null; font_size: number | null;
}
export interface MusicSettings {
  enabled: boolean; track: string; volume_db: number; ducking: boolean; fade_in_s: number; fade_out_s: number;
}
export interface Brief {
  schema_version?: number;
  title: string;
  input_mode: "idea" | "topic" | "full_script";
  idea: string;
  story_type: string;
  language: string;
  tone: string;
  target_duration_s: number;
  voice: VoiceSettings;
  visual_style: string;
  aspect_ratio: AspectRatio;
  motion_mode: MotionMode;
  captions: CaptionSettings;
  music: MusicSettings;
  quality_profile: Profile;
  auto_approve: boolean;
  fit_to_duration: boolean;
  scene_gap_s: number;
  seed: number | null;
  notes: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface Scene {
  id: string;
  narration: string;
  caption_text: string | null;
  on_screen_text: string | null;
  image_prompt: string;
  negative_prompt: string | null;
  motion_prompt: string;
  camera_move: CameraMove;
  use_ai_motion: boolean;
  duration_hint_s: number | null;
  seed: number | null;
}
export interface PublishMeta {
  title: string; description: string; hashtags: string[]; thumbnail_text: string; thumbnail_scene: string | null;
}
export interface Script {
  schema_version?: number;
  title: string;
  hook: string;
  language: string;
  visual_bible: string;
  scenes: Scene[];
  publish: PublishMeta;
  generated_by: Record<string, unknown>;
  edited_by_user: boolean;
  updated_at?: string | null;
}

export type StageStatus =
  | "pending" | "running" | "done" | "skipped" | "failed" | "stale" | "awaiting_approval" | "approved"
  | "blocked" | "cancelled" | "paused";

export interface ItemState {
  status: StageStatus; fingerprint: string | null; output: string | null; seed: number | null;
  duration_s: number | null; notes: string[]; error: string | null; attempts: number; updated_at: string | null;
}
export interface StageState {
  status: StageStatus; started_at: string | null; finished_at: string | null; duration_s: number | null;
  attempts: number; message: string | null; error: ApiErrorPayload | null; backend: string | null;
  model: string | null; fingerprint: string | null; warnings: string[]; items: Record<string, ItemState>;
}
export interface StoryState {
  story_id: string; project: string; stages: Record<string, StageState>;
  approvals: Record<string, { approved: boolean; at: string | null; by: string; fingerprint: string | null }>;
  force_regen: Record<string, string[]>; outputs: Record<string, string>; last_job_id: string | null;
  exported_at: string | null; updated_at: string | null;
}
export interface WordTiming { w: string; start: number; end: number }
export interface TimelineScene {
  id: string; index: number; start: number; end: number; audio_file: string; audio_duration: number;
  gap_after: number; words: WordTiming[];
}
export interface Timeline {
  total_duration: number; width: number; height: number; fps: number; target_duration: number | null;
  deviation_pct: number | null; word_timing_source: string; scenes: TimelineScene[];
}

export interface ApiErrorPayload { code: string; message: string; advice: string[]; details: Record<string, any> }

export type JobStatus =
  | "queued" | "running" | "cancelling" | "paused" | "awaiting_approval" | "blocked" | "completed" | "failed"
  | "cancelled" | "interrupted";
export interface Job {
  id: string; project: string | null; story: string | null; kind: string; status: JobStatus;
  plan: Record<string, any>; current_stage: string | null; stage_progress: number; overall_progress: number;
  message: string | null; control: string | null; error: ApiErrorPayload | null; eta_seconds: number | null;
  attempt: number; created_at: number; started_at: number | null; updated_at: number | null;
  finished_at: number | null; queue_position?: number | null;
}

export interface JobEvent {
  type: "job_event"; id: number; job_id: string; ts: number; event: string; stage: string | null;
  level: "debug" | "info" | "warning" | "error"; message: string; data: Record<string, any>;
}

export interface StorySummary {
  id: string; project: string; project_name?: string; title: string; idea: string; story_type: string | null;
  target_duration_s: number | null; status: string; has_script: boolean; has_final: boolean; poster: string | null;
  scene_count: number; created_at: string | null; updated_at: number; exported_at: string | null;
  last_job_id: string | null;
}
export interface MediaFile { name: string; path: string; size: number; mtime: number }
export interface QCCheck { id: string; label: string; status: "pass" | "warn" | "fail"; detail: string }
export interface StoryDetail {
  summary: StorySummary; brief: Brief; script: Script | null; state: StoryState; timeline: Timeline | null;
  job: Job | null; files: Record<string, MediaFile[]>;
  qc_report: { overall: string; counts: Record<string, number>; checks: QCCheck[]; duration: number } | null;
  metadata: Record<string, any> | null; path: string; brief_changed_since_script: boolean;
}

export interface ProjectSummary {
  slug: string; name: string; preset: string; description: string; path: string; story_count: number;
  reel_count: number; created_at: string | null; updated_at: string | null;
}
export interface BrandSettings {
  logo_enabled: boolean; logo_file: string; position: string; opacity: number; scale: number;
}
export interface ProjectConfig {
  name: string; slug: string; preset: string; description: string; defaults: Partial<Brief>;
  stage_models: Record<string, Record<string, any>>; model_map?: Partial<ModelMap>; brand: BrandSettings;
}
export interface Preset { id: string; name: string; description: string; defaults: Partial<Brief> }

export interface StageInfo { id: string; title: string; description: string; kind: string; engine: string; heavy: boolean }
export interface SystemInfo {
  version: string; python: string; platform: string;
  paths: Record<string, string>; bind: { host: string; port: number; loopback: boolean }; offline: boolean;
  ffmpeg: Record<string, any> | null; ffmpeg_error: ApiErrorPayload | null; gpu: GpuInfo; presets: Preset[];
  languages: Record<string, string>; aspect_ratios: Record<string, [number, number]>; camera_moves: CameraMove[];
  caption_styles: string[]; builtin_tracks: Record<string, string>;
  profiles: { id: Profile; label: string; description: string; keyframe: [number, number]; video: [number, number]; frames: number }[];
  stages: StageInfo[];
}
export interface GpuInfo {
  available: boolean; name: string; total_gb: number; used_gb: number; free_gb: number; util_pct: number | null;
  temp_c: number | null; driver: string; source: string; processes: { pid: number; name: string; used_gb: number | null }[];
}
export interface Resources {
  ts: number; gpu: GpuInfo; ram: { total_gb: number; available_gb: number; used_pct: number };
  cpu: { pct: number; cores: number }; disk: Record<string, { path: string; free_gb: number; total_gb: number }>;
}
export interface WorkerStatus {
  running: boolean; managed: boolean; pid: number | null; worker_id: string | null; state: string | null;
  current_job: string | null; loaded_model: { stage?: string; backend?: string; model?: string; engine?: string; loading?: boolean } | null;
  last_seen: number | null; crashes: number; message: string;
}

export interface StageModels {
  llm: { backend: "ollama" | "openai_compat"; model: string; num_ctx: number; temperature: number; max_tokens: number };
  tts: { backend: "kokoro_onnx" | "piper"; model_path: string; voices_path: string; default_voice: string; use_gpu: boolean; piper_binary: string };
  image: { backend: "comfyui"; template: string; models: Record<string, string>; steps: number | null; cfg: number | null; sampler: string | null; scheduler: string | null; negative_prompt: string };
  video: { backend: "none" | "comfyui"; template: string; models: Record<string, string>; steps: number | null; cfg: number | null; fps: number; max_ai_scenes: number };
  align: { backend: "script" | "faster_whisper"; model_path: string; device: "cpu" | "cuda"; compute_type: "int8" | "int8_float16" | "float16" | "float32"; beam_size: number; vad_filter: boolean };
}
export interface AppSettings {
  default_profile: Profile; vram_reserve_gb: number; auto_degrade_on_oom: boolean;
  require_heavy_confirmation: boolean; free_other_engines: boolean; allow_downloads: boolean;
  allow_third_party_downloads: boolean; ollama_url: string; openai_compat_url: string;
  comfyui: { url: string; managed: boolean; command: string; cwd: string; stop_after_use: boolean; start_timeout_s: number };
  video_codec: "h264" | "hevc"; encode_backend: "auto" | "nvenc" | "vaapi" | "videotoolbox" | "cpu";
  encode_min_free_vram_mb: number; x264_preset: string; crf: number; ffmpeg_threads: number;
  audio_bitrate_kbps: number; loudness_lufs: number; true_peak_db: number;
  service_paths: Record<string, string>;
  active_project: string | null; recycle_worker: boolean | null; stage_models: StageModels; model_map: ModelMap;
}
export interface EnvInfo {
  host: string; port: number; projects_dir: string; data_dir: string; models_dir: string; offline: boolean;
  allow_remote_backends: boolean; dev: boolean; hf_token_set: boolean; autostart_worker: boolean;
}

export type ModelMapKey = "script_model" | "voice_model" | "keyframes_model" | "motion_model" | "caption_model";
export type ModelMap = Record<ModelMapKey, string | null>;
export interface WorkflowOption {
  fixable?: "link_comfyui" | null;
  provider: string; loaded: boolean | null; risk: "safe" | "tight" | "high" | "unknown" | string; risk_label: string | null; live_server: boolean;
  id: string; name: string; family: string; format: string; quant: string; params: number | string | null;
  size_gb: number | null; vram_gb: number | null; fit: string; fit_label: string | null; path: string; live: boolean;
  compatible: boolean; errors: string[]; warnings: string[];
}
export interface WorkflowStage {
  key: ModelMapKey; stage: string; label: string; optional: boolean; selected: string | null;
  source: "global" | "project" | null; problem: string | null; options: WorkflowOption[];
}
export interface WorkflowPreset { model_map: Partial<ModelMap>; stage_models: Record<string, any>; description: string; saved_at: number }
export interface Workflow {
  project: string | null; global_map: ModelMap; project_map: Partial<ModelMap>; effective_map: Partial<ModelMap>;
  stages: WorkflowStage[]; ollama_reachable: boolean; presets: Record<string, WorkflowPreset>;
  folders: { id: number; path: string; label: string; model_count: number; exists: boolean }[]; comfyui_models_dir: string | null;
  resolved: { ok: boolean; bindings?: { key: string; stage: string; model_id: string; name: string; backend: string | null }[]; warnings?: string[]; error?: string; advice?: string[] };
  validation?: Record<string, { ok: boolean; errors: string[]; warnings: string[] }>;
}
export interface EncoderChoice {
  encoder: string; codec: string; api: string; hardware: boolean; label: string; reason: string; fallback: boolean; vaapi_device: string | null;
}
export interface EncodersReport {
  detected: { encoder: string; api: string; codec: string; working: boolean; detail: string }[];
  plan: (EncoderChoice & { error?: string }) | null; cpu_encoders?: Record<string, boolean>;
  gpu?: { available: boolean; name: string; free_mb: number; total_mb: number }; ffmpeg_error?: ApiErrorPayload;
}
export interface DestinationCheck {
  path: string; ok: boolean; exists?: boolean; will_create: boolean; writable: boolean; free_bytes?: number | null;
  needed_bytes?: number | null; enough_space?: boolean; problems: string[]; registered?: boolean;
}

export interface DetectedModel {
  id: string; name: string; path: string; kind: string; family: string; format: string; quant: string;
  size_bytes: number; weights_gb: number; params: number | null; vram_gb: number | null;
  compat: { status: "ok" | "offload" | "too_large" | "cpu_only" | "unknown"; label: string; notes: string[] };
  usable_with: string[]; stages: string[]; comfy: { folder: string; name: string; role: string } | null;
  incomplete: boolean; warnings: string[]; missing: string[]; details: Record<string, any>; demo: boolean; folder_id: number;
}
export interface ModelFolder { id: number; path: string; label: string; added_at: number; last_scan_at: number | null; builtin: number; exists: boolean; model_count: number }
export interface ScanStatus { running: boolean; folder: string | null; files_seen: number; models_found: number; started_at: number | null; finished_at: number | null; message: string; errors: string[] }
export interface Hardware { gpu_detected: boolean; gpu_name: string; vram_total_gb: number; vram_budget_gb: number; ram_total_gb: number; offload_ram_gb: number }

export interface Template {
  id: string; kind: "image" | "video"; title: string; description: string; family: string;
  requires_custom_nodes: string[]; required_models: Record<string, { node: string; input: string; default: string; folder: string; label?: string }>;
  defaults: Record<string, any>; vram_gb: number | null; ram_gb: number | null; size_multiple: number; fps: number | null;
  notes: string[]; source: string; model_options?: Record<string, string[] | null>; problems?: string[];
}

export interface CatalogEntry {
  id: string; stage: string; title: string; recommended: boolean; description: string;
  source: { type: string; repo?: string; file?: string; url?: string; model?: string; files?: string[]; publisher?: string };
  size_bytes: number | null; license: string; tier: "official" | "community" | "third_party"; dest_hint?: string;
  companions?: string[]; vram_gb?: number; ram_gb?: number; installed?: boolean; fit?: string;
}
export interface DownloadRow {
  id: string; kind: string; status: string; url: string | null; dest: string | null; total: number | null;
  downloaded: number; sha256: string | null; error: string | null; created_at: number; updated_at: number;
  data: { title?: string; tier?: string; license?: string; speed?: number; phase?: string; ollama_model?: string };
}
export interface InspectResult {
  source: Record<string, any>; entry: CatalogEntry | null; files: { file: string; url: string; size_bytes: number | null; sha256: string | null }[];
  license: string; tier: string; publisher: string; gated: boolean; needs_token: boolean; repo_url?: string;
  total_bytes: number | null; policy: { allowed: boolean; reason: string | null; needs_third_party_ack: boolean };
  destinations: { label: string; path: string }[]; default_folder?: string; ollama_model?: string; note?: string; page_url?: string;
}

export interface PreflightStage {
  stage: string; title: string; kind: string; est_seconds: number; backend: string | null; model: string | null;
  engine: string; fit: "ok" | "offload" | "blocked"; need_gb?: number | null; warnings: string[]; blocking: string[]; note?: string;
  encoder?: EncoderChoice;
}
export interface Preflight {
  project: string; story: string; bindings: { key: string; stage: string; model_id: string; name: string; backend: string | null }[]; profile: string; profile_label: string; stages: PreflightStage[];
  est_total_seconds: number; heavy_real: boolean; requires_confirmation: boolean; blocking: string[]; warnings: string[];
  system: { gpu: GpuInfo; ram_available_gb: number; disk_free_gb: number }; ai_motion_scenes: string[];
}

export interface DoctorCheck { id: string; label: string; status: "ok" | "warn" | "error" | "info"; detail: string; advice: string[] }

export interface LlmModel {
  id: string; model: string; provider: "lmstudio" | "ollama"; provider_label: string; loaded: boolean | null; quant: string;
  params_b: number | null; vram_gb: number | null; risk: "safe" | "tight" | "high" | "unknown"; label: string; selectable: boolean;
}
export interface LlmDiscovery {
  hardware: { gpu: string; vram_total_gb: number; vram_free_gb: number; budget_gb: number; ram_gb: number; gpu_available: boolean };
  providers: Record<string, { url: string; reachable: boolean; error: string | null }>;
  models: LlmModel[]; suggested: string | null; at: number;
}
export interface LlmTestResult { ok: boolean; status: number; latency_ms: number; error: string | null; load_failure: boolean; model: string }
export interface SanitizerEntry { at: number; scope: string; field: string; from: string; to: string; reason: string }

export interface ServiceStatus {
  id: string; label: string; status: "ok" | "offline" | "missing" | "warn" | "info"; detail: string; can_start: boolean;
  needs_path: boolean; binary: string | null; used: boolean; log_tail: string[]; advice: string[]; url?: string;
}
export interface ServiceStartResult {
  service: string; started: boolean; healthy: boolean; detail: string; pid: number | null; exit_code: number | null;
  needs_path: boolean; seconds: number; log_tail: string[]; status?: ServiceStatus;
}
export interface FixAllResult {
  results: ServiceStartResult[]; skipped: { service: string; reason: string }[]; services: ServiceStatus[]; all_healthy: boolean;
}

export interface ResourcesDetail {
  gpu: GpuInfo; ram: { total_gb: number; available_gb: number; used_pct: number }; cpu: { pct: number; cores: number };
  disk: Record<string, { path: string; free_gb: number; total_gb: number }>;
  worker: { running: boolean; state: string | null; pid: number | null; current_job: string | null; loaded_model: Record<string, any> | null };
  storage: { models_bytes: number; models_count: number; stories_bytes: number; stories_count: number; exports_bytes: number; temp_bytes: number };
  loaded_models: { provider: string; model: string; vram_gb: number | null }[];
  servers: Record<string, { url: string; reachable: boolean; error: string | null }>;
  assignments: { project: string | null; error?: string; stages: { key: string; label: string; stage: string; name: string; backend: string; from_workflow: boolean }[] };
  services: ServiceStatus[];
}
