"""Synthetic tests for opt-in spoiler protection and reversible reveal."""
import time
import unittest

from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

import spoilers
from ui_fixture import WindowTests
from media import normalize_key


class PolicyTests(unittest.TestCase):
    def test_only_unfinished_episodes_are_masked_and_input_is_unchanged(self):
        ep = dict(path="D:/test/secret.mkv", episode=3, season=2, filename="secret.mkv",
                  episodeTitle="spoiler", stillUrl="file:///secret.jpg", hasRating=True,
                  ratingText="9.9", finished=False)
        self.assertIs(spoilers.protected_episode(ep, "series", False, set()), ep)
        self.assertIs(spoilers.protected_episode(ep, "movie", True, set()), ep)
        hidden = spoilers.protected_episode(ep, "anime", True, set())
        self.assertTrue(hidden["spoilerHidden"])
        self.assertEqual(hidden["label"], "S02E03")
        for key in ("episodeTitle", "stillUrl", "filename", "ratingText"):
            self.assertEqual(hidden[key], "")
        self.assertFalse(hidden["hasRating"])
        self.assertEqual(hidden["path"], ep["path"])
        self.assertEqual(ep["episodeTitle"], "spoiler")
        revealed = spoilers.protected_episode(ep, "anime", True, {normalize_key(ep["path"])})
        self.assertFalse(revealed["spoilerHidden"])
        self.assertEqual(revealed["filename"], ep["filename"])
        complete = dict(ep, finished=True)
        self.assertIs(spoilers.protected_episode(complete, "anime", True, set()), complete)


class SpoilerUiTests(WindowTests):
    def test_setting_and_reveal_are_reactive_without_rescan(self):
        app = self.app
        show_id = app.latestCard["id"]
        key = app.tmdb.cache_key(app._built_by_id[show_id])
        now = int(time.time())
        app.tmdb._meta["shows"][key] = {
            "title": "Synthetic Show", "updated": now, "tmdb_id": 123,
        }
        app.tmdb.image_dir.mkdir(parents=True, exist_ok=True)
        still = QImage(32, 16, QImage.Format_RGB32)
        still.fill(0xff002244)
        self.assertTrue(still.save(str(app.tmdb.image_dir / "spoiler.jpg")))
        app.tmdb._meta.setdefault("episode_ratings", {})[key] = {
            "tmdb_id": 123, "seasons": {
                "1": {"updated": now, "source": "omdb", "stills_checked": True, "titles_checked": True,
                      "episodes": {"1": {"title": "Первый секрет", "rating": 9.1, "votes": 5,
                                          "source": "IMDb", "still": "spoiler.jpg"}}},
                "2": {"updated": now, "stills_checked": True, "titles_checked": True,
                      "episodes": {"1": {"title": "Второй секрет"}}},
            },
        }
        app._rebuild_views_only()
        app._refresh_player_view()
        app.openShow(show_id)
        QTest.qWait(70)
        # Detail artwork and the rating matrix may fill the initial viewport.
        # Bring the actual episode delegate on screen before checking/clicking it.
        self.find("objectName", "detail-page").positionViewAtEnd()
        QTest.qWait(50)
        first = app.selectedEpisode(0, 0)
        self.assertEqual(first["episodeTitle"], "Первый секрет")
        self.assertTrue(first["stillUrl"])
        self.assertTrue(first["hasRating"])
        self.find("text", "Первый секрет")
        self.assertFalse(app.features["spoilers"])

        app.navigate("settings")
        self.window.resize(1400, 900)
        QTest.qWait(70)
        self.click(self.find("objectName", "setting-spoilers"))
        self.assertTrue(app.journal.options["features"]["spoilers"])
        app.openShow(show_id)
        QTest.qWait(60)
        with app.journal.db() as db:
            db.execute("INSERT INTO sessions(path,series,title,label,started,seconds,day,finished) VALUES (?,?,?,?,?,?,?,?)",
                       (normalize_key(self.first), show_id, "Synthetic Show", "S01E01", now, 60,
                        time.strftime("%Y-%m-%d"), False))
        self.assertEqual(app.history["rows"][0]["label"], "S01E01")
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            QTest.qWait(80)
            self.find("objectName", "detail-page").positionViewAtEnd()
            QTest.qWait(50)
            row = app.selectedEpisode(0, 0)
            self.assertEqual(row["path"], self.first)
            self.assertTrue(row["partial"])
            self.assertEqual(row["episodeTitle"], "")
            self.assertEqual(row["stillUrl"], "")
            self.assertFalse(row["hasRating"])
            self.assertTrue(row["spoilerHidden"])
            self.find("text", "Сведения скрыты")
            button = self.find("objectName", "episode-spoiler-toggle")
            self.assertTrue(button.isEnabled())
            self.click(button)
            self.assertEqual(app.selectedEpisode(0, 0)["episodeTitle"], "Первый секрет")
            self.find("text", "Первый секрет")
            self.find("objectName", "detail-page").positionViewAtEnd()
            QTest.qWait(50)
            self.click(self.find("objectName", "episode-spoiler-toggle"))

        self.assertEqual(app._player_view["current"]["subtitle"], "S01E01")
        self.assertFalse(app._player_view["current"]["hasRating"])
        self.assertEqual(app.playerPanel["nextLabel"], "S02E01")
        self.assertEqual(app.playbackEpisodes()[1]["episodeTitle"], "")
        app.toggleEpisodeSpoilers(self.first.replace("\\\\", "/").upper())
        self.assertEqual(app._player_view["current"]["episodeTitle"], "Первый секрет")
        self.assertEqual(app.playbackEpisodes()[0]["episodeTitle"], "Первый секрет")
        self.assertIn("Первый секрет", app.history["rows"][0]["label"])
        self.assertEqual(app.playbackEpisodes()[1]["episodeTitle"], "")
        app.setFeature("spoilers", False)
        self.assertEqual(app.selectedEpisode(0, 0)["episodeTitle"], "Первый секрет")
        app.setFeature("spoilers", True)
        self.assertTrue(app.selectedEpisode(0, 0)["spoilerHidden"])
        app.markProgress(show_id, self.second, 2, True)
        self.assertTrue(app.selectedEpisode(1, 0)["finished"])
        self.assertEqual(app.selectedEpisode(1, 0)["episodeTitle"], "Второй секрет")
        app.setLanguage("en")
        QTest.qWait(60)
        self.find("text", "Details hidden")


if __name__ == "__main__":
    unittest.main()
