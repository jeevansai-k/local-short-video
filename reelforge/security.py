"""Path and network safety helpers.

All file access driven by user input goes through :func:`safe_join` /
:func:`validate_relpath`, and every engine URL through :func:`check_engine_url`.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .errors import PathSecurityError, ValidationFailed

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
STORY_ID_RE = re.compile(r"^story_\d{3,5}$")
SCENE_ID_RE = re.compile(r"^s\d{2,3}$")

WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")


def slugify(text: str, max_len: int = 48) -> str:
    """Turn a display name into a folder-safe slug (``"Horror Stories!"`` → ``horror_stories``)."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    text = re.sub(r"_+", "_", text)[:max_len].strip("_")
    if not text:
        text = "project"
    if text in WINDOWS_RESERVED:
        text = f"{text}_project"
    if not text[0].isalnum():
        text = f"p{text}"
    return text


def validate_slug(name: str, what: str = "name") -> str:
    if not isinstance(name, str) or not SLUG_RE.match(name):
        raise PathSecurityError(
            f"Invalid {what} '{name}'. Use 1-48 lowercase letters, numbers, '-' or '_' (must start with a letter or number)."
        )
    if name in WINDOWS_RESERVED:
        raise PathSecurityError(f"'{name}' is a reserved name on Windows.")
    return name


def validate_story_id(story_id: str) -> str:
    if not isinstance(story_id, str) or not STORY_ID_RE.match(story_id):
        raise PathSecurityError(f"Invalid story id '{story_id}'.")
    return story_id


def validate_scene_id(scene_id: str) -> str:
    if not isinstance(scene_id, str) or not SCENE_ID_RE.match(scene_id):
        raise PathSecurityError(f"Invalid scene id '{scene_id}'.")
    return scene_id


def validate_relpath(rel: str, *, max_len: int = 240) -> PurePosixPath:
    """Validate a client-supplied relative path ("images/scene_01.png")."""
    if not isinstance(rel, str) or not rel or len(rel) > max_len:
        raise PathSecurityError("Empty or too long path.")
    if "\x00" in rel:
        raise PathSecurityError("Invalid character in path.")
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or rel.startswith("//"):
        raise PathSecurityError("Absolute paths are not allowed here.")
    p = PurePosixPath(rel)
    for part in p.parts:
        if part in ("", ".", ".."):
            raise PathSecurityError("Path traversal is not allowed.")
        stem = part.split(".")[0].lower()
        if stem in WINDOWS_RESERVED:
            raise PathSecurityError(f"'{part}' is a reserved name on Windows.")
        if part.endswith((" ", ".")):
            raise PathSecurityError("Path parts may not end with a space or dot.")
    return p


def safe_join(base: Path, *parts: str | PurePosixPath) -> Path:
    """Join ``parts`` onto ``base`` and guarantee the result stays inside ``base``
    (symlinks resolved)."""
    base_resolved = Path(base).resolve()
    target = base_resolved
    for part in parts:
        rel = validate_relpath(str(part))
        target = target.joinpath(*rel.parts)
    resolved = target.resolve()
    if resolved != base_resolved and not resolved.is_relative_to(base_resolved):
        raise PathSecurityError("Path escapes the allowed folder.")
    return resolved


def is_within(path: Path, base: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(Path(base).resolve())
    except (OSError, ValueError):
        return False


def sanitize_filename(name: str, *, default: str = "file", max_len: int = 100) -> str:
    """Make an uploaded filename safe (keeps the extension)."""
    name = name.replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    name = _SAFE_FILENAME_RE.sub("_", name).strip(" .")
    if not name:
        name = default
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.lower() in WINDOWS_RESERVED or not stem:
        stem = f"{default}_{stem}" if stem else default
    ext = ext[:10]
    stem = stem[: max_len - len(ext) - 1]
    return f"{stem}.{ext}" if ext else stem


# --------------------------------------------------------------------- network
LOCAL_HOSTNAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}


def is_loopback_host(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if host in LOCAL_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_private_host(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if is_loopback_host(host):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith((".local", ".lan", ".home.arpa"))
    return ip.is_private or ip.is_link_local


def check_engine_url(url: str, *, allow_remote: bool = False, what: str = "engine") -> str:
    """Engines (Ollama, ComfyUI, ...) must run on this machine or the private network,
    so story content never leaves the user's network by accident."""
    parts = urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValidationFailed(f"Invalid {what} URL '{url}'. Example: http://127.0.0.1:11434")
    if not allow_remote and not is_private_host(parts.hostname):
        raise ValidationFailed(
            f"The {what} URL '{url}' points outside this computer/private network. "
            "Story content would leave your machine.",
            advice=["Use a local address such as http://127.0.0.1:PORT, or set RF_ALLOW_REMOTE_BACKENDS=true if you really mean it."],
        )
    return url.rstrip("/")
