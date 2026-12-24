"""Find which episode a clip comes from, and where in the episode it starts.

For every clip hash found in the database we compute
    delta = offset in episode - offset in clip.
If the clip really comes from episode E starting at time T, many hashes agree on
(E, delta = T). Random coincidences spread over many deltas.

A match is accepted only if:
  * enough hashes agree (MIN_ALIGNED),
  * the agreeing hashes are spread over most of the clip (MIN_COVERAGE): a sentence or a
    jingle repeated in several episodes covers only a few seconds of the clip,
  * it clearly beats the best *other* episode (MIN_RATIO).
If nothing is found, the clip is retried at a few playback speeds (social clips are
often sped up a little).
"""
import time

import numpy as np

from . import db
from .fingerprint import fingerprint_samples, load_audio_tempo, SR

MIN_ALIGNED = 12
MIN_COVERAGE = 0.5
MIN_RATIO = 2.0
BIN_MS = 64                     # tolerance when grouping offset differences
TEMPO_RETRIES = [0.952, 1.05, 0.971, 1.03, 0.909, 1.1, 0.8, 1.25]   # undo +5%, -5%, +3%, ...


def rank(q_hash, q_off, clip_s, db_hash, db_ep, db_off, top=5):
    """Return candidates [(episode_id, score, start_ms, coverage)] best first."""
    if len(db_hash) == 0:
        return []
    order = np.argsort(q_hash)
    qh, qo = q_hash[order], q_off[order]
    lo = np.searchsorted(qh, db_hash, "left")
    hi = np.searchsorted(qh, db_hash, "right")
    n = hi - lo                              # occurrences in the clip of each db row's hash
    rows = np.repeat(np.arange(len(db_hash)), n)
    m = np.repeat(lo, n) + (np.arange(len(rows)) - np.repeat(np.cumsum(n) - n, n))
    ep = db_ep[rows]
    clip_off = qo[m]
    dbin = (db_off[rows] - clip_off) // BIN_MS

    keys = ep * 10_000_000 + (dbin + 5_000_000)
    uniq, counts = np.unique(keys, return_counts=True)
    count_of = dict(zip(uniq.tolist(), counts.tolist()))
    best = {}                                 # episode -> (score, key)
    for key, c in count_of.items():
        total = c + count_of.get(key + 1, 0)  # merge with neighbouring bin
        e = key // 10_000_000
        if total > best.get(e, (0, 0))[0]:
            best[e] = (total, key)
    cands = sorted(best.items(), key=lambda kv: -kv[1][0])[:top]

    n_seconds = max(1, int(np.ceil(clip_s)))
    out = []
    for e, (score, key) in cands:
        sel = (keys == key) | (keys == key + 1)
        covered = np.unique(clip_off[sel] // 1000).size
        start_ms = int((key % 10_000_000 - 5_000_000) * BIN_MS)
        out.append((int(e), int(score), start_ms, round(min(1.0, covered / n_seconds), 2)))
    return out


def decide(cands):
    if not cands:
        return None
    e, score, start, cov = cands[0]
    second = max((c[1] for c in cands[1:]), default=0)
    if score >= MIN_ALIGNED and cov >= MIN_COVERAGE and score >= MIN_RATIO * max(second, 1):
        return cands[0]
    return None


def match_samples(conn, samples):
    clip_s = len(samples) / SR
    h, t = fingerprint_samples(samples)
    db_hash, db_ep, db_off = db.lookup_hashes(conn, h)
    return rank(h, t, clip_s, db_hash, db_ep, db_off), len(h)


def match_file(conn, path, try_tempos=True):
    t0 = time.perf_counter()
    samples = load_audio_tempo(path, 1.0)
    clip_s = len(samples) / SR
    cands, n_hashes = match_samples(conn, samples)
    winner, tempo = decide(cands), 1.0
    first = cands
    if winner is None and try_tempos and clip_s >= 5:
        for f in TEMPO_RETRIES:
            c2, _ = match_samples(conn, load_audio_tempo(path, f))
            if decide(c2):
                winner, tempo, cands = decide(c2), f, c2
                break
    total_ms = round((time.perf_counter() - t0) * 1000)

    shown = cands if winner else first
    result = {
        "found": winner is not None,
        "clip_seconds": round(clip_s, 1),
        "clip_hashes": int(n_hashes),
        "time_ms": total_ms,
        "score": shown[0][1] if shown else 0,
        "coverage": shown[0][3] if shown else 0,
        "second_score": max((c[1] for c in shown[1:]), default=0),
        "candidates": [{"episode_id": e, "score": s, "start_ms": d, "coverage": c} for e, s, d, c in shown[:3]],
    }
    if winner:
        e, score, start_ms, cov = winner
        info = db.episode_info(conn, e)
        start_s = max(start_ms, 0) / 1000
        s = int(round(start_s))
        result.update(start_seconds=round(start_s, 1),
                      start_hms=f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}",
                      clip_speed=round(1 / tempo, 2), **info)
    return result
