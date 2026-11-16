"""Error hierarchy. Every user-facing error carries a stable code, a clear
message and a list of actionable troubleshooting steps ("advice")."""

from __future__ import annotations

from typing import Any

# Default advice per error code. Specific raise sites can add more.
TROUBLESHOOTING: dict[str, list[str]] = {
    "ffmpeg_missing": [
        "Install FFmpeg. Windows: `winget install Gyan.FFmpeg` (then open a new terminal). Linux: `sudo apt install ffmpeg`.",
        "Or set RF_FFMPEG_PATH / RF_FFPROBE_PATH in .env to the full paths of ffmpeg and ffprobe.",
    ],
    "ffmpeg_failed": [
        "Open the story's logs/ffmpeg_*.log file for the full FFmpeg output.",
        "Check that the disk is not full and that no other program has the output file open.",
    ],
    "ollama_unreachable": [
        "Start Ollama (open the Ollama app, or run `ollama serve`).",
        "Check the Ollama URL in Settings (default http://127.0.0.1:11434).",
    ],
    "comfyui_unreachable": [
        "Start ComfyUI: `python main.py --listen 127.0.0.1 --port 8188 --reserve-vram 0.8 --disable-smart-memory`.",
        "Check the ComfyUI URL in Settings (default http://127.0.0.1:8188), or enable 'Managed ComfyUI' with your launch command.",
    ],
    "openai_compat_unreachable": [
        "Start your local OpenAI-compatible server (LM Studio server, llama.cpp `llama-server`, KoboldCpp...).",
        "Check its base URL in Settings (it usually ends with /v1).",
    ],
    "model_not_configured": [
        "Open Models → Stage assignment and pick a model for this stage, or assign a model in the Models page.",
    ],
    "model_missing": [
        "Open Models → Detected models and check that the model folder is added and scanned.",
    ],
    "oom": [
        "Close other programs that use the GPU (games, browsers with hardware acceleration, other AI tools).",
        "Use the Safe quality profile or lower the resolution / number of frames.",
        "Use a smaller quantization (for example Q4 → Q3 GGUF).",
        "Start ComfyUI with --lowvram (or --novram as a last resort).",
    ],
    "resources_blocked": [
        "Free GPU memory: close other GPU programs, then press Resume.",
        "Lower the quality profile in the story brief.",
    ],
    "disk_full": [
        "Free disk space on the drive that holds the projects folder, then press Retry.",
    ],
    "path_rejected": [
        "Use simple names (letters, numbers, - and _) and stay inside the project folder.",
    ],
    "llm_bad_output": [
        "Try again (LLM output is random), or use a slightly larger model.",
        "You can also write or edit the script manually in the Story Studio.",
    ],
    "tts_failed": [
        "Check the TTS model files in Models → Stage assignment (Kokoro needs both the .onnx and the voices .bin file).",
        "Try another voice or another voice model.",
    ],
    "download_blocked": [
        "Enable model downloads in Settings (and third-party sources if the source is not official).",
    ],
    "worker_unavailable": [
        "Restart the worker from Settings → Worker, or restart ReelForge.",
    ],
}


class ReelForgeError(Exception):
    """Base class for expected, user-facing errors."""

    code: str = "error"
    status: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        advice: list[str] | None = None,
        details: dict[str, Any] | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status:
            self.status = status
        base = TROUBLESHOOTING.get(self.code, [])
        self.advice = list(advice or []) + [a for a in base if a not in (advice or [])]
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "advice": self.advice, "details": self.details}


class ValidationFailed(ReelForgeError):
    code = "validation_error"
    status = 422


class NotFound(ReelForgeError):
    code = "not_found"
    status = 404


class Conflict(ReelForgeError):
    code = "conflict"
    status = 409


class PathSecurityError(ReelForgeError):
    code = "path_rejected"
    status = 400


class Forbidden(ReelForgeError):
    code = "forbidden"
    status = 403


class BackendUnavailable(ReelForgeError):
    code = "backend_unavailable"
    status = 503


class ModelNotConfigured(ReelForgeError):
    code = "model_not_configured"
    status = 400


class OutOfMemory(ReelForgeError):
    code = "oom"
    status = 507


class ResourceBlocked(ReelForgeError):
    code = "resources_blocked"
    status = 409


class FFmpegError(ReelForgeError):
    code = "ffmpeg_failed"
    status = 500


class DownloadError(ReelForgeError):
    code = "download_failed"
    status = 400


class ModelLoadFailed(ReelForgeError):
    """The inference server accepted the request but could not load the model (too big, crashed, out of memory)."""

    code = "llm_load_failed"
    status = 502


class DiskFull(DownloadError):
    code = "disk_full"
    status = 507


class JobControl(Exception):  # noqa: N818 - control-flow signal, not an error
    """Raised inside the worker to stop a job cooperatively."""


class JobCancelled(JobControl):
    pass


class JobPaused(JobControl):
    pass


class AwaitingApproval(JobControl):
    def __init__(self, gate: str) -> None:
        super().__init__(gate)
        self.gate = gate


def error_payload(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, ReelForgeError):
        return exc.to_dict()
    return {
        "code": "internal_error",
        "message": f"{type(exc).__name__}: {exc}",
        "advice": ["This is unexpected. Check data/logs/worker.log and the story's logs/pipeline.log.",
                   "Press Retry to run the failed step again."],
        "details": {},
    }
