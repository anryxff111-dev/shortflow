from __future__ import annotations

import asyncio
import json
import logging
import math
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import edge_tts

from app.pipeline.scriptwriter import SceneCue

logger = logging.getLogger(__name__)


@dataclass
class WordTiming:
    text: str
    start: float
    end: float
    scene_number: int
    clause_break: bool = False


@dataclass
class SceneAudioSegment:
    scene_number: int
    wav_path: Path
    duration: float
    start: float
    end: float


@dataclass
class VoiceoverResult:
    audio_path: Path
    ass_path: Path
    srt_path: Path
    total_duration: float
    scene_segments: list[SceneAudioSegment]
    word_timings: list[WordTiming]
    engine_used: str


def probe_duration(media_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    return max(0.2, float(out))


def _write_fallback_tone_wav(wav_path: Path, text: str) -> list[dict]:
    words = [w for w in text.split() if w.strip()]
    dur = max(2.2, len(words) * 0.38)
    sample_rate = 24000
    n_frames = int(dur * sample_rate)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_frames):
            t = i / sample_rate
            val = int(900 * math.sin(2 * math.pi * 220 * t) * (0.5 + 0.5 * math.sin(2 * math.pi * 2.5 * t)))
            frames.extend(val.to_bytes(2, byteorder="little", signed=True))
        wf.writeframes(bytes(frames))

    step = (dur - 0.2) / max(1, len(words))
    return [{"text": w, "start": 0.1 + idx * step, "end": 0.1 + (idx + 1) * step} for idx, w in enumerate(words)]


async def _synthesize_edge_with_retry(
    text: str,
    voice: str,
    mp3_path: Path,
    rate: str = "+5%",
    attempts: int = 3,
) -> list[dict]:
    last_exc: Exception | None = None
    voice_candidates = [voice, "en-US-BrianNeural", "en-US-AvaNeural"]

    for attempt in range(attempts):
        chosen_voice = voice if attempt == 0 else voice_candidates[attempt % len(voice_candidates)]
        try:
            communicate = edge_tts.Communicate(text=text, voice=chosen_voice, rate=rate, boundary="WordBoundary")
            audio_bytes = bytearray()
            word_events: list[dict] = []
            sentence_events: list[dict] = []

            async for chunk in communicate.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    audio_bytes.extend(chunk["data"])
                elif ctype == "WordBoundary":
                    start = float(chunk["offset"]) / 10_000_000.0
                    dur = max(0.08, float(chunk["duration"]) / 10_000_000.0)
                    word_events.append(
                        {
                            "text": str(chunk.get("text", "")).strip(),
                            "start": start,
                            "end": start + dur,
                        }
                    )
                elif ctype == "SentenceBoundary":
                    start = float(chunk["offset"]) / 10_000_000.0
                    dur = max(0.2, float(chunk["duration"]) / 10_000_000.0)
                    sentence_events.append(
                        {
                            "text": str(chunk.get("text", "")).strip(),
                            "start": start,
                            "end": start + dur,
                        }
                    )

            if not audio_bytes:
                raise RuntimeError("Empty audio returned by edge-tts")

            mp3_path.write_bytes(bytes(audio_bytes))

            if word_events:
                return [w for w in word_events if w["text"]]

            words = [w for w in text.split() if w.strip()]
            total = sentence_events[-1]["end"] if sentence_events else max(2.0, len(words) * 0.35)
            start0 = sentence_events[0]["start"] if sentence_events else 0.08
            span = max(0.5, total - start0)
            step = span / max(1, len(words))
            return [{"text": w, "start": start0 + i * step, "end": start0 + (i + 1) * step} for i, w in enumerate(words)]
        except Exception as exc:
            last_exc = exc
            logger.warning("edge-tts attempt %d failed (%s); retrying...", attempt + 1, exc)
            await asyncio.sleep(0.8 * (attempt + 1))

    raise RuntimeError(f"edge-tts failed after {attempts} attempts: {last_exc}")


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        secs += 1
        cs = 0
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def _format_srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    if ms >= 1000:
        secs += 1
        ms = 0
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def build_ass_subtitles(
    word_timings: list[WordTiming],
    ass_path: Path,
    caption_style: str = "bold_pop",
    words_per_group: int = 2,
) -> None:
    header = """[Script Info]
Title: YouTube Shorts Auto Captions
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Liberation Sans,62,&H00FFFFFF,&H0015CCFA,&H000A0C10,&H96000000,-1,0,0,0,100,100,1.2,0,1,6.0,2.5,2,65,65,220,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines: list[str] = [header]
    if not word_timings:
        ass_path.write_text("\n".join(lines), encoding="utf-8")
        return

    groups: list[list[WordTiming]] = []
    current: list[WordTiming] = []
    for wt in word_timings:
        pause_gap = (wt.start - current[-1].end) > 0.14 if current else False
        if current and (
            len(current) >= words_per_group
            or wt.scene_number != current[-1].scene_number
            or current[-1].clause_break
            or pause_gap
            or current[-1].text.endswith((".", "!", "?", ","))
        ):
            groups.append(current)
            current = []
        current.append(wt)
    if current:
        groups.append(current)

    for grp in groups:
        if caption_style == "clean_phrase":
            t0 = _format_ass_time(grp[0].start)
            t1 = _format_ass_time(grp[-1].end + 0.05)
            phrase = _escape_ass(" ".join(w.text.upper() for w in grp))
            lines.append(f"Dialogue: 0,{t0},{t1},Default,,0,0,0,,{phrase}")
        else:
            for idx, active_word in enumerate(grp):
                w_start = active_word.start
                w_end = grp[idx + 1].start if idx + 1 < len(grp) else (active_word.end + 0.06)
                if w_end <= w_start:
                    w_end = w_start + 0.12
                parts: list[str] = []
                for j, w in enumerate(grp):
                    token = _escape_ass(w.text.upper())
                    if j == idx:
                        parts.append(r"{\c&H003BD4FF&}" + token + r"{\c&H00FFFFFF&}")
                    else:
                        parts.append(token)
                t0 = _format_ass_time(w_start)
                t1 = _format_ass_time(w_end)
                lines.append(f"Dialogue: 0,{t0},{t1},Default,,0,0,0,,{' '.join(parts)}")

    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_srt_subtitles(word_timings: list[WordTiming], srt_path: Path, words_per_group: int = 5) -> None:
    lines: list[str] = []
    idx = 1
    for start in range(0, len(word_timings), words_per_group):
        chunk = word_timings[start : start + words_per_group]
        if not chunk:
            continue
        t0 = _format_srt_time(chunk[0].start)
        t1 = _format_srt_time(chunk[-1].end + 0.05)
        text = " ".join(w.text for w in chunk)
        lines.append(f"{idx}\n{t0} --> {t1}\n{text}\n")
        idx += 1
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def _scene_clause_break_words(narration: str) -> set[str]:
    """Return normalized words immediately followed by sentence/clause punctuation."""
    import re as _re

    breaks: set[str] = set()
    for raw_tok in narration.split():
        if raw_tok.endswith((".", "!", "?", ",", ";", ":", "—", "-")):
            clean = _re.sub(r"[^a-z0-9']", "", raw_tok.lower())
            if clean:
                breaks.add(clean)
    return breaks


def _partition_words_to_scenes(
    scenes: list[SceneCue],
    events: list[dict],
    total_duration: float,
    audio_path: Path,
) -> tuple[list[SceneAudioSegment], list[WordTiming]]:
    import re as _re

    # Map WordBoundary tokens sequentially across scenes using word counts per scene
    scene_word_counts = [max(1, len([w for w in s.narration.split() if w.strip()])) for s in scenes]
    total_expected = max(1, sum(scene_word_counts))
    total_events = len(events)

    word_timings: list[WordTiming] = []
    scene_segments: list[SceneAudioSegment] = []

    cursor = 0
    prev_end = 0.0
    for idx, scene in enumerate(scenes):
        is_last = idx == len(scenes) - 1
        if is_last:
            count = total_events - cursor
        else:
            count = max(1, round(total_events * (scene_word_counts[idx] / total_expected)))
            remaining_scenes = len(scenes) - idx - 1
            count = min(count, max(1, total_events - cursor - remaining_scenes))

        chunk = events[cursor : cursor + count]
        cursor += count

        if not chunk:
            seg_end = total_duration if is_last else min(total_duration, prev_end + 2.0)
            scene_segments.append(
                SceneAudioSegment(
                    scene_number=scene.scene_number,
                    wav_path=audio_path,
                    duration=max(0.5, seg_end - prev_end),
                    start=prev_end,
                    end=seg_end,
                )
            )
            prev_end = seg_end
            continue

        seg_end = total_duration if is_last else min(total_duration, chunk[-1]["end"] + 0.12)
        if seg_end <= prev_end:
            seg_end = min(total_duration, prev_end + 0.6)

        break_words = _scene_clause_break_words(scene.narration)
        for ev_i, ev in enumerate(chunk):
            w_norm = _re.sub(r"[^a-z0-9']", "", str(ev["text"]).lower())
            is_break = (ev_i == len(chunk) - 1) or (w_norm in break_words)
            word_timings.append(
                WordTiming(
                    text=ev["text"],
                    start=float(ev["start"]),
                    end=float(ev["end"]),
                    scene_number=scene.scene_number,
                    clause_break=is_break,
                )
            )

        scene_segments.append(
            SceneAudioSegment(
                scene_number=scene.scene_number,
                wav_path=audio_path,
                duration=max(0.5, seg_end - prev_end),
                start=prev_end,
                end=seg_end,
            )
        )
        prev_end = seg_end

    return scene_segments, word_timings


async def generate_voiceover(
    scenes: Iterable[SceneCue],
    output_dir: Path,
    voice: str = "en-US-AndrewNeural",
    caption_style: str = "bold_pop",
    rate: str = "+5%",
) -> VoiceoverResult:
    scene_list = list(scenes)
    output_dir.mkdir(parents=True, exist_ok=True)

    full_text = " ".join(s.narration.strip() for s in scene_list if s.narration.strip())
    raw_mp3 = output_dir / "voice_raw.mp3"
    final_mp3 = output_dir / "voice.mp3"
    engine_used = f"edge-tts:{voice}"

    try:
        events = await _synthesize_edge_with_retry(full_text, voice=voice, mp3_path=raw_mp3, rate=rate)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(raw_mp3),
                "-af",
                "apad=pad_dur=0.25,loudnorm=I=-14:TP=-1.5:LRA=9",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(final_mp3),
            ],
            check=True,
        )
        raw_mp3.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("Single-pass edge-tts failed (%s); using offline tone fallback", exc)
        engine_used = "offline_fallback"
        raw_wav = output_dir / "voice_fallback.wav"
        events = _write_fallback_tone_wav(raw_wav, full_text)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(raw_wav),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(final_mp3),
            ],
            check=True,
        )
        raw_wav.unlink(missing_ok=True)

    total_dur = probe_duration(final_mp3)
    scene_segments, word_timings = _partition_words_to_scenes(scene_list, events, total_dur, final_mp3)

    ass_path = output_dir / "captions.ass"
    srt_path = output_dir / "captions.srt"
    build_ass_subtitles(word_timings, ass_path, caption_style=caption_style)
    build_srt_subtitles(word_timings, srt_path)

    (output_dir / "timings.json").write_text(
        json.dumps(
            {
                "engine": engine_used,
                "total_duration": total_dur,
                "scenes": [
                    {
                        "scene_number": s.scene_number,
                        "start": round(s.start, 3),
                        "end": round(s.end, 3),
                        "duration": round(s.duration, 3),
                    }
                    for s in scene_segments
                ],
                "words_count": len(word_timings),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    return VoiceoverResult(
        audio_path=final_mp3,
        ass_path=ass_path,
        srt_path=srt_path,
        total_duration=total_dur,
        scene_segments=scene_segments,
        word_timings=word_timings,
        engine_used=engine_used,
    )
