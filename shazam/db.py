"""Database helpers (PostgreSQL via psycopg 3)."""
import os
from pathlib import Path

import numpy as np
import psycopg

# Default: database "shazam" on the local Postgres, as your own OS user (what Homebrew
# Postgres on a Mac expects). Set DATABASE_URL to use anything else, e.g.
#   export DATABASE_URL="postgresql://user:password@localhost:5432/shazam"
DSN = os.environ.get("DATABASE_URL", "dbname=shazam")
SCHEMA = Path(__file__).resolve().parent.parent / "schema.sql"


def connect():
    return psycopg.connect(DSN)


def init_db(conn):
    conn.execute(SCHEMA.read_text())
    conn.commit()


def ensure_index(conn):
    conn.execute("CREATE INDEX IF NOT EXISTS empreintes_hash_idx ON empreintes (hash)")
    conn.execute("ANALYZE empreintes")
    conn.commit()


def get_or_create_podcast(conn, nom, flux_rss=None, langue="fr"):
    row = conn.execute(
        "SELECT id FROM podcasts WHERE flux_rss IS NOT DISTINCT FROM %s AND nom = %s",
        (flux_rss, nom)).fetchone()
    if row:
        return row[0]
    return conn.execute(
        "INSERT INTO podcasts (nom, flux_rss, langue) VALUES (%s, %s, %s) RETURNING id",
        (nom, flux_rss, langue)).fetchone()[0]


def episode_exists(conn, podcast_id, guid):
    return conn.execute("SELECT id FROM episodes WHERE podcast_id=%s AND guid=%s",
                        (podcast_id, guid)).fetchone() is not None


def add_episode(conn, podcast_id, titre, guid, hashes, offsets_ms, duree_s,
                url_audio=None, url_page=None, date_pub=None, url_youtube=None):
    ep_id = conn.execute(
        """INSERT INTO episodes (podcast_id, titre, guid, url_audio, url_page, url_youtube,
                                 date_pub, duree_s, nb_empreintes)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (podcast_id, titre, guid, url_audio, url_page, url_youtube, date_pub, duree_s,
         len(hashes))).fetchone()[0]
    # COPY is much faster than INSERT for hundreds of thousands of rows.
    with conn.cursor().copy("COPY empreintes (hash, episode_id, offset_ms) FROM STDIN") as cp:
        for h, t in zip(hashes.tolist(), offsets_ms.tolist()):
            cp.write_row((h, ep_id, t))
    conn.commit()
    return ep_id


def lookup_hashes(conn, hashes):
    """Return arrays (hash, episode_id, offset_ms) for every stored row matching one of `hashes`."""
    uniq = np.unique(hashes).tolist()
    rows = conn.execute(
        "SELECT hash, episode_id, offset_ms FROM empreintes WHERE hash = ANY(%s)",
        (uniq,)).fetchall()
    if not rows:
        e = np.array([], np.int64)
        return e, e, e
    a = np.array(rows, dtype=np.int64)
    return a[:, 0], a[:, 1], a[:, 2]


def episode_info(conn, episode_id):
    row = conn.execute(
        """SELECT e.id, e.titre, p.nom, e.url_audio, e.url_page, e.url_youtube, e.url_apple, e.duree_s
           FROM episodes e JOIN podcasts p ON p.id = e.podcast_id WHERE e.id = %s""",
        (episode_id,)).fetchone()
    keys = ["episode_id", "titre", "podcast", "url_audio", "url_page", "url_youtube", "url_apple", "duree_s"]
    return dict(zip(keys, row)) if row else None
