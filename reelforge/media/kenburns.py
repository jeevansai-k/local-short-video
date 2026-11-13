"""Ken Burns (pan & zoom) motion for still keyframes, rendered by FFmpeg's zoompan.

The source is first scaled to *cover* the output and up-scaled by ``oversample``
(2x by default); zoompan works on integer pixel offsets, so oversampling keeps
slow moves smooth instead of jittery.
"""

from __future__ import annotations

from ..schemas.common import CAMERA_MOVES


def _ease(n_minus_1: int) -> str:
    # smoothstep(p) with p = on / (N-1)
    p = f"(on/{max(1, n_minus_1)})"
    return f"({p}*{p}*(3-2*{p}))"


def zoompan_exprs(move: str, frames: int, intensity: float = 0.12) -> tuple[str, str, str]:
    """Return (z, x, y) zoompan expressions for a camera move."""
    if move not in CAMERA_MOVES:
        move = "zoom_in"
    e = _ease(frames - 1)
    i = max(0.0, min(0.5, intensity))
    cx = "(iw-iw/zoom)/2"
    cy = "(ih-ih/zoom)/2"
    if move == "zoom_in":
        return f"1+{i}*{e}", cx, cy
    if move == "zoom_out":
        return f"1+{i}*(1-{e})", cx, cy
    z = f"{1 + i:.4f}"
    if move == "pan_left":
        return z, f"(iw-iw/zoom)*(1-{e})", cy
    if move == "pan_right":
        return z, f"(iw-iw/zoom)*{e}", cy
    if move == "pan_up":
        return z, cx, f"(ih-ih/zoom)*(1-{e})"
    if move == "pan_down":
        return z, cx, f"(ih-ih/zoom)*{e}"
    return "1", "0", "0"  # static


def still_filter(move: str, frames: int, width: int, height: int, fps: int,
                 intensity: float = 0.12, oversample: int = 2) -> str:
    """Filter chain turning one still image into ``frames`` frames of WxH video."""
    ow, oh = width * oversample, height * oversample
    z, x, y = zoompan_exprs(move, frames, intensity)
    return (
        f"scale={ow}:{oh}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={ow}:{oh},setsar=1,"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={width}x{height}:fps={fps},"
        "setsar=1,format=yuv420p"
    )
