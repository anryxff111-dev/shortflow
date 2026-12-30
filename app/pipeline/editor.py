from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.pipeline.audio_fx import generate_rank_pop_sfx, generate_upbeat_bgm


def _escape_filter_path(path: Path) -> str:
    s = str(path.resolve())
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def inspect_video(video_path: Path) -> dict:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,width,height,r_frame_rate",
            "-of",
            "json",
            str(video_path),
        ],
        text=True,
    )
    return json.loads(out)


def assemble_short_video(
    scene_clips: list[Path],
    voice_mp3: Path,
    ass_path: Path,
    output_mp4: Path,
    bgm_path: Path | None = None,
    scene_starts: list[float] | None = None,
    include_bgm: bool = True,
    include_rank_sfx: bool = False,
) -> Path:
    if not scene_clips:
        raise ValueError("No scene clips provided for assembly")

    work_dir = output_mp4.parent
    concat_file = work_dir / "video_concat.txt"
    concat_file.write_text(
        "\n".join(f"file '{clip.resolve()}'" for clip in scene_clips) + "\n",
        encoding="utf-8",
    )

    raw_video = work_dir / "raw_stitched.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            str(raw_video),
        ],
        check=True,
    )

    info = inspect_video(raw_video)
    video_dur = float(info.get("format", {}).get("duration", 35.0) or 35.0)

    effective_bgm = bgm_path
    if include_bgm and (effective_bgm is None or not effective_bgm.exists()):
        effective_bgm = generate_upbeat_bgm(work_dir / "bgm_upbeat.wav", duration_sec=max(12.0, video_dur + 2.0))

    sfx_wav: Path | None = None
    if include_rank_sfx and scene_starts:
        sfx_wav = generate_rank_pop_sfx(work_dir / "sfx_pop.wav")

    escaped_ass = _escape_filter_path(ass_path)
    vf = f"ass='{escaped_ass}'"

    inputs = ["-i", str(raw_video), "-i", str(voice_mp3)]
    filter_parts: list[str] = []
    mix_labels: list[str] = ["[voice]"]
    filter_parts.append("[1:a]volume=1.05[voice]")

    next_idx = 2
    if effective_bgm and effective_bgm.exists():
        inputs.extend(["-stream_loop", "-1", "-i", str(effective_bgm)])
        filter_parts.append(f"[{next_idx}:a]volume=0.14[bgm]")
        mix_labels.append("[bgm]")
        next_idx += 1

    if sfx_wav and sfx_wav.exists() and scene_starts:
        for i, start_sec in enumerate(scene_starts[:6]):
            delay_ms = max(0, int(round(start_sec * 1000)))
            inputs.extend(["-i", str(sfx_wav)])
            lbl = f"[sfx{i}]"
            filter_parts.append(f"[{next_idx}:a]adelay={delay_ms}|{delay_ms},volume=0.38{lbl}")
            mix_labels.append(lbl)
            next_idx += 1

    if len(mix_labels) > 1:
        filter_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[aout]"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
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
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_mp4),
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(raw_video),
            "-i",
            str(voice_mp3),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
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
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_mp4),
        ]

    subprocess.run(cmd, check=True)
    raw_video.unlink(missing_ok=True)
    return output_mp4
