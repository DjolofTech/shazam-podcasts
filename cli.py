"""Command line for the podcast Shazam prototype.

  python cli.py init
  python cli.py ingest-rss <feed_url> [--episodes 3]
  python cli.py ingest-file <audio_file> --podcast "Name" --title "Episode title"
  python cli.py match <clip_file>
  python cli.py apple              # fill Apple Podcasts links (no key needed)
  python cli.py youtube            # fill YouTube links (needs YOUTUBE_API_KEY)
  python cli.py stats
"""
import argparse
import json
import shutil
import sys
import time

from shazam import db, rss
from shazam.fingerprint import fingerprint_file
from shazam.matcher import match_file


def cmd_init(conn, a):
    db.init_db(conn)
    db.ensure_index(conn)
    print("Database ready.")


def cmd_ingest_rss(conn, a):
    title, lang, eps = rss.parse_feed(a.feed)
    pid = db.get_or_create_podcast(conn, title, a.feed, lang)
    print(f"{title} ({lang}) - {len(eps)} episodes in feed, ingesting {a.episodes}")
    done, failed = 0, []
    for ep in eps:
        if done >= a.episodes:
            break
        if db.episode_exists(conn, pid, ep["guid"]):
            print("  already in database:", ep["titre"])
            done += 1
            continue
        t0 = time.time()
        path = None
        try:
            path = rss.download(ep["url_audio"])
            h, t, dur = fingerprint_file(path)
        except Exception as e:          # stalled download, broken file...: skip this episode
            print(f"  !! skipped {ep['titre'][:70]}: {e}")
            failed.append(ep["titre"])
            continue                    # a skipped episode doesn't count toward --episodes
        finally:
            if path is not None:
                shutil.rmtree(path.parent, ignore_errors=True)   # audio is not kept, only hashes
        db.add_episode(conn, pid, ep["titre"], ep["guid"], h, t, dur, url_audio=ep["url_audio"],
                       url_page=ep["url_page"], date_pub=ep["date_pub"])
        done += 1
        print(f"  + {ep['titre'][:70]}  ({dur/60:.0f} min, {len(h):,} hashes, {time.time()-t0:.0f}s)")
    db.ensure_index(conn)
    try:
        from shazam.apple import fill_podcast
        fill_podcast(conn, pid)
    except Exception as e:              # Apple lookup is a bonus: never fail the ingest for it
        print(f"  Apple Podcasts lookup skipped: {e}")
    if failed:
        print(f"  {len(failed)} episode(s) skipped; run the same command again later to retry them.")


def cmd_ingest_file(conn, a):
    pid = db.get_or_create_podcast(conn, a.podcast, None, a.lang)
    t0 = time.time()
    h, t, dur = fingerprint_file(a.file)
    eid = db.add_episode(conn, pid, a.title, a.guid or a.title, h, t, dur, url_page=a.url)
    if not a.no_index:
        db.ensure_index(conn)
    print(f"episode {eid}: {a.title} ({dur/60:.1f} min, {len(h):,} hashes, {time.time()-t0:.1f}s)")


def cmd_match(conn, a):
    r = match_file(conn, a.clip)
    if a.json:
        print(json.dumps(r, default=str, indent=2, ensure_ascii=False))
        return
    if r["found"]:
        print(f"MATCH  {r['podcast']} - {r['titre']}")
        print(f"       clip starts at {r['start_hms']} in the episode")
        print(f"       Apple Podcasts: {r['url_apple'] or '(not found yet)'}")
        print(f"       YouTube: {r['url_youtube'] or '(not filled yet)'}")
        print(f"       audio:   {r['url_audio'] or '-'}")
        if r.get("clip_speed", 1.0) != 1.0:
            print(f"       (clip was played at about {r['clip_speed']}x speed)")
        print(f"       score {r['score']} vs next best {r['second_score']}, coverage {r['coverage']}, {r['time_ms']} ms")
    else:
        print(f"NO MATCH  (best score {r.get('score', 0)}, next {r.get('second_score', 0)}, "
              f"coverage {r.get('coverage', 0)}, {r['time_ms']} ms)")


def cmd_apple(conn, a):
    from shazam.apple import fill_all
    print(f"Linked {fill_all(conn)} episodes to Apple Podcasts.")


def cmd_youtube(conn, a):
    from shazam.youtube import fill_missing
    print(f"Filled {fill_missing(conn, a.limit)} YouTube links.")


def cmd_stats(conn, a):
    q = lambda s: conn.execute(s).fetchone()[0]
    print("podcasts  :", q("SELECT count(*) FROM podcasts"))
    print("episodes  :", q("SELECT count(*) FROM episodes"))
    print("hours     :", round(q("SELECT coalesce(sum(duree_s),0) FROM episodes") / 3600, 2))
    print("hashes    :", f"{q('SELECT count(*) FROM empreintes'):,}")
    print("table size:", q("SELECT pg_size_pretty(pg_total_relation_size('empreintes'))"))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    s = sub.add_parser("ingest-rss"); s.add_argument("feed"); s.add_argument("--episodes", type=int, default=3)
    s = sub.add_parser("ingest-file"); s.add_argument("file"); s.add_argument("--podcast", required=True)
    s.add_argument("--title", required=True); s.add_argument("--guid"); s.add_argument("--url")
    s.add_argument("--lang", default="fr"); s.add_argument("--no-index", action="store_true")
    s = sub.add_parser("match"); s.add_argument("clip"); s.add_argument("--json", action="store_true")
    sub.add_parser("apple")
    s = sub.add_parser("youtube"); s.add_argument("--limit", type=int, default=50)
    sub.add_parser("stats")
    a = p.parse_args()
    with db.connect() as conn:
        {"init": cmd_init, "ingest-rss": cmd_ingest_rss, "ingest-file": cmd_ingest_file,
         "match": cmd_match, "apple": cmd_apple, "youtube": cmd_youtube, "stats": cmd_stats}[a.cmd](conn, a)


if __name__ == "__main__":
    sys.exit(main())
