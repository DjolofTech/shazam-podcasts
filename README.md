# Shazam for podcasts (prototype)

Upload a short clip cut from a TikTok / Reels / Shorts video of a podcast or interview
(audio or video file). The app finds the original episode, the time in the episode
where the clip starts, and the episode's links (audio, page, YouTube when filled).

How it works, in one paragraph: episodes are downloaded from the podcasts' **public
RSS feeds**, turned into "fingerprints" (pairs of loud points in the spectrogram,
like Shazam), and stored in PostgreSQL. The audio itself is not kept. A clip is
fingerprinted the same way; the episode where many fingerprints line up at the same
time offset wins, and that offset is the start time of the clip.

## Run it on a Mac

```bash
# 1. tools (skip what you already have)
brew install python@3.12 ffmpeg postgresql@16
brew services start postgresql@16

# 2. code
git clone https://github.com/DjolofTech/shazam-podcasts.git && cd shazam-podcasts
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 3. database
createdb shazam
python cli.py init
#   By default the app connects to the database "shazam" as your Mac user (what Homebrew
#   Postgres expects), so nothing else is needed. If your Postgres uses another user or a
#   password (Postgres.app, DBngin, Docker...), set it first:
#   export DATABASE_URL="postgresql://USER:PASSWORD@localhost:5432/shazam"

# 4. load real episodes from RSS (5 newest per feed in feeds.txt)
./ingest_feeds.sh 5
#   A stalled or broken download is retried 3 times (resuming where it stopped when the
#   server allows it), then skipped so the rest of the feed still loads. Run the same
#   command again later to pick up skipped episodes; episodes already loaded are not redone.
#   or one feed:  python cli.py ingest-rss "<feed url>" --episodes 3

# 5. add Apple Podcasts links (also runs by itself at the end of each RSS ingest)
python cli.py apple

# 6. match a clip from the command line
python cli.py match ~/Downloads/clip.mp4

# 7. or the page
python app.py          # then open http://localhost:5000
```

On the page, press **Écouter** and play the clip near the computer's microphone (from your
phone, for example). The browser asks once for microphone permission. It listens for up to
15 seconds, tries a match at 6 s and 10 s, and stops as soon as it finds the episode.
Uploading a file is still there under "Ou envoyer un fichier".

The microphone only works on `localhost` or over HTTPS (browser rule), so to use it from your
phone you would need to serve the page over HTTPS.

Any file ffmpeg can read works as a clip: .mp4 from TikTok, .m4a, .mp3, .webm, voice memos.

To test with real clips: ingest a few episodes of a show, find a TikTok/Reel cut from one
of those episodes, download the video (or screen-record it with sound), and upload it.

## Files

| File | What it does |
|---|---|
| `schema.sql` | Tables `podcasts`, `episodes`, `empreintes` (+ index on `hash`) |
| `shazam/fingerprint.py` | Decode with ffmpeg (8 kHz mono), spectrogram, peak picking, peak-pair hashes |
| `shazam/matcher.py` | Lookup + vote by (episode, time offset), coverage and ratio checks, retry at other speeds |
| `shazam/db.py` | Postgres access (bulk insert with COPY) |
| `shazam/rss.py` | Read an RSS feed, download the enclosure audio (with retry and resume) |
| `shazam/apple.py` | Fill `episodes.url_apple` from Apple's public iTunes API (no key) |
| `shazam/youtube.py` | Fill `episodes.url_youtube` with the YouTube Data API (needs a key, see below) |
| `cli.py` | `init`, `ingest-rss`, `ingest-file`, `match`, `youtube`, `stats` |
| `app.py`, `templates/index.html` | Page with a record button (microphone) and file upload + `POST /api/match` (JSON) |
| `feeds.txt`, `ingest_feeds.sh` | A real French-language feed to start with, and how to add more |
| `tests/make_test_audio.py`, `tests/run_eval.py` | Test set generator and accuracy test |

## Database

```
podcasts   (id, nom, flux_rss, langue)
podcasts.apple_id                                      -- Apple Podcasts show id
episodes   (id, podcast_id, titre, guid, url_audio, url_page, url_youtube, url_apple, date_pub, duree_s, nb_empreintes)
empreintes (hash INT, episode_id INT, offset_ms INT)   -- index on hash
```

`hash` packs (frequency of peak 1, frequency of peak 2, time gap) in 27 bits.
`offset_ms` is where peak 1 sits in the episode.

## Matching rules

A clip is matched to episode E only if all three hold:
1. at least 12 fingerprints agree on the same (E, time offset);
2. those agreeing fingerprints cover at least 50% of the clip's seconds (a sentence,
   a jingle or an ad read that repeats across episodes only covers a few seconds);
3. E scores at least 2x the next best episode.

If nothing matches, the clip is retried at 0.8x to 1.25x speed (clips are often sped up).

## Test results (cloud test run, Dec 24 2026)

The build machine could not reach podcast hosts, so the test used 14 generated French
speech episodes of 25 minutes (synthetic voices, each show with its own intro jingle).
12 were loaded (5 hours, 5.1 M fingerprints). Clips were cut at random positions and
degraded like social-media clips:

| Clip type | 10 s | 20 s | 30 s |
|---|---|---|---|
| Clean, re-encoded AAC | 12/12 | 12/12 | 12/12 |
| Phone-like (300-3400 Hz, echo, noise at 15 dB) | 11/12 | 12/12 | 12/12 |
| Background music at -6 dB | 12/12 | 12/12 | 12/12 |
| Heavy noise at 0 dB | 12/12 | 12/12 | 12/12 |
| Sped up 5% | 12/12 | 12/12 | 12/12 |

- 179/180 found, **0 wrong episodes**. Start time correct within 1 s in 178 of 179.
- Clips from episodes not in the database (36 clips: a 4th episode of a loaded show with the
  same voices and jingle, and an unknown show): **0 false matches**.
- Intro jingle alone (shared by all episodes of a show): correctly answers "no match"
  rather than guessing an episode.
- Time per clip: about 0.3 s median; up to 3 s when nothing matches (speed retries).

Caveat: synthetic voices are cleaner than real recordings, and the test set is small.
Run `tests/run_eval.py` on real episodes before trusting these numbers.

## Storage and scale

- About 1 M fingerprints and **~60 MB of Postgres per hour of audio** (table + index).
- 1,000 hours ≈ 60 GB, 10,000 hours ≈ 600 GB. Fingerprinting takes ~20 s per hour of audio
  on one CPU core, plus the download.
- To go further: halve storage with fewer pairs per peak (`FAN_OUT` 10 → 5), partition
  `empreintes` by hash, or move fingerprints to a key-value store (Redis, RocksDB, ClickHouse)
  and keep Postgres for podcasts/episodes. Ingest only shows that are actually clipped on
  social media (interviews, talk shows) and their recent episodes first.

## Updating an existing install

```bash
git pull
python cli.py init      # adds new columns to your existing database; keeps your data
```

## Apple Podcasts links

`python cli.py apple` finds each show on Apple Podcasts (by RSS feed URL, else by exact
name) with Apple's free iTunes API, then links our episodes to Apple's by RSS guid, audio
file name or title. On the result page, "écouter" opens the Apple Podcasts episode when
there is one, otherwise the episode's web page, otherwise the MP3.

Limits: Apple's API lists only a show's 200 most recent episodes, and allows about 20
requests a minute (we make 2 per show). Shows not on Apple keep the page or MP3 link.
Spotify and YouTube links need API keys and come next.

## YouTube links

`episodes.url_youtube` is empty for now. We never download audio from YouTube (against its
terms); we only look up the video version of an episode we got from RSS:

```bash
export YOUTUBE_API_KEY=...        # Google Cloud console -> YouTube Data API v3
python cli.py youtube --limit 50
```

It searches "podcast name + episode title" and keeps the result whose title is close enough.
Each search costs 100 of the 10,000 free daily quota units (~100 episodes/day). Better at
scale: store each podcast's YouTube channel once, list its uploads (1 unit per 50 videos),
and match titles locally.

## Known limits

- Only finds episodes already ingested.
- Pitch-shifted clips (sped up "chipmunk" style) are not handled; tempo changes are.
- A clip that is mostly someone else talking over the podcast (duet/reaction videos) may fail.
- The same audio published as two episodes (re-runs, "best of") returns no match because
  neither clearly wins; it should instead return both.
