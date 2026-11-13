"""Resolve which backend runs each stage (global settings + project overrides +
mock mode) and construct backend instances."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import ModelNotConfigured
from ..media.ffmpeg import FFmpegInfo
from ..schemas.project import ProjectConfig
from ..schemas.settings import AppSettings, StageModels, deep_merge
from .base import AlignBackend, ImageBackend, LLMBackend, TTSBackend, VideoBackend
from .comfyui.backends import ComfyUIImage, ComfyUIVideo
from .comfyui.client import ComfyUIClient
from .comfyui.manager import ComfyUIProcess
from .comfyui.templates import list_templates
from .mock import MockImage, MockLLM, MockTTS, MockVideo


def effective_stage_models(app: AppSettings, project: ProjectConfig | None = None) -> StageModels:
    base = app.stage_models.model_dump()
    if project and project.stage_models:
        base = deep_merge(base, project.stage_models)
    sm = StageModels.model_validate(base)
    if app.mode == "mock":
        sm.llm.backend = "mock"
        sm.tts.backend = "mock"
        sm.image.backend = "mock"
        sm.video.backend = "mock"
        sm.align.backend = "script"
    return sm


def engines_in_use(app: AppSettings, sm: StageModels) -> set[str]:
    """External engines that the current configuration may have loaded models into."""
    if app.mode == "mock":
        return set()
    used = set()
    if sm.llm.backend == "ollama":
        used.add("ollama")
    if sm.image.backend == "comfyui" or sm.video.backend == "comfyui":
        used.add("comfyui")
    return used


class BackendFactory:
    def __init__(self, app: AppSettings, env: Settings, stage_models: StageModels, *,
                 ffmpeg: FFmpegInfo | None = None, project_dir: Path | None = None,
                 story_type: str = "custom") -> None:
        self.app = app
        self.env = env
        self.sm = stage_models
        self.ffmpeg = ffmpeg
        self.project_dir = project_dir
        self.story_type = story_type
        self.delay = env.mock_delay_scale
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
        return MockLLM(self.delay)

    def tts(self) -> TTSBackend:
        c = self.sm.tts
        if c.backend == "kokoro_onnx":
            from .tts_kokoro_onnx import KokoroOnnxTTS

            return KokoroOnnxTTS(c.model_path, c.voices_path, use_gpu=c.use_gpu)
        if c.backend == "piper":
            from .tts_piper import PiperTTS

            return PiperTTS(c.model_path, binary=c.piper_binary, use_gpu=c.use_gpu)
        return MockTTS(self.delay)

    def image(self) -> ImageBackend:
        c = self.sm.image
        if c.backend == "comfyui":
            t = self._template(c.template, "image")
            overrides = {"steps": c.steps, "cfg": c.cfg, "sampler": c.sampler, "scheduler": c.scheduler}
            return ComfyUIImage(self.comfy_client(), t, c.models, overrides, self.comfy_process())
        return MockImage(self.delay, self.story_type)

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
                                ffmpeg=self.ffmpeg)
        if self.ffmpeg is None:
            raise ModelNotConfigured("FFmpeg is required for mock video clips.")
        return MockVideo(self.ffmpeg, self.delay)

    def aligner(self) -> AlignBackend | None:
        c = self.sm.align
        if c.backend == "faster_whisper":
            from .align_whisper import FasterWhisperAligner

            return FasterWhisperAligner(c.model_path, device=c.device, compute_type=c.compute_type)
        return None
