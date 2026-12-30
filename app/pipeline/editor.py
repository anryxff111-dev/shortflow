from __future__ import annotations

import json
import subprocess
from pathlib import Path


def _escape_filter_path(path: Path) -> str:
    # Escape characters special to FFmpeg filtergraph arguments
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

    escaped_ass = _escape_filter_path(ass_path)
    # Subtle top progress bar + burned-in ASS dynamic word captions
    vf = f"ass='{escaped_ass}'"

    if bgm_path and bgm_path.exists():
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(raw_video),
            "-i",
            str(voice_mp3),
            "-stream_loop",
            "-1",
            "-i",
            str(bgm_path),
            "-filter_complex",
            "[2:a]volume=0.11[bgm];[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]",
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
    # Clean up intermediate stitched file
    raw_video.unlink(missing_ok=True)
    return output_mp4
