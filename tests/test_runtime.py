from __future__ import annotations

import pytest

from reelforge.backends.base import Backend
from reelforge.errors import OutOfMemory, ResourceBlocked
from reelforge.runtime.manager import ModelRuntimeManager
from reelforge.runtime.oom import is_oom, oom_advice
from reelforge.runtime.profiles import (
    PROFILES,
    degrade_keyframe,
    degrade_video,
    fit_size,
    keyframe_size,
    valid_frames,
)
from reelforge.runtime.resources import GpuInfo
from reelforge.schemas.settings import AppSettings


class FakeEngines:
    def __init__(self) -> None:
        self.released: list[set[str]] = []

    def release(self, engines: set[str]) -> list[str]:
        self.released.append(set(engines))
        return [f"released {e}" for e in sorted(engines)]


class FakeBackend(Backend):
    def __init__(self, engine: str, need: float | None, offload: bool = True) -> None:
        self.engine = engine
        self.name = f"fake_{engine}"
        self.need = need
        self.supports_offload = offload
        self.calls: list[str] = []

    def check(self) -> None:
        self.calls.append("check")

    def load(self) -> None:
        self.calls.append("load")

    def unload(self) -> None:
        self.calls.append("unload")

    def vram_estimate_gb(self) -> float | None:
        return self.need


def gpu(free: float, total: float = 6.0) -> GpuInfo:
    return GpuInfo(available=True, name="RTX 3050 Laptop", total_gb=total, used_gb=total - free, free_gb=free)


def manager(env, free: float, engines_in_use: set[str] | None = None):
    events: list[tuple[str, dict]] = []
    eng = FakeEngines()
    m = ModelRuntimeManager(AppSettings(), env, engines_in_use=engines_in_use or {"ollama", "comfyui"},
                            emit=lambda t, msg, d: events.append((t, d)), gpu_probe=lambda: gpu(free),
                            engine_control=eng, settle_seconds=0.0)
    return m, events, eng


def test_exclusive_releases_other_engines_and_unloads(env) -> None:
    m, events, eng = manager(env, free=5.5)
    b = FakeBackend("comfyui", 4.0)
    with m.exclusive("keyframes", b):
        assert m.current["engine"] == "comfyui"
    assert eng.released == [{"ollama"}]  # never asks the engine it is about to use
    assert b.calls == ["check", "load", "unload"]
    types = [t for t, _ in events if t.startswith("model.")]
    assert types == ["model.loading", "model.loaded", "model.unloading", "model.unloaded"]
    assert m.current is None


def test_unload_happens_even_on_error(env) -> None:
    m, events, _ = manager(env, free=5.5)
    b = FakeBackend("ollama", 3.0)
    with pytest.raises(RuntimeError):
        with m.exclusive("script", b):
            raise RuntimeError("boom")
    assert b.calls[-1] == "unload"
    assert events[-1][0] == "model.unloaded"


def test_preflight_ok_offload_blocked(env) -> None:
    m, _, _ = manager(env, free=5.0)
    assert m.preflight("keyframes", FakeBackend("comfyui", 3.5))["fit"] == "ok"
    pre = m.preflight("keyframes", FakeBackend("comfyui", 7.5))
    assert pre["fit"] == "offload" and pre["warnings"]
    assert m.preflight("keyframes", FakeBackend("inproc", 7.5, offload=False))["fit"] == "blocked"
    m2, _, _ = manager(env, free=0.6)
    with pytest.raises(ResourceBlocked) as ei:
        with m2.exclusive("keyframes", FakeBackend("comfyui", 4.0)):
            pass
    assert ei.value.advice
    assert m2.preflight("voiceover", FakeBackend("none", None))["fit"] == "ok"


def test_model_less_backends_never_touch_engines(env) -> None:
    m, _, eng = manager(env, free=5.0)
    with m.exclusive("script", FakeBackend("none", None)):
        pass
    assert eng.released == []


def test_oom_detection_and_advice() -> None:
    assert is_oom(OutOfMemory("x"))
    assert is_oom(RuntimeError("CUDA error: out of memory"))
    assert is_oom("torch.OutOfMemoryError: Allocation on device 0")
    assert not is_oom(ValueError("bad value"))
    tips = oom_advice("keyframes", width=720, height=1280)
    assert any("720x1280" in t for t in tips)


def test_profiles_and_sizes() -> None:
    safe = PROFILES["safe"]
    assert keyframe_size(safe, "9:16", 16) == (576, 1024)
    assert keyframe_size(safe, "9:16", 8, family="sd15") == (512, 912)
    w, h = fit_size((576, 1024), "16:9", 16)
    assert w > h and w % 16 == 0 and h % 16 == 0
    assert valid_frames(30) == 29 and valid_frames(33) == 33
    assert degrade_keyframe(720, 1280) == (576, 1024)
    assert degrade_keyframe(320, 576) is None
    assert degrade_video(480, 832, 49) == (480, 832, 33)
    assert degrade_video(384, 512, 17) is None
