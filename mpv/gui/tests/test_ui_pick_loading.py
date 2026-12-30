"""Exercise progressive provider results through the native recommendation page."""
import threading
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from picks import BATCH, MAX_REFILL_FETCH
from tmdb import MissingPickToken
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
            return [remote(i) for i in range(4, BATCH + 1)], 0

        def art(*args):
            art_started.set()
            art_release.wait(4)
            return False

        try:
            with patch.object(self.app.tmdb, 'discover_picks', side_effect=discover), \
                    patch('pick_cache.download_art', side_effect=art):
                self.app.navigate('picks')
                self.wait_for(lambda: len(self.cards()) == 3)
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
                self.assertEqual(len(self.cards()), BATCH)
                self.assertTrue(buttons[0].hasActiveFocus())
                self.assertEqual([v.property('text') for v in walk(self.window.contentItem())
                                  if v.objectName() == 'pick-title'][:3], prefix)
                self.assertEqual(len(self.variant('history')), 0)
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

    def variant(self, name):
        value = self.shelf().property(name)
        return value if isinstance(value, list) else value.toVariant()

    def cards(self):
        return self.variant('cards')

    def dismiss_last(self):
        more = [v for v in walk(self.window.contentItem()) if v.objectName() == 'pick-more'][-1]
        more.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)
        hide = self.find('objectName', 'pick-hidden')
        hide.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)

    def test_local_dismiss_refills_only_missing_slot_and_stops_at_exhaustion(self):
        sample = self.app._all_views[0]
        self.app._all_views = [
            dict(sample, kind='series', id='refill-' + str(i), linkedId='', watchedCount=0,
                 manualWatched=False, genres=['Drama'], yearText='2024', posterUrl='',
                 displayTitle='Replacement ' + str(i))
            for i in range(BATCH + 2)
        ]
        self.app._by_id = {row["id"]: row for row in self.app._all_views}
        self.window.setProperty('picksState', {'external': False, 'kind': 'series'})
        self.app.navigate('picks')
        self.wait_for(lambda: not self.shelf().property('loading'))
        shown = {r['identity'] for r in self.cards()}
        engine = self.app._picks_engine
        for expected in (BATCH, BATCH, BATCH - 1):
            old = [r['identity'] for r in self.cards()]
            request_number = self.app._pick_request
            self.dismiss_last()
            self.wait_for(lambda: not self.shelf().property('loading'))
            ids = [r['identity'] for r in self.cards()]
            self.assertEqual(len(ids), expected)
            self.assertEqual(ids[:BATCH - 1], old[:-1])
            self.assertNotIn(old[-1], ids)
            self.assertEqual(len(self.variant('history')), 0)
            if expected == BATCH:
                self.assertGreater(self.app._pick_request, request_number)
                self.assertEqual(self.app._pick_snapshot.limit, 1)
                self.assertNotIn(ids[-1], shown)
                shown.add(ids[-1])
            else:
                self.assertEqual(self.app._pick_request, request_number)
        self.assertEqual(len(engine.seen[(False, 'series')]), BATCH + 2)
        self.assertEqual(self.shelf().property('nextPage'), 0)

    def test_dismiss_during_progress_refills_once_without_duplicate_or_extra_network(self):
        started, release = (threading.Event() for _ in range(2))
        calls = []
        self.app._all_views = []
        self.app._by_id = {}
        self.window.setProperty('picksState', {'external': True, 'kind': 'series'})

        def discover(*args, page, **kwargs):
            calls.append(page)
            if page == 1:
                return [remote(i, poster=False) for i in range(1, 4)], 2
            started.set()
            release.wait(4)
            return [remote(i, poster=False) for i in range(4, 14)], 0

        try:
            with patch.object(self.app.tmdb, 'discover_picks', side_effect=discover):
                self.app.navigate('picks')
                self.wait_for(lambda: len(self.cards()) == 3)
                self.assertTrue(started.wait(1))
                old = [r['identity'] for r in self.cards()]
                self.dismiss_last()
                self.assertTrue(self.shelf().property('loading'))
                self.assertEqual(len(self.cards()), 2)
                release.set()
                self.wait_for(lambda: not self.shelf().property('loading'))
                ids = [r['identity'] for r in self.cards()]
                self.assertEqual(len(ids), BATCH)
                self.assertEqual(ids[:2], old[:-1])
                self.assertNotIn(old[-1], ids)
                self.assertEqual(len(set(ids)), BATCH)
                self.assertEqual(len(self.variant('history')), 0)
                self.assertEqual(self.app._pick_snapshot.limit, 1)
                self.assertEqual(calls, [1, 2])
                self.assertEqual(len(self.app._picks_engine.seen[(True, 'series')]), BATCH + 1)
        finally:
            release.set()
            if self.app._picks_engine:
                self.app._picks_engine.close()
                self.wait_for(lambda: not self.app._picks_engine.running)

    def test_refill_with_filtered_provider_pages_stops_at_budget(self):
        calls = []
        rows = [remote(i, poster=False) for i in range(1, BATCH + 1)]
        self.app._all_views = []
        self.app._by_id = {}
        self.window.setProperty('picksState', {'external': True, 'kind': 'series'})

        def discover(*args, page, **kwargs):
            calls.append(page)
            return rows, page + 1

        with patch.object(self.app.tmdb, 'discover_picks', side_effect=discover):
            self.app.navigate('picks')
            self.wait_for(lambda: not self.shelf().property('loading'))
            self.wait_for(lambda: not self.app._picks_engine.running)
            before = len(calls)
            old = [r['identity'] for r in self.cards()]
            self.dismiss_last()
            self.wait_for(lambda: not self.shelf().property('loading'))
            self.wait_for(lambda: not self.app._picks_engine.running)
            number = self.app._pick_request
            QTest.qWait(100)
            self.assertEqual(self.app._pick_request, number)
            # Underfilled shelves may scan beyond the ordinary two-page path.
            fetched = calls[before:]
            self.assertGreater(len(fetched), 0)
            self.assertLessEqual(len(fetched), MAX_REFILL_FETCH)
            self.assertEqual(fetched, list(range(calls[before - 1] + 1,
                                                 calls[before - 1] + 1 + len(fetched))))
            self.assertEqual([r['identity'] for r in self.cards()], old[:-1])
            self.assertTrue(self.shelf().property('emptyPage'))
            self.assertGreater(self.shelf().property('nextPage'), 0)
            self.assertEqual(len(self.app._picks_engine.seen[(True, 'series')]), BATCH)

    def test_show_more_uses_all_six_preloaded_posters_without_cdn_or_provider_wait(self):
        started, release = threading.Event(), threading.Event()
        providers, downloads = [], []
        self.app._all_views = []
        self.app._by_id = {}
        self.window.setProperty('picksState', {'external': True, 'kind': 'series'})
        next_urls = {remote(i)["posterUrl"] for i in range(BATCH + 1, 2 * BATCH + 1)}

        def discover(*args, page, **kwargs):
            providers.append(page)
            start = 1 if page == 1 else BATCH + 1
            return [remote(i) for i in range(start, start + BATCH)], 2 if page == 1 else 0

        def download(service, source, filename, epoch):
            downloads.append(source)
            if source in next_urls:
                started.set()
                if not release.wait(3):
                    return False
            service.image_dir.mkdir(parents=True, exist_ok=True)
            image = QImage(32, 48, QImage.Format_RGB32)
            image.fill(Qt.blue)
            return image.save(str(service.image_dir / filename))

        try:
            with patch.object(self.app.tmdb, 'discover_picks', side_effect=discover), \
                    patch('pick_cache.download_art', side_effect=download):
                self.app.navigate('picks')
                self.wait_for(lambda: not self.shelf().property('loading'))
                self.wait_for(started.is_set)
                first_ids = {row['identity'] for row in self.cards()}
                engine = self.app._picks_engine
                self.assertEqual(len(first_ids), BATCH)
                self.assertEqual(len(engine.seen[(True, 'series')]), BATCH)
                self.assertEqual(sum(url in next_urls for url in downloads), 1)
                self.assertEqual(providers, [1, 2])
                self.assertFalse(self.app.journal.options.get('pickSkips'))
                # Simulate reading the current shelf while the next CDN
                # request is blocked. Let it finish before clicking next.
                release.set()
                self.wait_for(lambda: not engine.running and not engine.art.workers)
                self.assertEqual(set(downloads), {remote(i)["posterUrl"] for i in range(1, 2 * BATCH + 1)})
                self.assertEqual(len(downloads), 2 * BATCH)
                self.assertEqual(len(engine.seen[(True, 'series')]), BATCH)
                before = list(downloads)
                self.click(self.find('objectName', 'picks-next'))
                self.wait_for(lambda: not self.shelf().property('loading'))
                rows = self.cards()
                self.assertEqual({row['identity'] for row in rows},
                                 {f'tmdb:tv:{i}' for i in range(BATCH + 1, 2 * BATCH + 1)})
                self.assertFalse(first_ids & {row['identity'] for row in rows})
                # Poster paths are already in the first metadata result, not
                # delivered after a second slow thumbnail request.
                self.assertTrue(all(row['poster'].startswith('file:') for row in rows))
                self.wait_for(lambda: all(item.property('path').startswith('file:')
                    for item in walk(self.window.contentItem()) if item.objectName() == 'pick-art'))
                self.wait_for(lambda: not engine.running and not engine.art.workers)
                self.assertEqual(downloads, before)
                self.assertEqual(providers, [1, 2])
                self.assertEqual(len(engine.seen[(True, 'series')]), 2 * BATCH)
                self.assertEqual(len(self.app.journal.options.get('pickSkips', {})), BATCH)
        finally:
            release.set()
            if self.app._picks_engine:
                self.app._picks_engine.close()
                self.wait_for(lambda: not self.app._picks_engine.running and not self.app._picks_engine.art.workers)

    def test_partial_provider_auth_error_retry_retains_accepted_cards(self):
        calls = []
        self.app._all_views = []
        self.app._by_id = {}
        self.window.setProperty('picksState', {'external': True, 'kind': 'series'})

        def discover(*args, page, **kwargs):
            calls.append(page)
            if page == 1:
                return [remote(i, poster=False) for i in range(1, 4)], 2
            if calls.count(2) == 1:
                raise MissingPickToken()
            return [remote(i, poster=False) for i in range(4, BATCH + 1)], 0

        with patch.object(self.app.tmdb, 'discover_picks', side_effect=discover):
            self.app.navigate('picks')
            self.wait_for(lambda: self.shelf().property('failed'))
            old = [row['identity'] for row in self.cards()]
            self.assertEqual(len(old), 3)
            QTest.qWait(1100)  # Provider cursor has a bounded retry backoff.
            retry = self.find('objectName', 'picks-retry')
            retry.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Space)
            self.wait_for(lambda: not self.shelf().property('loading'))
            ids = [row['identity'] for row in self.cards()]
            self.assertEqual(len(ids), BATCH)
            self.assertEqual(ids[:3], old)
            self.assertEqual(self.app._pick_snapshot.limit, BATCH - 3)
            self.assertFalse(self.shelf().property('failed'))
