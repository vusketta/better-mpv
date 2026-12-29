"""Exercise progressive provider results through the native recommendation page."""
import threading
from unittest.mock import patch

from picks import BATCH
from test_pick_cache import remote
from ui_fixture import WindowTests, walk


class PickLoadingUiTests(WindowTests):
    def shelf(self):
        return self.find('objectName', 'recommendation-shelf')

    def test_refill_updates_same_first_delegates_and_history_without_waiting_for_art(self):
        started, release, art_started, art_release = (threading.Event() for _ in range(4))
        calls = []
        self.app._all_views = []
        self.app._by_id = {}
        self.window.setProperty('picksState', {'external': True, 'kind': 'series'})

        def discover(*args, page, **kwargs):
            calls.append(page)
            if page == 1:
                return [remote(i) for i in range(1, 4)], 2
            started.set()
            release.wait(4)
            return [remote(i) for i in range(4, 9)], 0

        def art(*args):
            art_started.set()
            art_release.wait(4)
            return False

        try:
            with patch.object(self.app.tmdb, 'discover_picks', side_effect=discover), \
                    patch('pick_cache.download_art', side_effect=art):
                self.app.navigate('picks')
                self.wait_for(lambda: len(self.shelf().property('cards').toVariant()) == 3)
                self.assertTrue(started.wait(1))
                self.assertTrue(art_started.wait(1))
                self.assertTrue(self.shelf().property('loading'))
                buttons = [v for v in walk(self.window.contentItem()) if v.objectName() == 'pick-bookmark']
                self.assertEqual(len(buttons), 3)
                self.assertTrue(buttons[0].isEnabled())
                buttons[0].forceActiveFocus()
                titles = [v.property('text') for v in walk(self.window.contentItem()) if v.objectName() == 'pick-title']
                prefix = titles[:3]
                release.set()
                self.wait_for(lambda: not self.shelf().property('loading'))
                self.assertEqual(len(self.shelf().property('cards').toVariant()), BATCH)
                self.assertTrue(buttons[0].hasActiveFocus())
                self.assertEqual([v.property('text') for v in walk(self.window.contentItem())
                                  if v.objectName() == 'pick-title'][:3], prefix)
                self.assertEqual(len(self.shelf().property('history').toVariant()), 0)
                engine = self.app._picks_engine
                self.assertEqual(len(engine.seen[(True, 'series')]), BATCH)
                self.assertEqual(len(engine.impressions.recent[(True, 'series')]), BATCH)
                self.assertEqual(calls, [1, 2])
                art_release.set()
                self.wait_for(lambda: not engine.art.workers)
        finally:
            release.set()
            art_release.set()
            if self.app._picks_engine:
                self.app._picks_engine.close()
                self.wait_for(lambda: not self.app._picks_engine.running and not self.app._picks_engine.art.workers)
