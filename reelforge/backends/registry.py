"""Resolve which backend runs each stage (global settings + project overrides)
and construct the real backend instances. There is no simulated backend: a stage whose
model is not configured fails with an actionable error."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ModelNotConfigured
from ..media.ffmpeg import FFmpegInfo
from ..schemas.project import ProjectConfig
from ..schemas.settings import AppSettings, StageModels, deep_merge, strip_legacy_stage_models
from .base import AlignBackend, ImageBackend, LLMBackend, TTSBackend, VideoBackend
from .comfyui.backends import ComfyUIImage, ComfyUIVideo
from .comfyui.client import ComfyUIClient
from .comfyui.manager import ComfyUIProcess
from .comfyui.templates import list_templates


def effective_stage_models(app: AppSettings, project: ProjectConfig | None = None) -> StageModels:
    """Stage parameters: global settings overlaid with the project's partial overrides."""
    base = app.stage_models.model_dump()
    if project and project.stage_models:
        base = deep_merge(base, strip_legacy_stage_models(project.stage_models))
    return StageModels.model_validate(base)


def engines_in_use(app: AppSettings, sm: StageModels) -> set[str]:
    """External engines that the current configuration may have loaded models into."""
    used = set()
    if sm.llm.backend == "ollama":
        used.add("ollama")
    if sm.image.backend == "comfyui" or sm.video.backend == "comfyui":
        used.add("comfyui")
    return used


class BackendFactory:
    def __init__(self, app: AppSettings, env: Settings, stage_models: StageModels, *,
                 ffmpeg: FFmpegInfo | None = None, project_dir: Path | None = None,
                 story_type: str = "custom", encoder_planner: Callable[[str], Any] | None = None) -> None:
        self.app = app
        self.env = env
        self.sm = stage_models
        self.ffmpeg = ffmpeg
        self.project_dir = project_dir
        self.story_type = story_type
        self.encoder_planner = encoder_planner
        self._comfy_client: ComfyUIClient | None = None
        self._comfy_process: ComfyUIProcess | None = None

    # ------------------------------------------------------------- shared
    def comfy_client(self) -> ComfyUIClient:
        if self._comfy_client is None:
            self._comfy_client = ComfyUIClient(self.app.comfyui.url, allow_remote=self.env.allow_remote_backends)
        return self._comfy_client

    def comfy_process(self) -> ComfyUIProcess | None:
        c = self.app.comfyui
        if not c.managed:
            return None
        if self._comfy_process is None:
            self._comfy_process = ComfyUIProcess(self.comfy_client(), c.command, c.cwd, c.start_timeout_s,
                                                 log_path=self.env.logs_path / "comfyui.log")
        return self._comfy_process

    def templates(self) -> dict[str, Any]:
        extra = [self.project_dir / "models" / "workflows"] if self.project_dir else []
        return list_templates(extra)

    def _template(self, template_id: str, kind: str):
        templates = self.templates()
        t = templates.get(template_id)
        if t is None:
            raise ModelNotConfigured(f"ComfyUI workflow template '{template_id}' was not found.",
                                     advice=[f"Available {kind} templates: " +
                                             ", ".join(k for k, v in templates.items() if v.kind == kind)])
        if t.kind != kind:
            raise ModelNotConfigured(f"Template '{template_id}' is a {t.kind} workflow, not a {kind} workflow.")
        return t

    # ------------------------------------------------------------- stages
    def llm(self) -> LLMBackend:
        c = self.sm.llm
        if c.backend == "ollama":
            from .llm_ollama import OllamaLLM

            return OllamaLLM(self.app.ollama_url, c.model, num_ctx=c.num_ctx, temperature=c.temperature,
                             max_tokens=c.max_tokens, allow_remote=self.env.allow_remote_backends)
        if c.backend == "openai_compat":
            from .llm_openai_compat import OpenAICompatLLM

            return OpenAICompatLLM(self.app.openai_compat_url, c.model, temperature=c.temperature,
                                   max_tokens=c.max_tokens, allow_remote=self.env.allow_remote_backends)
        raise ModelNotConfigured(f"Unknown script backend '{c.backend}'.")

    def tts(self) -> TTSBackend:
        c = self.sm.tts
        if c.backend == "kokoro_onnx":
            from .tts_kokoro_onnx import KokoroOnnxTTS

            return KokoroOnnxTTS(c.model_path, c.voices_path, use_gpu=c.use_gpu)
        if c.backend == "piper":
            from .tts_piper import PiperTTS

            return PiperTTS(c.model_path, binary=c.piper_binary, use_gpu=c.use_gpu)
        raise ModelNotConfigured(f"Unknown voice backend '{c.backend}'.")

    def image(self) -> ImageBackend:
        c = self.sm.image
        if c.backend == "comfyui":
            t = self._template(c.template, "image")
            overrides = {"steps": c.steps, "cfg": c.cfg, "sampler": c.sampler, "scheduler": c.scheduler}
            return ComfyUIImage(self.comfy_client(), t, c.models, overrides, self.comfy_process())
        raise ModelNotConfigured(f"Unknown keyframe backend '{c.backend}'.")

    def video(self) -> VideoBackend | None:
        c = self.sm.video
        if c.backend == "none":
            return None
        if c.backend == "comfyui":
            if self.ffmpeg is None:
                raise ModelNotConfigured("FFmpeg is required for video clips.")
            t = self._template(c.template, "video")
            overrides = {"steps": c.steps, "cfg": c.cfg}
            return ComfyUIVideo(self.comfy_client(), t, c.models, overrides, self.comfy_process(),
                                ffmpeg=self.ffmpeg, encoder_planner=self.encoder_planner)
        raise ModelNotConfigured(f"Unknown motion backend '{c.backend}'.")

    def aligner(self) -> AlignBackend | None:
        c = self.sm.align
        if c.backend == "faster_whisper":
            from .align_whisper import FasterWhisperAligner

            return FasterWhisperAligner(c.model_path, device=c.device, compute_type=c.compute_type,
                                        beam_size=c.beam_size, vad_filter=c.vad_filter)
        return None
