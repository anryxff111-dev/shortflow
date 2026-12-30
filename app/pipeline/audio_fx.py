from __future__ import annotations

import math
import struct
import wave
from pathlib import Path


def _soft_pluck(freq: float, t: float, decay: float = 5.5) -> float:
    if t < 0.0:
        return 0.0
    env = math.exp(-decay * t) * min(1.0, t / 0.012)
    # Warm marimba-like timbre: fundamental + soft 2nd harmonic
    return env * (0.78 * math.sin(2 * math.pi * freq * t) + 0.22 * math.sin(2 * math.pi * (freq * 2.0) * t))


def _soft_bass(freq: float, t: float) -> float:
    if t < 0.0:
        return 0.0
    env = math.exp(-3.2 * t) * min(1.0, t / 0.015)
    return env * math.sin(2 * math.pi * freq * t)


def generate_upbeat_bgm(out_wav: Path, duration_sec: float = 45.0, sample_rate: int = 44100) -> Path:
    """Synthesize a clean, cheerful, royalty-free marimba/lo-fi groove WAV."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    bpm = 122.0
    beat_dur = 60.0 / bpm
    step_dur = beat_dur / 2.0  # eighth-note steps

    # Playful major-pop progression: C -> G -> Am -> F (frequencies in Hz)
    chords = [
        (130.81, [523.25, 659.25, 783.99, 1046.50, 783.99, 659.25, 523.25, 659.25]),  # C
        (98.00, [392.00, 493.88, 587.33, 783.99, 587.33, 493.88, 392.00, 587.33]),   # G
        (110.00, [440.00, 523.25, 659.25, 880.00, 659.25, 523.25, 440.00, 523.25]),  # Am
        (87.31, [349.23, 440.00, 523.25, 698.46, 523.25, 440.00, 349.23, 523.25]),   # F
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

        # Soft bass hits on beats 0, 3, 4
        bass_step = step_idx % 8
        bass_val = 0.0
        if bass_step in (0, 3, 4):
            bass_val = _soft_bass(bass_freq, t_step) * 0.40
        else:
            # Ring slightly from step 0/4
            prev_hit = 0 if bass_step < 3 else (3 if bass_step == 3 else 4)
            bass_val = _soft_bass(bass_freq, t - ((step_idx - bass_step + prev_hit) * step_dur)) * 0.28

        # Marimba arpeggio melody
        mel_val = _soft_pluck(mel_freq, t_step, decay=6.0) * 0.42

        # Soft kick thump on quarter beats (step_idx % 2 == 0)
        kick_val = 0.0
        if step_idx % 2 == 0 and t_step < 0.09:
            k_freq = 115.0 * math.exp(-26.0 * t_step) + 45.0
            kick_val = math.sin(2 * math.pi * k_freq * t_step) * math.exp(-24.0 * t_step) * 0.35

        # Gentle fade-in / fade-out
        fade = min(1.0, t / 0.4, max(0.0, (duration_sec - t) / 0.6))
        sample = (mel_val + bass_val + kick_val) * fade * 0.72
        pcm = max(-32767, min(32767, int(sample * 32767)))
        buf.extend(struct.pack("<hh", pcm, pcm))

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))
    return out_wav


def generate_rank_pop_sfx(out_wav: Path, sample_rate: int = 44100) -> Path:
    """Create a crisp 0.22s two-tone chime pop for each rank reveal (#5 -> #1)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    dur = 0.22
    n_frames = int(dur * sample_rate)
    buf = bytearray()
    for i in range(n_frames):
        t = i / sample_rate
        # Quick upward pitch chirp + bright chime
        p1 = math.sin(2 * math.pi * 660.0 * t) * math.exp(-18.0 * t) * 0.45
        p2 = math.sin(2 * math.pi * 987.77 * max(0.0, t - 0.045)) * math.exp(-15.0 * max(0.0, t - 0.045)) * (0.55 if t >= 0.045 else 0.0)
        val = (p1 + p2) * min(1.0, t / 0.006)
        pcm = max(-32767, min(32767, int(val * 32767)))
        buf.extend(struct.pack("<hh", pcm, pcm))

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(buf))
    return out_wav
