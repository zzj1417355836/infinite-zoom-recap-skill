---
name: infinite-zoom-recap
description: >-
  Creates seamless looping Droste infinite-zoom-in ("无限循环缩放" / "套娃缩放" /
  "My2026 memories") recap videos from ~16 (or any 3+) ordered images and video
  clips, with auto aspect-ratio detection, configurable stepped stop-motion
  cadence (default 15fps), borderless nested cards, warm handwritten overlay
  text, subtle vintage film dust, and optional BGM muxing. Use when the user
  supplies a batch of photos/clips or a folder and asks to generate an
  infinite-zoom or annual recap edit in this style.
---

# Infinite Zoom Recap (`无限循环缩放`)

Renders seamless-loop infinite zoom-in videos modeled after the `"2026无限循环缩放"` template:
- Both **文字版** (`My2026` / `memories` warm amber handwritten overlay + subtle flickering vintage dust) and **无字纯净版** by default.
- Exact stepped stop-motion zoom cadence (`--hold 2` → **`15fps` 轻抽帧** default; `--hold 4` → `7.5fps` 复古强抽帧; `--hold 1` → `30fps` 丝滑连续缩放).
- Auto-detects landscape or portrait output dimensions (`--aspect auto`).
- **Audio note**: No copyrighted BGM is committed to the public repository. Pass `--bgm <audio_or_video>` or use a local `resources/default_bgm.mp3` if the user placed one there; otherwise pass `--no-bgm`.

## Workflow Steps

### 1. Check Dependencies
Ensure `ffmpeg`, `ffprobe`, and Python packages `cv2`, `PIL`, and `numpy` are available:
```powershell
python -c "import cv2, PIL, numpy; print('OK')"
ffmpeg -version | Select-Object -First 1
```
If `cv2` or `PIL` is missing, install with `pip install pillow opencv-python-headless`.

### 2. Prepare & Confirm Shot List
- **If the user gives files or a folder directly**: preserve their requested order (or natural filename order for a folder). Confirm Shot 0 if they care which image/clip serves as the opening & closing landing frame.
- **If any video clips are long (>15s), have black intros/outros, or show window/monitor borders**: extract a quick contact sheet with `ffmpeg`/`cv2` to pick clean action start timestamps and optional `crop` / `trim` values, then pass a JSON `--manifest`.
- **If the user asks to search their PC for clips**: confirm ownership/selection before rendering so unrelated clips are excluded.

Optional JSON manifest format (`--manifest shots.json`):
```json
[
  {"path": "./media/01_cover.png", "trim": [0, 0, 0, 0]},
  {"path": "./media/02_action.mp4", "start": 12.5, "duration": 5.0, "crop": "iw*0.94:ih*0.94:iw*0.04:ih*0.03"}
]
```
- `trim` (images only): `[top, bottom, left, right]` pixels removed before cover crop (useful for photo-mode watermark bars or window chrome).
- `start` / `duration` / `crop` (videos only): `crop` is an FFmpeg crop expression `w:h:x:y` applied before scaling.

### 3. Render
Run [render_infinite_zoom.py](./scripts/render_infinite_zoom.py):

- **From an ordered list of files** (outputs both versions):
  ```bash
  python ~/.gemini/config/skills/infinite-zoom-recap/scripts/render_infinite_zoom.py \
    --inputs "a.png" "b.mp4" "c.jpg" \
    --bgm "bgm.mp3" \
    --out-dir "./output" \
    --prefix "2026年度回顾"
  ```
- **From a folder** (natural sort order):
  ```bash
  python ~/.gemini/config/skills/infinite-zoom-recap/scripts/render_infinite_zoom.py \
    --input-dir "./media" \
    --bgm "bgm.mp3" \
    --out-dir "./output" \
    --prefix "2026无限循环"
  ```
- **From a JSON manifest** (precise clip timestamps/crops):
  ```bash
  python ~/.gemini/config/skills/infinite-zoom-recap/scripts/render_infinite_zoom.py \
    --manifest "shots.json" \
    --bgm "bgm.mp3" \
    --out-dir "./output" \
    --prefix "2026年度游戏回顾"
  ```

Useful optional flags:
- `--bgm PATH` (audio or video file — audio is extracted automatically) or `--no-bgm` (silent output)
- `--mode both|text|clean` (default: `both`)
- `--hold 2` (`15fps` 轻抽帧, default) | `--hold 4` (`7.5fps` 强复古抽帧) | `--hold 1` (`30fps` 丝滑)
- `--duration SECONDS` (auto-matches BGM length when omitted; `500` frames for a `16.6–16.7s` BGM)
- `--aspect auto|16:9|4:3|3:4|9:16` (default: `auto` — automatically picks `1920×1080` for landscape, `1440×1080` for 4:3, `1080×1440` for 3:4 portrait, or `1080×1920` for 9:16 portrait batches!)
- `--width W --height H` (explicit override when both are passed)
- `--left-text "My2026" --right-text "memories" --font-size 70 --no-dust`
- `--ratio 0.34` (nested card size fraction, `0.25–0.42`)

### 4. Verify Output
1. Inspect both generated MP4s with `ffprobe` (confirm resolution, `30/1` fps, expected duration, `yuv420p`, AAC audio stream when BGM enabled).
2. Extract 2–3 frames (`f=0`, mid-shot, final frame) into a scratch directory and visually verify with `read_file`: no black bars, bezels, or watermark strips; legible text on the text version; spotless clean version; seamless return to Shot 0 at the end.
3. Return clickable `file://` links to the finished outputs and summarize the shot order.
