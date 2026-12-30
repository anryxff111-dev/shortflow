from __future__ import annotations

import hashlib
import json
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

# Verified clean, high-resolution, open-license pet video files from Wikimedia Commons (pre-vetted)
WIKIMEDIA_PET_CLIPS = [
    "https://upload.wikimedia.org/wikipedia/commons/7/7a/Black_and_tuxedo_kittens.webm",
    "https://upload.wikimedia.org/wikipedia/commons/2/21/Puppy_playing.webm",
    "https://upload.wikimedia.org/wikipedia/commons/0/04/Goldendoodle_and_Black_Lab_puppies_play_fighting_in_slow_motion.webm",
    "https://upload.wikimedia.org/wikipedia/commons/5/54/Goldendoodle_and_Black_Lab_puppies_playing_in_slow_motion.webm",
    "https://upload.wikimedia.org/wikipedia/commons/3/3f/Christmas_Puppy_ctr.webm",
]


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (245, 158, 11)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _probe_video_stream(path_or_url: str | Path) -> tuple[int, int, float]:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=width,height",
            "-of",
            "json",
            str(path_or_url),
        ],
        text=True,
        timeout=12,
    )
    info = json.loads(out)
    streams = info.get("streams", [])
    w = int(streams[0].get("width", 0)) if streams else 0
    h = int(streams[0].get("height", 0)) if streams else 0
    dur = float(info.get("format", {}).get("duration", 0.0) or 0.0)
    return w, h, dur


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

    for y in range(height):
        t = y / (height - 1)
        r = int(top_c[0] * (1 - t) + bot_c[0] * t)
        g = int(top_c[1] * (1 - t) + bot_c[1] * t)
        b = int(top_c[2] * (1 - t) + bot_c[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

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

    draw.rectangle([130, 360, 148, 412], fill=accent_c)
    label = f"{preset['name'].upper()}  •  SCENE {scene.scene_number}"
    draw.text((170, 366), label[:38], font=badge_font, fill=accent_c)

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

    draw.text((130, 675), f"Focus: {scene.visual_query[:34]}", font=sub_font, fill=(185, 198, 214))
    image_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(image_path), quality=94)


def render_ranking_overlay_png(
    overlay_path: Path,
    banner_top: str,
    banner_highlight: str,
    all_scenes: list[SceneCue],
    active_rank: int,
) -> Path:
    """Create a viral 1080x1920 transparent PNG with top hook banner and progressive 1-5 leaderboard."""
    width, height = 1080, 1920
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    try:
        top_font = ImageFont.truetype(FONT_BOLD, 64)
        hi_font = ImageFont.truetype(FONT_BOLD, 72)
        rank_num_font = ImageFont.truetype(FONT_BOLD, 34)
        rank_lbl_font = ImageFont.truetype(FONT_BOLD, 30)
    except Exception:
        top_font = hi_font = rank_num_font = rank_lbl_font = ImageFont.load_default()

    # Soft top readability scrim so white/gold hook text pops over any clip
    for y in range(290):
        alpha = int(170 * (1.0 - y / 290.0))
        draw.line([(0, y), (width, y)], fill=(8, 10, 16, alpha))

    # Top centered viral hook banner (Line 1 white, Line 2 gold)
    top_text = (banner_top or "RANKING FUNNIEST").upper()
    hi_text = (banner_highlight or "PET MOMENTS").upper()
    tb1 = draw.textbbox((0, 0), top_text, font=top_font, stroke_width=6)
    w1 = tb1[2] - tb1[0]
    draw.text(
        ((width - w1) // 2, 82),
        top_text,
        font=top_font,
        fill=(255, 255, 255, 255),
        stroke_width=6,
        stroke_fill=(10, 12, 18, 255),
    )

    tb2 = draw.textbbox((0, 0), hi_text, font=hi_font, stroke_width=7)
    w2 = tb2[2] - tb2[0]
    draw.text(
        ((width - w2) // 2, 154),
        hi_text,
        font=hi_font,
        fill=(250, 204, 21, 255),
        stroke_width=7,
        stroke_fill=(10, 12, 18, 255),
    )

    # Map ranks 1..5 to their labels (revealed progressively as countdown goes 5 -> 1)
    rank_map: dict[int, str] = {}
    for sc in all_scenes:
        if sc.rank is not None:
            rank_map[int(sc.rank)] = (sc.rank_label or sc.visual_caption or "CLIP").upper()

    badge_colors = {
        1: (250, 204, 21, 255),   # Gold
        2: (226, 232, 240, 255),  # Silver
        3: (251, 146, 60, 255),   # Bronze
        4: (56, 189, 248, 255),   # Sky
        5: (167, 139, 250, 255),  # Lavender
    }

    start_y = 266
    row_h = 52
    gap = 8
    box_x = 30
    box_w = 376

    for r in range(1, 6):
        y0 = start_y + (r - 1) * (row_h + gap)
        y1 = y0 + row_h
        is_active = r == active_rank
        is_revealed = r >= active_rank

        bg_fill = (14, 18, 28, 225) if is_active else (10, 14, 22, 165)
        border_col = (250, 204, 21, 255) if is_active else (255, 255, 255, 55)
        border_w = 3 if is_active else 1

        draw.rounded_rectangle([box_x, y0, box_x + box_w, y1], radius=13, fill=bg_fill, outline=border_col, width=border_w)

        # Rank number pill
        bcol = badge_colors.get(r, (203, 213, 225, 255))
        draw.rounded_rectangle([box_x + 7, y0 + 7, box_x + 51, y1 - 7], radius=9, fill=bcol)
        num_str = str(r)
        nb = draw.textbbox((0, 0), num_str, font=rank_num_font)
        nw = nb[2] - nb[0]
        nh = nb[3] - nb[1]
        draw.text(
            (box_x + 7 + (44 - nw) // 2, y0 + (row_h - nh) // 2 - 4),
            num_str,
            font=rank_num_font,
            fill=(15, 18, 25, 255),
        )

        # Label text
        label = rank_map.get(r, "CLIP") if is_revealed else "???"
        text_fill = (250, 204, 21, 255) if is_active else ((248, 250, 252, 250) if is_revealed else (148, 163, 184, 195))
        draw.text((box_x + 64, y0 + 10), label[:19], font=rank_lbl_font, fill=text_fill)

    overlay_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(overlay_path), format="PNG")
    return overlay_path


def _animate_image_to_clip(
    image_path: Path,
    clip_path: Path,
    duration: float,
    scene_number: int,
    overlay_png: Path | None = None,
) -> None:
    fps = 30
    frames = max(30, int(math.ceil(duration * fps)))
    if scene_number % 2 == 1:
        zoom_expr = "min(zoom+0.0014,1.16)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        zoom_expr = "1.14"
        x_expr = "(iw-iw/zoom)*0.5 + (iw-iw/zoom)*0.35*sin(on/42)"
        y_expr = "(ih-ih/zoom)*0.5"

    if overlay_png and overlay_png.exists():
        fc = (
            f"[0:v]scale=1240:2204:force_original_aspect_ratio=increase,crop=1240:2204,"
            f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s=1080x1920:fps={fps},format=yuv420p[base];"
            f"[base][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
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
                "-loop",
                "1",
                "-i",
                str(overlay_png),
                "-t",
                f"{duration:.3f}",
                "-filter_complex",
                fc,
                "-map",
                "[vout]",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                str(clip_path),
            ],
            check=True,
        )
    else:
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
                "fast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                str(clip_path),
            ],
            check=True,
        )


def _compose_clip_with_blur_and_overlay(
    source_video: Path,
    out_mp4: Path,
    duration: float,
    overlay_png: Path | None = None,
) -> None:
    """Compose a full-screen 9:16 viral clip: blurred moving backdrop + tall vivid foreground + ranking overlay."""
    w, h, _ = _probe_video_stream(source_video)
    is_tall_portrait = w > 0 and h > 0 and (h / w) >= 1.35

    if overlay_png and overlay_png.exists():
        if is_tall_portrait:
            fc = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                "setsar=1,fps=30,eq=contrast=1.06:saturation=1.14,unsharp=5:5:0.7[vid];"
                "[vid][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
            )
        else:
            # Make foreground tall enough (1080x1240) so video dominates screen cleanly with minimal blur bars
            fc = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                "boxblur=26:4,eq=brightness=-0.20:saturation=1.15,setsar=1,fps=30[bg];"
                "[0:v]scale=1080:1240:force_original_aspect_ratio=increase,crop=1080:1240,"
                "eq=contrast=1.06:saturation=1.14,unsharp=5:5:0.75,setsar=1,fps=30[fg];"
                "[bg][fg]overlay=0:310[comp];"
                "[comp][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
            )
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(source_video),
            "-loop",
            "1",
            "-i",
            str(overlay_png),
            "-t",
            f"{duration:.3f}",
            "-an",
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            str(out_mp4),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(source_video),
            "-t",
            f"{duration:.3f}",
            "-an",
            "-vf",
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            str(out_mp4),
        ]
    subprocess.run(cmd, check=True)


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


async def _fetch_free_pet_videos(
    client: httpx.AsyncClient,
    count: int,
    cache_dir: Path,
    seed: str,
) -> list[Path]:
    """Fetch real HD pet video clips (random.dog MP4 pool + Wikimedia Commons HD cat/puppy videos)."""
    pet_cache = cache_dir / "pets"
    pet_cache.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "ShortflowStudio/1.0 (https://anryxff111-dev.github.io/shortflow/)"}

    candidate_urls: list[str] = []
    try:
        r = await client.get("https://random.dog/doggos", timeout=10.0)
        if r.status_code == 200:
            mp4s = [f"https://random.dog/{f}" for f in r.json() if str(f).lower().endswith(".mp4")]
            rng = random.Random(seed)
            rng.shuffle(mp4s)
            candidate_urls.extend(mp4s[:30])
    except Exception as exc:
        logger.debug("random.dog list fetch failed: %s", exc)

    # Interleave verified Wikimedia Commons cat/puppy clips so Shorts feature both cats and dogs
    wm_list = list(WIKIMEDIA_PET_CLIPS)
    random.Random(seed).shuffle(wm_list)
    merged: list[str] = []
    for i in range(max(len(candidate_urls), len(wm_list))):
        if i < len(wm_list) and i % 2 == 0:
            merged.append(wm_list[i])
        if i < len(candidate_urls):
            merged.append(candidate_urls[i])

    ready_paths: list[Path] = []
    seen_hashes: set[str] = set()

    for url in merged:
        if len(ready_paths) >= count:
            break
        key = hashlib.md5(url.encode()).hexdigest()[:12]
        if key in seen_hashes:
            continue
        ext = ".webm" if url.lower().endswith(".webm") else ".mp4"
        local_file = pet_cache / f"pet_{key}{ext}"

        try:
            if not (local_file.exists() and local_file.stat().st_size > 150_000):
                dl = await client.get(url, headers=headers, timeout=25.0)
                if dl.status_code != 200 or len(dl.content) < 150_000:
                    continue
                local_file.write_bytes(dl.content)

            w, h, dur = _probe_video_stream(local_file)
            if max(w, h) >= 720 and dur >= 3.0:
                seen_hashes.add(key)
                ready_paths.append(local_file)
            else:
                local_file.unlink(missing_ok=True)
        except Exception:
            local_file.unlink(missing_ok=True)
            continue

    return ready_paths


async def _fetch_3d_ai_frame(
    client: httpx.AsyncClient,
    prompt: str,
    out_jpg: Path,
) -> Path | None:
    """Try generating a 3D Pixar-style frame using OpenAI / Gemini / Pollinations (optional)."""
    oai_key = settings.effective_openai_key()
    if oai_key:
        try:
            base = settings.openai_base_url.rstrip("/")
            resp = await client.post(
                f"{base}/images/generations",
                headers={"Authorization": f"Bearer {oai_key}", "Content-Type": "application/json"},
                json={
                    "model": "gpt-image-1",
                    "prompt": f"Pixar 3D animation still frame, vibrant cinematic lighting, cute expressive pet, {prompt}",
                    "size": "1024x1536",
                },
                timeout=45.0,
            )
            if resp.status_code == 200:
                import base64
                data = resp.json()["data"][0]
                if "b64_json" in data:
                    out_jpg.write_bytes(base64.b64decode(data["b64_json"]))
                    return out_jpg
                if "url" in data:
                    dl = await client.get(data["url"], timeout=25.0)
                    if dl.status_code == 200:
                        out_jpg.write_bytes(dl.content)
                        return out_jpg
        except Exception as exc:
            logger.debug("OpenAI image generation skipped: %s", exc)
    return None


async def prepare_scene_clips(
    scenes: list[SceneCue],
    durations: list[float],
    output_dir: Path,
    niche: str,
    topic: str,
    layout_mode: str = "standard",
    banner_top: str = "",
    banner_highlight: str = "",
) -> tuple[list[Path], str]:
    clips_dir = output_dir / "video_scenes"
    clips_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = settings.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)

    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    effective_layout = layout_mode if layout_mode != "standard" else preset.get("layout_mode", "standard")
    is_ranking = effective_layout == "ranking"
    is_pet_niche = niche in ("pet_ranking", "3d_pet_stories")

    clip_paths: list[Path] = []
    stock_hits = 0

    async with httpx.AsyncClient(follow_redirects=True) as client:
        # Pre-fetch distinct HD pet clips when in a pet niche without paid stock keys
        free_pet_pool: list[Path] = []
        if is_pet_niche and not (settings.effective_pexels_key() or settings.effective_pixabay_key()):
            free_pet_pool = await _fetch_free_pet_videos(
                client=client,
                count=len(scenes),
                cache_dir=cache_dir,
                seed=topic,
            )

        for idx, (scene, dur) in enumerate(zip(scenes, durations)):
            out_clip = clips_dir / f"clip_{scene.scene_number:02d}.mp4"
            overlay_png: Path | None = None
            if is_ranking:
                active_rank = scene.rank if scene.rank is not None else max(1, len(scenes) - idx)
                overlay_png = render_ranking_overlay_png(
                    overlay_path=clips_dir / f"overlay_{scene.scene_number:02d}.png",
                    banner_top=banner_top or "RANKING FUNNIEST",
                    banner_highlight=banner_highlight or "PET MOMENTS",
                    all_scenes=scenes,
                    active_rank=active_rank,
                )

            # 1. Check for pre-staged 3D animation frame (for 3d_pet_stories)
            if niche == "3d_pet_stories":
                staged_3d = clips_dir / f"scene_3d_{scene.scene_number:02d}.png"
                ai_img = staged_3d if staged_3d.exists() else await _fetch_3d_ai_frame(
                    client, scene.visual_query, clips_dir / f"scene_3d_{scene.scene_number:02d}.jpg"
                )
                if ai_img and ai_img.exists():
                    _animate_image_to_clip(ai_img, out_clip, duration=dur, scene_number=scene.scene_number, overlay_png=overlay_png)
                    stock_hits += 1
                    clip_paths.append(out_clip)
                    continue

            # 2. Pexels / Pixabay / Free HD Pet Video Pool
            source_mp4: Path | None = None
            try:
                source_mp4 = await _fetch_pexels_clip(client, scene.visual_query, cache_dir)
                if source_mp4 is None:
                    source_mp4 = await _fetch_pixabay_clip(client, scene.visual_query, cache_dir)
            except Exception as exc:
                logger.warning("Stock media lookup failed for '%s': %s", scene.visual_query, exc)

            if source_mp4 is None and idx < len(free_pet_pool):
                source_mp4 = free_pet_pool[idx]

            if source_mp4 is not None and source_mp4.exists():
                try:
                    _compose_clip_with_blur_and_overlay(source_mp4, out_clip, duration=dur, overlay_png=overlay_png)
                    stock_hits += 1
                    clip_paths.append(out_clip)
                    continue
                except Exception as exc:
                    logger.warning("Clip compose failed (%s); falling back", exc)

            # 3. Last-resort editorial motion backdrop (with ranking overlay if ranking)
            backdrop_img = clips_dir / f"bg_{scene.scene_number:02d}.jpg"
            _render_editorial_backdrop(backdrop_img, scene, niche=niche, topic=topic)
            _animate_image_to_clip(backdrop_img, out_clip, duration=dur, scene_number=scene.scene_number, overlay_png=overlay_png)
            clip_paths.append(out_clip)

    source_summary = (
        "hd_pet_clips"
        if (is_pet_niche and stock_hits == len(scenes))
        else (
            "stock_video"
            if stock_hits == len(scenes)
            else ("hybrid_stock_and_motion" if stock_hits > 0 else "editorial_motion_graphics")
        )
    )
    return clip_paths, source_summary
