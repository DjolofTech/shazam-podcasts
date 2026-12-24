-- Shazam for podcasts: database schema (PostgreSQL)

CREATE TABLE IF NOT EXISTS podcasts (
    id          SERIAL PRIMARY KEY,
    nom         TEXT NOT NULL,
    flux_rss    TEXT UNIQUE,          -- RSS feed URL (NULL for local test files)
    langue      TEXT,                 -- e.g. 'fr'
    created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS episodes (
    id            SERIAL PRIMARY KEY,
    podcast_id    INTEGER NOT NULL REFERENCES podcasts(id) ON DELETE CASCADE,
    titre         TEXT NOT NULL,
    guid          TEXT,               -- RSS <guid>, used to avoid ingesting twice
    url_audio     TEXT,               -- enclosure URL from the RSS feed
    url_page      TEXT,               -- episode web page (RSS <link>)
    url_youtube   TEXT,               -- filled later by youtube_lookup.py (empty for now)
    date_pub      TIMESTAMPTZ,
    duree_s       REAL,
    nb_empreintes INTEGER DEFAULT 0,
    created_at    TIMESTAMPTZ DEFAULT now(),
    UNIQUE (podcast_id, guid)
);

-- One row per landmark hash. This is the big table (~25-30k rows per minute of audio).
CREATE TABLE IF NOT EXISTS empreintes (
    hash        INTEGER NOT NULL,     -- 27-bit landmark hash (f1, f2, dt)
    episode_id  INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    offset_ms   INTEGER NOT NULL      -- position of the anchor peak in the episode
);

-- Created after bulk loading (faster), see shazam/db.py
-- CREATE INDEX IF NOT EXISTS empreintes_hash_idx ON empreintes (hash);
