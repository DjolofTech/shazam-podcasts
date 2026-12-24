"""Read a podcast RSS feed and download episode audio (the public enclosure files)."""
import email.utils
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
UA = {"User-Agent": "shazam-podcasts-prototype/0.1"}


def _get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout)


def _duration(text):
    if not text:
        return None
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def parse_feed(url):
    """Return (podcast_title, language, [episode dicts]) newest first."""
    with _get(url) as r:
        root = ET.fromstring(r.read())
    ch = root.find("channel")
    title = (ch.findtext("title") or url).strip()
    lang = (ch.findtext("language") or "").strip()[:5] or None
    eps = []
    for it in ch.findall("item"):
        enc = it.find("enclosure")
        if enc is None or not enc.get("url"):
            continue
        pub = it.findtext("pubDate")
        try:
            pub_dt = email.utils.parsedate_to_datetime(pub) if pub else None
        except (TypeError, ValueError):
            pub_dt = None
        eps.append({
            "titre": (it.findtext("title") or "").strip(),
            "guid": (it.findtext("guid") or enc.get("url")).strip(),
            "url_audio": enc.get("url"),
            "url_page": (it.findtext("link") or "").strip() or None,
            "date_pub": pub_dt,
            "duree_s": _duration(it.findtext(ITUNES + "duration")),
        })
    return title, lang, eps


def download(url, dest_dir=None):
    dest_dir = Path(dest_dir or tempfile.mkdtemp(prefix="ep_"))
    dest = dest_dir / "episode.audio"
    with _get(url, timeout=300) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    return dest
