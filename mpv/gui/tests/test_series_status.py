import unittest

from series_status import classify, describe, release_fields


def episode(index, season=1, done=True, **extra):
    return dict(season=season, episode=index, progress=dict(finished=done), **extra)


class SeriesStatusTests(unittest.TestCase):
    def status(self, files, **meta):
        return classify(dict(episodes=files, watched_count=sum(e["progress"]["finished"] for e in files)),
                        meta, "2026-03-10")

    def test_ongoing_movie_and_manual_entry_keep_local_status(self):
        from viewmodel import build_show_view
        from unittest.mock import Mock
        service = Mock()
        service.cached.return_value = dict(status="Returning Series", episodes=20)
        service.poster_file.return_value = service.backdrop_file.return_value = None
        for kind, manual in (("movie", False), ("anime", True)):
            show = dict(id="item", kind=kind, folder="Example", episodes=[], seasons=[], manual=manual,
                        manual_watched=True, watched_count=1, episode_count=1)
            view = build_show_view(show, service)
            self.assertTrue(view["completed"])
            self.assertFalse(view["canContinue"])

    def test_release_signals(self):
        for status in ("Returning Series", "In Production", "Planned", "Pilot"):
            self.assertTrue(self.status([episode(1)], status=status)["ongoing"])
        self.assertTrue(release_fields(dict(in_production=True))["ongoing"])
        self.assertFalse(release_fields(dict(next_episode_to_air=dict(season_number=0, episode_number=1)))["ongoing"])
        self.assertFalse(release_fields(dict(status="Canceled", in_production=True))["ongoing"])

    def test_announced_episode_and_stale_dates(self):
        details = dict(season_number=1, episode_number=3, air_date="2026-03-12")
        fields = release_fields(dict(next_episode_to_air=details))
        status = self.status([episode(1), episode(2)], **fields)
        self.assertEqual(status["releaseState"], "scheduled")
        self.assertFalse(status["completed"])
        for value in ("2026-03-09", "bad", None):
            fields["next_air_date"] = value
            self.assertEqual(self.status([episode(1)], **fields)["nextAirDate"], "")

    def test_known_and_unknown_totals(self):
        for total, percent, text in ((8, 25, "2/8"), (2, 0, ""), (None, 0, ""), ("bad", 0, "")):
            status = self.status([episode(1), episode(2)], status="Returning Series", episodes=total)
            progress = dict(resumeKind="restart", primaryPath="replay")
            describe(progress, status)
            self.assertEqual((progress["percentBar"], progress["remainingLabel"]), (percent, text))
            self.assertFalse(progress["barGreen"])
            self.assertEqual(progress["primaryPath"], "replay")

    def test_new_episode_requires_evidence(self):
        fields = release_fields(dict(last_episode_to_air=dict(season_number=1, episode_number=3,
                                                              air_date="2026-03-09")))
        self.assertTrue(self.status([episode(1), episode(2)], **fields)["hasNewEpisodes"])
        self.assertFalse(self.status([episode(3)], **fields)["hasNewEpisodes"])
        self.assertFalse(self.status([episode(0, 0)], **fields)["hasNewEpisodes"])
        fields["last_air_date"] = "2026-03-12"
        self.assertFalse(self.status([episode(1)], **fields)["hasNewEpisodes"])

    def test_terminal_status_and_partial_library(self):
        for state in ("Ended", "Canceled"):
            self.assertTrue(self.status([episode(1)], status=state, episodes=1)["completed"])
            self.assertFalse(self.status([episode(1)], status=state, episodes=2)["completed"])
        self.assertTrue(self.status([episode(1)])["completed"])
        self.assertFalse(self.status([episode(1), episode(2, done=False, missing=True)])["completed"])

    def test_specials_and_duplicate_encodes_do_not_pad_main_total(self):
        episodes = [episode(1), episode(1), episode(1, 0, filename="S00E01.mkv"),
                    episode(2, filename="Example.OVA.02.mkv"), episode(3, filename="Example ONA.mkv")]
        status = self.status(episodes, status="Ended", episodes=2)
        self.assertFalse(status["completed"])
        self.assertEqual(status["regularWatched"], 1)
        self.assertTrue(self.status(episodes + [episode(2)], status="Ended", episodes=2)["completed"])
