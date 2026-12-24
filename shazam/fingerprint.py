"""Landmark (peak-pair) audio fingerprinting, Shazam-style.

1. Decode any audio/video file to 8 kHz mono with ffmpeg.
2. Compute a log-magnitude spectrogram.
3. Keep local maxima ("peaks") of the spectrogram: they survive noise,
   compression and phone recording much better than the raw signal.
4. Pair each peak (anchor) with a few later peaks: hash = (f1, f2, dt).
   Each hash is stored with the anchor's time in the episode.
"""
import subprocess

import numpy as np
from scipy.ndimage import maximum_filter
from scipy.signal import stft

SR = 8000            # sample rate after decoding (speech fits in 0-4 kHz)
N_FFT = 1024         # 128 ms window
HOP = 256            # 32 ms between frames -> timestamp resolution
FRAME_MS = HOP * 1000.0 / SR

PEAK_NEIGHBORHOOD = (15, 9)   # (freq bins, frames) area a peak must dominate
PEAKS_PER_SECOND = 30         # density cap after picking
FAN_OUT = 10                  # pairs per anchor
DT_MIN, DT_MAX = 1, 63        # target zone in frames (32 ms .. 2 s)
DF_MAX = 160                  # max frequency jump in bins (~625 Hz)
F_MIN_BIN = 4                 # ignore < ~30 Hz (rumble)


def load_audio(path, start_s=None, duration_s=None):
    """Decode any file ffmpeg understands (mp3, m4a, mp4, webm, wav...) to float32 mono 8 kHz."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start_s is not None:
        cmd += ["-ss", str(start_s)]
    cmd += ["-i", str(path)]
    if duration_s is not None:
        cmd += ["-t", str(duration_s)]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def load_audio_tempo(path, tempo=1.0):
    """Like load_audio, optionally changing playback speed without changing pitch (atempo)."""
    if abs(tempo - 1.0) < 1e-3:
        return load_audio(path)
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "1",
           "-af", f"atempo={tempo}", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, check=True, capture_output=True).stdout, dtype=np.float32)


def spectrogram(samples):
    _, _, z = stft(samples, fs=SR, nperseg=N_FFT, noverlap=N_FFT - HOP,
                   boundary=None, padded=False)
    mag = np.abs(z)
    return 20 * np.log10(mag + 1e-6)   # shape (freq_bins, frames)


def find_peaks(spec):
    """Return arrays (frame_idx, freq_idx) of spectral peaks, sorted by time."""
    local_max = maximum_filter(spec, size=PEAK_NEIGHBORHOOD, mode="constant", cval=-200) == spec
    # Ignore silent parts: a peak must stand out from the median level of its frame.
    frame_median = np.median(spec, axis=0, keepdims=True)
    loud = spec > frame_median + 10
    mask = local_max & loud
    mask[:F_MIN_BIN, :] = False
    freqs, frames = np.nonzero(mask)
    if len(frames) == 0:
        return np.array([], int), np.array([], int)
    strengths = spec[freqs, frames]

    # Density cap per 1-second block so loud passages don't dominate.
    frames_per_sec = int(round(1000 / FRAME_MS))
    block = frames // frames_per_sec
    keep = np.zeros(len(frames), dtype=bool)
    order = np.lexsort((-strengths, block))
    b_sorted = block[order]
    starts = np.searchsorted(b_sorted, np.unique(b_sorted))
    for s, e in zip(starts, list(starts[1:]) + [len(order)]):
        keep[order[s:min(e, s + PEAKS_PER_SECOND)]] = True
    frames, freqs = frames[keep], freqs[keep]
    o = np.lexsort((freqs, frames))
    return frames[o], freqs[o]


def hashes_from_peaks(frames, freqs):
    """Yield (hash, anchor_frame) pairs. hash = f1(10 bits) | f2(10 bits) | dt(7 bits)."""
    n = len(frames)
    out_h, out_t = [], []
    for i in range(n):
        t1, f1 = frames[i], freqs[i]
        count = 0
        j = i + 1
        while j < n and count < FAN_OUT:
            dt = frames[j] - t1
            if dt > DT_MAX:
                break
            if dt >= DT_MIN and abs(int(freqs[j]) - int(f1)) <= DF_MAX:
                h = (int(f1) & 0x3FF) << 17 | (int(freqs[j]) & 0x3FF) << 7 | (int(dt) & 0x7F)
                out_h.append(h)
                out_t.append(t1)
                count += 1
            j += 1
    return np.array(out_h, dtype=np.int64), np.array(out_t, dtype=np.int64)


def fingerprint_samples(samples):
    """Return (hashes, offsets_ms) for a mono 8 kHz signal."""
    if len(samples) < N_FFT:
        return np.array([], np.int64), np.array([], np.int64)
    spec = spectrogram(samples)
    frames, freqs = find_peaks(spec)
    h, t = hashes_from_peaks(frames, freqs)
    return h, np.round(t * FRAME_MS).astype(np.int64)


def fingerprint_file(path, start_s=None, duration_s=None):
    samples = load_audio(path, start_s, duration_s)
    h, t = fingerprint_samples(samples)
    return h, t, len(samples) / SR
