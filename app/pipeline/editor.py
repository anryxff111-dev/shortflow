from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.config import settings
from app.pipeline.audio_fx import (
    fetch_viral_bgm,
    generate_boom_sfx,
    generate_rank_pop_sfx,
    generate_whoosh_sfx,
)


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

    work_dir = output_dir = output_mp4.parent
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
    video_dur = float(info.get("format", {}).get("duration", 22.0) or 22.0)
    raw_has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))

    effective_bgm = bgm_path
    if include_bgm and (effective_bgm is None or not effective_bgm.exists()):
        effective_bgm = fetch_viral_bgm(
            cache_dir=settings.cache_dir,
            out_wav=work_dir / "bgm_viral.wav",
            seed=output_dir.name,
            duration_sec=max(12.0, video_dur + 1.5),
        )

    whoosh_wav: Path | None = None
    pop_wav: Path | None = None
    boom_wav: Path | None = None
    if include_rank_sfx and scene_starts:
        whoosh_wav = generate_whoosh_sfx(work_dir / "sfx_whoosh.wav")
        pop_wav = generate_rank_pop_sfx(work_dir / "sfx_pop.wav")
        boom_wav = generate_boom_sfx(work_dir / "sfx_boom.wav")

    escaped_ass = _escape_filter_path(ass_path)
    vf = f"ass='{escaped_ass}'"

    inputs = ["-i", str(raw_video), "-i", str(voice_mp3)]
    filter_parts: list[str] = ["[1:a]volume=1.08[voice]"]
    mix_labels: list[str] = ["[voice]"]

    # Layer original clip audio (barks/meows) softly if present
    if raw_has_audio:
        filter_parts.append("[0:a]volume=0.38[clipaudio]")
        mix_labels.append("[clipaudio]")

    next_idx = 2
    if effective_bgm and effective_bgm.exists():
        inputs.extend(["-stream_loop", "-1", "-i", str(effective_bgm)])
        filter_parts.append(f"[{next_idx}:a]volume=0.22[bgm]")
        mix_labels.append("[bgm]")
        next_idx += 1

    if include_rank_sfx and scene_starts and whoosh_wav and pop_wav and boom_wav:
        last_idx = len(scene_starts) - 1
        for i, start_sec in enumerate(scene_starts[:6]):
            delay_ms = max(0, int(round(start_sec * 1000)))
            # Immediate opening air-whoosh at t=0s and right before each cut
            w_ms = 0 if i == 0 else max(0, delay_ms - 110)
            inputs.extend(["-i", str(whoosh_wav)])
            filter_parts.append(f"[{next_idx}:a]adelay={w_ms}|{w_ms},volume=0.42[w{i}]")
            mix_labels.append(f"[w{i}]")
            next_idx += 1

            # Rank #1 gets the dramatic bass boom impact; #5-#2 get crisp bubble pop ding
            if i == last_idx:
                inputs.extend(["-i", str(boom_wav)])
                filter_parts.append(f"[{next_idx}:a]adelay={delay_ms}|{delay_ms},volume=0.56[b{i}]")
                mix_labels.append(f"[b{i}]")
            else:
                inputs.extend(["-i", str(pop_wav)])
                filter_parts.append(f"[{next_idx}:a]adelay={delay_ms}|{delay_ms},volume=0.45[p{i}]")
                mix_labels.append(f"[p{i}]")
            next_idx += 1

    filter_parts.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[aout]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-err_detect",
        "ignore_err",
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
        "18",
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
