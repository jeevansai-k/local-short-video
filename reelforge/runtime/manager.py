"""Model runtime manager: the single gate every heavy model passes through.

Guarantees, in this order, for each heavy stage:
  1. one heavy model at a time (process lock + cross-process GPU file lock held by the worker),
  2. every *other* engine is asked to release its models first,
  3. a preflight check compares free VRAM/RAM with the model's estimate
     (ok / offload with warning / blocked with advice),
  4. load → run → unload, with model events for the UI,
  5. VRAM is re-measured after unloading.
"""

from __future__ import annotations

import gc
import logging
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psutil

from ..backends.base import Backend
from ..config import Settings
from ..errors import ResourceBlocked
from ..schemas.settings import AppSettings
from .engines import EngineControl
from .resources import GpuInfo, gpu_info

log = logging.getLogger(__name__)

Emit = Callable[[str, str, dict[str, Any]], None]  # (event_type, message, data)


def _noop_emit(t: str, m: str, d: dict[str, Any]) -> None:
    return None


class ModelRuntimeManager:
    def __init__(self, app: AppSettings, env: Settings, *, engines_in_use: set[str] | None = None,
                 emit: Emit = _noop_emit, gpu_probe: Callable[[], GpuInfo] = gpu_info,
                 engine_control: EngineControl | None = None, settle_seconds: float = 8.0) -> None:
        self.app = app
        self.env = env
        self.engines_in_use = engines_in_use or set()
        self.emit = emit
        self.gpu_probe = gpu_probe
        self.engines = engine_control or EngineControl(app, env)
        self.settle_seconds = settle_seconds
        self._lock = threading.RLock()
        self.current: dict[str, Any] | None = None
        self.history: list[dict[str, Any]] = []

    # ---------------------------------------------------------- preflight
    def preflight(self, stage: str, backend: Backend) -> dict[str, Any]:
        res: dict[str, Any] = {"stage": stage, "engine": backend.engine, "backend": backend.name,
                               "model": backend.model_label(), "fit": "ok", "warnings": [], "need_gb": None}
        if backend.engine in ("mock", "none"):
            return res
        gpu = self.gpu_probe()
        need = backend.vram_estimate_gb()
        ram_need = backend.ram_estimate_gb()
        ram_free = psutil.virtual_memory().available / 1024**3
        res.update(need_gb=need, free_gb=gpu.free_gb if gpu.available else None,
                   total_gb=gpu.total_gb if gpu.available else None, ram_free_gb=round(ram_free, 2),
                   ram_need_gb=ram_need)
        if backend.engine == "openai_compat":
            res["warnings"].append("The OpenAI-compatible server keeps its model in GPU memory after the script "
                                   "stage. Unload it in LM Studio / stop llama-server before images are generated.")
        if not gpu.available:
            if need and need > 0.5:
                res["fit"] = "offload"
                res["warnings"].append("No NVIDIA GPU detected - this model will run on the CPU and can be very slow.")
        elif need:
            budget = max(0.5, gpu.total_gb - self.app.vram_reserve_gb)
            usable = min(budget, gpu.free_gb - 0.2)
            if gpu.free_gb < 1.0 and need > 0.8:
                res["fit"] = "blocked"
                res["warnings"].append(
                    f"Only {gpu.free_gb:.1f} GB of GPU memory is free; this step needs about {need:.1f} GB.")
            elif need <= usable:
                res["fit"] = "ok"
            elif backend.supports_offload:
                res["fit"] = "offload"
                res["warnings"].append(
                    f"This model needs about {need:.1f} GB but {max(0.0, usable):.1f} GB is usable on the GPU; "
                    "part of it will run from system RAM (slower, but safe).")
            else:
                res["fit"] = "blocked"
                res["warnings"].append(f"This model needs about {need:.1f} GB of GPU memory; only "
                                       f"{max(0.0, usable):.1f} GB is usable.")
            if gpu.temp_c and gpu.temp_c >= 85:
                res["warnings"].append(f"GPU temperature is {gpu.temp_c:.0f} °C. Make sure the laptop is cooled.")
        if ram_need and ram_free < ram_need:
            res["warnings"].append(f"About {ram_need:.0f} GB of free RAM is recommended; {ram_free:.1f} GB is free. "
                                   "Close other programs to avoid swapping.")
            if ram_free < ram_need * 0.5:
                res["fit"] = "blocked"
        return res

    def _gpu_processes(self) -> list[dict[str, Any]]:
        try:
            return gpu_info(with_processes=True).processes
        except Exception:
            return []

    # ------------------------------------------------------------ exclusive
    def release_others(self, keep_engine: str) -> list[str]:
        if not self.app.free_other_engines:
            return []
        others = {e for e in self.engines_in_use if e != keep_engine}
        if not others:
            return []
        before = self.gpu_probe()
        notes = self.engines.release(others)
        if notes and before.available:
            deadline = time.monotonic() + self.settle_seconds
            last = before.free_gb
            while time.monotonic() < deadline:
                time.sleep(0.5)
                now = self.gpu_probe().free_gb
                if now <= last + 0.05 and now > before.free_gb:
                    break
                last = now
        return notes

    @contextmanager
    def exclusive(self, stage: str, backend: Backend) -> Iterator[Backend]:
        with self._lock:
            is_real = backend.engine not in ("mock", "none")
            if is_real:
                for note in self.release_others(backend.engine):
                    self.emit("log", note, {"level": "info"})
            pre = self.preflight(stage, backend)
            self.emit("resources.preflight", f"{stage}: {pre['fit']}", pre)
            for w in pre["warnings"]:
                self.emit("log", w, {"level": "warning"})
            if pre["fit"] == "blocked":
                procs = self._gpu_processes()
                advice = list(pre["warnings"])
                if procs:
                    names = ", ".join(f"{p['name']} ({p['used_gb'] or '?'} GB)" for p in procs[:6])
                    advice.append(f"Programs currently using the GPU: {names}.")
                raise ResourceBlocked(f"Not enough free memory to start '{stage}' safely.", advice=advice,
                                      details={"preflight": pre, "gpu_processes": procs})
            vram_before = self.gpu_probe().used_gb if is_real else None
            self.emit("model.loading", f"Loading {backend.model_label()} ({backend.name})",
                      {"stage": stage, "backend": backend.name, "model": backend.model_label(),
                       "engine": backend.engine, "vram_used_gb": vram_before})
            t0 = time.monotonic()
            backend.check()
            backend.load()
            vram_loaded = self.gpu_probe().used_gb if is_real else None
            self.current = {"stage": stage, "backend": backend.name, "model": backend.model_label(),
                            "engine": backend.engine, "since": time.time()}
            self.emit("model.loaded", f"Loaded {backend.model_label()} in {time.monotonic() - t0:.1f}s",
                      {**self.current, "load_seconds": round(time.monotonic() - t0, 2), "vram_used_gb": vram_loaded})
            try:
                yield backend
            finally:
                self.emit("model.unloading", f"Unloading {backend.model_label()}", dict(self.current or {}))
                try:
                    backend.unload()
                except Exception as exc:  # never let unload errors hide the real error
                    log.warning("Unload of %s failed: %s", backend.name, exc)
                proc = getattr(backend, "process", None)
                if proc is not None and self.app.comfyui.stop_after_use and getattr(proc, "started_by_us", False):
                    proc.stop()
                self._free_python_memory()
                vram_after = self.gpu_probe().used_gb if is_real else None
                self.emit("model.unloaded", f"Unloaded {backend.model_label()}",
                          {"stage": stage, "backend": backend.name, "model": backend.model_label(),
                           "vram_used_gb": vram_after})
                self.history.append({**(self.current or {}), "until": time.time()})
                self.current = None

    def unload_everything(self) -> list[str]:
        notes = self.engines.release({"ollama", "comfyui"})
        self._free_python_memory()
        return notes

    @staticmethod
    def _free_python_memory() -> None:
        gc.collect()
        torch = sys.modules.get("torch")
        if torch is not None:
            try:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                    torch.cuda.ipc_collect()
            except Exception:
                pass
