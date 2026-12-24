#!/usr/bin/env bash
# Ingest the newest N episodes of every feed in feeds.txt (default 5).
set -euo pipefail
N="${1:-5}"
grep -v '^\s*#' feeds.txt | grep -v '^\s*$' | while read -r feed; do
  python3 cli.py ingest-rss "$feed" --episodes "$N" || echo "!! failed: $feed"
done
python3 cli.py stats
