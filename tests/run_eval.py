"""Cut test clips from episodes, degrade them like social-media clips, and measure matching.

  python tests/run_eval.py AUDIO_DIR [--per-episode 1]

Needs the episodes listed in AUDIO_DIR/manifest.json, with the ones marked "ingest"
already loaded into the database (guid = file name).
"""
import argparse
import json
import random
import statistics
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shazam import db  # noqa: E402
from shazam.matcher import match_file  # noqa: E402
from make_test_audio import jingle  # noqa: E402

SR = 16000


def decode(path, start, dur):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-i", str(path), "-t", str(dur),
                          "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def pink(n, rng):
    w = np.random.default_rng(rng.randint(0, 2**31)).standard_normal(n)
    f = np.fft.rfft(w)
    f /= np.sqrt(np.arange(1, len(f) + 1))
    p = np.fft.irfft(f, n)
    return (p / p.std()).astype(np.float32)


def at_snr(signal, noise, snr_db):
    ps = np.mean(signal ** 2) + 1e-12
    pn = np.mean(noise ** 2) + 1e-12
    return signal + noise * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))


def encode(samples, out, filters=None, bitrate="64k"):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-"]
    if filters:
        cmd += ["-af", filters]
    cmd += ["-ar", "44100", "-c:a", "aac", "-b:a", bitrate, str(out)]
    subprocess.run(cmd, input=np.clip(samples, -1, 1).astype(np.float32).tobytes(), check=True)


def make_variant(x, kind, rng, out):
    if kind == "clean (AAC re-encode)":
        encode(x, out, bitrate="96k")
    elif kind == "phone (band-limited, echo, noise 15 dB)":
        y = at_snr(x, pink(len(x), rng), 15)
        encode(y, out, "highpass=f=300,lowpass=f=3400,aecho=0.8:0.6:35:0.3,acompressor", "48k")
    elif kind == "background music (-6 dB) + AAC":
        m = jingle(rng.randint(100, 10_000), seconds=len(x) / SR + 1)[:len(x)]
        encode(at_snr(x, m, 6), out, bitrate="64k")
    elif kind == "heavy noise (0 dB) + AAC":
        encode(at_snr(x, pink(len(x), rng), 0), out, bitrate="64k")
    elif kind == "sped up 5% (atempo 1.05)":
        encode(x, out, "atempo=1.05", "64k")
    else:
        raise ValueError(kind)


POSITIVE_KINDS = ["clean (AAC re-encode)", "phone (band-limited, echo, noise 15 dB)",
                  "background music (-6 dB) + AAC", "heavy noise (0 dB) + AAC", "sped up 5% (atempo 1.05)"]
NEGATIVE_KINDS = ["clean (AAC re-encode)", "phone (band-limited, echo, noise 15 dB)"]
DURATIONS = [10, 20, 30]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio_dir")
    ap.add_argument("--per-episode", type=int, default=1)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    adir = Path(a.audio_dir)
    manifest = json.loads((adir / "manifest.json").read_text())
    rng = random.Random(7)
    conn = db.connect()
    guid2ep = dict(conn.execute("SELECT guid, id FROM episodes").fetchall())
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for e in manifest:
            path = adir / e["file"]
            kinds = POSITIVE_KINDS if e["ingest"] else NEGATIVE_KINDS
            reps = a.per_episode if e["ingest"] else 3 * a.per_episode
            for _ in range(reps):
                for dur in DURATIONS:
                    start = round(rng.uniform(12, e["seconds"] - dur - 1), 2)   # after the intro jingle
                    x = decode(path, start, dur)
                    for kind in kinds:
                        clip = Path(tmp) / "clip.m4a"
                        make_variant(x, kind, rng, clip)
                        r = match_file(conn, clip)
                        rows.append({"file": e["file"], "in_db": e["ingest"], "kind": kind, "dur": dur,
                                     "true_start": start, "expected": guid2ep.get(e["file"]) if e["ingest"] else None,
                                     "found": r["found"], "got": r.get("episode_id"), "got_start": r.get("start_seconds"),
                                     "score": r.get("score", 0), "second": r.get("second_score", 0),
                                     "ms": r["time_ms"], "cov": r.get("coverage", 0), "speed": r.get("clip_speed")})
            print("done", e["file"], file=sys.stderr)
        # intro-jingle-only clips: the same jingle opens every episode of a show
        for e in manifest:
            if e["ingest"] and e["file"].endswith("_e0.mp3"):
                x = decode(adir / e["file"], 0, 8)
                clip = Path(tmp) / "clip.m4a"
                make_variant(x, "clean (AAC re-encode)", rng, clip)
                r = match_file(conn, clip)
                rows.append({"file": e["file"], "in_db": True, "kind": "intro jingle only (shared by episodes)",
                             "dur": 8, "true_start": 0, "expected": None, "found": r["found"],
                             "got": r.get("episode_id"), "got_start": r.get("start_seconds"),
                             "score": r.get("score", 0), "second": r.get("second_score", 0),
                             "ms": r["time_ms"], "cov": r.get("coverage", 0), "speed": r.get("clip_speed")})
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1))
    report(rows)


def report(rows):
    print("\n=== Clips from episodes IN the database ===")
    print(f"{'variant':45s} {'dur':>4s} {'n':>3s} {'correct':>8s} {'wrong':>6s} {'none':>5s} {'time ok':>8s}")
    grp = defaultdict(list)
    for r in rows:
        if r["in_db"] and r["expected"] is not None:
            grp[(r["kind"], r["dur"])].append(r)
    for (kind, dur), rs in sorted(grp.items(), key=lambda kv: (POSITIVE_KINDS.index(kv[0][0]), kv[0][1])):
        ok = [r for r in rs if r["found"] and r["got"] == r["expected"]]
        wrong = [r for r in rs if r["found"] and r["got"] != r["expected"]]
        none = [r for r in rs if not r["found"]]
        t_ok = [r for r in ok if abs(r["got_start"] - r["true_start"]) <= 1.0]
        print(f"{kind:45s} {dur:>4d} {len(rs):>3d} {len(ok):>8d} {len(wrong):>6d} {len(none):>5d} {len(t_ok):>5d}/{len(ok)}")
    print("\n=== Clips from episodes NOT in the database (should say no match) ===")
    neg = [r for r in rows if not r["in_db"]]
    by = defaultdict(list)
    for r in neg:
        by[(r["file"], r["kind"])].append(r)
    for (f, kind), rs in sorted(by.items()):
        fp = [r for r in rs if r["found"]]
        print(f"{f:20s} {kind:45s} n={len(rs):3d} false matches={len(fp)}  max score={max(r['score'] for r in rs)} max coverage={max(r['cov'] for r in rs)}")
    jing = [r for r in rows if r["kind"].startswith("intro jingle")]
    if jing:
        print("\n=== Intro jingle only (same in every episode of a show) ===")
        for r in jing:
            print(f"{r['file']:20s} found={r['found']} got_episode={r['got']} score={r['score']} second={r['second']} coverage={r['cov']}")
    ms = [r["ms"] for r in rows]
    print(f"\nMatch time per clip: median {statistics.median(ms):.0f} ms, max {max(ms)} ms "
          f"(p90 {sorted(ms)[int(len(ms)*0.9)]} ms)")
    pos = [r for r in rows if r["in_db"] and r["expected"] is not None]
    okc = [r["cov"] for r in pos if r["found"] and r["got"] == r["expected"]]
    print("Coverage of correct matches: min", min(okc, default=0), "| median", statistics.median(okc) if okc else 0)
    print("Score of correct matches: min", min((r["score"] for r in pos if r["found"] and r["got"] == r["expected"]), default=0),
          "| best non-match score among negatives:", max((r["score"] for r in neg), default=0))


if __name__ == "__main__":
    main()
