"""Model folder registry and read-only scanner."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..db import Database, dumps, loads
from ..errors import NotFound, ValidationFailed
from .compat import hardware_budget
from .detectors import (
    PICKLE_EXT,
    WEIGHT_EXT,
    detect_ct2_whisper,
    detect_diffusers,
    detect_gguf,
    detect_ollama_store,
    detect_onnx,
    detect_pickle,
    detect_safetensors,
    detect_transformers,
)
from .explain import explain_path

log = logging.getLogger(__name__)

SKIP_DIRS = {"node_modules", "__pycache__", ".git", "venv", ".venv", "site-packages", "$recycle.bin",
             "system volume information", "windows", "program files", "program files (x86)", "appdata",
             "custom_nodes", "input", "output", "temp", "user"}
MAX_DEPTH = 8
MAX_ENTRIES = 200_000
TIME_BUDGET_S = 90.0


class ScanStatus:
    def __init__(self) -> None:
        self.running = False
        self.folder: str | None = None
        self.files_seen = 0
        self.models_found = 0
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.message = ""
        self.errors: list[str] = []

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class ModelScanner:
    def __init__(self, db: Database, publish: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.db = db
        self.publish = publish or (lambda m: None)
        self.status = ScanStatus()
        self._lock = threading.Lock()

    # ------------------------------------------------------------- folders
    def folders(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT f.*, (SELECT COUNT(*) FROM models m WHERE m.folder_id=f.id) AS model_count "
                             "FROM model_folders f ORDER BY builtin DESC, id")
        for r in rows:
            r["exists"] = Path(r["path"]).is_dir()
        return rows

    def add_folder(self, path: str, label: str = "", builtin: bool = False) -> dict[str, Any]:
        raw = (path or "").strip().strip('"')
        if not raw:
            raise ValidationFailed("Enter a folder path.")
        p = Path(os.path.expandvars(raw)).expanduser()
        if not p.is_absolute():
            raise ValidationFailed("Use a full (absolute) path, e.g. C:\\ComfyUI\\models or /home/me/models.")
        if p.is_file():                      # a model FILE was given: register the folder that holds it
            p = p.parent
        if not p.is_dir():
            raise ValidationFailed(f"Not found: {p}. Check the path (for a drive mounted at /mnt/..., make sure it is mounted).")
        p = p.resolve()
        if p == Path(p.anchor):
            raise ValidationFailed("Scanning a whole drive is too slow. Pick the folder that contains your models.")
        existing = self.db.query_one("SELECT * FROM model_folders WHERE path=?", (str(p),))
        if existing:
            return existing
        self.db.execute("INSERT INTO model_folders(path, label, added_at, builtin) VALUES(?,?,?,?)",
                        (str(p), label or p.name, time.time(), 1 if builtin else 0))
        return self.db.query_one("SELECT * FROM model_folders WHERE path=?", (str(p),))  # type: ignore[return-value]

    def remove_folder(self, folder_id: int) -> None:
        row = self.db.query_one("SELECT * FROM model_folders WHERE id=?", (folder_id,))
        if not row:
            raise NotFound("Folder not found.")
        self.db.execute("DELETE FROM models WHERE folder_id=?", (folder_id,))
        self.db.execute("DELETE FROM model_folders WHERE id=?", (folder_id,))

    def suggestions(self) -> list[dict[str, str]]:
        home = Path.home()
        cands: list[tuple[str, Path]] = []
        if os.environ.get("OLLAMA_MODELS"):
            cands.append(("Ollama models (OLLAMA_MODELS)", Path(os.environ["OLLAMA_MODELS"])))
        cands.append(("Ollama models", home / ".ollama" / "models"))
        if sys.platform.startswith("linux"):
            cands.append(("Ollama models (service)", Path("/usr/share/ollama/.ollama/models")))
        hf_home = Path(os.environ.get("HF_HOME", home / ".cache" / "huggingface"))
        cands.append(("Hugging Face cache", hf_home / "hub"))
        for base in [home, home / "Documents", home / "Desktop", Path("C:/"), Path("D:/")]:
            for name in ("ComfyUI", "ComfyUI_windows_portable/ComfyUI", "comfyui"):
                cands.append(("ComfyUI models", base / name / "models"))
        cands.append(("LM Studio models", home / ".lmstudio" / "models"))
        cands.append(("LM Studio models", home / ".cache" / "lm-studio" / "models"))
        known = {r["path"] for r in self.db.query("SELECT path FROM model_folders")}
        out, seen = [], set()
        for label, p in cands:
            try:
                if p.is_dir():
                    rp = str(p.resolve())
                    if rp not in known and rp not in seen:
                        seen.add(rp)
                        out.append({"label": label, "path": rp})
            except OSError:
                continue
        return out

    # ---------------------------------------------------------------- scan
    def scan_when_idle(self, folder_ids: list[int] | None = None, timeout: float = 600.0) -> dict[str, Any]:
        """Like scan(), but waits for a scan that is already running (e.g. the start-up scan) instead of failing."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                return self.scan(folder_ids)
            except ValidationFailed as exc:
                if "already running" not in exc.message or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)

    def scan(self, folder_ids: list[int] | None = None, reserve_gb: float = 0.8) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            raise ValidationFailed("A scan is already running.")
        st = self.status = ScanStatus()
        st.running = True
        st.started_at = time.time()
        try:
            budget = hardware_budget(reserve_gb)
            folders = [f for f in self.folders() if folder_ids is None or f["id"] in folder_ids]
            for f in folders:
                st.folder = f["path"]
                self._emit()
                if not Path(f["path"]).is_dir():
                    st.errors.append(f"Folder missing: {f['path']}")
                    continue
                records = self._scan_folder(Path(f["path"]), budget, st)
                with self.db.transaction():
                    self.db.conn.execute("DELETE FROM models WHERE folder_id=?", (f["id"],))
                    for rec in records:
                        self.db.conn.execute(
                            "INSERT OR REPLACE INTO models(id, folder_id, path, size, mtime, data, scanned_at) "
                            "VALUES(?,?,?,?,?,?,?)",
                            (rec["id"], f["id"], rec["path"], rec["size_bytes"], 0, dumps(rec), time.time()))
                self.db.execute("UPDATE model_folders SET last_scan_at=? WHERE id=?", (time.time(), f["id"]))
                st.models_found += len(records)
            self._link_companions()
            st.message = f"Found {st.models_found} models in {len(folders)} folder(s)."
        finally:
            st.running = False
            st.finished_at = time.time()
            self._lock.release()
            self._emit()
        return st.to_dict()

    def ensure_registered(self, paths: list[str]) -> list[str]:
        """Register the folder of every existing model file/folder in ``paths`` (e.g. paths saved in Settings) that
        no registered folder covers yet. Returns the folders added."""
        added: list[str] = []
        for raw in paths:
            if not raw:
                continue
            try:
                p = Path(os.path.expandvars(raw)).expanduser()
                if not p.exists() or not p.is_absolute():
                    continue
                folder = p.parent if p.is_file() else p
                if self.covering_folder(folder) is None and folder != Path(folder.anchor):
                    self.add_folder(str(folder), f"Configured: {folder.name}")
                    added.append(str(folder))
            except Exception as exc:  # unreadable mount etc.: never block start-up
                log.debug("ensure_registered(%s): %s", raw, exc)
        return added

    # ----------------------------------------------------------- ComfyUI placement
    COMFY_SUBDIRS = ("unet", "checkpoints", "vae", "diffusion_models", "text_encoders", "clip", "loras")

    def comfy_models_dir(self) -> Path | None:
        """The ComfyUI ``models`` folder among the registered folders (or one inside them)."""
        for f in self.folders():
            for cand in (Path(f["path"]), Path(f["path"]) / "models"):
                if cand.is_dir() and any((cand / s).is_dir() for s in self.COMFY_SUBDIRS):
                    return cand
        return None

    @staticmethod
    def comfy_subfolder(rec: dict[str, Any]) -> str | None:
        kind, fmt = rec.get("kind"), rec.get("format")
        if kind == "vae":
            return "vae"
        if kind == "text_encoder":
            return "text_encoders"
        if kind == "lora":
            return "loras"
        if kind in ("image", "video") and fmt in ("gguf", "safetensors"):
            if (rec.get("details") or {}).get("role") == "checkpoint":
                return "checkpoints"
            return "unet" if fmt == "gguf" else "diffusion_models"
        return None

    COMPANIONS = {"flux": {"flux_vae", "t5xxl", "clip_l"}, "wan22_5b": {"wan22_vae", "umt5"}}

    def _link_file(self, rec: dict[str, Any], root: Path) -> Path:
        sub = self.comfy_subfolder(rec)
        if sub is None:
            raise ValidationFailed(f"'{rec.get('name')}' is not a ComfyUI model file.")
        src = Path(rec["path"])
        dst = root / sub / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_symlink() and not dst.exists():  # dangling link left by a moved / deleted file: replace it
            dst.unlink()
        if dst.is_symlink() or dst.exists():
            if dst.resolve() != src.resolve():
                raise ValidationFailed(f"{dst} already exists and is a different file. Rename one of them.")
            return dst
        try:
            dst.symlink_to(src)
        except OSError as exc:
            raise ValidationFailed(
                f"Could not create a link in {dst.parent}: {exc.strerror or exc}.",
                advice=["On Windows, enable Developer Mode (allows symbolic links) or copy the file there yourself.",
                        "Or add the model's folder to ComfyUI's extra_model_paths.yaml."]) from exc
        return dst

    def link_with_companions(self, model_id: str, root: Path) -> dict[str, Any]:
        """Link a FLUX / SDXL / Wan model AND the VAE / text encoders it needs into ComfyUI's ``models`` folder,
        then re-index that folder once. Returns the id of the linked main model and what was linked."""
        rec = self.get(model_id)
        fam = rec.get("family", "")
        todo = [rec]
        need = self.COMPANIONS.get(fam, set())
        have = {r.get("family") for r in self.list() if r.get("comfy") and r.get("family") in need}
        for r in self.list():
            if r.get("family") in need - have and not r.get("comfy") and r.get("kind") in ("vae", "text_encoder"):
                todo.append(r)
                have.add(r.get("family"))
        linked = [self._link_file(r, root) for r in todo]
        folder = self.covering_folder(root) or self.add_folder(str(root), "ComfyUI models")
        self.scan_when_idle([folder["id"]])
        from .detectors import model_id as _mid

        return {"model_id": _mid(linked[0]), "linked": [str(p) for p in linked], "comfy_models": str(root)}

    def link_into_comfyui(self, model_id: str) -> dict[str, Any]:
        """Make a model that lives elsewhere visible to ComfyUI with a symbolic link (no copy, no move)."""
        rec = self.get(model_id)
        if rec.get("comfy"):
            raise ValidationFailed("This model is already inside a ComfyUI models folder.")
        sub = self.comfy_subfolder(rec)
        if sub is None:
            raise ValidationFailed(f"'{rec.get('name')}' ({rec.get('kind')}/{rec.get('format')}) is not a ComfyUI model file.")
        root = self.comfy_models_dir()
        if root is None:
            raise ValidationFailed(
                "ReelForge does not know where ComfyUI's models folder is.",
                details={"advice": ["Add ComfyUI's models folder (e.g. ~/AI/ComfyUI/models) as a model folder first.",
                                    "Or add this folder to ComfyUI's extra_model_paths.yaml."]})
        src = Path(rec["path"])
        dst = root / sub / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_symlink() or dst.exists():
            if dst.resolve() != src.resolve():
                raise ValidationFailed(f"{dst} already exists and is a different file.")
        else:
            try:
                dst.symlink_to(src)
            except OSError as exc:
                raise ValidationFailed(
                    f"Could not create a link in {dst.parent}: {exc.strerror or exc}.",
                    details={"advice": ["On Windows, enable Developer Mode (allows symbolic links) or copy the file there yourself.",
                                        "Or add the model's folder to ComfyUI's extra_model_paths.yaml."]}) from exc
        folder = self.covering_folder(root)
        self.scan([folder["id"]] if folder else None)
        return {"linked": str(dst), "subfolder": sub, "comfy_models": str(root)}

    # ------------------------------------------------- downloads auto-registration
    def covering_folder(self, path: Path) -> dict[str, Any] | None:
        """The registered model folder that contains ``path`` (the deepest one), if any."""
        best = None
        for f in self.folders():
            root = Path(f["path"])
            try:
                path.resolve().relative_to(root)
            except ValueError:
                continue
            if best is None or len(f["path"]) > len(best["path"]):
                best = f
        return best

    def register_download(self, dest: Path, reserve_gb: float = 0.8) -> dict[str, Any]:
        """Make a freshly downloaded file discoverable without any manual step.

        * the file's folder is registered as a model folder unless a registered folder already contains it,
        * the file's own directory (not the whole registered tree) is re-indexed,
        * companion links (VAE / text encoder / voices) are refreshed.
        """
        dest = Path(dest).resolve()
        folder = self.covering_folder(dest.parent) or self.add_folder(str(dest.parent), f"Downloads: {dest.parent.name}")
        if not self._lock.acquire(timeout=300):
            raise ValidationFailed("A scan is still running; the download will be indexed on the next scan.")
        st = self.status = ScanStatus()
        st.running, st.started_at, st.folder = True, time.time(), str(dest.parent)
        try:
            budget = hardware_budget(reserve_gb)
            records = self._scan_folder(dest.parent, budget, st)
            prefix = str(dest.parent).rstrip("/\\") + os.sep
            with self.db.transaction():
                for row in self.db.query("SELECT id, path FROM models WHERE folder_id=?", (folder["id"],)):
                    if str(row["path"]).startswith(prefix):
                        self.db.conn.execute("DELETE FROM models WHERE id=?", (row["id"],))
                for rec in records:
                    self.db.conn.execute(
                        "INSERT OR REPLACE INTO models(id, folder_id, path, size, mtime, data, scanned_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (rec["id"], folder["id"], rec["path"], rec["size_bytes"], 0, dumps(rec), time.time()))
            self._link_companions()
            st.models_found = len(records)
            st.message = f"Indexed {len(records)} model(s) in {dest.parent}."
        finally:
            st.running = False
            st.finished_at = time.time()
            self._lock.release()
            self._emit()
        return {"folder": folder, "indexed": st.models_found, "registered_now": folder.get("last_scan_at") is None}

    def _emit(self) -> None:
        self.publish({"type": "scan", **self.status.to_dict()})

    def _scan_folder(self, root: Path, budget: dict[str, Any], st: ScanStatus) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        deadline = time.monotonic() + TIME_BUDGET_S
        stack: deque[tuple[Path, int]] = deque([(root, 0)])   # breadth-first: shallow folders are never starved by deep trees
        entries_seen = 0
        while stack:
            if time.monotonic() > deadline:
                st.errors.append(f"Scan of {root} stopped after {int(TIME_BUDGET_S)} s (folder too large).")
                break
            d, depth = stack.popleft()
            try:
                with os.scandir(d) as it:
                    entries = list(it)
            except OSError as exc:
                st.errors.append(f"Cannot read {d}: {exc.strerror or exc}")
                continue
            entries_seen += len(entries)
            if entries_seen > MAX_ENTRIES:
                st.errors.append(f"Stopped scanning {root}: more than {MAX_ENTRIES} entries.")
                break
            names = {e.name for e in entries}
            claimed = False
            # --- directory-level detection
            if "manifests" in names and "blobs" in names:
                out += detect_ollama_store(d, budget)
                continue
            if "model_index.json" in names:
                rec = detect_diffusers(d, budget)
                if rec:
                    out.append(rec)
                    continue
            if "model.bin" in names:
                rec = detect_ct2_whisper(d, budget, names)
                if rec:
                    out.append(rec)
                    continue
            if "config.json" in names and any(n.endswith((".safetensors", ".bin")) for n in names) \
                    and not any(n.endswith(".gguf") for n in names):
                rec = detect_transformers(d, budget, names)
                if rec:
                    out.append(rec)
                    claimed = True
            # --- files
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        low = e.name.lower()
                        if claimed or depth >= MAX_DEPTH or low.startswith(".") or low in SKIP_DIRS:
                            continue
                        stack.append((Path(e.path), depth + 1))
                        continue
                    if claimed or not e.is_file(follow_symlinks=True):
                        continue
                except OSError:
                    continue
                ext = os.path.splitext(e.name)[1].lower()
                if ext not in WEIGHT_EXT:
                    continue
                st.files_seen += 1
                if st.files_seen % 25 == 0:
                    self._emit()
                p = Path(e.path)
                try:
                    rec = self._detect_file(p, ext, names, budget)
                except OSError as exc:
                    st.errors.append(f"Cannot read {p.name}: {exc}")
                    continue
                except Exception as exc:  # unexpected header layout: skip THIS file, keep scanning the folder
                    log.warning("Could not identify %s: %s", p, exc)
                    st.errors.append(f"Could not identify {p.name} ({type(exc).__name__}); other files were still scanned.")
                    continue
                if rec:
                    out.append(rec)
        return out

    @staticmethod
    def _detect_file(p: Path, ext: str, names: set[str], budget: dict[str, Any]) -> dict[str, Any] | None:
        # Some detectors identify a model by name alone, so verify it can actually be opened.
        with p.open("rb"):
            pass
        if ext == ".gguf":
            return detect_gguf(p, budget)
        if ext in (".safetensors", ".sft"):
            return detect_safetensors(p, budget)
        if ext == ".onnx":
            return detect_onnx(p, budget, names)
        if ext in PICKLE_EXT:
            if p.name.lower().startswith("voices"):
                return None  # Kokoro voice pack: a companion of the .onnx model, not a model itself
            if p.stat().st_size < 1_000_000:
                return None  # small .bin/.pt files are rarely models (optimizer states, voices...)
            return detect_pickle(p, budget)
        return None

    def index_path(self, path: str, reserve_gb: float = 0.8) -> dict[str, Any]:
        """Detect and register ONE model file (or model folder) directly - no folder walk, so it works even when the
        surrounding tree is huge or slow. Returns ``{"folder", "models": [...], "problems": [...]}``; ``problems``
        explains exactly why nothing was recognised."""
        raw = os.path.expandvars((path or "").strip().strip('"').strip("'"))
        p = Path(raw).expanduser()
        if not raw or not p.is_absolute():
            raise ValidationFailed("Use a full (absolute) path, e.g. /mnt/data/models/kokoro-v1.0.onnx")
        if not p.exists():
            why = explain_path(p)
            raise ValidationFailed(why[0], advice=why[1:], details={"problems": why})
        folder = self.add_folder(str(p.parent if p.is_file() else p))      # raises with a clear message if unreadable
        covering = self.covering_folder(p if p.is_dir() else p.parent) or folder
        budget = hardware_budget(reserve_gb)
        st = ScanStatus()
        records: list[dict[str, Any]] = []
        try:
            if p.is_file():
                names = set(os.listdir(p.parent))
                rec = self._detect_file(p, p.suffix.lower(), names, budget)
                records = [rec] if rec else []
            elif p.is_dir():
                records = self._scan_folder(p, budget, st)
        except OSError as exc:
            return {"folder": folder, "models": [], "problems": [f"Cannot read {p}: {exc.strerror or exc}."]}
        with self.db.transaction():
            for rec in records:
                self.db.conn.execute(
                    "INSERT OR REPLACE INTO models(id, folder_id, path, size, mtime, data, scanned_at) VALUES(?,?,?,?,?,?,?)",
                    (rec["id"], covering["id"], rec["path"], rec["size_bytes"], 0, dumps(rec), time.time()))
        if records:
            self._link_companions()
        problems = list(st.errors) + ([] if records else explain_path(p))
        return {"folder": folder, "models": [{"id": r["id"], "name": r["name"], "kind": r["kind"], "family": r["family"],
                                              "missing": r["missing"]} for r in records], "problems": problems}

    def _link_companions(self) -> None:
        rows = self.db.query("SELECT id, data FROM models")
        recs = [loads(r["data"], {}) for r in rows]
        fams: dict[str, set[str]] = {}
        for r in recs:
            fams.setdefault(r.get("kind", ""), set()).add(r.get("family", ""))
        vaes = fams.get("vae", set())
        tes = fams.get("text_encoder", set())
        for r in recs:
            missing = [m for m in r.get("missing", []) if not m.startswith("companion:")]
            needs: list[str] = []
            if r.get("kind") == "image" and r.get("family") == "flux" and r.get("details", {}).get("role") != "checkpoint":
                if "flux_vae" not in vaes:
                    needs.append("companion: FLUX VAE (ae.safetensors) in ComfyUI/models/vae")
                if "t5xxl" not in tes:
                    needs.append("companion: T5-XXL text encoder (t5xxl_fp8 or t5-v1_1-xxl GGUF)")
                if "clip_l" not in tes:
                    needs.append("companion: CLIP-L text encoder (clip_l.safetensors)")
            if r.get("kind") == "video" and str(r.get("family", "")).startswith("wan"):
                want_vae = "wan22_vae" if r.get("family") == "wan22_5b" else "wan21_vae"
                if want_vae not in vaes:
                    needs.append(f"companion: {'Wan 2.2' if want_vae == 'wan22_vae' else 'Wan 2.1'} VAE in ComfyUI/models/vae")
                if "umt5" not in tes:
                    needs.append("companion: UMT5-XXL text encoder (umt5_xxl_fp8 or GGUF)")
            r["missing"] = missing + needs
            self.db.execute("UPDATE models SET data=? WHERE id=?", (dumps(r), r["id"]))

    # --------------------------------------------------------------- query
    def list(self, kind: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT folder_id, data FROM models ORDER BY path")
        out = []
        for row in rows:
            rec = loads(row["data"], {})
            rec["folder_id"] = row["folder_id"]
            if kind and rec.get("kind") != kind:
                continue
            out.append(rec)
        order = {"llm": 0, "tts": 1, "image": 2, "video": 3, "stt": 4, "vae": 5, "text_encoder": 6}
        out.sort(key=lambda r: (order.get(r.get("kind", ""), 9), r.get("name", "").lower()))
        return out

    def get(self, model_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT folder_id, data FROM models WHERE id=?", (model_id,))
        if not row:
            raise NotFound("Model not found (rescan the folders).")
        rec = loads(row["data"], {})
        rec["folder_id"] = row["folder_id"]
        return rec
