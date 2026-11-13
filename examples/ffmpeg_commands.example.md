# Example FFmpeg commands (what ReelForge runs)

ReelForge builds these commands as argument lists (never through a shell) and runs them with the
**story folder as the working directory**, so every path is relative. That avoids the classic Windows
problem of `C:` drive letters breaking the `subtitles=` filter.

The commands below are copied from a real mock run (`logs/ffmpeg_assembly.log` in every story folder
records the exact commands used for that story).

## 1. One segment per scene (Ken Burns from a still keyframe)

The 576×1024 keyframe is scaled to *cover* 2× the output size (2160×3840), then `zoompan` creates
`d` frames with an eased zoom. Oversampling keeps slow moves smooth. Each segment is cached
(`temp/segments/seg_NN_<fingerprint>.mp4`) and only re-rendered when its inputs change.

```bash
ffmpeg -hide_banner -nostdin -y -i images/scene_01.png \
  -filter_complex "[0:v]scale=2160:3840:force_original_aspect_ratio=increase:flags=lanczos,crop=2160:3840,setsar=1,zoompan=z='1+0.12*((on/98)*(on/98)*(3-2*(on/98)))':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=99:s=1080x1920:fps=30,setsar=1,format=yuv420p[v]" \
  -map "[v]" -frames:v 99 -r 30 -c:v libx264 -preset veryfast -crf 16 -pix_fmt yuv420p \
  -video_track_timescale 15360 -an temp/segments/seg_01.mp4
```

Other camera moves change only the `z`, `x`, `y` expressions, e.g. `pan_left`:
`z='1.12':x='(iw-iw/zoom)*(1-((on/98)*(on/98)*(3-2*(on/98))))':y='(ih-ih/zoom)/2'`.

## 2. AI clip segment (scene with image-to-video)

A short clip (e.g. Wan 2.2, 33 frames @ 24 fps) is cover-scaled to 1080×1920, converted to 30 fps
and, if it is shorter than the scene, played forward-then-backward until the scene is filled:

```bash
ffmpeg -i clips/scene_04.mp4 -filter_complex "[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1,split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1:a=0,loop=loop=2:size=82:start=0,setpts=N/(30*TB),format=yuv420p[v]" \
  -map "[v]" -frames:v 150 -r 30 -c:v libx264 -preset veryfast -crf 16 -pix_fmt yuv420p -an temp/segments/seg_04.mp4
```

## 3. Join the segments without re-encoding

`temp/concat.txt` contains lines such as `file 'segments/seg_01_a9f47ae379e6.mp4'`.

```bash
ffmpeg -f concat -safe 0 -i temp/concat.txt -c copy -movflags +faststart temp/video_concat.mp4
```

## 4. Final pass: captions, music ducking, loudness, encoding

```bash
ffmpeg -i temp/video_concat.mp4 -i audio/narration.wav -stream_loop -1 -i <data>/cache/music/dark_drone.wav \
  -filter_complex "[0:v]setpts=PTS-STARTPTS,subtitles=filename=subtitles/captions.ass[vs];[vs]format=yuv420p[vout];\
[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad=whole_dur=19.084[nar];\
[2:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=-22.0dB,atrim=0:19.084,asetpts=PTS-STARTPTS,afade=t=in:st=0:d=1.00,afade=t=out:st=17.084:d=2.00[mus];\
[nar]asplit=2[nar_a][nar_sc];[mus][nar_sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];\
[nar_a][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix];\
[mix]loudnorm=I=-14.0:TP=-1.5:LRA=11,aresample=48000[aout]" \
  -map "[vout]" -map "[aout]" -c:v libx264 -preset medium -crf 20 -profile:v high -level:v 4.2 -pix_fmt yuv420p -r 30 -g 60 \
  -c:a aac -b:a 192k -ar 48000 -ac 2 -movflags +faststart -t 19.084 final/reel.mp4
```

* `sidechaincompress` lowers the music while the narrator speaks (ducking).
* `loudnorm I=-14` matches the loudness that Reels/Shorts/TikTok normalise to.
* `+faststart` puts the index at the start of the file so it streams/uploads cleanly.
* With a project logo, an `overlay` branch is added after `subtitles`.
* With **Settings → Encoder = NVENC**, `-c:v libx264 …` becomes
  `-c:v h264_nvenc -preset p5 -tune hq -rc vbr -cq 21 -b:v 0`.

## 5. Quality checks

```bash
ffprobe -v error -print_format json -show_format -show_streams final/reel.mp4
ffmpeg -nostats -i final/reel.mp4 -filter_complex ebur128=peak=true -f null -     # loudness
ffmpeg -nostats -i final/reel.mp4 -af silencedetect=noise=-50dB:d=2.5 -f null -   # long silences
ffmpeg -nostats -i final/reel.mp4 -vf blackdetect=d=1.0:pix_th=0.08 -an -f null -  # black frames
```
