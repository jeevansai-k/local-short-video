"""GPU / RAM / disk / CPU monitoring.

GPU data comes from NVML (nvidia-ml-py) when available, otherwise from
``nvidia-smi``; machines without an NVIDIA GPU report ``available: False``.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import psutil

log = logging.getLogger(__name__)

_nvml_lock = threading.Lock()
_nvml_state: dict[str, Any] = {"init": False, "failed": False}


@dataclass
class GpuInfo:
    available: bool = False
    name: str = ""
    total_gb: float = 0.0
    used_gb: float = 0.0
    free_gb: float = 0.0
    util_pct: float | None = None
    temp_c: float | None = None
    driver: str = ""
    source: str = "none"
    processes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _nvml():
    if _nvml_state["failed"]:
        return None
    try:
        import pynvml  # provided by nvidia-ml-py
    except ImportError:
        _nvml_state["failed"] = True
        return None
    with _nvml_lock:
        if not _nvml_state["init"]:
            try:
                pynvml.nvmlInit()
                _nvml_state["init"] = True
            except Exception:  # NVMLError: no driver / no GPU
                _nvml_state["failed"] = True
                return None
    return pynvml


def _decode(v: Any) -> str:
    return v.decode() if isinstance(v, bytes) else str(v)


def gpu_info(index: int = 0, with_processes: bool = False) -> GpuInfo:
    nv = _nvml()
    if nv is not None:
        try:
            h = nv.nvmlDeviceGetHandleByIndex(index)
            mem = nv.nvmlDeviceGetMemoryInfo(h)
            info = GpuInfo(available=True, name=_decode(nv.nvmlDeviceGetName(h)), total_gb=mem.total / 1024**3,
                           used_gb=mem.used / 1024**3, free_gb=mem.free / 1024**3, source="nvml")
            try:
                info.util_pct = float(nv.nvmlDeviceGetUtilizationRates(h).gpu)
            except Exception:
                pass
            try:
                info.temp_c = float(nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU))
            except Exception:
                pass
            try:
                info.driver = _decode(nv.nvmlSystemGetDriverVersion())
            except Exception:
                pass
            if with_processes:
                info.processes = _nvml_processes(nv, h)
            return _rounded(info)
        except Exception as exc:  # pragma: no cover - driver hiccup
            log.debug("NVML query failed: %s", exc)
    return _nvidia_smi(with_processes)


def _nvml_processes(nv, handle) -> list[dict[str, Any]]:
    out = []
    try:
        procs = nv.nvmlDeviceGetComputeRunningProcesses(handle)
    except Exception:
        return out
    for p in procs:
        used = getattr(p, "usedGpuMemory", None)
        try:
            name = psutil.Process(p.pid).name()
        except psutil.Error:
            name = "?"
        out.append({"pid": p.pid, "name": name,
                    "used_gb": round(used / 1024**3, 2) if isinstance(used, int) and used > 0 else None})
    return out


def _nvidia_smi(with_processes: bool) -> GpuInfo:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return GpuInfo()
    kw = {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu,driver_version",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, **kw)
        line = out.stdout.strip().splitlines()[0]
        name, total, used, free, util, temp, driver = [x.strip() for x in line.split(",")]
        info = GpuInfo(available=True, name=name, total_gb=float(total) / 1024, used_gb=float(used) / 1024,
                       free_gb=float(free) / 1024, util_pct=_f(util), temp_c=_f(temp), driver=driver,
                       source="nvidia-smi")
        if with_processes:
            p = subprocess.run([exe, "--query-compute-apps=pid,process_name,used_memory",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, **kw)
            for row in p.stdout.strip().splitlines():
                parts = [x.strip() for x in row.split(",")]
                if len(parts) >= 3:
                    info.processes.append({"pid": int(parts[0]) if parts[0].isdigit() else None,
                                           "name": Path(parts[1]).name,
                                           "used_gb": round(float(parts[2]) / 1024, 2) if _f(parts[2]) else None})
        return _rounded(info)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return GpuInfo()


def _f(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rounded(i: GpuInfo) -> GpuInfo:
    i.total_gb = round(i.total_gb, 2)
    i.used_gb = round(i.used_gb, 2)
    i.free_gb = round(i.free_gb, 2)
    return i


def disk_free_gb(path: Path) -> float:
    try:
        p = Path(path)
        while not p.exists() and p.parent != p:
            p = p.parent
        return round(shutil.disk_usage(p).free / 1024**3, 2)
    except OSError:
        return 0.0


_cpu_last = {"t": 0.0, "v": 0.0}


def system_snapshot(paths: dict[str, Path] | None = None, with_processes: bool = False) -> dict[str, Any]:
    vm = psutil.virtual_memory()
    now = time.monotonic()
    if now - _cpu_last["t"] > 1.0:
        _cpu_last["v"] = psutil.cpu_percent(interval=None)
        _cpu_last["t"] = now
    disks = {}
    for label, p in (paths or {}).items():
        try:
            du = shutil.disk_usage(p if Path(p).exists() else Path(p).anchor or "/")
            disks[label] = {"path": str(p), "free_gb": round(du.free / 1024**3, 2),
                            "total_gb": round(du.total / 1024**3, 2)}
        except OSError:
            continue
    return {
        "ts": time.time(),
        "gpu": gpu_info(with_processes=with_processes).to_dict(),
        "ram": {"total_gb": round(vm.total / 1024**3, 2), "available_gb": round(vm.available / 1024**3, 2),
                "used_pct": vm.percent},
        "cpu": {"pct": _cpu_last["v"], "cores": psutil.cpu_count(logical=True)},
        "disk": disks,
    }
