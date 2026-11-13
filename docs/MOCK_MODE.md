# Mock mode — test everything before downloading models

Mock mode is the default on first start (**Settings → Mode**). Every stage uses a stand-in that needs no
model and almost no memory, while the rest of the system — folders, queue, worker, progress, approvals,
FFmpeg rendering, export — is the real thing.

| Stage | Mock behaviour |
|---|---|
| Script | deterministic writer using the story type's vocabulary + keywords from your idea; full scripts are split into scenes without changing your words |
| Voiceover | soft tone "speech": one burst per word, pauses at punctuation, exact word timings (you can *hear* caption sync) |
| Keyframes | procedural placeholder images (gradient sky, moon, mountains, scene number, the image prompt) at the profile size |
| AI motion | short FFmpeg-animated clips from the keyframe (for scenes marked AI motion) |
| Captions / assembly / QC / export | real: ASS/SRT/VTT, Ken Burns segments, ducked music, loudness normalisation, H.264 MP4, ffprobe checks |
| Music | built-in synthesized tracks (`Ambient pad`, `Dark drone`, `Uplift`) — no downloads |

`RF_MOCK_DELAY_SCALE` in `.env` adds short realistic waits (1.0) so you can watch the progress bars; set it to
`0` for maximum speed.

## 10-minute tour

1. **Dashboard** → click a preset tile (e.g. *Horror Stories*). This creates `projects/horror_stories/` with
   `config.json`, `prompts/`, `assets/`, `models/`, `stories/`, `output/`.
2. **New story** → write an idea, keep the defaults (45 s, Ken Burns, Safe profile, music on) →
   **Create & write script**.
3. The script appears in a few seconds. Edit a narration line, reorder two scenes, change a camera move,
   switch on *AI motion* for one scene and set the brief's motion to *AI motion for selected scenes*
   (Edit brief) → **Save**.
4. **Approve & produce video** → you land on **Pipeline**: overall and step progress, ETA, the stage list,
   scene thumbnails appearing, the current-model card (loading/unloading mock models), resources and the live
   log. Try **Pause** and **Resume**, or **Cancel** and then **Run pipeline** again — finished scenes are reused.
5. When the job waits for you, open **Review & Export**: play the reel, play single scenes, change one image
   prompt and click **New image** (only that scene is regenerated), then **Approve & export**.
6. **Projects → Outputs** lists `output/<date>_story_001_<title>.mp4/.srt/.jpg/.txt`. **Post text** gives
   copy buttons for title, description and hashtags.
7. **Models**: run `python scripts/make_fake_model_library.py`, add the printed folder, and see detection,
   VRAM estimates, *fits in 6 GB* badges and missing-companion warnings. Click **Use** on a fake Kokoro model to
   see how stage assignment works (stay in mock mode — the fake files cannot generate anything).
8. **Downloads**: the *Test download (local, 32 MB)* entry is served by ReelForge itself — try pause, resume,
   cancel and *Verify checksum* without internet.
9. **Settings → Real models** with the LLM stage set to Ollama shows the heavy-job confirmation dialog
   (with "Ollama not reachable" advice if it is not installed). Switch back to **Mock mode** afterwards.

## What mock mode proves

* Folder structure, story numbering, resumable state files and logs.
* Job queue, background worker, supervision/restart, pause/cancel/retry, approvals.
* SSE progress, ETA, resource meters, model load/unload events.
* Caption timing, Ken Burns motion, music ducking, loudness, QC, export, thumbnails.
* That FFmpeg on your machine has the needed features (libx264, libass, filters).

What it cannot prove: the speed and memory use of real models on your GPU — the preflight dialog,
`perf_stats` timings and the Pipeline page take over from there.
