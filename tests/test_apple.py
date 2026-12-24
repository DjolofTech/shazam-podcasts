"""Offline test of the Apple Podcasts matching, with responses shaped like Apple's iTunes API.

  python tests/test_apple.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shazam import apple  # noqa: E402

SEARCH_RESULTS = [   # shape of https://itunes.apple.com/search?media=podcast&entity=podcast
    {"wrapperType": "track", "kind": "podcast", "collectionId": 111, "collectionName": "Génération Do It Yourself",
     "feedUrl": "https://example.org/other-feed.xml"},          # same name, different feed
    {"wrapperType": "track", "kind": "podcast", "collectionId": 222, "collectionName": "GDIY (rediffusion)",
     "feedUrl": "https://feeds.example.fr/feed/abc.xml"},       # our feed, different name
]
LOOKUP_RESULTS = [   # shape of https://itunes.apple.com/lookup?id=...&entity=podcastEpisode
    {"wrapperType": "track", "kind": "podcast", "collectionId": 222},
    {"wrapperType": "podcastEpisode", "kind": "podcast-episode", "trackId": 1, "trackName": "#401 - Une autre histoire",
     "episodeGuid": "guid-401", "episodeUrl": "https://cdn.example.fr/a/401.mp3",
     "trackViewUrl": "https://podcasts.apple.com/fr/podcast/gdiy/id222?i=1"},
    {"wrapperType": "podcastEpisode", "kind": "podcast-episode", "trackId": 2, "trackName": "#402 – L’IA en Afrique !",
     "episodeGuid": "apple-changed-guid", "episodeUrl": "https://cdn.example.fr/a/402.mp3",
     "trackViewUrl": "https://podcasts.apple.com/fr/podcast/gdiy/id222?i=2"},
    {"wrapperType": "podcastEpisode", "kind": "podcast-episode", "trackId": 3, "trackName": "#403 Hors-série",
     "episodeGuid": "x", "episodeUrl": "https://cdn.example.fr/a/403-final.mp3?updated=1",
     "trackViewUrl": "https://podcasts.apple.com/fr/podcast/gdiy/id222?i=3"},
]


class AppleMatching(unittest.TestCase):
    def test_show_by_feed_url_beats_same_name(self):
        show = apple.pick_show(SEARCH_RESULTS, "http://www.feeds.example.fr/feed/abc.xml/", "Génération Do It Yourself")
        self.assertEqual(show["collectionId"], 222)

    def test_show_by_name_when_feed_differs(self):
        show = apple.pick_show(SEARCH_RESULTS, "https://moved.example/feed.xml", "generation do it yourself")
        self.assertEqual(show["collectionId"], 111)

    def test_show_not_found(self):
        self.assertIsNone(apple.pick_show(SEARCH_RESULTS, "https://nope/feed", "Autre podcast"))

    def test_episodes_by_guid_file_and_title(self):
        ours = [
            (10, "guid-401", "anything", "https://tracker.example/r/cdn.example.fr/a/whatever.mp3"),  # guid
            (11, "our-guid", "#402 - L'IA en Afrique", "https://other.example/x.mp3"),               # title
            (12, "our-guid-3", "Titre différent", "https://redirect.example/p/cdn/403-final.mp3"),   # file name
            (13, "nope", "Pas sur Apple", "https://cdn.example.fr/a/999.mp3"),                     # no match
        ]
        got = apple.match_episodes(ours, [r for r in LOOKUP_RESULTS if r["wrapperType"] == "podcastEpisode"])
        self.assertEqual(got, {10: "https://podcasts.apple.com/fr/podcast/gdiy/id222?i=1",
                               11: "https://podcasts.apple.com/fr/podcast/gdiy/id222?i=2",
                               12: "https://podcasts.apple.com/fr/podcast/gdiy/id222?i=3"})

    def test_show_episodes_filters_the_show_row(self):
        orig = apple._get_json
        apple._get_json = lambda url, params, timeout=30: {"results": LOOKUP_RESULTS}
        try:
            eps = apple.show_episodes(222)
        finally:
            apple._get_json = orig
        self.assertEqual([e["trackId"] for e in eps], [1, 2, 3])


if __name__ == "__main__":
    unittest.main(verbosity=2)
