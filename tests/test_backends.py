from __future__ import annotations

import io
import json
import sys
import textwrap
import types
from pathlib import Path

import httpx
import numpy as np
import pytest
from PIL import Image

from reelforge.backends.align_whisper import map_timings
from reelforge.backends.comfyui.backends import ComfyUIImage
from reelforge.backends.comfyui.client import ComfyUIClient, ComfyUIError
from reelforge.backends.comfyui.templates import auto_template, list_templates
from reelforge.backends.llm_ollama import OllamaLLM
from reelforge.backends.llm_openai_compat import OpenAICompatLLM
from reelforge.errors import ModelNotConfigured, OutOfMemory
from reelforge.llm.parsing import SCRIPT_JSON_SCHEMA


# ------------------------------------------------------------------ Ollama
def ollama_transport(calls: list[dict]) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content or b"{}")
        calls.append({"path": req.url.path, "body": body})
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.12.0"})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:4b", "model": "qwen3:4b", "size": 2_500_000_000}]})
        if req.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "thinking"]})
        if req.url.path == "/api/generate":
            return httpx.Response(200, json={"done": True})
        if req.url.path == "/api/chat":
            parts = ['{"title": "T", ', '"scenes": []', "}"]
            lines = [json.dumps({"message": {"content": p}, "done": False}) for p in parts]
            lines.append(json.dumps({"message": {"content": ""}, "done": True}))
            return httpx.Response(200, content="\n".join(lines).encode())
        return httpx.Response(404, json={"error": "not found"})
    return httpx.MockTransport(handler)


def test_ollama_generate_and_unload() -> None:
    calls: list[dict] = []
    llm = OllamaLLM("http://127.0.0.1:11434", "qwen3:4b", transport=ollama_transport(calls))
    llm.check()
    assert llm.vram_estimate_gb() and 2.5 < llm.vram_estimate_gb() < 4
    out = llm.generate("sys", "user", json_schema=SCRIPT_JSON_SCHEMA)
    assert out == '{"title": "T", "scenes": []}'
    chat = next(c for c in calls if c["path"] == "/api/chat")["body"]
    assert chat["format"] == SCRIPT_JSON_SCHEMA and chat["think"] is False and chat["stream"] is True
    assert chat["options"]["num_ctx"] == 4096
    llm.unload()
    assert calls[-1]["path"] == "/api/generate" and calls[-1]["body"]["keep_alive"] == 0


def test_ollama_missing_model_and_oom() -> None:
    llm = OllamaLLM("http://127.0.0.1:11434", "llama3.2:3b", transport=ollama_transport([]))
    with pytest.raises(ModelNotConfigured) as ei:
        llm.check()
    assert any("ollama pull llama3.2:3b" in a for a in ei.value.advice)

    def oom(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "model requires more system memory (9 GiB) than is available"})
    llm2 = OllamaLLM("http://127.0.0.1:11434", "x", transport=httpx.MockTransport(oom))
    llm2._caps = []
    with pytest.raises(OutOfMemory):
        llm2.generate("s", "u")


def test_ollama_refuses_remote_url() -> None:
    from reelforge.errors import ValidationFailed

    with pytest.raises(ValidationFailed):
        OllamaLLM("http://ollama.example.com:11434", "x")


def test_openai_compat_stream() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "local-model"}]})
        body = json.loads(req.content)
        assert body["response_format"] == {"type": "json_object"}
        chunks = ["data: " + json.dumps({"choices": [{"delta": {"content": p}}]}) for p in ("{\"a\"", ": 1}")]
        return httpx.Response(200, content=("\n\n".join(chunks) + "\n\ndata: [DONE]\n\n").encode())
    llm = OpenAICompatLLM("http://127.0.0.1:1234/v1", "", transport=httpx.MockTransport(handler))
    llm.check()
    assert llm.model == "local-model"
    assert llm.generate("s", "u") == '{"a": 1}'


def test_openai_compat_never_guesses_between_several_models() -> None:
    """LM Studio lists every downloaded model; an unselected model must not silently become the first (huge) one."""
    from reelforge.errors import ModelNotConfigured

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "qwen-27b"}, {"id": "unsloth/qwen3.5-4b"}]})
    transport = httpx.MockTransport(handler)
    with pytest.raises(ModelNotConfigured, match="will not guess") as ei:
        OpenAICompatLLM("http://127.0.0.1:1234/v1", "", transport=transport).check()
    assert any("qwen3.5-4b" in a for a in ei.value.advice)
    llm = OpenAICompatLLM("http://127.0.0.1:1234/v1", "unsloth/qwen3.5-4b", transport=transport)
    llm.check()
    assert llm.model == "unsloth/qwen3.5-4b"
    with pytest.raises(ModelNotConfigured, match="no model named"):
        OpenAICompatLLM("http://127.0.0.1:1234/v1", "nope", transport=transport).check()


# ----------------------------------------------------------------- ComfyUI
def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 112), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


def comfy_transport(state: dict) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "0.3"}, "devices": [{"name": "cuda:0"}]})
        if p == "/object_info":
            return httpx.Response(200, json=state["object_info"])
        if p == "/prompt":
            state["submitted"] = json.loads(req.content)["prompt"]
            if state.get("reject"):
                return httpx.Response(400, json={"error": {"message": "Prompt outputs failed validation"},
                                                 "node_errors": {"1": {"class_type": "UnetLoaderGGUF",
                                                                       "errors": [{"message": "Value not in list"}]}}})
            return httpx.Response(200, json={"prompt_id": "pid1", "number": 1})
        if p == "/history/pid1":
            if state.get("oom"):
                return httpx.Response(200, json={"pid1": {"status": {"status_str": "error", "completed": False, "messages": [
                    ["execution_error", {"exception_type": "torch.OutOfMemoryError",
                                         "exception_message": "Allocation on device", "node_type": "KSampler"}]]}}})
            return httpx.Response(200, json={"pid1": {"status": {"status_str": "success", "completed": True},
                                                      "outputs": {"9": {"images": [{"filename": "rf_00001_.png",
                                                                                     "subfolder": "reelforge",
                                                                                     "type": "output"}]}}}})
        if p == "/view":
            return httpx.Response(200, content=png_bytes())
        if p == "/free":
            state["freed"] = True
            return httpx.Response(200)
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def flux_object_info() -> dict:
    return {
        "UnetLoaderGGUF": {"input": {"required": {"unet_name": [["flux1-schnell-Q4_K_S.gguf"]]}}},
        "DualCLIPLoaderGGUF": {"input": {"required": {"clip_name1": [["t5-v1_1-xxl-encoder-Q4_K_M.gguf"]],
                                                      "clip_name2": [["clip_l.safetensors"]], "type": [["flux"]]}}},
        "VAELoader": {"input": {"required": {"vae_name": [["ae.safetensors"]]}}},
        "CLIPTextEncode": {}, "EmptySD3LatentImage": {}, "KSampler": {}, "VAEDecode": {}, "SaveImage": {},
    }


def test_comfyui_image_generation(tmp_path: Path) -> None:
    state = {"object_info": flux_object_info()}
    client = ComfyUIClient("http://127.0.0.1:8188", transport=comfy_transport(state))
    tpl = list_templates()["flux_schnell_gguf_t2i"]
    img = ComfyUIImage(client, tpl, {}, {"steps": None})
    img.load()
    meta = img.generate(prompt='a "quoted" {prompt}', negative="", width=576, height=1024, seed=7,
                        out_path=tmp_path / "scene_01.png")
    assert (tmp_path / "scene_01.png").is_file() and meta["prompt_id"] == "pid1"
    wf = state["submitted"]
    assert wf["4"]["inputs"]["text"] == 'a "quoted" {prompt}'
    assert wf["7"]["inputs"]["seed"] == 7 and wf["6"]["inputs"]["width"] == 576
    img.unload()
    assert state["freed"]


def test_comfyui_validation_and_errors(tmp_path: Path) -> None:
    info = flux_object_info()
    del info["UnetLoaderGGUF"]
    tpl = list_templates()["flux_schnell_gguf_t2i"]
    problems = tpl.validate(info)
    assert any("UnetLoaderGGUF" in p and "ComfyUI-GGUF" in p for p in problems)
    ok_info = flux_object_info()
    assert tpl.validate(ok_info) == []
    assert any("missing.gguf" in p for p in tpl.validate(ok_info, {"unet_name": "missing.gguf"}))
    state = {"object_info": ok_info, "reject": True}
    client = ComfyUIClient("http://127.0.0.1:8188", transport=comfy_transport(state))
    with pytest.raises(ComfyUIError) as ei:
        client.queue_prompt({"1": {"class_type": "X", "inputs": {}}})
    assert any("Value not in list" in a for a in ei.value.advice)
    state2 = {"object_info": ok_info, "oom": True}
    c2 = ComfyUIClient("http://127.0.0.1:8188", transport=comfy_transport(state2))
    with pytest.raises(OutOfMemory):
        c2.wait("pid1", expected_seconds=1)


def test_auto_template_maps_user_workflow() -> None:
    wf = list_templates()["sdxl_t2i"].workflow
    t = auto_template(wf, template_id="custom", title="c")
    assert {"seed", "positive_prompt", "negative_prompt", "width", "height", "filename_prefix"} <= set(t.inputs)
    built = t.build({"positive_prompt": "hello", "seed": 3})
    assert built["2"]["inputs"]["text"] == "hello" and built["5"]["inputs"]["seed"] == 3


# ---------------------------------------------------------------- TTS/STT
def test_kokoro_adapter_with_stub(tmp_path: Path, monkeypatch) -> None:
    from reelforge.backends.tts_kokoro_onnx import KokoroOnnxTTS
    from tests.support.fake_models import build_fake_library

    build_fake_library(tmp_path)
    seen = []

    class Kokoro:
        def __init__(self, model, voices):
            self.model = model

        def create(self, text, voice, speed, lang):
            seen.append((text, voice, speed, lang))
            return np.ones(2400, dtype=np.float32) * 0.1, 24000
    monkeypatch.setitem(sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=Kokoro))
    tts = KokoroOnnxTTS(str(tmp_path / "tts/kokoro/kokoro-v1.0.onnx"), str(tmp_path / "tts/kokoro/voices-v1.0.bin"))
    tts.check()
    ids = [v.id for v in tts.voices()]
    assert "am_michael" in ids and "hf_alpha" in ids
    res = tts.synthesize("First sentence. Second one!", voice="bm_george", speed=1.1, language="en")
    assert [s[0] for s in seen] == ["First sentence.", "Second one!"]
    assert seen[0][3] == "en-gb" and seen[0][2] == pytest.approx(1.1)
    assert res.sample_rate == 24000 and len(res.samples) == 2400 * 2 + int(0.12 * 24000)


def test_piper_adapter_with_stub_binary(tmp_path: Path) -> None:
    from reelforge.backends.tts_piper import PiperTTS

    if sys.platform.startswith("win"):
        pytest.skip("stub binary uses a POSIX shebang")
    voice = tmp_path / "en_US-test.onnx"
    voice.write_bytes(b"x")
    (tmp_path / "en_US-test.onnx.json").write_text(json.dumps({"audio": {"sample_rate": 22050}, "language": {"code": "en_US"}}))
    stub = tmp_path / "piper"
    stub.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import sys, wave
        args = sys.argv[1:]
        out = args[args.index("--output_file") + 1]
        text = sys.stdin.read()
        with wave.open(out, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
            w.writeframes(b"\\x10\\x00" * (2205 * max(1, len(text.split()))))
        """))
    stub.chmod(0o755)
    tts = PiperTTS(str(voice), binary=str(stub))
    tts.check()
    assert tts.voices()[0].language == "en-us"
    res = tts.synthesize("three little words", voice="", speed=1.0)
    assert res.sample_rate == 22050 and len(res.samples) == 2205 * 3


def test_whisper_timing_mapping() -> None:
    script = ["Hello,", "brave", "new", "world."]
    recognized = [("hello", 0.0, 0.4), ("brave", 0.5, 0.9), ("world", 1.5, 2.0)]
    out = map_timings(script, recognized, start=10.0, end=12.5)
    assert [w.w for w in out] == script  # spelling from the script
    assert out[0].start == pytest.approx(10.0) and out[3].start == pytest.approx(11.5)
    assert out[1].end <= out[2].start + 1e-6 <= out[3].start + 1e-6  # "new" interpolated between neighbours
