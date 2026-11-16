# ComfyUI workflow templates

The built-in templates live in `reelforge/backends/comfyui/workflows/`:

| Template | Kind | Needs |
|---|---|---|
| `flux_schnell_gguf_t2i` | image | ComfyUI-GGUF, `flux1-schnell-Q4_K_S.gguf` (unet), T5-XXL (GGUF or fp8) + `clip_l.safetensors` (text_encoders), `ae.safetensors` (vae) |
| `sdxl_t2i` | image | any SDXL checkpoint (defaults tuned for SDXL-Lightning 4-step) |
| `sd15_t2i` | image | any SD 1.5 checkpoint |
| `wan22_ti2v_5b_gguf_i2v` | video | ComfyUI-GGUF, `Wan2.2-TI2V-5B-Q4_K_M.gguf` (unet), UMT5 encoder, `wan2.2_vae.safetensors` |
| `wan22_ti2v_5b_i2v` | video | `wan2.2_ti2v_5B_fp16.safetensors` (diffusion_models, loaded as fp8), UMT5 fp8, `wan2.2_vae.safetensors` |

## Template format

```json
{
  "id": "my_workflow",
  "kind": "image",
  "title": "My workflow",
  "requires_custom_nodes": [],
  "required_models": {
    "ckpt_name": {"node": "1", "input": "ckpt_name", "default": "model.safetensors", "folder": "checkpoints"}
  },
  "defaults": {"steps": 20, "cfg": 6.0, "width": 576, "height": 1024},
  "inputs": {
    "positive_prompt": [{"node": "2", "input": "text"}],
    "negative_prompt": [{"node": "3", "input": "text"}],
    "seed": [{"node": "5", "input": "seed"}],
    "width": [{"node": "4", "input": "width"}],
    "height": [{"node": "4", "input": "height"}],
    "filename_prefix": [{"node": "7", "input": "filename_prefix"}]
  },
  "outputs": ["7"],
  "workflow": { "...": "the graph from ComfyUI 'Save (API Format)'" }
}
```

ReelForge writes values into the graph by **node id + input name** (never by string replacement), so
prompts with quotes or braces are safe. Video templates also map `start_image` (a `LoadImage` node),
`frames` and `fps`.

## Using your own workflow

1. In ComfyUI enable *Settings → Dev mode*, build your workflow, then **Save (API Format)**.
2. Copy the `.json` into your project folder: `projects/<project>/models/workflows/`
   (or upload it in *Projects → Assets → Custom ComfyUI workflows*).
3. A raw API export is mapped automatically (KSampler seed/steps/cfg, the positive/negative
   CLIPTextEncode nodes, EmptyLatentImage size, LoadImage, SaveImage). For anything unusual, wrap it in
   the template format above.
4. It appears in *Models → Stage parameters → Workflow template*.

Before every run ReelForge asks ComfyUI (`/object_info`) whether all node types and model files exist
and tells you exactly what is missing.
