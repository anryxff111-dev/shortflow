from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.config import NICHE_PRESETS

FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (245, 158, 11)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _extract_frame(video_path: Path, out_jpg: Path, at_sec: float = 2.0) -> bool:
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-ss",
                f"{at_sec:.2f}",
                "-i",
                str(video_path),
                "-vframes",
                "1",
                "-q:v",
                "2",
                str(out_jpg),
            ],
            check=True,
        )
        return out_jpg.exists()
    except Exception:
        return False


def _wrap_text(text: str, max_chars: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:3]


def generate_thumbnails(
    video_path: Path,
    headline: str,
    niche: str,
    output_dir: Path,
) -> tuple[Path, Path]:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    accent = _hex_to_rgb(preset.get("accent_hex", "#FACC15"))

    raw_frame = output_dir / "_frame_tmp.jpg"
    has_frame = _extract_frame(video_path, raw_frame, at_sec=2.0)

    cover_path = output_dir / "cover.jpg"
    thumb_path = output_dir / "thumbnail.jpg"

    try:
        badge_font = ImageFont.truetype(FONT_BOLD, 34)
        cover_font = ImageFont.truetype(FONT_BOLD, 88)
        thumb_font = ImageFont.truetype(FONT_BOLD, 82)
    except Exception:
        badge_font = cover_font = thumb_font = ImageFont.load_default()

    # 1. Vertical Shorts Cover (1080x1920)
    if has_frame:
        base_v = Image.open(raw_frame).convert("RGB").resize((1080, 1920))
    else:
        base_v = Image.new("RGB", (1080, 1920), (18, 24, 34))

    scrim_v = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    sv_draw = ImageDraw.Draw(scrim_v)
    for y in range(1260, 1920):
        alpha = int(195 * ((y - 1260) / 660.0) ** 1.3)
        sv_draw.line([(0, y), (1080, y)], fill=(8, 10, 16, alpha))
    cover_img = Image.alpha_composite(base_v.convert("RGBA"), scrim_v).convert("RGB")
    cd = ImageDraw.Draw(cover_img)
    if preset.get("layout_mode") != "ranking":
        cd.rectangle([72, 1460, 92, 1516], fill=accent)
        cd.text((112, 1466), preset["name"].upper()[:30], font=badge_font, fill=accent)
        y_pos = 1540
        for line in _wrap_text(headline.upper(), 14):
            cd.text((74, y_pos + 4), line, font=cover_font, fill=(0, 0, 0))
            cd.text((72, y_pos), line, font=cover_font, fill=(255, 255, 255))
            y_pos += 102
    cover_img.save(str(cover_path), quality=94)

    # 2. 16:9 Thumbnail (1280x720)
    if has_frame:
        src = Image.open(raw_frame).convert("RGB")
        w, h = src.size
        target_h = int(w * 720 / 1280)
        # Focus squarely inside the main pet clip region (skipping top blur band)
        top = max(0, min(h - target_h, int(h * 0.28)))
        cropped = src.crop((0, top, w, min(h, top + target_h))).resize((1280, 720))
    else:
        cropped = Image.new("RGB", (1280, 720), (18, 24, 34))

    scrim_h = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(scrim_h)
    for x in range(1280):
        ratio = max(0.0, 1.0 - x / 860.0)
        alpha = int(205 * ratio)
        sh_draw.line([(x, 0), (x, 720)], fill=(10, 14, 20, alpha))
    thumb_img = Image.alpha_composite(cropped.convert("RGBA"), scrim_h).convert("RGB")
    td = ImageDraw.Draw(thumb_img)
    td.rectangle([64, 140, 80, 196], fill=accent)
    badge_title = "TOP 5 PET RANKING" if preset.get("layout_mode") == "ranking" else preset["name"].upper()[:24]
    td.text((100, 146), badge_title, font=badge_font, fill=accent)
    y_pos = 230
    for line in _wrap_text(headline.upper(), 16):
        td.text((68, y_pos + 4), line, font=thumb_font, fill=(0, 0, 0))
        td.text((64, y_pos), line, font=thumb_font, fill=(255, 255, 255))
        y_pos += 100
    thumb_img.save(str(thumb_path), quality=94)

    raw_frame.unlink(missing_ok=True)
    return thumb_path, cover_path
