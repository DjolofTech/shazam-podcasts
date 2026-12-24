"""Read a podcast RSS feed and download episode audio (the public enclosure files)."""
import email.utils
import tempfile
import time
import urllib.error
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


class DownloadError(Exception):
    pass


def download(url, dest_dir=None, attempts=4, read_timeout=30):
    """Download an episode, retrying a stalled or broken transfer.

    Each read waits at most `read_timeout` seconds. On a failure we wait a little and
    try again, resuming where we stopped when the server supports it (HTTP Range),
    otherwise starting over. Raises DownloadError after `attempts` failures.
    """
    dest_dir = Path(dest_dir or tempfile.mkdtemp(prefix="ep_"))
    dest = dest_dir / "episode.audio"
    last_err = None
    for attempt in range(1, attempts + 1):
        have = dest.stat().st_size if dest.exists() else 0
        headers = dict(UA)
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=read_timeout) as r:
                status = getattr(r, "status", 200)
                if have and status == 206:
                    mode = "ab"                      # server resumed
                elif have and status == 416:
                    return dest                      # nothing left to fetch
                else:
                    mode = "wb"                      # full file again
                with open(dest, mode) as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
            if dest.exists() and dest.stat().st_size > 0:
                return dest
            last_err = "empty file"
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:
                return dest
            last_err = f"HTTP {e.code}"
            if 400 <= e.code < 500 and e.code not in (408, 429):
                break                                # won't get better by retrying
        except (OSError, TimeoutError) as e:         # timeouts, resets, DNS errors
            last_err = f"{type(e).__name__}: {e}"
        if attempt < attempts:
            print(f"    download failed ({last_err}), retry {attempt}/{attempts - 1}...", flush=True)
            time.sleep(min(2 ** attempt, 20))
    raise DownloadError(f"gave up after {attempt} attempt(s): {last_err}")
