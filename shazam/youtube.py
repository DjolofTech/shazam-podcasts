"""Fill episodes.url_youtube with the YouTube Data API v3 (needs YOUTUBE_API_KEY).

We never download audio from YouTube (against its terms). We only *search* for the
video version of an episode we already fingerprinted from the RSS feed:
query = podcast name + episode title, take the best result whose title is close enough.

Quota: a search costs 100 units; the free quota is 10,000 units/day -> ~100 lookups/day.
For scale, a better route is to map each podcast to its YouTube channel once, then list
that channel's uploads (playlistItems, 1 unit per 50 videos) and match titles locally.
"""
import difflib
import json
import os
import urllib.parse
import urllib.request

API = "https://www.googleapis.com/youtube/v3/search"


def find_youtube_url(podcast, titre, api_key=None, min_similarity=0.6):
    api_key = api_key or os.environ.get("YOUTUBE_API_KEY")
    if not api_key:
        return None
    q = urllib.parse.urlencode({"part": "snippet", "type": "video", "maxResults": 5,
                                "q": f"{podcast} {titre}", "key": api_key})
    with urllib.request.urlopen(f"{API}?{q}", timeout=30) as r:
        items = json.load(r).get("items", [])
    best, best_sim = None, 0.0
    for it in items:
        sim = difflib.SequenceMatcher(None, titre.lower(), it["snippet"]["title"].lower()).ratio()
        if sim > best_sim:
            best, best_sim = it, sim
    if best and best_sim >= min_similarity:
        return f"https://www.youtube.com/watch?v={best['id']['videoId']}"
    return None


def fill_missing(conn, limit=50):
    rows = conn.execute(
        """SELECT e.id, p.nom, e.titre FROM episodes e JOIN podcasts p ON p.id = e.podcast_id
           WHERE e.url_youtube IS NULL AND p.flux_rss IS NOT NULL ORDER BY e.id LIMIT %s""",
        (limit,)).fetchall()
    n = 0
    for ep_id, nom, titre in rows:
        url = find_youtube_url(nom, titre)
        if url:
            conn.execute("UPDATE episodes SET url_youtube=%s WHERE id=%s", (url, ep_id))
            n += 1
    conn.commit()
    return n
