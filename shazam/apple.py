"""Fill episodes.url_apple with Apple Podcasts links, using Apple's public iTunes API (no key).

1. Find the show on Apple: search by podcast name, keep the result whose feedUrl is our
   RSS feed (or, failing that, whose name matches exactly). Its collectionId is saved
   in podcasts.apple_id so the search is done once per show.
2. List the show's episodes on Apple (lookup, up to 200 most recent episodes) and match
   ours by RSS guid, then by audio file name, then by title.

Apple's API answers about 20 requests a minute; we make 1-2 per podcast.
"""
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request

SEARCH = "https://itunes.apple.com/search"
LOOKUP = "https://itunes.apple.com/lookup"
COUNTRY = "fr"


def _get_json(url, params, timeout=30):
    req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}",
                                 headers={"User-Agent": "shazam-podcasts-prototype/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def norm_text(s):
    """Lowercase, no accents, no punctuation, single spaces: 'Épisode #12 : L’IA' -> 'episode 12 l ia'."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))      # drop accents
    s = "".join(ch if ch.isalnum() else " " for ch in s.lower())       # ’ – ! # ... -> space
    return " ".join(s.encode("ascii", "ignore").decode().split())


def norm_feed(url):
    """Compare feed URLs loosely: no scheme, no 'www.', no trailing slash."""
    u = (url or "").strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    return u.rstrip("/")


def audio_name(url):
    """File name of an audio URL, ignoring query strings and tracking redirects."""
    path = urllib.parse.urlparse(url or "").path
    return path.rsplit("/", 1)[-1].lower() if path else ""


def pick_show(results, feed_url, name):
    shows = [r for r in results if r.get("kind") == "podcast" or r.get("wrapperType") == "track"]
    want = norm_feed(feed_url)
    for r in shows:
        if want and norm_feed(r.get("feedUrl")) == want:
            return r
    for r in shows:
        if norm_text(r.get("collectionName")) == norm_text(name):
            return r
    return None


def find_show(feed_url, name):
    data = _get_json(SEARCH, {"media": "podcast", "entity": "podcast", "term": name,
                              "country": COUNTRY, "limit": 25})
    return pick_show(data.get("results", []), feed_url, name)


def show_episodes(apple_id):
    data = _get_json(LOOKUP, {"id": apple_id, "entity": "podcastEpisode", "limit": 200,
                              "country": COUNTRY})
    return [r for r in data.get("results", []) if r.get("wrapperType") == "podcastEpisode"
            or r.get("kind") == "podcast-episode"]


def match_episodes(ours, apple_eps):
    """ours: [(episode_id, guid, title, url_audio)]. Returns {episode_id: apple trackViewUrl}."""
    by_guid, by_file, by_title = {}, {}, {}
    for a in apple_eps:
        url = a.get("trackViewUrl")
        if not url:
            continue
        if a.get("episodeGuid"):
            by_guid.setdefault(a["episodeGuid"].strip(), url)
        if audio_name(a.get("episodeUrl")):
            by_file.setdefault(audio_name(a["episodeUrl"]), url)
        if a.get("trackName"):
            by_title.setdefault(norm_text(a["trackName"]), url)
    out = {}
    for ep_id, guid, title, url_audio in ours:
        url = (by_guid.get((guid or "").strip())
               or (by_file.get(audio_name(url_audio)) if audio_name(url_audio) else None)
               or by_title.get(norm_text(title)))
        if url:
            out[ep_id] = url
    return out


def fill_podcast(conn, podcast_id, verbose=True):
    """Look up one podcast on Apple and fill url_apple for its episodes. Returns (matched, missing)."""
    nom, feed, apple_id = conn.execute(
        "SELECT nom, flux_rss, apple_id FROM podcasts WHERE id=%s", (podcast_id,)).fetchone()
    if not apple_id:
        show = find_show(feed, nom)
        if not show:
            if verbose:
                print(f"  Apple Podcasts: '{nom}' not found")
            return 0, None
        apple_id = show["collectionId"]
        conn.execute("UPDATE podcasts SET apple_id=%s WHERE id=%s", (apple_id, podcast_id))
        conn.commit()
        time.sleep(1)                       # be gentle with Apple's rate limit
    ours = conn.execute(
        "SELECT id, guid, titre, url_audio FROM episodes WHERE podcast_id=%s AND url_apple IS NULL",
        (podcast_id,)).fetchall()
    if not ours:
        return 0, 0
    found = match_episodes(ours, show_episodes(apple_id))
    for ep_id, url in found.items():
        conn.execute("UPDATE episodes SET url_apple=%s WHERE id=%s", (url, ep_id))
    conn.commit()
    if verbose:
        print(f"  Apple Podcasts: {nom}: {len(found)}/{len(ours)} episodes linked")
    return len(found), len(ours) - len(found)


def fill_all(conn):
    ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT p.id FROM podcasts p JOIN episodes e ON e.podcast_id = p.id "
        "WHERE e.url_apple IS NULL AND p.flux_rss IS NOT NULL ORDER BY p.id").fetchall()]
    total = 0
    for pid in ids:
        try:
            total += fill_podcast(conn, pid)[0]
        except Exception as e:              # network error, rate limit...: try the next show
            print(f"  Apple Podcasts lookup failed for podcast {pid}: {e}")
        time.sleep(1)
    return total
