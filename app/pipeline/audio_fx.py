from __future__ import annotations

import hashlib
import logging
import math
import random
import struct
import subprocess
import wave
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

# Royalty-free CC-BY viral YouTube Shorts songs by Kevin MacLeod (hosted on Archive.org)
VIRAL_BGM_TRACKS = [
    (
        "monkeys_spinning_monkeys",
        "https://archive.org/download/4071monkeysspinningmonkeysbykevinmacleod/4071-monkeys-spinning-monkeys-by-kevin-macleod.mp3",
    ),
    (
        "fluffing_a_duck",
        "https://archive.org/download/3766fluffingaduckbykevinmacleod/3766-fluffing-a-duck-by-kevin-macleod.mp3",
    ),
    (
        "scheming_weasel",
        "https://archive.org/download/kevin-mac-leod-scheming-weasel/Kevin%20MacLeod%20-%20Scheming%20Weasel.mp3",
    ),
    (
        "maccary_bay",
        "https://archive.org/download/Kevin-MacLeod_Maccary-Bay_2016_FullAlbum/Maccary%20Bay/Kevin%20MacLeod%20-%2001%20-%20Maccary%20Bay.mp3",
    ),
]


def _soft_pluck(freq: float, t: float, decay: float = 5.5) -> float:
    if t < 0.0:
        return 0.0
    env = math.exp(-decay * t) * min(1.0, t / 0.012)
    return env * (0.78 * math.sin(2 * math.pi * freq * t) + 0.22 * math.sin(2 * math.pi * (freq * 2.0) * t))


def _soft_bass(freq: float, t: float) -> float:
    if t < 0.0:
        return 0.0
    env = math.exp(-3.2 * t) * min(1.0, t / 0.015)
    return env * math.sin(2 * math.pi * freq * t)


def generate_upbeat_bgm(out_wav: Path, duration_sec: float = 45.0, sample_rate: int = 44100) -> Path:
    """Offline fallback upbeat marimba/lo-fi groove WAV."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    bpm = 124.0
    beat_dur = 60.0 / bpm
    step_dur = beat_dur / 2.0

    chords = [
        (130.81, [523.25, 659.25, 783.99, 1046.50, 783.99, 659.25, 523.25, 659.25]),
        (98.00, [392.00, 493.88, 587.33, 783.99, 587.33, 493.88, 392.00, 587.33]),
        (110.00, [440.00, 523.25, 659.25, 880.00, 659.25, 523.25, 440.00, 523.25]),
        (87.31, [349.23, 440.00, 523.25, 698.46, 523.25, 440.00, 349.23, 523.25]),
    ]

    total_frames = int(math.ceil(duration_sec * sample_rate))
    buf = bytearray()

    for i in range(total_frames):
        t = i / sample_rate
        step_idx = int(t / step_dur)
        chord_idx = (step_idx // 8) % len(chords)
        note_idx = step_idx % 8
        t_step = t - step_idx * step_dur

        bass_freq, arp = chords[chord_idx]
        mel_freq = arp[note_idx]
        bass_step = step_idx % 8
        if bass_step in (0, 3, 4):
            bass_val = _soft_bass(bass_freq, t_step) * 0.40
        else:
            prev_hit = 0 if bass_step < 3 else (3 if bass_step == 3 else 4)
            bass_val = _soft_bass(bass_freq, t - ((step_idx - bass_step + prev_hit) * step_dur)) * 0.28

        mel_val = _soft_pluck(mel_freq, t_step, decay=6.0) * 0.42
        kick_val = 0.0
        if step_idx % 2 == 0 and t_step < 0.09:
            k_freq = 115.0 * math.exp(-26.0 * t_step) + 45.0
            kick_val = math.sin(2 * math.pi * k_freq * t_step) * math.exp(-24.0 * t_step) * 0.35

        fade = min(1.0, t / 0.35, max(0.0, (duration_sec - t) / 0.6))
        sample = (mel_val + bass_val + kick_val) * fade * 0.72
        pcm = max(-32767, min(32767, int(sample * 32767)))
        buf.extend(struct.pack("<hh", pcm, pcm))

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))
    return out_wav


def fetch_viral_bgm(cache_dir: Path, out_wav: Path, seed: str, duration_sec: float) -> Path:
    """Download & cache a real viral Kevin MacLeod track (Monkeys Spinning Monkeys / Fluffing A Duck / etc.)."""
    bgm_cache = cache_dir / "bgm"
    bgm_cache.mkdir(parents=True, exist_ok=True)

    tracks = list(VIRAL_BGM_TRACKS)
    idx = int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(tracks)
    ordered = tracks[idx:] + tracks[:idx]

    headers = {"User-Agent": "ShortflowStudio/1.0"}
    for name, url in ordered:
        cached_mp3 = bgm_cache / f"{name}.mp3"
        try:
            if not (cached_mp3.exists() and cached_mp3.stat().st_size > 100_000):
                dl = httpx.get(url, headers=headers, follow_redirects=True, timeout=25.0)
                if dl.status_code == 200 and len(dl.content) > 100_000:
                    cached_mp3.write_bytes(dl.content)
            if cached_mp3.exists() and cached_mp3.stat().st_size > 100_000:
                # Start around 2-6s into track where melody kicks in immediately, loop/trim cleanly
                fade_out_start = max(1.0, duration_sec - 0.8)
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-stream_loop",
                        "-1",
                        "-ss",
                        "2.5",
                        "-i",
                        str(cached_mp3),
                        "-t",
                        f"{duration_sec:.2f}",
                        "-af",
                        f"afade=t=in:st=0:d=0.35,afade=t=out:st={fade_out_start:.2f}:d=0.75,aresample=44100",
                        "-ac",
                        "2",
                        str(out_wav),
                    ],
                    check=True,
                )
                return out_wav
        except Exception as exc:
            logger.warning("Failed fetching viral BGM %s (%s)", name, exc)

    return generate_upbeat_bgm(out_wav, duration_sec=duration_sec)


def generate_whoosh_sfx(out_wav: Path, sample_rate: int = 44100) -> Path:
    """Create a crisp 0.28s air-rush transition whoosh SFX using swept bandpass noise."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_noise = out_wav.with_name("_raw_whoosh_noise.wav")
    dur = 0.28
    n_frames = int(dur * sample_rate)
    rng = random.Random(42)
    buf = bytearray()
    for i in range(n_frames):
        t = i / sample_rate
        # Smooth Gaussian bell envelope peaking at 0.13s
        env = math.exp(-((t - 0.13) / 0.065) ** 2)
        white = rng.uniform(-1.0, 1.0)
        pcm = max(-32767, min(32767, int(white * env * 0.65 * 32767)))
        buf.extend(struct.pack("<hh", pcm, pcm))

    with wave.open(str(raw_noise), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(raw_noise),
            "-af",
            "lowpass=f=2400,highpass=f=280,volume=1.4",
            str(out_wav),
        ],
        check=True,
    )
    raw_noise.unlink(missing_ok=True)
    return out_wav


def generate_rank_pop_sfx(out_wav: Path, sample_rate: int = 44100) -> Path:
    """Create a crisp 0.20s CapCut-style bubble pop + bright ding chime."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    dur = 0.20
    n_frames = int(dur * sample_rate)
    buf = bytearray()
    for i in range(n_frames):
        t = i / sample_rate
        # Bubble pop chirp (400Hz -> 1300Hz quickly) + bright bell harmonic
        pop_freq = 420.0 + 950.0 * min(1.0, t / 0.045)
        pop = math.sin(2 * math.pi * pop_freq * t) * math.exp(-28.0 * t) * 0.55
        ding_t = max(0.0, t - 0.035)
        ding = (
            math.sin(2 * math.pi * 1174.66 * ding_t) * 0.40
            + math.sin(2 * math.pi * 1760.00 * ding_t) * 0.22
        ) * math.exp(-15.0 * ding_t) * (1.0 if t >= 0.035 else 0.0)
        val = (pop + ding) * min(1.0, t / 0.005)
        pcm = max(-32767, min(32767, int(val * 32767)))
        buf.extend(struct.pack("<hh", pcm, pcm))

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))
    return out_wav


def generate_boom_sfx(out_wav: Path, sample_rate: int = 44100) -> Path:
    """Create a punchy 0.65s bass drop / vine-boom impact + bright #1 chime."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    dur = 0.65
    n_frames = int(dur * sample_rate)
    buf = bytearray()
    for i in range(n_frames):
        t = i / sample_rate
        # Sub-bass pitch drop 145Hz -> 44Hz
        freq = 44.0 + 101.0 * math.exp(-14.0 * t)
        sub = math.sin(2 * math.pi * freq * t) * math.exp(-4.8 * t) * 0.72
        # Transient punch click + #1 crown shimmer
        punch = math.sin(2 * math.pi * 240.0 * t) * math.exp(-38.0 * t) * 0.35
        chime = math.sin(2 * math.pi * 1567.98 * t) * math.exp(-8.5 * t) * 0.24
        val = (sub + punch + chime) * min(1.0, t / 0.006)
        pcm = max(-32767, min(32767, int(val * 32767)))
        buf.extend(struct.pack("<hh", pcm, pcm))

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))
    return out_wav
