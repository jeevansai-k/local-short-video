"""Download policy: trust tiers, host allow-list and approval rules.

Nothing is ever downloaded automatically. A download needs:
  1. downloads enabled in Settings (off by default) and not RF_OFFLINE,
  2. an explicit approval request from the UI for that exact file,
  3. for community/third-party sources: the third-party setting AND a per-download acknowledgement.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from ..config import Settings
from ..errors import DownloadError
from ..schemas.settings import AppSettings

OFFICIAL_HF_OWNERS = {
    "black-forest-labs", "Wan-AI", "Qwen", "hexgrad", "Systran", "rhasspy", "ByteDance", "Comfy-Org",
    "comfyanonymous", "stabilityai", "stable-diffusion-v1-5", "Lightricks", "meta-llama", "google",
    "microsoft", "openai", "mistralai",
}
OFFICIAL_GITHUB_REPOS = {"thewh1teagle/kokoro-onnx"}
HF_HOSTS = ("huggingface.co", "hf.co")
GITHUB_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com",
                "githubusercontent.com")
OLLAMA_HOSTS = ("registry.ollama.ai", "ollama.com")


def _host_matches(host: str, domains: tuple[str, ...]) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


def tier_for_hf(repo: str) -> str:
    owner = repo.split("/", 1)[0]
    return "official" if owner in OFFICIAL_HF_OWNERS else "community"


def tier_for_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if _host_matches(host, HF_HOSTS):
        segs = [s for s in parts.path.split("/") if s]
        repo = "/".join(segs[:2]) if len(segs) >= 2 else ""
        return tier_for_hf(repo) if repo else "community"
    if host == "github.com":
        segs = [s for s in parts.path.split("/") if s]
        repo = "/".join(segs[:2]) if len(segs) >= 2 else ""
        if repo in OFFICIAL_GITHUB_REPOS and "/releases/download/" in parts.path:
            return "official"
        return "third_party"
    return "third_party"


def redirect_allowed(url: str, tier: str) -> bool:
    """Which hosts a download may be redirected to (CDNs of the original host)."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        return False
    host = parts.hostname or ""
    if tier == "third_party":
        return True  # explicitly approved arbitrary URL; still HTTPS only
    return _host_matches(host, HF_HOSTS + GITHUB_HOSTS)


def check_allowed(app: AppSettings, env: Settings, *, tier: str, acknowledged_third_party: bool = False,
                  url: str | None = None) -> None:
    if env.offline:
        raise DownloadError("ReelForge is in offline mode (RF_OFFLINE=true): downloads are disabled.",
                            code="download_blocked")
    if not app.allow_downloads:
        raise DownloadError("Model downloads are turned off. Enable them in Settings → Downloads first.",
                            code="download_blocked")
    if url is not None and urlsplit(url).scheme != "https":
        raise DownloadError("Only HTTPS downloads are allowed.", code="download_blocked")
    if tier in ("community", "third_party"):
        if not app.allow_third_party_downloads:
            raise DownloadError(
                "This file is not published by the model's original author (community/third-party source). "
                "Enable 'Allow third-party sources' in Settings to download it.", code="download_blocked")
        if not acknowledged_third_party:
            raise DownloadError("Please confirm that you trust this third-party source.", code="download_blocked")
