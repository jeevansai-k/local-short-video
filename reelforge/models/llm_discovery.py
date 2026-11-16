"""Live discovery of text models on the local servers (LM Studio, Ollama) and a memory-risk estimate for each.

Nothing here is cached: every call asks the servers, so the answer always matches what is installed *now*.
The parameter count and quantisation are read from the model name / Ollama details, so the VRAM figure is an
estimate (weights + ~0.8 GB for KV cache and runtime), clearly labelled as such in the UI.
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from ..backends.failures import is_load_failure
from ..config import Settings
from ..errors import ReelForgeError, ValidationFailed
from ..runtime.resources import gpu_info
from ..schemas.settings import AppSettings
from ..security import check_engine_url
from .workflow import OLLAMA_PREFIX, OPENAI_PREFIX

_PARAMS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([bm])(?![a-z])", re.I)
_QUANTS = (("fp32", 4.0), ("f32", 4.0), ("fp16", 2.0), ("f16", 2.0), ("bf16", 2.0), ("q8", 1.07), ("8bit", 1.07),
           ("8-bit", 1.07), ("q6", 0.82), ("q5", 0.69), ("q4", 0.6), ("4bit", 0.6), ("4-bit", 0.6), ("q3", 0.45),
           ("q2", 0.35), ("iq", 0.4))


def estimate_params_b(*names: str) -> float | None:
    """Billions of parameters from e.g. ``qwen3.5-4b`` / ``4.0B`` / ``270m``; the first (largest-context) hit wins."""
    for name in names:
        m = _PARAMS.search(name or "")
        if m:
            v = float(m.group(1))
            return round(v / 1000, 3) if m.group(2).lower() == "m" else v
    return None


def bytes_per_param(*names: str) -> float:
    low = " ".join(names).lower()
    for key, bpp in _QUANTS:
        if key in low:
            return bpp
    return 0.6  # Q4_K_M-like default, what LM Studio / Ollama ship most often


def estimate_vram_gb(params_b: float | None, *names: str) -> float | None:
    if params_b is None:
        return None
    return round(params_b * bytes_per_param(*names) + 0.8, 1)


def risk_for(vram_gb: float | None, budget_gb: float) -> str:
    if vram_gb is None:
        return "unknown"
    if vram_gb <= budget_gb * 0.92:
        return "safe"
    if vram_gb <= budget_gb * 1.4:
        return "tight"
    return "high"


def _label(params_b: float | None, vram: float | None, risk: str, gpu_name: str) -> str:
    size = f"{params_b:g}B" if params_b else "?B"
    if vram is None:
        return f"{size} • size unknown"
    gpu = gpu_name or "this PC"
    tail = {"safe": f"Safe for {gpu}", "tight": f"Tight on {gpu} (partly CPU)", "high": "High OOM Risk",
            "unknown": "unknown"}[risk]
    return f"{size} • ~{vram:.1f} GB VRAM — {tail}"


def _client(base: str, env: Settings, what: str, timeout: float = 3.0) -> tuple[httpx.Client, str]:
    root = check_engine_url(base, allow_remote=env.allow_remote_backends, what=what)
    return httpx.Client(timeout=timeout, trust_env=False), root


def _lmstudio_root(url: str) -> str:
    return re.sub(r"/v1/?$", "", url.rstrip("/"))


def _entry(provider: str, raw: str, *, loaded: bool | None, quant: str = "", params_b: float | None,
           budget: float, gpu_name: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    vram = estimate_vram_gb(params_b, raw, quant)
    risk = risk_for(vram, budget)
    prefix = OLLAMA_PREFIX if provider == "ollama" else OPENAI_PREFIX
    return {"id": f"{prefix}{raw}", "model": raw, "provider": provider,
            "provider_label": {"lmstudio": "LM Studio", "ollama": "Ollama"}[provider], "loaded": loaded,
            "quant": quant, "params_b": params_b, "vram_gb": vram, "risk": risk,
            "label": _label(params_b, vram, risk, gpu_name), "selectable": True, **(extra or {})}


def hardware(reserve_gb: float) -> dict[str, Any]:
    g = gpu_info()
    import psutil

    ram = psutil.virtual_memory().total / 1024**3
    budget = max(0.5, g.total_gb - reserve_gb) if g.available else round(ram * 0.4, 1)
    return {"gpu": g.name if g.available else "", "vram_total_gb": g.total_gb, "vram_free_gb": g.free_gb,
            "budget_gb": round(budget, 1), "ram_gb": round(ram, 1), "gpu_available": g.available}


def discover_lmstudio(app: AppSettings, env: Settings, hw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"provider": "lmstudio", "url": app.openai_compat_url, "reachable": False, "models": [],
                           "error": None}
    try:
        client, base = _client(app.openai_compat_url, env, "OpenAI-compatible server")
    except ValidationFailed as exc:
        out["error"] = exc.message
        return out
    root = _lmstudio_root(base)
    with client:
        try:  # LM Studio's native REST API reports load state, type and quantisation
            r = client.get(root + "/api/v0/models")
            if r.status_code == 200:
                out["reachable"] = True
                for m in r.json().get("data", []):
                    if m.get("type") in ("embeddings", "embedding"):
                        continue
                    rid = m.get("id") or ""
                    if not rid:
                        continue
                    out["models"].append(_entry(
                        "lmstudio", rid, loaded=m.get("state") == "loaded", quant=str(m.get("quantization") or ""),
                        params_b=estimate_params_b(rid, str(m.get("arch") or "")), budget=hw["budget_gb"],
                        gpu_name=hw["gpu"], extra={"max_context": m.get("max_context_length")}))
                return out
        except (httpx.HTTPError, ValueError):
            pass
        try:  # generic OpenAI-compatible list (llama.cpp server, older LM Studio): no load state
            r = client.get(base + "/models")
            if r.status_code == 200:
                out["reachable"] = True
                for m in r.json().get("data", []):
                    rid = m.get("id") or ""
                    if rid and "embed" not in rid.lower():
                        out["models"].append(_entry("lmstudio", rid, loaded=None, params_b=estimate_params_b(rid),
                                                    budget=hw["budget_gb"], gpu_name=hw["gpu"]))
            else:
                out["error"] = f"HTTP {r.status_code}"
        except (httpx.HTTPError, ValueError) as exc:
            out["error"] = f"{type(exc).__name__}: not reachable at {base}"
    return out


def discover_ollama(app: AppSettings, env: Settings, hw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"provider": "ollama", "url": app.ollama_url, "reachable": False, "models": [],
                           "error": None}
    try:
        client, base = _client(app.ollama_url, env, "Ollama")
    except ValidationFailed as exc:
        out["error"] = exc.message
        return out
    with client:
        try:
            tags = client.get(base + "/api/tags")
            if tags.status_code != 200:
                out["error"] = f"HTTP {tags.status_code}"
                return out
            out["reachable"] = True
            try:
                ps = client.get(base + "/api/ps", timeout=2.0).json().get("models", [])
            except (httpx.HTTPError, ValueError):
                ps = []
            loaded = {m.get("name") or m.get("model") for m in ps}
            for m in tags.json().get("models", []):
                name = m.get("name") or m.get("model") or ""
                d = m.get("details") or {}
                if not name or "embed" in name.lower():
                    continue
                params = estimate_params_b(str(d.get("parameter_size") or ""), name)
                out["models"].append(_entry("ollama", name, loaded=name in loaded, quant=str(d.get("quantization_level") or ""),
                                            params_b=params, budget=hw["budget_gb"], gpu_name=hw["gpu"]))
        except (httpx.HTTPError, ValueError) as exc:
            out["error"] = f"{type(exc).__name__}: not reachable at {base}"
    return out


def discover(app: AppSettings, env: Settings) -> dict[str, Any]:
    hw = hardware(app.vram_reserve_gb)
    lm = discover_lmstudio(app, env, hw)
    ol = discover_ollama(app, env, hw)
    return {"hardware": hw, "providers": {"lmstudio": {k: v for k, v in lm.items() if k != "models"},
                                           "ollama": {k: v for k, v in ol.items() if k != "models"}},
            "models": lm["models"] + ol["models"], "at": time.time()}


def lightweight_choice(models: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Best model that fits: already loaded first, then the largest one rated safe, else the smallest."""
    safe = [m for m in models if m["risk"] == "safe"]
    if safe:
        return sorted(safe, key=lambda m: (not m.get("loaded"), -(m["params_b"] or 0)))[0]
    sized = [m for m in models if m["vram_gb"] is not None]
    return min(sized, key=lambda m: m["vram_gb"]) if sized else (models[0] if models else None)


# ------------------------------------------------------------------ 1-token test ping
def test_model(app: AppSettings, env: Settings, provider: str, model: str) -> dict[str, Any]:
    """Send a 1-token request. Success proves the server can actually LOAD and run the model."""
    if not model:
        raise ValidationFailed("Choose a model first.")
    t0 = time.monotonic()
    try:
        if provider == "ollama":
            client, base = _client(app.ollama_url, env, "Ollama", timeout=180.0)
            with client:
                r = client.post(base + "/api/generate", json={"model": model, "prompt": "Hi", "stream": False,
                                                              "options": {"num_predict": 1}, "keep_alive": 0})
        else:
            client, base = _client(app.openai_compat_url, env, "OpenAI-compatible server", timeout=180.0)
            with client:
                r = client.post(base + "/chat/completions", json={
                    "model": model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1, "stream": False})
    except ReelForgeError:
        raise
    except httpx.HTTPError as exc:
        return {"ok": False, "status": 0, "latency_ms": round((time.monotonic() - t0) * 1000),
                "error": f"Cannot reach the server ({type(exc).__name__}). Is it running?", "load_failure": False}
    text = r.text
    ok = r.status_code == 200
    msg = ""
    if not ok:
        try:
            body = r.json()
            err = body.get("error")
            msg = (err.get("message") if isinstance(err, dict) else err) or text
        except ValueError:
            msg = text
    return {"ok": ok, "status": r.status_code, "latency_ms": round((time.monotonic() - t0) * 1000),
            "error": None if ok else str(msg)[:400], "load_failure": (not ok) and is_load_failure(text)}
