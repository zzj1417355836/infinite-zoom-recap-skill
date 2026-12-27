#!/usr/bin/env python3
"""
Reusable Droste Infinite-Zoom-In ("2026无限循环缩放") Video Renderer.

Supports any ordered mix of images and videos (recommended ~16 shots) and outputs
a text+vintage-dust version and/or a pure clean version, with BGM muxed or silent.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".m4v"}

# Proven 16-shot alternating quadrant layout matching 屿南风's template (for ratio ~0.34)
BASE_NEST_POS = [
    (0.07, 0.07),  # 0->1: Top-Left
    (0.09, 0.58),  # 1->2: Bottom-Left
    (0.59, 0.08),  # 2->3: Top-Right
    (0.58, 0.57),  # 3->4: Bottom-Right
    (0.33, 0.07),  # 4->5: Top-Center
    (0.08, 0.09),  # 5->6: Top-Left
    (0.09, 0.57),  # 6->7: Bottom-Left
    (0.07, 0.33),  # 7->8: Center-Left
    (0.59, 0.09),  # 8->9: Top-Right
    (0.57, 0.58),  # 9->10: Bottom-Right
    (0.09, 0.08),  # 10->11: Top-Left
    (0.10, 0.57),  # 11->12: Bottom-Left
    (0.59, 0.33),  # 12->13: Center-Right
    (0.33, 0.08),  # 13->14: Top-Center
    (0.58, 0.09),  # 14->15: Top-Right
    (0.08, 0.08),  # 15->0: Top-Left (seamless return)
]


def natural_sort_key(path: Path):
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def run_cmd(args: list[str]) -> str:
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="ignore")[-1500:]
        raise RuntimeError(f"Command failed ({' '.join(args[:6])}...):\n{err}")
    return proc.stdout.decode("utf-8", errors="ignore").strip()


def probe_duration(path: str) -> float:
    out = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            path,
        ]
    )
    try:
        return max(0.0, float(out.splitlines()[0].strip()))
    except Exception:
        return 0.0


def build_nest_positions(n_shots: int, ratio: float) -> list[tuple[float, float]]:
    lo = 0.06
    hi = max(lo + 0.01, 0.94 - ratio)
    positions: list[tuple[float, float]] = []
    for i in range(n_shots):
        bx, by = BASE_NEST_POS[i % len(BASE_NEST_POS)]
        # Re-scale base coordinates cleanly if ratio != 0.34
        scale_span = (hi - lo) / (0.94 - 0.34 - lo) if abs(0.94 - 0.34 - lo) > 1e-6 else 1.0
        nx = lo + (bx - lo) * scale_span
        ny = lo + (by - lo) * scale_span
        nx = min(hi, max(lo, nx))
        ny = min(hi, max(lo, ny))
        positions.append((nx, ny))
    return positions


def build_schedule(n_shots: int, total_frames: int, hold: int) -> list[tuple[int, float, int]]:
    hold = max(1, int(hold))

    # Exact template-matched schedule for 16 shots, 500 frames (16.667s @ 30fps)
    if n_shots == 16 and total_frames == 500 and hold in (1, 2, 4):
        sched: list[tuple[int, float, int]] = [(0, 0.0, 8)]
        s0_steps = 40 // hold
        for s in range(1, s0_steps + 1):
            sched.append((0, s / float(s0_steps + 1), hold))
        mid_steps = 28 // hold
        for i in range(1, 15):
            for s in range(mid_steps):
                sched.append((i, s / float(mid_steps), hold))
        last_steps = 32 // hold
        for s in range(last_steps):
            sched.append((15, s / float(last_steps), hold))
        sched.append((0, 0.0, 28))
        assert sum(h for _, _, h in sched) == total_frames
        return sched

    # General N-shot / arbitrary duration stepped schedule
    intro_hold = max(hold * 2, int(round(total_frames * 0.016 / hold)) * hold)
    outro_hold = max(hold * 4, int(round(total_frames * 0.056 / hold)) * hold)
    # Keep holds reasonable on very short test renders
    if intro_hold + outro_hold >= total_frames * 0.35:
        intro_hold = max(hold, int(round(total_frames * 0.05 / hold)) * hold)
        outro_hold = max(hold, int(round(total_frames * 0.08 / hold)) * hold)

    zoom_budget = max(n_shots * hold, total_frames - intro_hold - outro_hold)
    total_units = zoom_budget // hold
    rem_frames = zoom_budget - total_units * hold

    # Give Shot 0 slightly more intro zoom time (~1.35x) if budget allows
    weights = [1.35 if i == 0 else 1.0 for i in range(n_shots)]
    w_sum = sum(weights)
    unit_alloc = [max(1, int(round(total_units * w / w_sum))) for w in weights]
    diff = total_units - sum(unit_alloc)
    idx_adj = 0
    while diff != 0:
        target = idx_adj % n_shots
        if diff > 0:
            unit_alloc[target] += 1
            diff -= 1
        elif unit_alloc[target] > 1:
            unit_alloc[target] -= 1
            diff += 1
        idx_adj += 1

    sched = [(0, 0.0, intro_hold)]
    for s in range(1, unit_alloc[0] + 1):
        sched.append((0, s / float(unit_alloc[0] + 1), hold))
    for i in range(1, n_shots):
        steps = unit_alloc[i]
        for s in range(steps):
            sched.append((i, s / float(steps), hold))
    sched.append((0, 0.0, outro_hold + rem_frames))
    assert sum(h for _, _, h in sched) == total_frames, f"{sum(h for _, _, h in sched)} != {total_frames}"
    return sched


def cover_crop_resize(bgr: np.ndarray, w: int, h: int, trim=(0, 0, 0, 0)) -> np.ndarray:
    top, bot, left, right = trim
    ih, iw = bgr.shape[:2]
    y1 = ih - bot if bot > 0 else ih
    x1 = iw - right if right > 0 else iw
    if top < y1 and left < x1:
        bgr = bgr[top:y1, left:x1]
    ih, iw = bgr.shape[:2]
    target_ar = w / float(h)
    ar = iw / float(ih)
    if ar > target_ar:
        new_w = max(1, int(round(ih * target_ar)))
        x0 = (iw - new_w) // 2
        bgr = bgr[:, x0 : x0 + new_w]
    elif ar < target_ar:
        new_h = max(1, int(round(iw / target_ar)))
        y0 = (ih - new_h) // 2
        bgr = bgr[y0 : y0 + new_h, :]
    return cv2.resize(bgr, (w, h), interpolation=cv2.INTER_LANCZOS4)


def load_image_exif_safe(path: str, w: int, h: int, trim=(0, 0, 0, 0)) -> np.ndarray:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        rgb = np.array(im, dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return cover_crop_resize(bgr, w, h, trim=trim)


def build_mipmap(img_bgr: np.ndarray, w: int, h: int):
    m1 = img_bgr
    m2 = cv2.resize(img_bgr, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA)
    m4 = cv2.resize(m2, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    m8 = cv2.resize(m4, (max(1, w // 8), max(1, h // 8)), interpolation=cv2.INTER_AREA)
    return (m1, m2, m4, m8)


def normalize_video_clip(
    src_path: str,
    out_path: str,
    w: int,
    h: int,
    start: float | None = None,
    duration: float | None = None,
    crop_expr: str | None = None,
) -> None:
    total_dur = probe_duration(src_path)
    clip_dur = 5.0 if duration is None else max(0.5, float(duration))
    if start is None:
        if total_dur > 8.0:
            start_sec = min(total_dur * 0.25, max(0.0, total_dur - clip_dur))
        elif total_dur > clip_dur:
            start_sec = max(0.0, (total_dur - clip_dur) * 0.3)
        else:
            start_sec = 0.0
    else:
        start_sec = max(0.0, float(start))

    effective_dur = min(clip_dur, max(0.5, total_dur - start_sec)) if total_dur > 0 else clip_dur
    vf_parts = []
    if crop_expr:
        vf_parts.append(f"crop={crop_expr}")
    vf_parts.append(f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos")
    vf_parts.append(f"crop={w}:{h}")
    vf_parts.append("fps=60")
    vf_parts.append("format=yuv420p")

    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{start_sec:.3f}",
            "-t",
            f"{effective_dur:.3f}",
            "-i",
            src_path,
            "-vf",
            ",".join(vf_parts),
            "-frames:v",
            str(min(300, max(1, int(round(effective_dur * 60))))),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "12",
            "-an",
            out_path,
        ]
    )


def load_clip_frames(path: str) -> list[np.ndarray]:
    cap = cv2.VideoCapture(path)
    frames: list[np.ndarray] = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    if not frames:
        raise RuntimeError(f"Decoded 0 frames from clip: {path}")
    return frames


def resolve_font(font_override: str | None, font_size: int):
    candidates = []
    if font_override:
        candidates.append(font_override)
    candidates.extend(
        [
            r"C:\Windows\Fonts\segoepr.ttf",
            r"C:\Windows\Fonts\Inkfree.ttf",
            r"C:\Windows\Fonts\segoescb.ttf",
            r"C:\Windows\Fonts\comic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for fp in candidates:
        if fp and os.path.exists(fp):
            return ImageFont.truetype(fp, font_size), fp
    return ImageFont.load_default(), "PIL-default"


def probe_media_ar(shot: dict) -> float:
    path = shot["path"]
    if shot["kind"] == "image":
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            iw, ih = im.size
        return iw / float(max(1, ih))
    out = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            path,
        ]
    )
    try:
        sw, sh = out.splitlines()[0].strip().split("x")
        return float(sw) / float(max(1.0, float(sh)))
    except Exception:
        return 16.0 / 9.0


def resolve_canvas_size(shots: list[dict], args) -> tuple[int, int]:
    if args.width is not None and args.height is not None:
        return int(args.width), int(args.height)
    aspect_map = {
        "16:9": (1920, 1080),
        "4:3": (1440, 1080),
        "3:4": (1080, 1440),
        "9:16": (1080, 1920),
    }
    if args.aspect != "auto":
        return aspect_map[args.aspect]
    ars = [probe_media_ar(s) for s in shots]
    med_ar = float(np.median(ars))
    if med_ar >= 1.50:
        return (1920, 1080)
    if med_ar >= 1.15:
        return (1440, 1080)
    if med_ar >= 0.66:
        return (1080, 1440)
    return (1080, 1920)


def build_text_overlay(
    w: int,
    h: int,
    left_text: str,
    right_text: str,
    font_path: str | None,
    font_size: int,
):
    if w >= h:
        scaled_size = int(round(font_size * (h / 1080.0)))
        items = [
            (left_text, int(w * 0.145), int(h * 0.495)),
            (right_text, int(w * 0.855), int(h * 0.505)),
        ]
        grad_top, grad_bot = 0.45, 0.55
    else:
        scaled_size = int(round(font_size * 0.74 * (w / 1080.0)))
        items = [
            (left_text, int(w * 0.19), int(h * 0.495)),
            (right_text, int(w * 0.81), int(h * 0.505)),
        ]
        grad_top, grad_bot = 0.47, 0.53
    font, used_font = resolve_font(font_path, max(18, scaled_size))
    print(f"  Overlay font: {used_font} @ {scaled_size}px")

    mask_img = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask_img)
    shadow_img = Image.new("L", (w, h), 0)
    shdraw = ImageDraw.Draw(shadow_img)

    for text, cx, cy in items:
        if not text:
            continue
        bbox = mdraw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = cx - tw // 2 - bbox[0]
        ty = cy - th // 2 - bbox[1]
        mdraw.text((tx, ty), text, font=font, fill=255)
        shdraw.text((tx + 3, ty + 4), text, font=font, fill=255)

    shadow_blur = shadow_img.filter(ImageFilter.GaussianBlur(radius=4))
    shadow_arr = (np.array(shadow_blur, dtype=np.float32) / 255.0) * 0.78

    y_grad = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    y_norm = np.clip((y_grad - grad_top) / max(0.05, grad_bot - grad_top), 0.0, 1.0)
    fill_r = 244.0 * (1.0 - y_norm) + 223.0 * y_norm
    fill_g = 172.0 * (1.0 - y_norm) + 142.0 * y_norm
    fill_b = 50.0 * (1.0 - y_norm) + 27.0 * y_norm
    fill_bgr = np.zeros((h, w, 3), dtype=np.float32)
    fill_bgr[:, :, 0] = fill_b
    fill_bgr[:, :, 1] = fill_g
    fill_bgr[:, :, 2] = fill_r

    fa = np.array(mask_img, dtype=np.float32) / 255.0
    out_a = shadow_arr.copy()
    out_bgr = np.zeros((h, w, 3), dtype=np.float32)
    out_bgr[:, :, 1] = 8.0 * out_a
    out_bgr[:, :, 2] = 16.0 * out_a

    out_bgr = fill_bgr * fa[:, :, None] + out_bgr * (1.0 - fa[:, :, None])
    out_a = fa + out_a * (1.0 - fa)
    return out_bgr, out_a


class VintageDust:
    """Subtle fine white film dust specks & tiny occasional scratches flickering every 2 frames."""

    def __init__(self, w: int, h: int, seed: int = 2026):
        self.w = w
        self.h = h
        self.seed = seed
        self.cached_slot = -1
        self.cached_specs = []

    def apply(self, frame_idx: int, bgr: np.ndarray) -> np.ndarray:
        slot = frame_idx // 2
        if slot != self.cached_slot:
            self.cached_slot = slot
            rng = np.random.default_rng(self.seed * 100 + slot * 31)
            specs = []
            for _ in range(int(rng.integers(10, 19))):
                x = int(rng.integers(12, max(13, self.w - 12)))
                y = int(rng.integers(12, max(13, self.h - 12)))
                r = int(rng.integers(1, 3))
                op = float(rng.uniform(0.22, 0.48))
                specs.append(("dot", x, y, r, op))
            if rng.random() < 0.45:
                x = int(rng.integers(40, max(41, self.w - 40)))
                y = int(rng.integers(40, max(41, self.h - 40)))
                dx = int(rng.integers(-6, 7))
                dy = int(rng.integers(-4, 5))
                op = float(rng.uniform(0.18, 0.36))
                specs.append(("line", x, y, x + dx, y + dy, op))
            self.cached_specs = specs

        out = bgr.copy()
        for sp in self.cached_specs:
            if sp[0] == "dot":
                _, x, y, r, op = sp
                patch = out[y - r : y + r + 1, x - r : x + r + 1].astype(np.float32)
                yy, xx = np.ogrid[-r : r + 1, -r : r + 1]
                wmask = np.clip(1.0 - (xx * xx + yy * yy) / float(r * r + 0.5), 0.0, 1.0) * op
                col = np.array([242.0, 248.0, 255.0], dtype=np.float32)
                out[y - r : y + r + 1, x - r : x + r + 1] = np.clip(
                    patch * (1.0 - wmask[:, :, None]) + col * wmask[:, :, None], 0, 255
                ).astype(np.uint8)
            else:
                _, x0, y0, x1, y1, op = sp
                tmp = out.copy()
                cv2.line(tmp, (x0, y0), (x1, y1), (242, 248, 255), 1, cv2.LINE_AA)
                cv2.addWeighted(tmp, op, out, 1.0 - op, 0, out)
        return out


def blend_borderless_card(
    canvas: np.ndarray,
    src_mipmap,
    w: int,
    h: int,
    tx0: float,
    ty0: float,
    s_k: float,
    layer_alpha: float = 1.0,
    shadow_alpha: float = 0.0,
) -> None:
    tw = s_k * w
    th = s_k * h
    tx1 = tx0 + tw
    ty1 = ty0 + th
    if tx1 <= 0 or ty1 <= 0 or tx0 >= w or ty0 >= h or tw < 2 or th < 2:
        return

    if s_k >= 0.55:
        src, src_scale = src_mipmap[0], 1.0
    elif s_k >= 0.27:
        src, src_scale = src_mipmap[1], 2.0
    elif s_k >= 0.13:
        src, src_scale = src_mipmap[2], 4.0
    else:
        src, src_scale = src_mipmap[3], 8.0

    pad = 12
    rx0 = max(0, int(math.floor(tx0)) - pad)
    ry0 = max(0, int(math.floor(ty0)) - pad)
    rx1 = min(w, int(math.ceil(tx1)) + pad)
    ry1 = min(h, int(math.ceil(ty1)) + pad)
    rw, rh = rx1 - rx0, ry1 - ry0
    if rw <= 0 or rh <= 0:
        return

    roi = canvas[ry0:ry1, rx0:rx1].astype(np.float32)
    xs = (np.arange(rx0, rx1, dtype=np.float32) + 0.5)[None, :]
    ys = (np.arange(ry0, ry1, dtype=np.float32) + 0.5)[:, None]

    if shadow_alpha > 0.01:
        sh_dx = 3.5 * max(0.35, min(1.0, s_k * 2.0))
        sh_dy = 4.5 * max(0.35, min(1.0, s_k * 2.0))
        sh_spread = max(3.0, 8.0 * s_k * 1.8)
        sdx = np.maximum(0.0, np.maximum((tx0 + sh_dx) - xs, xs - (tx1 + sh_dx)))
        sdy = np.maximum(0.0, np.maximum((ty0 + sh_dy) - ys, ys - (ty1 + sh_dy)))
        sdist = np.sqrt(sdx * sdx + sdy * sdy)
        sh_mask = (np.clip(1.0 - sdist / sh_spread, 0.0, 1.0) ** 1.7) * (0.18 * shadow_alpha)
        roi *= 1.0 - sh_mask[:, :, None]

    ms_x = (s_k * w) / float(src.shape[1])
    ms_y = (s_k * h) / float(src.shape[0])
    M = np.array([[ms_x, 0.0, tx0 - rx0], [0.0, ms_y, ty0 - ry0]], dtype=np.float32)
    warped = cv2.warpAffine(
        src, M, (rw, rh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    ).astype(np.float32)

    d_in = np.minimum(np.minimum(xs - tx0, tx1 - xs), np.minimum(ys - ty0, ty1 - ys))
    card_mask = np.clip(d_in + 0.5, 0.0, 1.0) * layer_alpha

    roi = warped * card_mask[:, :, None] + roi * (1.0 - card_mask[:, :, None])
    canvas[ry0:ry1, rx0:rx1] = np.clip(roi, 0, 255).astype(np.uint8)


def open_encoder(
    out_path: str,
    w: int,
    h: int,
    fps: int,
    bgm_wav: str | None,
    crf: int,
    preset: str,
) -> subprocess.Popen:
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "-",
    ]
    if bgm_wav:
        cmd.extend(["-i", bgm_wav, "-map", "0:v", "-map", "1:a"])
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
        ]
    )
    if bgm_wav:
        cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-shortest"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", out_path])
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)


def load_shots_spec(args) -> list[dict]:
    items: list[dict] = []
    if args.manifest:
        with open(args.manifest, "r", encoding="utf-8") as fp:
            raw = json.load(fp)
        if not isinstance(raw, list):
            raise ValueError("--manifest JSON must be a list of shot objects")
        for obj in raw:
            if isinstance(obj, str):
                items.append({"path": obj})
            elif isinstance(obj, dict) and "path" in obj:
                items.append(obj)
            else:
                raise ValueError(f"Invalid manifest entry: {obj}")
    elif args.input_dir:
        folder = Path(args.input_dir)
        if not folder.is_dir():
            raise FileNotFoundError(f"Input directory not found: {folder}")
        files = [
            p
            for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in (IMAGE_EXTS | VIDEO_EXTS)
        ]
        files.sort(key=natural_sort_key)
        items = [{"path": str(p)} for p in files]
    elif args.inputs:
        items = [{"path": p} for p in args.inputs]
    else:
        raise ValueError("Provide one of --inputs, --input-dir, or --manifest")

    if len(items) < 3:
        raise ValueError(f"Need at least 3 media items for infinite zoom (got {len(items)})")

    normalized: list[dict] = []
    for obj in items:
        p = str(Path(obj["path"]))
        if not os.path.exists(p):
            raise FileNotFoundError(f"Media file not found: {p}")
        ext = Path(p).suffix.lower()
        if ext in IMAGE_EXTS:
            kind = "image"
        elif ext in VIDEO_EXTS:
            kind = "video"
        else:
            raise ValueError(f"Unsupported media extension '{ext}': {p}")
        trim = tuple(obj.get("trim", [0, 0, 0, 0]))
        if len(trim) != 4:
            raise ValueError(f"'trim' must have 4 ints [top, bot, left, right]: {obj}")
        normalized.append(
            {
                "path": p,
                "name": obj.get("name", Path(p).name),
                "kind": kind,
                "trim": trim,
                "start": obj.get("start"),
                "duration": obj.get("duration"),
                "crop": obj.get("crop"),
            }
        )
    return normalized


def parse_args():
    parser = argparse.ArgumentParser(
        description="Render 无限循环缩放 (Droste infinite-zoom-in) recap videos from images/videos."
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--inputs", nargs="+", help="Ordered list of image/video file paths")
    src.add_argument("--input-dir", help="Directory containing images/videos (natural filename sort)")
    src.add_argument("--manifest", help="JSON manifest file describing ordered shots and crops")

    bgm_grp = parser.add_mutually_exclusive_group()
    bgm_grp.add_argument("--bgm", help="Path to audio/video BGM (defaults to bundled default_bgm.mp3)")
    bgm_grp.add_argument("--no-bgm", action="store_true", help="Render silent videos without audio")

    parser.add_argument("--out-dir", default=".", help="Output directory (default: current directory)")
    parser.add_argument("--prefix", default="无限循环缩放", help="Output filename prefix")
    parser.add_argument("--mode", choices=["both", "text", "clean"], default="both")
    parser.add_argument(
        "--aspect",
        choices=["auto", "16:9", "4:3", "3:4", "9:16"],
        default="auto",
        help="Canvas aspect ratio (default: auto-detected from input median ratio)",
    )
    parser.add_argument("--width", type=int, default=None, help="Explicit output width (with --height)")
    parser.add_argument("--height", type=int, default=None, help="Explicit output height (with --width)")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument(
        "--hold",
        type=int,
        default=2,
        help="Stepped stop-motion hold frames: 2=15fps (default), 4=7.5fps vintage, 1=smooth 30fps",
    )
    parser.add_argument("--duration", type=float, default=None, help="Target duration in seconds")
    parser.add_argument("--ratio", type=float, default=0.34, help="Nested card scale ratio (0.25-0.42)")
    parser.add_argument("--left-text", default="My2026", help="Left (or top on vertical) overlay text")
    parser.add_argument("--right-text", default="memories", help="Right (or bottom on vertical) overlay text")
    parser.add_argument("--font-size", type=int, default=70)
    parser.add_argument("--font", default=None, help="Custom TTF/OTF font path")
    parser.add_argument("--no-dust", action="store_true", help="Disable vintage film dust on text version")
    parser.add_argument("--crf", type=int, default=17)
    parser.add_argument("--preset", default="medium")
    return parser.parse_args()


def main():
    args = parse_args()
    t0 = time.time()

    fps = max(1, args.fps)
    ratio = min(0.45, max(0.20, args.ratio))
    hold = max(1, args.hold)

    shots = load_shots_spec(args)
    n_shots = len(shots)
    w, h = resolve_canvas_size(shots, args)
    print(f"Loaded {n_shots} shots ({sum(1 for s in shots if s['kind']=='video')} video, {sum(1 for s in shots if s['kind']=='image')} image)")

    # Resolve BGM path
    default_bgm = Path(__file__).resolve().parent.parent / "resources" / "default_bgm.mp3"
    bgm_src: str | None = None
    if not args.no_bgm:
        if args.bgm:
            bgm_src = args.bgm
            if not os.path.exists(bgm_src):
                raise FileNotFoundError(f"BGM file not found: {bgm_src}")
        elif default_bgm.exists():
            bgm_src = str(default_bgm)

    # Resolve target duration & total frame count
    if args.duration is not None:
        target_dur = max(1.0, float(args.duration))
        total_frames = int(round(target_dur * fps))
    elif bgm_src:
        bgm_dur = probe_duration(bgm_src)
        if 16.55 <= bgm_dur <= 16.75 and fps == 30:
            total_frames = 500  # Exact match to 16.667s template timing
        else:
            total_frames = max(n_shots * hold, int(round(bgm_dur * fps)))
        target_dur = total_frames / float(fps)
    else:
        target_dur = max(3.0, float(n_shots))
        total_frames = int(round(target_dur * fps))

    sched = build_schedule(n_shots, total_frames, hold)
    nest_pos = build_nest_positions(n_shots, ratio)
    print(
        f"Output: {w}x{h} @ {fps}fps | hold={hold} ({fps/hold:.1f}fps stepped) | "
        f"{len(sched)} steps -> {total_frames} frames ({total_frames/fps:.3f}s)"
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_clean = str(out_dir / f"{args.prefix}_无字纯净版.mp4")
    out_text = str(out_dir / f"{args.prefix}_文字版.mp4")

    with tempfile.TemporaryDirectory(prefix="infzoom_") as tmpdir:
        bgm_wav: str | None = None
        if bgm_src:
            bgm_wav = os.path.join(tmpdir, "bgm.wav")
            print(f"Preparing BGM from: {bgm_src}")
            run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    bgm_src,
                    "-vn",
                    "-af",
                    f"apad=whole_dur={total_frames / float(fps):.6f}",
                    "-t",
                    f"{total_frames / float(fps):.6f}",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                    bgm_wav,
                ]
            )

        static_imgs: dict[int, tuple] = {}
        clip_paths: dict[int, str] = {}
        for idx, s in enumerate(shots):
            if s["kind"] == "image":
                arr = load_image_exif_safe(s["path"], w, h, trim=s["trim"])
                static_imgs[idx] = build_mipmap(arr, w, h)
                print(f"  [img  {idx:02d}] {s['name']}")
            else:
                cp = os.path.join(tmpdir, f"clip_{idx:02d}.mp4")
                normalize_video_clip(
                    s["path"],
                    cp,
                    w,
                    h,
                    start=s["start"],
                    duration=s["duration"],
                    crop_expr=s["crop"],
                )
                clip_paths[idx] = cp
                print(f"  [vid  {idx:02d}] {s['name']}")

        need_clean = args.mode in ("both", "clean")
        need_text = args.mode in ("both", "text")

        txt_bgr = txt_a_3 = dust = None
        if need_text:
            txt_bgr, txt_a = build_text_overlay(w, h, args.left_text, args.right_text, args.font, args.font_size)
            txt_a_3 = txt_a[:, :, None]
            if not args.no_dust:
                dust = VintageDust(w, h, seed=2026)

        enc_clean = open_encoder(out_clean, w, h, fps, bgm_wav, args.crf, args.preset) if need_clean else None
        enc_text = open_encoder(out_text, w, h, fps, bgm_wav, args.crf, args.preset) if need_text else None

        clip_cache: dict[int, list[np.ndarray]] = {}
        depth = min(5, n_shots)
        global_f = 0

        for step_idx, (i, u, h_count) in enumerate(sched):
            active_set = {(i + k) % n_shots for k in range(depth)}
            for k_idx in list(clip_cache.keys()):
                if k_idx not in active_set:
                    del clip_cache[k_idx]
            for idx in active_set:
                if idx in clip_paths and idx not in clip_cache:
                    clip_cache[idx] = load_clip_frames(clip_paths[idx])

            x0_i, y0_i = nest_pos[i]
            px = x0_i / (1.0 - ratio)
            py = y0_i / (1.0 - ratio)
            S = (1.0 / ratio) ** u

            layers = []
            xk, yk, sk = px * (1.0 - S), py * (1.0 - S), S
            for k in range(depth):
                idx_k = (i + k) % n_shots
                layers.append((k, idx_k, xk, yk, sk))
                nx0, ny0 = nest_pos[idx_k]
                xk = xk + sk * nx0
                yk = yk + sk * ny0
                sk = sk * ratio

            # Layer 0 (full-screen background)
            _, idx0, lx0, ly0, ls0 = layers[0]
            if idx0 in static_imgs:
                src0 = static_imgs[idx0][0]
            else:
                fr_list = clip_cache[idx0]
                t_norm = min(1.0, max(0.0, ((depth - 1) + u) / float(depth)))
                src0 = fr_list[int(round(t_norm * (len(fr_list) - 1)))]
            M0 = np.array([[ls0, 0.0, lx0 * w], [0.0, ls0, ly0 * h]], dtype=np.float32)
            canvas = cv2.warpAffine(src0, M0, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

            # Nested borderless layers
            for k, idx_k, lxk, lyk, lsk in layers[1:]:
                if idx_k in static_imgs:
                    mip = static_imgs[idx_k]
                else:
                    fr_list = clip_cache[idx_k]
                    t_norm = min(1.0, max(0.0, ((depth - 1 - k) + u) / float(depth)))
                    mip = build_mipmap(fr_list[int(round(t_norm * (len(fr_list) - 1)))], w, h)
                layer_alpha = u if (k == depth - 1 and depth == 5) else 1.0
                shadow_alpha = max(0.0, min(1.0, (0.96 - lsk) / 0.14)) * layer_alpha
                blend_borderless_card(
                    canvas, mip, w, h, lxk * w, lyk * h, lsk, layer_alpha=layer_alpha, shadow_alpha=shadow_alpha
                )

            if need_clean:
                clean_bytes = canvas.tobytes()
                for _ in range(h_count):
                    enc_clean.stdin.write(clean_bytes)

            if need_text:
                base_text = np.clip(canvas.astype(np.float32) * (1.0 - txt_a_3) + txt_bgr, 0, 255).astype(np.uint8)
                for off in range(h_count):
                    fr_out = dust.apply(global_f + off, base_text) if dust else base_text
                    enc_text.stdin.write(fr_out.tobytes())

            global_f += h_count
            if (step_idx + 1) % 30 == 0 or step_idx == len(sched) - 1:
                print(
                    f"  Step {step_idx+1:3d}/{len(sched)} | frame={global_f:3d}/{total_frames} | elapsed={time.time()-t0:.1f}s",
                    flush=True,
                )

        if enc_clean:
            enc_clean.stdin.close()
            _, err = enc_clean.communicate()
            if enc_clean.returncode != 0:
                raise RuntimeError(f"Clean encode failed: {err.decode('utf-8', errors='ignore')}")
            print(f"Saved: {out_clean}")

        if enc_text:
            enc_text.stdin.close()
            _, err = enc_text.communicate()
            if enc_text.returncode != 0:
                raise RuntimeError(f"Text encode failed: {err.decode('utf-8', errors='ignore')}")
            print(f"Saved: {out_text}")

    print(f"ALL DONE in {time.time()-t0:.1f}s!")


if __name__ == "__main__":
    main()
