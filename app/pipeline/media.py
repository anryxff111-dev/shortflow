from __future__ import annotations

import hashlib
import logging
import math
import random
import subprocess
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

from app.config import NICHE_PRESETS, settings
from app.pipeline.scriptwriter import SceneCue

logger = logging.getLogger(__name__)

FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

MOOD_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "hook": ((15, 23, 34), (30, 58, 78), (245, 158, 11)),
    "intriguing": ((14, 29, 38), (20, 74, 84), (34, 197, 94)),
    "tension": ((33, 18, 22), (82, 31, 37), (239, 68, 68)),
    "reveal": ((16, 32, 28), (22, 83, 66), (16, 185, 129)),
    "outro": ((20, 26, 38), (44, 62, 86), (56, 189, 248)),
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (245, 158, 11)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _render_editorial_backdrop(
    image_path: Path,
    scene: SceneCue,
    niche: str,
    topic: str,
) -> None:
    width, height = 1080, 1920
    top_c, bot_c, accent_c = MOOD_PALETTES.get(scene.mood.lower(), MOOD_PALETTES["intriguing"])
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["tech_ai"])
    if "accent_hex" in preset and scene.scene_number == 1:
        accent_c = _hex_to_rgb(preset["accent_hex"])

    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)

    # Smooth vertical gradient
    for y in range(height):
        t = y / (height - 1)
        r = int(top_c[0] * (1 - t) + bot_c[0] * t)
        g = int(top_c[1] * (1 - t) + bot_c[1] * t)
        b = int(top_c[2] * (1 - t) + bot_c[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Subtle layered atmospheric circles (no grid lines)
    rng = random.Random(f"{topic}:{scene.scene_number}")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for _ in range(7):
        cx = rng.randint(120, width - 120)
        cy = rng.randint(260, height - 420)
        rad = rng.randint(140, 380)
        alpha = rng.randint(14, 34)
        odraw.ellipse(
            [cx - rad, cy - rad, cx + rad, cy + rad],
            fill=(accent_c[0], accent_c[1], accent_c[2], alpha),
        )

    # Crisp dark contrast band in center-top for visual balance
    odraw.rounded_rectangle(
        [80, 300, width - 80, 760],
        radius=36,
        fill=(10, 14, 20, 130),
        outline=(accent_c[0], accent_c[1], accent_c[2], 140),
        width=3,
    )
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    try:
        badge_font = ImageFont.truetype(FONT_BOLD, 34)
        head_font = ImageFont.truetype(FONT_BOLD, 74)
        sub_font = ImageFont.truetype(FONT_REG, 38)
    except Exception:
        badge_font = head_font = sub_font = ImageFont.load_default()

    # Scene badge + accent bar
    draw.rectangle([130, 360, 148, 412], fill=accent_c)
    label = f"{preset['name'].upper()}  •  SCENE {scene.scene_number}"
    draw.text((170, 366), label[:38], font=badge_font, fill=accent_c)

    # Visual caption headline wrapped cleanly
    caption = (scene.visual_caption or scene.visual_query).upper()
    words = caption.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) <= 18:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    y_cursor = 448
    for line in lines[:3]:
        draw.text((130, y_cursor), line, font=head_font, fill=(248, 250, 252))
        y_cursor += 92

    # Subtle context keyword footer inside card
    draw.text((130, 675), f"Focus: {scene.visual_query[:34]}", font=sub_font, fill=(185, 198, 214))

    image_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(image_path), quality=94)


def _animate_image_to_clip(image_path: Path, clip_path: Path, duration: float, scene_number: int) -> None:
    fps = 30
    frames = max(30, int(math.ceil(duration * fps)))
    # Alternate gentle zoom-in vs subtle pan across scenes
    if scene_number % 2 == 1:
        zoom_expr = "min(zoom+0.0012,1.15)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        zoom_expr = "1.12"
        x_expr = "(iw-iw/zoom)*0.5 + (iw-iw/zoom)*0.35*sin(on/45)"
        y_expr = "(ih-ih/zoom)*0.5"

    vf = (
        f"scale=1240:2204,zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={frames}:s=1080x1920:fps={fps},format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-i",
            str(image_path),
            "-t",
            f"{duration:.3f}",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(clip_path),
        ],
        check=True,
    )


async def _fetch_pexels_clip(client: httpx.AsyncClient, query: str, cache_dir: Path) -> Path | None:
    api_key = settings.effective_pexels_key()
    if not api_key:
        return None
    cache_key = hashlib.md5(f"pexels:{query}".encode()).hexdigest()[:12]
    cached = cache_dir / f"pexels_{cache_key}.mp4"
    if cached.exists() and cached.stat().st_size > 10_000:
        return cached

    resp = await client.get(
        "https://api.pexels.com/videos/search",
        params={"query": query, "orientation": "portrait", "size": "medium", "per_page": 5},
        headers={"Authorization": api_key},
        timeout=12.0,
    )
    resp.raise_for_status()
    videos = resp.json().get("videos", [])
    for vid in videos:
        files = sorted(
            [f for f in vid.get("video_files", []) if f.get("file_type") == "video/mp4"],
            key=lambda f: abs((f.get("height") or 0) - 1920),
        )
        if not files:
            continue
        link = files[0].get("link")
        if not link:
            continue
        dl = await client.get(link, timeout=25.0)
        dl.raise_for_status()
        cached.write_bytes(dl.content)
        return cached
    return None


async def _fetch_pixabay_clip(client: httpx.AsyncClient, query: str, cache_dir: Path) -> Path | None:
    api_key = settings.effective_pixabay_key()
    if not api_key:
        return None
    cache_key = hashlib.md5(f"pixabay:{query}".encode()).hexdigest()[:12]
    cached = cache_dir / f"pixabay_{cache_key}.mp4"
    if cached.exists() and cached.stat().st_size > 10_000:
        return cached

    resp = await client.get(
        "https://pixabay.com/api/videos/",
        params={"key": api_key, "q": query, "per_page": 5},
        timeout=12.0,
    )
    resp.raise_for_status()
    hits = resp.json().get("hits", [])
    for hit in hits:
        vids = hit.get("videos", {})
        for quality in ("medium", "large", "small"):
            url = vids.get(quality, {}).get("url")
            if url:
                dl = await client.get(url, timeout=25.0)
                dl.raise_for_status()
                cached.write_bytes(dl.content)
                return cached
    return None


def _fit_stock_clip_to_scene(source_mp4: Path, out_mp4: Path, duration: float) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(source_mp4),
            "-t",
            f"{duration:.3f}",
            "-an",
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(out_mp4),
        ],
        check=True,
    )


async def prepare_scene_clips(
    scenes: list[SceneCue],
    durations: list[float],
    output_dir: Path,
    niche: str,
    topic: str,
) -> tuple[list[Path], str]:
    clips_dir = output_dir / "video_scenes"
    clips_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = settings.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)

    clip_paths: list[Path] = []
    stock_hits = 0

    async with httpx.AsyncClient(follow_redirects=True) as client:
        for scene, dur in zip(scenes, durations):
            out_clip = clips_dir / f"clip_{scene.scene_number:02d}.mp4"
            stock_mp4: Path | None = None

            try:
                stock_mp4 = await _fetch_pexels_clip(client, scene.visual_query, cache_dir)
                if stock_mp4 is None:
                    stock_mp4 = await _fetch_pixabay_clip(client, scene.visual_query, cache_dir)
            except Exception as exc:
                logger.warning("Stock media lookup failed for '%s': %s", scene.visual_query, exc)

            if stock_mp4 is not None and stock_mp4.exists():
                try:
                    _fit_stock_clip_to_scene(stock_mp4, out_clip, dur)
                    stock_hits += 1
                    clip_paths.append(out_clip)
                    continue
                except Exception as exc:
                    logger.warning("Stock clip transcode failed (%s); falling back to procedural motion", exc)

            backdrop_img = clips_dir / f"bg_{scene.scene_number:02d}.jpg"
            _render_editorial_backdrop(backdrop_img, scene, niche=niche, topic=topic)
            _animate_image_to_clip(backdrop_img, out_clip, duration=dur, scene_number=scene.scene_number)
            clip_paths.append(out_clip)

    source_summary = (
        "stock_video"
        if stock_hits == len(scenes)
        else ("hybrid_stock_and_motion" if stock_hits > 0 else "editorial_motion_graphics")
    )
    return clip_paths, source_summary
