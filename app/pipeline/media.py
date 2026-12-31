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
FONT_BOLD_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf"
FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

MOOD_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "hook": ((15, 23, 34), (30, 58, 78), (245, 158, 11)),
    "intriguing": ((14, 29, 38), (20, 74, 84), (34, 197, 94)),
    "tension": ((33, 18, 22), (82, 31, 37), (239, 68, 68)),
    "reveal": ((16, 32, 28), (22, 83, 66), (16, 185, 129)),
    "outro": ((20, 26, 38), (44, 62, 86), (56, 189, 248)),
}

# Verified strictly >=720p (min(w, h) >= 720) open-license Cat & Puppy HD clips from Wikimedia Commons
WIKIMEDIA_PET_CLIPS = [
    ("https://upload.wikimedia.org/wikipedia/commons/9/94/Green_eyed_cat.webm", 0.0),           # 1080x1920 portrait cat
    ("https://upload.wikimedia.org/wikipedia/commons/7/7a/Black_and_tuxedo_kittens.webm", 6.0), # 1920x1080 kittens
    ("https://upload.wikimedia.org/wikipedia/commons/7/72/Three_orange_kittens_following_their_mother.webm", 2.0), # 1920x1080
    ("https://upload.wikimedia.org/wikipedia/commons/0/04/Goldendoodle_and_Black_Lab_puppies_play_fighting_in_slow_motion.webm", 8.0), # 1280x720
    ("https://upload.wikimedia.org/wikipedia/commons/3/3f/Christmas_Puppy_ctr.webm", 4.0),       # 1920x1080 puppy
]


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (245, 158, 11)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _probe_video_stream(path_or_url: str | Path) -> tuple[int, int, float, bool]:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height",
            "-of",
            "json",
            str(path_or_url),
        ],
        text=True,
        timeout=12,
    )
    info = json.loads(out)
    streams = info.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    w = int(v_stream.get("width", 0))
    h = int(v_stream.get("height", 0))
    dur = float(info.get("format", {}).get("duration", 0.0) or 0.0)
    return w, h, dur, has_audio


def _is_strict_720p(w: int, h: int) -> bool:
    """Enforce strict >= 720p quality on EVERY clip (never < 720 on the short edge)."""
    return min(w, h) >= 720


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


def _draw_stroked_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    stroke_width: int = 6,
    stroke_fill: tuple[int, int, int, int] = (8, 10, 14, 255),
) -> None:
    x, y = pos
    draw.text(
        (x + 3, y + 4),
        text,
        font=font,
        fill=(0, 0, 0, 140),
        stroke_width=stroke_width,
        stroke_fill=(0, 0, 0, 140),
    )
    draw.text(
        (x, y),
        text,
        font=font,
        fill=fill,
        stroke_width=stroke_width,
        stroke_fill=stroke_fill,
    )


def render_ranking_overlay_png(
    overlay_path: Path,
    banner_top: str,
    banner_highlight: str,
    all_scenes: list[SceneCue],
    active_rank: int,
    banner_subhook: str = "(Don't miss the last one!)",
    reaction_pop: str = "",
) -> Path:
    """Render authentic viral Ranking Shorts overlay matching AniRank/Niki Ranks/Epic Replay style."""
    width, height = 1080, 1920
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    try:
        title_font = ImageFont.truetype(FONT_BOLD_ITALIC, 66)
        hi_font = ImageFont.truetype(FONT_BOLD_ITALIC, 70)
        sub_font = ImageFont.truetype(FONT_BOLD, 34)
        rank_num_font = ImageFont.truetype(FONT_BOLD_ITALIC, 58)
        rank_lbl_font = ImageFont.truetype(FONT_BOLD_ITALIC, 46)
        pop_font = ImageFont.truetype(FONT_BOLD_ITALIC, 84)
        wm_font = ImageFont.truetype(FONT_BOLD, 28)
    except Exception:
        title_font = hi_font = sub_font = rank_num_font = rank_lbl_font = pop_font = wm_font = ImageFont.load_default()

    # 1. Pure black top header band (0..235) fading smoothly into video (235..325)
    draw.rectangle([0, 0, width, 235], fill=(0, 0, 0, 255))
    for y in range(235, 325):
        alpha = int(255 * (1.0 - (y - 235) / 90.0))
        draw.line([(0, y), (width, y)], fill=(0, 0, 0, alpha))

    top_words = (banner_top or "Ranking BEST").strip().split()
    if len(top_words) >= 2:
        part_a = " ".join(top_words[:-1]) + " "
        part_b = top_words[-1]
    else:
        part_a = (banner_top or "Ranking ")
        part_b = ""

    w_a = draw.textlength(part_a, font=title_font)
    w_b = draw.textlength(part_b, font=title_font)
    start_x1 = int((width - (w_a + w_b)) // 2)
    draw.text((start_x1, 46), part_a, font=title_font, fill=(255, 255, 255, 255))
    if part_b:
        draw.text((start_x1 + int(w_a), 46), part_b, font=title_font, fill=(56, 189, 248, 255))

    hi_text = (banner_highlight or "PET MOMENTS").strip().upper()
    w_hi = draw.textlength(hi_text, font=hi_font)
    draw.text((int((width - w_hi) // 2), 120), hi_text, font=hi_font, fill=(250, 204, 21, 255))

    sub_text = (banner_subhook or "(Don't miss the last one!)").strip()
    w_sub = draw.textlength(sub_text, font=sub_font)
    draw.text((int((width - w_sub) // 2), 204), sub_text, font=sub_font, fill=(74, 222, 128, 255))

    # 2. Floating colored 1..5 numbers (NO dark boxes!) — blank until revealed
    rank_map: dict[int, str] = {}
    for sc in all_scenes:
        if sc.rank is not None:
            rank_map[int(sc.rank)] = (sc.rank_label or "Moment").strip()

    num_colors = {
        1: (250, 204, 21, 255),   # Gold
        2: (56, 189, 248, 255),   # Sky Blue
        3: (248, 113, 113, 255),  # Coral Red
        4: (96, 165, 250, 255),   # Blue
        5: (74, 222, 128, 255),   # Neon Green
    }

    start_y = 430
    row_step = 88
    left_x = 48

    for r in range(1, 6):
        y0 = start_y + (r - 1) * row_step
        is_active = r == active_rank
        is_revealed = r >= active_rank

        num_str = f"{r}."
        ncol = num_colors.get(r, (255, 255, 255, 255))
        _draw_stroked_text(draw, (left_x, y0), num_str, font=rank_num_font, fill=ncol, stroke_width=7)

        if is_revealed:
            lbl = rank_map.get(r, "")
            lbl_fill = (255, 255, 255, 255) if is_active else (241, 245, 249, 215)
            _draw_stroked_text(
                draw,
                (left_x + 76, y0 + 8),
                lbl[:20],
                font=rank_lbl_font,
                fill=lbl_fill,
                stroke_width=6,
            )

    # 3. Playful bottom-center reaction pop + subtle handle watermark
    if reaction_pop.strip():
        pop = reaction_pop.strip().upper()
        w_pop = draw.textlength(pop, font=pop_font)
        pop_x = int((width - w_pop) // 2)
        pop_y = 1475
        _draw_stroked_text(
            draw,
            (pop_x, pop_y),
            pop,
            font=pop_font,
            fill=(249, 168, 212, 255),
            stroke_width=9,
        )

    wm_text = "@ShortflowPets"
    w_wm = draw.textlength(wm_text, font=wm_font)
    draw.text((int((width - w_wm) // 2), 1418), wm_text, font=wm_font, fill=(255, 255, 255, 115))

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
            f"[base][1:v]overlay=0:0:format=auto,format=yuv420p[vout];"
            f"anullsrc=r=44100:cl=stereo[aout]"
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
                "-map",
                "[aout]",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(clip_path),
            ],
            check=True,
        )
    else:
        fc = (
            f"[0:v]scale=1240:2204,zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':"
            f"d={frames}:s=1080x1920:fps={fps},format=yuv420p[vout];"
            f"anullsrc=r=44100:cl=stereo[aout]"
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
                "-filter_complex",
                fc,
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(clip_path),
            ],
            check=True,
        )


def _compose_clip_with_blur_and_overlay(
    source_video: Path,
    out_mp4: Path,
    duration: float,
    overlay_png: Path | None = None,
    seek_offset: float = 0.0,
) -> None:
    """Compose crisp 1080p HD vertical clip with CapCut entrance punch and preserved native audio."""
    w, h, src_dur, has_audio = _probe_video_stream(source_video)
    aspect = (h / w) if (w > 0 and h > 0) else 1.0
    effective_ss = seek_offset if (seek_offset > 0.0 and src_dur > seek_offset + duration) else 0.0

    # Subtle 0.18s entrance zoom-punch (1.07 -> 1.00) on every cut for energetic CapCut feel
    punch_zoom = "scale=w='iw*(1+0.07*max(0,1-t/0.18))':h='ih*(1+0.07*max(0,1-t/0.18))':eval=frame,crop=1080:1685"

    if overlay_png and overlay_png.exists():
        if aspect >= 0.85:
            v_graph = (
                f"[0:v]scale=1080:1685:force_original_aspect_ratio=increase,crop=1080:1685,"
                f"setsar=1,fps=30,eq=contrast=1.06:saturation=1.14,unsharp=5:5:0.75,{punch_zoom}[vid];"
                f"color=c=black:s=1080x1920:r=30[blk];"
                f"[blk][vid]overlay=0:235:shortest=1[comp];"
                f"[comp][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
            )
        else:
            v_graph = (
                f"[0:v]scale=1080:1685:force_original_aspect_ratio=increase,crop=1080:1685,"
                f"boxblur=28:4,eq=brightness=-0.16:saturation=1.14,setsar=1,fps=30[bg];"
                f"[0:v]scale=1080:1280:force_original_aspect_ratio=increase,crop=1080:1280,"
                f"eq=contrast=1.06:saturation=1.14,unsharp=5:5:0.75,setsar=1,fps=30[fg];"
                f"[bg][fg]overlay=0:180,{punch_zoom}[stage];"
                f"color=c=black:s=1080x1920:r=30[blk];"
                f"[blk][stage]overlay=0:235:shortest=1[comp];"
                f"[comp][1:v]overlay=0:0:format=auto,format=yuv420p[vout]"
            )
        if has_audio:
            a_graph = "[0:a]aresample=44100,aformat=channel_layouts=stereo,loudnorm=I=-22:TP=-2[aout]"
        else:
            a_graph = "anullsrc=r=44100:cl=stereo[aout]"

        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-ss",
            f"{effective_ss:.2f}",
            "-i",
            str(source_video),
            "-loop",
            "1",
            "-i",
            str(overlay_png),
            "-t",
            f"{duration:.3f}",
            "-filter_complex",
            f"{v_graph};{a_graph}",
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(out_mp4),
        ]
    else:
        v_graph = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p[vout]"
        a_graph = "[0:a]aresample=44100,aformat=channel_layouts=stereo[aout]" if has_audio else "anullsrc=r=44100:cl=stereo[aout]"
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-ss",
            f"{effective_ss:.2f}",
            "-i",
            str(source_video),
            "-t",
            f"{duration:.3f}",
            "-filter_complex",
            f"{v_graph};{a_graph}",
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(out_mp4),
        ]
    subprocess.run(cmd, check=True)


async def _fetch_pexels_clip(client: httpx.AsyncClient, query: str, cache_dir: Path) -> Path | None:
    api_key = settings.effective_pexels_key()
    if not api_key:
        return None
    cache_key = hashlib.md5(f"pexels720:{query}".encode()).hexdigest()[:12]
    cached = cache_dir / f"pexels_{cache_key}.mp4"
    if cached.exists() and cached.stat().st_size > 100_000:
        return cached

    resp = await client.get(
        "https://api.pexels.com/videos/search",
        params={"query": query, "orientation": "portrait", "size": "medium", "per_page": 8},
        headers={"Authorization": api_key},
        timeout=12.0,
    )
    resp.raise_for_status()
    videos = resp.json().get("videos", [])
    for vid in videos:
        files = sorted(
            [
                f for f in vid.get("video_files", [])
                if f.get("file_type") == "video/mp4" and min(f.get("width") or 0, f.get("height") or 0) >= 720
            ],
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
    cache_key = hashlib.md5(f"pixabay720:{query}".encode()).hexdigest()[:12]
    cached = cache_dir / f"pixabay_{cache_key}.mp4"
    if cached.exists() and cached.stat().st_size > 100_000:
        return cached

    resp = await client.get(
        "https://pixabay.com/api/videos/",
        params={"key": api_key, "q": query, "per_page": 6},
        timeout=12.0,
    )
    resp.raise_for_status()
    hits = resp.json().get("hits", [])
    for hit in hits:
        vids = hit.get("videos", {})
        for quality in ("large", "medium"):
            entry = vids.get(quality, {})
            url = entry.get("url")
            if url and min(entry.get("width", 0), entry.get("height", 0)) >= 720:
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
) -> list[tuple[Path, float]]:
    """Fetch strictly >=720p HD Cat & Dog clips (min(w, h) >= 720) with no blurry low-res clips."""
    pet_cache = cache_dir / "pets"
    pet_cache.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "ShortflowStudio/1.0 (https://anryxff111-dev.github.io/shortflow/)"}

    # Purge any legacy sub-720p cached clips
    for old_clip in pet_cache.glob("*"):
        try:
            w, h, _, _ = _probe_video_stream(old_clip)
            if not _is_strict_720p(w, h):
                old_clip.unlink(missing_ok=True)
        except Exception:
            old_clip.unlink(missing_ok=True)

    dog_candidates: list[tuple[str, float]] = []
    try:
        r = await client.get("https://random.dog/doggos", timeout=10.0)
        if r.status_code == 200:
            mp4s = [(f"https://random.dog/{f}", 0.0) for f in r.json() if str(f).lower().endswith(".mp4")]
            random.Random(seed).shuffle(mp4s)
            dog_candidates.extend(mp4s[:55])
    except Exception as exc:
        logger.debug("random.dog list fetch failed: %s", exc)

    wm_list = list(WIKIMEDIA_PET_CLIPS)
    random.Random(seed).shuffle(wm_list)

    merged: list[tuple[str, float]] = []
    for i in range(max(len(dog_candidates), len(wm_list))):
        if i < len(wm_list):
            merged.append(wm_list[i])
        if i < len(dog_candidates):
            merged.append(dog_candidates[i])

    portrait_or_square_720: list[tuple[Path, float]] = []
    landscape_720: list[tuple[Path, float]] = []
    seen_hashes: set[str] = set()

    for url, seek_ss in merged:
        if len(portrait_or_square_720) >= count:
            break
        if len(portrait_or_square_720) + len(landscape_720) >= count + 6:
            break
        key = hashlib.md5(url.encode()).hexdigest()[:12]
        if key in seen_hashes:
            continue
        ext = ".webm" if url.lower().endswith(".webm") else ".mp4"
        local_file = pet_cache / f"pet720_{key}{ext}"

        try:
            if not (local_file.exists() and local_file.stat().st_size > 250_000):
                dl = await client.get(url, headers=headers, timeout=30.0)
                if dl.status_code != 200 or len(dl.content) < 250_000:
                    continue
                local_file.write_bytes(dl.content)

            w, h, dur, _ = _probe_video_stream(local_file)
            if _is_strict_720p(w, h) and dur >= 3.5:
                seen_hashes.add(key)
                if h >= w * 0.85:
                    portrait_or_square_720.append((local_file, seek_ss))
                else:
                    landscape_720.append((local_file, seek_ss))
            else:
                local_file.unlink(missing_ok=True)
        except Exception:
            local_file.unlink(missing_ok=True)
            continue

    return (portrait_or_square_720 + landscape_720)[:count]


async def _fetch_3d_ai_frame(
    client: httpx.AsyncClient,
    prompt: str,
    out_jpg: Path,
) -> Path | None:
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
    banner_subhook: str = "",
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
        free_pet_pool: list[tuple[Path, float]] = []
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
                    banner_top=banner_top or "Ranking BEST",
                    banner_highlight=banner_highlight or "PET MOMENTS",
                    all_scenes=scenes,
                    active_rank=active_rank,
                    banner_subhook=banner_subhook or "(Don't miss the last one!)",
                    reaction_pop=scene.visual_caption,
                )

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

            source_mp4: Path | None = None
            seek_ss = 0.0
            try:
                source_mp4 = await _fetch_pexels_clip(client, scene.visual_query, cache_dir)
                if source_mp4 is None:
                    source_mp4 = await _fetch_pixabay_clip(client, scene.visual_query, cache_dir)
            except Exception as exc:
                logger.warning("Stock media lookup failed for '%s': %s", scene.visual_query, exc)

            if source_mp4 is None and idx < len(free_pet_pool):
                source_mp4, seek_ss = free_pet_pool[idx]

            if source_mp4 is not None and source_mp4.exists():
                try:
                    _compose_clip_with_blur_and_overlay(
                        source_mp4, out_clip, duration=dur, overlay_png=overlay_png, seek_offset=seek_ss
                    )
                    stock_hits += 1
                    clip_paths.append(out_clip)
                    continue
                except Exception as exc:
                    logger.warning("Clip compose failed (%s); falling back", exc)

            backdrop_img = clips_dir / f"bg_{scene.scene_number:02d}.jpg"
            _render_editorial_backdrop(backdrop_img, scene, niche=niche, topic=topic)
            _animate_image_to_clip(backdrop_img, out_clip, duration=dur, scene_number=scene.scene_number, overlay_png=overlay_png)
            clip_paths.append(out_clip)

    source_summary = (
        "hd_720p_pet_clips"
        if (is_pet_niche and stock_hits == len(scenes))
        else (
            "stock_video"
            if stock_hits == len(scenes)
            else ("hybrid_stock_and_motion" if stock_hits > 0 else "editorial_motion_graphics")
        )
    )
    return clip_paths, source_summary
