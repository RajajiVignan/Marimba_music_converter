#!/usr/bin/env python3
"""
PyDroid 3 friendly marimba converter.

Converts an input music file into a marimba-themed WAV output.
Supports WAV directly and MP3 via ffmpeg (if available).
"""

import argparse
import math
import os
import random
import re
import struct
import subprocess
import tempfile
import wave


# -----------------------------
# Import / music configuration
# -----------------------------
SAMPLE_RATE = 44100
MASTER_GAIN = 0.72
MARIMBA_LOW_MIDI = 48   # C3
MARIMBA_HIGH_MIDI = 96  # C7
NOTE_RE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d)$")
DEFAULT_INPUT_DIR = "input"
SUPPORTED_EXTS = (".wav", ".mp3")


def midi_to_freq(midi_note):
    return 440.0 * (2.0 ** ((midi_note - 69) / 12.0))


def clamp_to_marimba_range(midi_note):
    """Move note by octaves into marimba range."""
    while midi_note < MARIMBA_LOW_MIDI:
        midi_note += 12
    while midi_note > MARIMBA_HIGH_MIDI:
        midi_note -= 12
    return midi_note


def freq_to_midi(freq):
    if freq <= 0:
        return MARIMBA_LOW_MIDI
    midi = int(round(69 + 12 * math.log(freq / 440.0, 2)))
    return clamp_to_marimba_range(midi)


def resample_linear(samples, src_rate, dst_rate):
    if src_rate == dst_rate or not samples:
        return samples
    out_len = int(len(samples) * float(dst_rate) / float(src_rate))
    out = [0.0] * max(1, out_len)
    scale = float(src_rate) / float(dst_rate)
    for i in range(len(out)):
        pos = i * scale
        left = int(pos)
        right = min(left + 1, len(samples) - 1)
        frac = pos - left
        out[i] = samples[left] * (1.0 - frac) + samples[right] * frac
    return out


def decode_wav_to_mono_f32(path):
    with wave.open(path, "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        src_rate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if sampwidth == 1:
        vals = [(b - 128) / 128.0 for b in raw]
    elif sampwidth == 2:
        count = len(raw) // 2
        ints = struct.unpack("<%dh" % count, raw)
        vals = [x / 32768.0 for x in ints]
    elif sampwidth == 4:
        count = len(raw) // 4
        ints = struct.unpack("<%di" % count, raw)
        vals = [x / 2147483648.0 for x in ints]
    else:
        raise ValueError("Unsupported WAV sample width: %d bytes" % sampwidth)

    if channels > 1:
        mono = []
        for i in range(0, len(vals), channels):
            mono.append(sum(vals[i:i + channels]) / float(channels))
        vals = mono

    vals = resample_linear(vals, src_rate, SAMPLE_RATE)
    return vals


def decode_input_audio(source_path):
    ext = os.path.splitext(source_path)[1].lower()
    if ext == ".wav":
        return decode_wav_to_mono_f32(source_path)
    if ext == ".mp3":
        fd, temp_wav = tempfile.mkstemp(prefix="marimba_src_", suffix=".wav")
        os.close(fd)
        try:
            cmd = [
                "ffmpeg", "-y", "-i", source_path, "-ac", "1", "-ar", str(SAMPLE_RATE), temp_wav
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(
                    "MP3 conversion failed. Install ffmpeg in PyDroid 3 or provide WAV.\n%s"
                    % (proc.stderr[-600:] if proc.stderr else "ffmpeg error")
                )
            return decode_wav_to_mono_f32(temp_wav)
        finally:
            if os.path.exists(temp_wav):
                os.remove(temp_wav)
    raise ValueError("Unsupported input type: %s" % ext)


def find_default_source():
    if not os.path.isdir(DEFAULT_INPUT_DIR):
        return None
    candidates = []
    for name in sorted(os.listdir(DEFAULT_INPUT_DIR)):
        if name.lower().endswith(SUPPORTED_EXTS):
            candidates.append(os.path.join(DEFAULT_INPUT_DIR, name))
    return candidates[0] if candidates else None


def frame_rms(samples, start, size):
    if start >= len(samples):
        return 0.0
    end = min(start + size, len(samples))
    if end <= start:
        return 0.0
    acc = 0.0
    for i in range(start, end):
        s = samples[i]
        acc += s * s
    return math.sqrt(acc / float(end - start))


def detect_pitch_autocorr(frame, sample_rate, min_hz=120.0, max_hz=1800.0):
    n = len(frame)
    if n < 64:
        return 0.0
    min_lag = max(2, int(sample_rate / max_hz))
    max_lag = min(n - 1, int(sample_rate / min_hz))
    if max_lag <= min_lag:
        return 0.0

    # Remove DC before autocorrelation.
    mean = sum(frame) / float(n)
    centered = [x - mean for x in frame]
    energy = sum(x * x for x in centered)
    if energy < 1e-6:
        return 0.0

    best_lag = 0
    best_corr = 0.0
    for lag in range(min_lag, max_lag + 1):
        corr = 0.0
        for i in range(n - lag):
            corr += centered[i] * centered[i + lag]
        if corr > best_corr:
            best_corr = corr
            best_lag = lag
    if best_lag == 0:
        return 0.0

    normalized = best_corr / energy
    if normalized < 0.18:
        return 0.0
    return float(sample_rate) / float(best_lag)


def extract_note_events(samples):
    frame = 2048
    hop = 512
    if len(samples) < frame:
        return []

    rms_values = []
    for start in range(0, len(samples) - frame, hop):
        rms_values.append(frame_rms(samples, start, frame))
    if not rms_values:
        return []

    avg_rms = sum(rms_values) / float(len(rms_values))
    threshold = max(0.01, avg_rms * 0.65)

    events = []
    active = None
    start_idx = 0
    last_idx = 0
    last_rms = 0.0

    idx = 0
    for start in range(0, len(samples) - frame, hop):
        current_rms = rms_values[idx]
        is_voiced = current_rms >= threshold
        if is_voiced:
            seg = samples[start:start + frame]
            f0 = detect_pitch_autocorr(seg, SAMPLE_RATE)
            if f0 > 0:
                midi = freq_to_midi(f0)
                if active is None:
                    active = midi
                    start_idx = start
                    last_idx = start
                else:
                    if abs(midi - active) >= 2:
                        dur = (last_idx - start_idx + frame) / float(SAMPLE_RATE)
                        if dur >= 0.08:
                            velocity = min(1.0, max(0.2, last_rms / 0.25))
                            events.append((active, start_idx / float(SAMPLE_RATE), dur, velocity))
                        active = midi
                        start_idx = start
                    last_idx = start
                    last_rms = current_rms
        else:
            if active is not None:
                dur = (last_idx - start_idx + frame) / float(SAMPLE_RATE)
                if dur >= 0.08:
                    velocity = min(1.0, max(0.2, last_rms / 0.25))
                    events.append((active, start_idx / float(SAMPLE_RATE), dur, velocity))
                active = None
        idx += 1

    if active is not None:
        dur = (last_idx - start_idx + frame) / float(SAMPLE_RATE)
        if dur >= 0.08:
            velocity = min(1.0, max(0.2, last_rms / 0.25))
            events.append((active, start_idx / float(SAMPLE_RATE), dur, velocity))

    if not events:
        # Fallback: build a pulse texture from global pitch estimate.
        center = samples[: min(len(samples), SAMPLE_RATE * 2)]
        f0 = detect_pitch_autocorr(center, SAMPLE_RATE)
        base_midi = freq_to_midi(f0 if f0 > 0 else 220.0)
        t = 0.0
        length = len(samples) / float(SAMPLE_RATE)
        while t < length:
            events.append((base_midi, t, 0.22, 0.55))
            t += 0.28
    return events


# -----------------------------
# Synthesis functions
# -----------------------------
def marimba_tone(freq, duration_sec):
    """Create a marimba-like percussive tone using decaying harmonics."""
    n = max(1, int(duration_sec * SAMPLE_RATE))
    out = [0.0] * n

    partials = [
        (1.00, 1.00, 7.0),
        (2.76, 0.35, 8.5),
        (5.40, 0.20, 10.5),
        (8.93, 0.13, 12.0),
    ]

    attack_samples = max(1, int(0.004 * SAMPLE_RATE))
    for i in range(n):
        t = i / float(SAMPLE_RATE)
        sample = 0.0
        for ratio, amp, decay in partials:
            sample += amp * math.sin(2.0 * math.pi * (freq * ratio) * t) * math.exp(-decay * t)
        if i < attack_samples:
            sample *= (i / float(attack_samples))
        # Small deterministic "mallet click" component for realism.
        click = 0.04 * (1.0 - min(1.0, t / 0.01)) * math.sin(2.0 * math.pi * 3000.0 * t)
        out[i] = sample + click
    return out


def mix_into(buffer_data, tone_data, start_idx, gain):
    for i, value in enumerate(tone_data):
        idx = start_idx + i
        if idx >= len(buffer_data):
            break
        buffer_data[idx] += value * gain


def build_original_counter_voice(base_events, rng):
    """
    Build an original pulse line inspired by post-minimal texture:
    repeated cells + shifting offsets, but not copied from any source.
    """
    if not base_events:
        return []
    source_pitches = [midi for midi, _, _, _ in base_events]
    base = min(source_pitches)

    cell = [0, 7, 12, 5, 10, 14]
    events = []
    shift = rng.randrange(len(cell))
    total_notes = max(16, min(256, len(base_events) * 2))
    t = 0.0
    for i in range(total_notes):
        interval = cell[(i + shift) % len(cell)]
        if i % 5 == 0:
            shift = (shift + 1) % len(cell)
        pitch = clamp_to_marimba_range(base + interval + rng.choice([0, 0, 12, -12]))
        duration = rng.choice([0.16, 0.24, 0.32, 0.40])
        velocity = rng.choice([0.30, 0.35, 0.42, 0.48])
        events.append((pitch, t, duration, velocity))
        t += duration
    return events


def render_piece(detected_events, seed):
    rng = random.Random(seed)
    counter_voice = build_original_counter_voice(detected_events, rng)

    last_main = 0.0
    for _, start, dur, _ in detected_events:
        last_main = max(last_main, start + dur)
    last_counter = 0.0
    for _, start, dur, _ in counter_voice:
        last_counter = max(last_counter, start + dur)
    total_sec = max(last_main, last_counter) + 2.0
    buffer_len = int(total_sec * SAMPLE_RATE)
    audio = [0.0] * buffer_len

    for midi_note, start_sec, dur_sec, velocity in detected_events:
        freq = midi_to_freq(midi_note)
        tone = marimba_tone(freq, min(1.6, dur_sec + 0.05))
        start_idx = int(start_sec * SAMPLE_RATE)
        mix_into(audio, tone, start_idx, gain=0.92 * velocity)

    for midi_note, start_sec, dur_sec, velocity in counter_voice:
        freq = midi_to_freq(midi_note)
        tone = marimba_tone(freq, min(1.2, dur_sec + 0.03))
        start_idx = int((start_sec + 0.02) * SAMPLE_RATE)
        mix_into(audio, tone, start_idx, gain=0.70 * velocity)

    # Soft limiter / normalize
    peak = max(1e-9, max(abs(s) for s in audio))
    norm = min(1.0, MASTER_GAIN / peak)
    pcm = bytearray()
    for s in audio:
        x = max(-1.0, min(1.0, s * norm))
        pcm.extend(struct.pack("<h", int(x * 32767)))
    return pcm


def choose_output_path(path_arg):
    if path_arg:
        return path_arg
    preferred = "/storage/emulated/0/Music/marimba_output.wav"
    folder = os.path.dirname(preferred)
    if os.path.isdir(folder):
        return preferred
    return os.path.join(os.getcwd(), "marimba_output.wav")


def save_wav(output_path, pcm_data):
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with wave.open(output_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(pcm_data))


def main():
    parser = argparse.ArgumentParser(
        description="Convert a WAV/MP3 input file into a marimba-themed WAV."
    )
    parser.add_argument(
        "--source",
        help="Path to source audio file (.wav or .mp3). Default: first file found in input/",
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducible output")
    parser.add_argument("--output", help="Output WAV path")
    args = parser.parse_args()

    source = args.source or find_default_source()
    if not source:
        raise SystemExit(
            "No input audio found. Put a .wav or .mp3 in input/ or use --source path/to/file"
        )

    samples = decode_input_audio(source)
    detected_events = extract_note_events(samples)
    pcm = render_piece(detected_events, seed=args.seed)
    out_path = choose_output_path(args.output)
    save_wav(out_path, pcm)

    print("Marimba file created:")
    print(out_path)
    print("Source file: %s" % source)
    print("Detected notes/events: %d" % len(detected_events))


if __name__ == "__main__":
    main()
