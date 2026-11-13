"""Runtime settings editable from the UI (stored in the SQLite settings table)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import QualityProfileName


class LLMStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["mock", "ollama", "openai_compat"] = "mock"
    model: str = Field("", max_length=200, description="Ollama model tag (e.g. qwen3:4b) or server model id.")
    num_ctx: int = Field(4096, ge=1024, le=32768)
    temperature: float = Field(0.8, ge=0.0, le=2.0)
    max_tokens: int = Field(2048, ge=256, le=8192)


class TTSStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["mock", "kokoro_onnx", "piper"] = "mock"
    model_path: str = Field("", max_length=1000, description="kokoro-v1.0.onnx or a Piper voice .onnx file.")
    voices_path: str = Field("", max_length=1000, description="Kokoro voices-v1.0.bin file.")
    default_voice: str = Field("", max_length=120)
    use_gpu: bool = False
    piper_binary: str = Field("piper", max_length=1000)


class ImageStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["mock", "comfyui"] = "mock"
    template: str = Field("flux_schnell_gguf_t2i", max_length=200)
    models: dict[str, str] = Field(default_factory=dict, description="Template model slot → ComfyUI file name.")
    steps: int | None = Field(None, ge=1, le=150)
    cfg: float | None = Field(None, ge=0.0, le=30.0)
    sampler: str | None = Field(None, max_length=60)
    scheduler: str | None = Field(None, max_length=60)
    negative_prompt: str = Field("", max_length=1000)


class VideoStageConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["none", "mock", "comfyui"] = "none"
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
    compute_type: str = Field("int8", max_length=20)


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
    mode: Literal["mock", "real"] = "mock"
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
    encoder: Literal["libx264", "h264_nvenc"] = "libx264"
    x264_preset: Literal["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"] = "medium"
    crf: int = Field(20, ge=14, le=32)
    ffmpeg_threads: int = Field(0, ge=0, le=64, description="0 = automatic (CPU cores - 2).")
    active_project: str | None = None
    recycle_worker: bool | None = None
    stage_models: StageModels = Field(default_factory=StageModels)


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out
