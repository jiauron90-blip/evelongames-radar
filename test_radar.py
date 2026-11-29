import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import radar


PRESS = {"name": "Prensa", "url": "https://press.example/feed", "official": False}
OFFICIAL = {"name": "Estudio", "url": "https://studio.example/feed", "official": True}


def story(source, title, path):
    return dict(source=source, title=title, url=f"https://example.com/{path}",
                image="", published=None, summary="")


class RadarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.args = SimpleNamespace(dry_run=False, state=Path(folder.name) / "state.json")
        self.state = {"sources": {}, "history": {}}

    def test_reads_rss_and_atom(self):
        rss = b'<rss><channel><item><title>Game patch</title><link>https://example.com/patch</link><pubDate>Sun, 29 Nov 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/"><entry><title>Game trailer</title><link href="https://example.com/trailer"/><media:thumbnail url="https://example.com/pic.jpg"/></entry></feed>'
        self.assertIsInstance(list(radar.read_feed(rss, PRESS))[0]["published"], int)
        self.assertEqual(list(radar.read_feed(atom, OFFICIAL))[0]["image"], "https://example.com/pic.jpg")

    def test_rules_and_tracking(self):
        item = story(PRESS, "Studio reportedly reveals a release date", "one")
        self.assertEqual(radar.classify(item)[0], "rumores")
        self.assertEqual(radar.classify(story(PRESS, "New gaming mouse review", "two"))[2], "Baja")
        self.assertEqual(radar.canonical("http://www.example.com/a/?utm_source=x&id=2#foo"),
                         "https://example.com/a?id=2")

    def test_warmup_and_cross_source_dedup(self):
        old = story(PRESS, "Studio announces an upcoming game", "one")
        later = story(PRESS, "Studio announces new Star Ocean remake", "two")
        original = story(OFFICIAL, "New Star Ocean remake: studio announces release", "three")
        with patch("radar.fetch", return_value=([old], {})), patch("radar.post") as send:
            self.assertEqual(radar.run(self.args, [PRESS, OFFICIAL], self.state, "secret"), 0)
            send.assert_not_called()
        with patch("radar.fetch", side_effect=lambda source, _: ([original if source == OFFICIAL else later], {})), patch("radar.post") as send:
            self.assertEqual(radar.run(self.args, [PRESS, OFFICIAL], self.state, "secret"), 0)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[1]["title"], original["title"])
            radar.run(self.args, [PRESS, OFFICIAL], self.state, "secret")
            self.assertEqual(send.call_count, 1)

    def test_steam_highlights_omit_routine_patches(self):
        source = dict(OFFICIAL, highlights_only=True)
        routine = story(source, "Patch notes 1.0.4", "routine")
        routine["summary"] = "Updates since the expansion was released."
        self.assertEqual(radar.classify(routine)[2], "Baja")
        self.assertEqual(radar.classify(story(source, "Major content update", "major")),
                         ("actualizaciones", "Actualizaciones importantes", "Alta"))
        self.assertEqual(radar.classify(story(source, "Free weekend starts Friday", "free"))[0],
                         "gratis")

    def test_editorial_filters_and_relative_time(self):
        low = story(PRESS, "New Fortnite skin launches on Friday", "skin")
        important = story(PRESS, "Fortnite announces new Chapter 8", "chapter")
        self.assertEqual(radar.classify(low)[2], "Baja")
        self.assertEqual(radar.classify(important)[2], "Alta")
        league = dict(OFFICIAL, name="League of Legends · YouTube", highlights_only=True)
        self.assertEqual(radar.classify(story(league, "New champion spotlight", "champion"))[2],
                         "Alta")
        important["published"] = 1795965300
        fields = radar.embed(important, "Anuncios", "Alta")["fields"]
        self.assertEqual(fields[-1]["value"], "<t:1795965300:f> · <t:1795965300:R>")

    def test_failed_delivery_is_retryable(self):
        update = story(PRESS, "Studio announces an expansion", "expansion")
        self.state["sources"][PRESS["url"]] = {"cache": {}}
        with patch("radar.fetch", return_value=([update], {})), patch("radar.post", side_effect=RuntimeError("fallo")):
            self.assertEqual(radar.run(self.args, [PRESS], self.state, "secret"), 1)
        self.assertNotIn(radar.canonical(update["url"]), self.state["history"])

    def test_simulation_does_not_post_or_write(self):
        self.args.dry_run = True
        with patch("radar.fetch", return_value=([story(PRESS, "A new game patch", "new")], {})), patch("radar.post") as send:
            self.assertEqual(radar.run(self.args, [PRESS], self.state, ""), 0)
            send.assert_not_called()
            self.assertFalse(self.args.state.exists())

    def test_production_posts_only_high_priority(self):
        self.state["sources"][PRESS["url"]] = {"cache": {}}
        items = [story(PRESS, "Studio announces a new expansion", "expansion"),
                 story(PRESS, "Gameplay trailer for Omega", "omega")]
        with patch("radar.fetch", return_value=(items, {})), patch("radar.post") as send, patch("radar.time.sleep"):
            self.assertEqual(radar.run(self.args, [PRESS], self.state, "secret"), 0)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[1]["title"], items[0]["title"])

    def test_steam_trending_notifies_only_new_apps_after_warmup(self):
        source = dict(OFFICIAL, kind="steam_trending")
        page = radar.SteamTrending(source)
        page.feed('<a class="search_result_row" href="https://store.steampowered.com/app/42/Test/?x=1">'
                  '<span class="title">Old &amp; Known</span></a>'
                  '<a class="search_result_row" href="https://store.steampowered.com/sub/4/">'
                  '<span class="title">Bundle</span></a>')
        old = page.items["42"]
        self.assertEqual(old["title"], "Old & Known")
        self.assertEqual(list(page.items), ["42"])
        new = dict(old, title="New Game", trending_id="43",
                   url="https://store.steampowered.com/app/43/")
        with patch("radar.fetch", side_effect=[([old], {}), ([old, new], {}), ([old, new], {})]), \
             patch("radar.post") as send, patch("radar.time.sleep"):
            radar.run(self.args, [source], self.state, "secret")
            send.assert_not_called()
            radar.run(self.args, [source], self.state, "secret")
            radar.run(self.args, [source], self.state, "secret")
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[1]["title"], "New Game")
        self.assertEqual(send.call_args.args[1]["fields"][-1]["name"], "Detectado")

    def test_live_sample_labels_alerts_without_writing_history(self):
        items = [story(OFFICIAL, f"Studio announces {name}", name)
                 for name in ("Alpha", "Bravo", "Gamma", "Delta")]
        items.append(story(OFFICIAL, "Gameplay trailer for Omega", "omega"))
        with patch("radar.fetch", return_value=(items, {})), patch("radar.post") as send, patch("radar.time.sleep"):
            self.assertEqual(radar.run(self.args, [OFFICIAL], self.state, "secret", sample=True), 0)
        self.assertEqual(send.call_count, 4)
        self.assertTrue(all("Muestra editorial" in call.args[1]["footer"]["text"]
                            for call in send.call_args_list))
        self.assertFalse(self.args.state.exists())
