"""ComfyUI workflow templates (API format + input mapping).

A template file looks like::

    {
      "id": "flux_schnell_gguf_t2i", "kind": "image", "title": "...",
      "requires_custom_nodes": ["ComfyUI-GGUF"],
      "required_models": {"unet_name": {"node": "1", "input": "unet_name", "default": "...", "folder": "unet"}},
      "defaults": {"steps": 4, "cfg": 1.0},
      "inputs": {"positive_prompt": [{"node": "4", "input": "text"}], ...},
      "outputs": ["9"],
      "workflow": { ... ComfyUI "Save (API Format)" graph ... }
    }

Values are written into the graph by node id / input name (never by string
templating), so prompts containing quotes or braces cannot break the JSON.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...errors import ValidationFailed

TEMPLATES_DIR = Path(__file__).parent / "workflows"

KNOWN_CUSTOM_NODES = {
    "UnetLoaderGGUF": "ComfyUI-GGUF (city96)",
    "UnetLoaderGGUFAdvanced": "ComfyUI-GGUF (city96)",
    "CLIPLoaderGGUF": "ComfyUI-GGUF (city96)",
    "DualCLIPLoaderGGUF": "ComfyUI-GGUF (city96)",
    "VHS_VideoCombine": "ComfyUI-VideoHelperSuite",
}


@dataclass
class WorkflowTemplate:
    id: str
    kind: str
    title: str
    workflow: dict[str, Any]
    inputs: dict[str, list[dict[str, str]]]
    description: str = ""
    family: str = ""
    requires_custom_nodes: list[str] = field(default_factory=list)
    required_models: dict[str, dict[str, Any]] = field(default_factory=dict)
    defaults: dict[str, Any] = field(default_factory=dict)
    outputs: list[str] = field(default_factory=list)
    vram_gb: float | None = None
    ram_gb: float | None = None
    size_multiple: int = 16
    fps: int | None = None
    notes: list[str] = field(default_factory=list)
    source: str = "builtin"
    path: str | None = None

    # ------------------------------------------------------------------ build
    def build(self, values: dict[str, Any]) -> dict[str, Any]:
        wf = copy.deepcopy(self.workflow)
        merged = {**self.defaults, **{k: v for k, v in values.items() if v is not None}}
        for slot, meta in self.required_models.items():
            if slot not in merged and meta.get("default"):
                merged[slot] = meta["default"]
        for name, value in merged.items():
            targets = self.inputs.get(name, [])
            if name in self.required_models and not targets:
                meta = self.required_models[name]
                targets = [{"node": str(meta["node"]), "input": meta["input"]}]
            for t in targets:
                node = wf.get(str(t["node"]))
                if node is None:
                    raise ValidationFailed(f"Template {self.id}: node {t['node']} not found for input '{name}'.")
                node.setdefault("inputs", {})[t["input"]] = value
        return wf

    # --------------------------------------------------------------- checks
    def class_types(self) -> set[str]:
        return {n.get("class_type", "") for n in self.workflow.values() if isinstance(n, dict)}

    def validate(self, object_info: dict[str, Any], values: dict[str, Any] | None = None) -> list[str]:
        """Problems that would make ComfyUI reject the workflow (missing nodes/models)."""
        problems: list[str] = []
        for ct in sorted(self.class_types()):
            if ct and ct not in object_info:
                pack = KNOWN_CUSTOM_NODES.get(ct)
                hint = f" Install the '{pack}' custom node pack (ComfyUI-Manager) and restart ComfyUI." if pack else ""
                problems.append(f"ComfyUI has no node type '{ct}'.{hint}")
        values = values or {}
        for slot, meta in self.required_models.items():
            chosen = values.get(slot) or meta.get("default")
            options = self.model_options_for(object_info, slot)
            if options is not None and chosen not in options:
                folder = meta.get("folder", "models")
                problems.append(
                    f"Model file '{chosen}' for '{meta.get('label', slot)}' is not available in ComfyUI "
                    f"(put it in ComfyUI/models/{folder} and restart/refresh ComfyUI).")
        return problems

    def model_options_for(self, object_info: dict[str, Any], slot: str) -> list[str] | None:
        meta = self.required_models.get(slot)
        if not meta:
            return None
        node = self.workflow.get(str(meta["node"]), {})
        info = object_info.get(node.get("class_type", ""))
        if not info:
            return None
        spec = (info.get("input", {}).get("required", {}) or {}).get(meta["input"]) or \
               (info.get("input", {}).get("optional", {}) or {}).get(meta["input"])
        if not spec or not isinstance(spec, list | tuple) or not spec:
            return None
        first = spec[0]
        if isinstance(first, list):
            return [str(x) for x in first]
        if len(spec) > 1 and isinstance(spec[1], dict) and "options" in spec[1]:
            return [str(x) for x in spec[1]["options"]]
        return None

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "title": self.title, "description": self.description,
            "family": self.family, "requires_custom_nodes": self.requires_custom_nodes,
            "required_models": self.required_models, "defaults": self.defaults, "vram_gb": self.vram_gb,
            "ram_gb": self.ram_gb, "size_multiple": self.size_multiple, "fps": self.fps, "notes": self.notes,
            "source": self.source, "inputs": sorted(self.inputs),
        }


def _from_dict(data: dict[str, Any], *, source: str, path: str | None) -> WorkflowTemplate:
    if "workflow" not in data or not isinstance(data["workflow"], dict):
        raise ValidationFailed("Template must contain a 'workflow' object (ComfyUI API format).")
    try:
        return WorkflowTemplate(
            id=str(data["id"]), kind=str(data.get("kind", "image")), title=str(data.get("title", data["id"])),
            workflow=data["workflow"], inputs=data.get("inputs", {}), description=data.get("description", ""),
            family=data.get("family", ""), requires_custom_nodes=data.get("requires_custom_nodes", []),
            required_models=data.get("required_models", {}), defaults=data.get("defaults", {}),
            outputs=[str(o) for o in data.get("outputs", [])], vram_gb=data.get("vram_gb"),
            ram_gb=data.get("ram_gb"), size_multiple=int(data.get("size_multiple", 16)), fps=data.get("fps"),
            notes=data.get("notes", []), source=source, path=path,
        )
    except KeyError as exc:
        raise ValidationFailed(f"Template is missing required key {exc}.")


def load_template(path: Path, *, source: str = "builtin") -> WorkflowTemplate:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationFailed(f"Cannot read workflow template {Path(path).name}: {exc}")
    if isinstance(data, dict) and "workflow" not in data and all(
            isinstance(v, dict) and "class_type" in v for v in data.values()):
        # A raw "Save (API Format)" export: build a template automatically.
        return auto_template(data, template_id=f"custom_{Path(path).stem}", title=Path(path).stem,
                             source=source, path=str(path))
    data.setdefault("id", Path(path).stem)
    return _from_dict(data, source=source, path=str(path))


def list_templates(extra_dirs: list[Path] | None = None) -> dict[str, WorkflowTemplate]:
    out: dict[str, WorkflowTemplate] = {}
    for f in sorted(TEMPLATES_DIR.glob("*.json")):
        t = load_template(f)
        out[t.id] = t
    for d in extra_dirs or []:
        if not Path(d).is_dir():
            continue
        for f in sorted(Path(d).glob("*.json")):
            try:
                t = load_template(f, source="project")
            except ValidationFailed:
                continue
            out[t.id] = t
    return out


def auto_template(workflow: dict[str, Any], *, template_id: str, title: str, source: str = "user",
                  path: str | None = None) -> WorkflowTemplate:
    """Guess an input mapping for a user-exported API workflow."""
    inputs: dict[str, list[dict[str, str]]] = {}
    outputs: list[str] = []
    kind = "image"
    sampler_node = None
    pos_node = neg_node = None
    for nid, node in workflow.items():
        ct = node.get("class_type", "")
        ins = node.get("inputs", {})
        if ct in ("KSampler", "KSamplerAdvanced"):
            sampler_node = nid
            seed_key = "seed" if "seed" in ins else "noise_seed"
            inputs.setdefault("seed", []).append({"node": nid, "input": seed_key})
            for k in ("steps", "cfg"):
                if k in ins:
                    inputs.setdefault(k, []).append({"node": nid, "input": k})
            pos = ins.get("positive")
            neg = ins.get("negative")
            if isinstance(pos, list):
                pos_node = str(pos[0])
            if isinstance(neg, list):
                neg_node = str(neg[0])
        elif ct in ("EmptyLatentImage", "EmptySD3LatentImage", "Wan22ImageToVideoLatent", "WanImageToVideo",
                    "EmptyHunyuanLatentVideo", "LTXVImgToVideo"):
            for k in ("width", "height"):
                if k in ins:
                    inputs.setdefault(k, []).append({"node": nid, "input": k})
            if "length" in ins:
                inputs.setdefault("frames", []).append({"node": nid, "input": "length"})
                kind = "video"
        elif ct == "LoadImage":
            inputs.setdefault("start_image", []).append({"node": nid, "input": "image"})
            kind = "video"
        elif ct in ("SaveImage", "SaveVideo", "SaveWEBM", "VHS_VideoCombine", "SaveAnimatedWEBP"):
            outputs.append(nid)
            if "filename_prefix" in ins:
                inputs.setdefault("filename_prefix", []).append({"node": nid, "input": "filename_prefix"})
    for name, nid in (("positive_prompt", pos_node), ("negative_prompt", neg_node)):
        if nid and nid in workflow and "text" in workflow[nid].get("inputs", {}):
            inputs.setdefault(name, []).append({"node": nid, "input": "text"})
    if not sampler_node or "positive_prompt" not in inputs or not outputs:
        raise ValidationFailed(
            "Could not understand this workflow automatically (need a KSampler, a CLIPTextEncode prompt and a "
            "SaveImage/SaveVideo node). Wrap it in a template file with an explicit 'inputs' mapping.")
    return WorkflowTemplate(id=template_id, kind=kind, title=title, workflow=workflow, inputs=inputs,
                            outputs=outputs, source=source, path=path,
                            description="Custom workflow (inputs mapped automatically).")
