"""Runtime settings editable from the UI (stored in the SQLite settings table)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import QualityProfileName


class LLMStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["ollama", "openai_compat"] = "ollama"
    model: str = Field("", max_length=200, description="Ollama model tag (e.g. qwen3:4b) or server model id.")
    num_ctx: int = Field(4096, ge=1024, le=32768, description="Context window in tokens (KV-cache VRAM grows linearly).")
    temperature: float = Field(0.8, ge=0.0, le=2.0, description="Softmax temperature.")
    max_tokens: int = Field(2048, ge=256, le=8192, description="Maximum generated tokens (num_predict).")


class TTSStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["kokoro_onnx", "piper"] = "kokoro_onnx"
    model_path: str = Field("", max_length=1000, description="kokoro-v1.0.onnx or a Piper voice .onnx file.")
    voices_path: str = Field("", max_length=1000, description="Kokoro voices-v1.0.bin file.")
    default_voice: str = Field("", max_length=120)
    use_gpu: bool = Field(False, description="ONNX Runtime CUDAExecutionProvider instead of CPUExecutionProvider.")
    piper_binary: str = Field("piper", max_length=1000)


class ImageStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["comfyui"] = "comfyui"
    template: str = Field("flux_schnell_gguf_t2i", max_length=200)
    models: dict[str, str] = Field(default_factory=dict, description="Template model slot → ComfyUI file name.")
    steps: int | None = Field(None, ge=1, le=150)
    cfg: float | None = Field(None, ge=0.0, le=30.0)
    sampler: str | None = Field(None, max_length=60)
    scheduler: str | None = Field(None, max_length=60)
    negative_prompt: str = Field("", max_length=1000)


class VideoStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["none", "comfyui"] = "none"
    template: str = Field("wan22_ti2v_5b_gguf_i2v", max_length=200)
    models: dict[str, str] = Field(default_factory=dict)
    steps: int | None = Field(None, ge=1, le=100)
    cfg: float | None = Field(None, ge=0.0, le=20.0)
    fps: int = Field(24, ge=8, le=30)
    max_ai_scenes: int = Field(3, ge=0, le=40)


class AlignStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["script", "faster_whisper"] = "script"
    model_path: str = Field("", max_length=1000, description="Folder of a faster-whisper (CTranslate2) model.")
    device: Literal["cpu", "cuda"] = "cpu"
    compute_type: Literal["int8", "int8_float16", "float16", "float32"] = "int8"
    beam_size: int = Field(5, ge=1, le=10, description="Beam search width (1 = greedy). Higher = more accurate words, slower.")
    vad_filter: bool = Field(False, description="Silero VAD pre-filter: skips non-speech before decoding.")


STAGE_MAP_KEYS = ("script_model", "voice_model", "keyframes_model", "motion_model", "caption_model")


class StageModelMap(BaseModel):
    """Which registered model runs each pipeline stage (values are model-registry ids).

    ``None`` leaves the stage on whatever the advanced stage settings say. For
    ``motion_model`` and ``caption_model`` the sentinel ``"none"`` explicitly disables the AI
    stage (Ken Burns motion / script-derived caption timing).
    """

    model_config = ConfigDict(extra="ignore")
    script_model: str | None = Field(None, max_length=200)
    voice_model: str | None = Field(None, max_length=200)
    keyframes_model: str | None = Field(None, max_length=200)
    motion_model: str | None = Field(None, max_length=200)
    caption_model: str | None = Field(None, max_length=200)

    def assigned(self) -> dict[str, str]:
        return {k: v for k in STAGE_MAP_KEYS if (v := getattr(self, k))}


class StageModels(BaseModel):
    model_config = ConfigDict(extra="ignore")
    llm: LLMStageConfig = Field(default_factory=LLMStageConfig)
    tts: TTSStageConfig = Field(default_factory=TTSStageConfig)
    image: ImageStageConfig = Field(default_factory=ImageStageConfig)
    video: VideoStageConfig = Field(default_factory=VideoStageConfig)
    align: AlignStageConfig = Field(default_factory=AlignStageConfig)


class ComfyUISettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    url: str = "http://127.0.0.1:8188"
    managed: bool = Field(False, description="Let ReelForge start/stop ComfyUI with the command below.")
    command: str = Field("", max_length=2000, description="e.g. python main.py --listen 127.0.0.1 --port 8188 --reserve-vram 0.8")
    cwd: str = Field("", max_length=1000, description="ComfyUI folder (working directory for the command).")
    stop_after_use: bool = True
    start_timeout_s: int = Field(240, ge=10, le=1800)


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    default_profile: QualityProfileName = "safe"
    vram_reserve_gb: float = Field(0.8, ge=0.0, le=8.0)
    auto_degrade_on_oom: bool = True
    require_heavy_confirmation: bool = True
    free_other_engines: bool = True
    allow_downloads: bool = False
    allow_third_party_downloads: bool = False
    ollama_url: str = "http://127.0.0.1:11434"
    openai_compat_url: str = "http://127.0.0.1:1234/v1"
    comfyui: ComfyUISettings = Field(default_factory=ComfyUISettings)
    # --- video/audio encoding (GPU-first; CPU only when no hardware encoder works or VRAM is occupied)
    video_codec: Literal["h264", "hevc"] = "h264"
    encode_backend: Literal["auto", "nvenc", "vaapi", "videotoolbox", "cpu"] = "auto"
    encode_min_free_vram_mb: int = Field(1024, ge=256, le=8192,
                                         description="Below this much free VRAM the NVENC session is not started.")
    x264_preset: Literal["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"] = "medium"
    crf: int = Field(20, ge=14, le=32, description="Quality target: CRF (x264/x265), CQ (NVENC), QP (VAAPI).")
    ffmpeg_threads: int = Field(0, ge=0, le=64, description="CPU encoder threads. 0 = automatic (CPU cores - 2).")
    audio_bitrate_kbps: int = Field(192, ge=96, le=320)
    loudness_lufs: float = Field(-14.0, ge=-23.0, le=-9.0, description="EBU R128 integrated loudness target.")
    true_peak_db: float = Field(-1.5, ge=-3.0, le=-0.5)
    service_paths: dict[str, str] = Field(default_factory=dict, description="Executable per service (lmstudio -> lms, "
                                                                           "ollama) when it is not on PATH.")
    active_project: str | None = None
    recycle_worker: bool | None = None
    stage_models: StageModels = Field(default_factory=StageModels)
    model_map: StageModelMap = Field(default_factory=StageModelMap)


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def strip_legacy(d: dict[str, Any] | None) -> dict[str, Any]:
    """Drop settings written by older versions (mock mode, mock stage backends, old encoder field) so that
    stored settings keep loading instead of falling back to defaults."""
    out = dict(d or {})
    for k in ("mode", "encoder"):
        out.pop(k, None)
    sm = out.get("stage_models")
    if isinstance(sm, dict):
        out["stage_models"] = strip_legacy_stage_models(sm)
    return out


def strip_legacy_stage_models(sm: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for stage, cfg in (sm or {}).items():
        if isinstance(cfg, dict):
            cfg = dict(cfg)
            if cfg.get("backend") == "mock":
                cfg.pop("backend")
            if stage == "align" and cfg.get("compute_type") not in (None, "int8", "int8_float16", "float16", "float32"):
                cfg.pop("compute_type")
        cleaned[stage] = cfg
    return cleaned
