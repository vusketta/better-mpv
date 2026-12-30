"""Native synopsis interactions are driven by existing, offline card payloads."""
from unittest.mock import patch
import json
import threading

import pick_cache as pc

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from i18n import set_language
from picks import BATCH
from ui_fixture import WindowTests, walk


class PickPreviewTests(WindowTests):
    def named(self, name):
        return [v for v in walk(self.window.contentItem()) if v.objectName() == name]

    def prepare(self):
        sample = self.app._all_views[0]
        descriptions = {}
        rows = []
        for i in range(BATCH):
            title = 'Очень длинное название сериала для проверки описания ' + str(i)
            overview = (('История о далёком путешествии и необычайном открытии. ' * 14)
                        if i % 2 == 0 else '')
            descriptions[title] = bool(overview)
            rows.append(dict(sample, kind='series', id='preview-' + str(i), linkedId='',
                             watchedCount=0, manualWatched=False, genres=['Drama'], yearText='2024',
                             posterUrl='', displayTitle=title, overview=overview))
        self.app._all_views = rows
        self.app._by_id = {row['id']: row for row in rows}
        self.window.setProperty('picksState', {'external': False, 'kind': 'series'})
        self.app.navigate('picks')
        self.shelf = self.find('objectName', 'recommendation-shelf')
        self.wait_for(lambda: not self.shelf.property('loading'))
        return descriptions

    def move(self, item, point=None):
        if point is None:
            point = item.boundingRect().center()
        QTest.mouseMove(self.window, item.mapToScene(point).toPoint())
        QTest.qWait(35)

    def test_hover_focus_and_panel_geometry_at_three_window_sizes(self):
        descriptions = self.prepare()
        title = self.find('objectName', 'pick-preview-title')
        description = self.find('objectName', 'pick-preview-description')
        panel = self.find('objectName', 'pick-preview')
        scroller = self.find('objectName', 'picks-scroll')
        request = self.app._pick_request
        cards = self.named('pick-art')
        titles = [item.property('text') for item in self.named('pick-title')]
        self.assertEqual(len(cards), BATCH)
        for width, height, font_size in ((1020, 700, 13), (1400, 900, 15), (1920, 1080, 16)):
            self.window.resize(width, height)
            self.find('objectName', 'picks-local').forceActiveFocus()
            scroller.setProperty('contentY', 0)
            QTest.qWait(55)
            self.move(panel)
            self.assertEqual(title.property('text'), 'Краткое описание')
            self.assertIn('Tab', description.property('text'))
            panel_top = panel.mapToScene(QPointF(0, 0)).y()
            self.assertLess(scroller.mapToScene(scroller.boundingRect().bottomLeft()).y(), panel_top)
            self.assertLessEqual(panel.mapToScene(panel.boundingRect().bottomLeft()).y(), height)
            self.assertGreater(panel.height(), 80)
            # At full HD the synopsis must use the same inset and width as
            # its surrounding panel, not stop at an arbitrary pixel limit.
            self.assertAlmostEqual(description.mapToItem(panel, QPointF()).x(), 12, delta=1)
            self.assertAlmostEqual(description.width(), panel.width() - 24, delta=1)
            self.assertEqual(description.property('font').pixelSize(), font_size)
            self.assertGreater(description.property('lineHeight'), font_size)
            first_card = cards[0].parentItem().parentItem()
            self.assertLessEqual(first_card.mapToScene(first_card.boundingRect().bottomLeft()).y(), panel_top)
            before = (panel.height(), scroller.height(), scroller.property('contentHeight'),
                      [item.mapToScene(QPointF(0, 0)) for item in cards])
            for i, art in enumerate(cards[:min(4, self.shelf.property('columns'))]):
                self.move(art, QPointF(art.width() / 2, 55))
                self.assertEqual(title.property('text'), titles[i])
                self.assertEqual(description.property('text') == 'Нет описания', not descriptions[titles[i]])
                self.assertGreaterEqual(description.property('maximumLineCount'), 2 if width == 1020 else 3)
                if descriptions[titles[i]] and width < 1920:
                    self.assertTrue(description.property('truncated'))
                self.assertAlmostEqual(description.width(), panel.width() - 24, delta=1)
                self.assertEqual((panel.height(), scroller.height(), scroller.property('contentHeight'),
                                  [item.mapToScene(QPointF(0, 0)) for item in cards]), before)
            self.move(panel)
            # Focus still reveals card controls when the second row is offscreen.
            target = self.named('pick-more')[-1]
            target.forceActiveFocus(Qt.TabFocusReason)
            QTest.qWait(40)
            self.assertEqual(title.property('text'), titles[-1])
            self.assertLessEqual(target.mapToScene(target.boundingRect().bottomLeft()).y(), panel_top)
            self.assertEqual(self.app._pick_request, request)

    def test_online_payload_localization_and_no_repeat_requests_on_hover(self):
        self.addCleanup(set_language, 'ru')
        row = dict(displayTitle='Synthetic overview', overview='A small adventure. <b>Not markup.</b>',
                   genres=[], yearText='', url='https://www.themoviedb.org/tv/912')
        old = dict(row, displayTitle='Missing synopsis', overview='', url='https://www.themoviedb.org/tv/913')
        self.app._all_views = []
        with patch.object(self.app.tmdb, 'discover_picks', return_value=([row, old], 0)) as provider, \
                patch.object(self.app.tmdb, 'pick_synopsis', return_value=("", "en-US")) as details:
            self.window.setProperty('picksState', {'external': True, 'kind': 'series'})
            self.app.navigate('picks')
            shelf = self.find('objectName', 'recommendation-shelf')
            self.wait_for(lambda: not shelf.property('loading'))
            self.window.resize(1400, 900)
            QTest.qWait(55)
            self.app.setFeature('spoilers', True)
            description = self.find('objectName', 'pick-preview-description')
            panel = self.find('objectName', 'pick-preview')
            self.app.setLanguage('en')
            # A language change legitimately refreshes the recommendation scope.
            self.wait_for(lambda: not shelf.property('loading'))
            QTest.qWait(50)
            # The catalog has two entries, but the provider's seen set can skip
            # both after refreshing. Explicit replay reopens them.
            if not self.named('pick-art'):
                self.click(self.find('objectName', 'picks-empty-retry'))
                self.wait_for(lambda: not shelf.property('loading'))
            request_count = provider.call_count
            self.assertEqual(len(self.named('pick-title')), 2)
            self.find('objectName', 'picks-local').forceActiveFocus()
            self.move(panel)
            self.assertIn('Hover over', description.property('text'))
            for i, title in enumerate(self.named('pick-title')):
                self.move(self.named('pick-art')[i], QPointF(50, 50))
                expected = row['overview'] if title.property('text') == row['displayTitle'] else 'No description'
                self.wait_for(lambda: description.property('text') == expected)
            self.assertEqual(provider.call_count, request_count)
            details.assert_called_once()

    def test_removed_card_and_empty_filter_do_not_leave_a_stale_description(self):
        self.prepare()
        panel = self.find('objectName', 'pick-preview')
        self.move(panel)
        target = self.named('pick-more')[-1]
        target.forceActiveFocus(Qt.TabFocusReason)
        title = self.find('objectName', 'pick-preview-title')
        previous = title.property('text')
        QTest.keyClick(self.window, Qt.Key_Space)
        hide = self.find('objectName', 'pick-hidden')
        hide.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.wait_for(lambda: len(self.named('pick-art')) == BATCH - 1)
        self.assertNotEqual(title.property('text'), previous)
        self.click(self.find('objectName', 'picks-anime'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertFalse(panel.isVisible())
        self.assertFalse(self.named('pick-preview-title'))

    def test_legacy_anime_hover_loads_async_and_reuses_disposable_cache(self):
        self.app._all_views = []
        self.app._by_id = {}
        row = dict(displayTitle='Legacy anime', genres=[], yearText='',
                   url='https://www.themoviedb.org/tv/912')
        key = json.dumps(("anime", "ru-RU", 0, (), 1), ensure_ascii=False)
        pc.write_page(self.app.tmdb, key, [row], 0, self.app.tmdb.cache_epoch)
        movie_key = json.dumps(("anime", "ru-RU", ("movie", 0), (), 1), ensure_ascii=False)
        pc.write_page(self.app.tmdb, movie_key, [], 0, self.app.tmdb.cache_epoch)
        started, release = threading.Event(), threading.Event()
        def details(*args, **kwargs):
            started.set()
            release.wait(3)
            return "Recovered synopsis.", "en-US"
        try:
            with patch.object(self.app.tmdb, 'discover_picks') as provider, \
                    patch.object(self.app.tmdb, 'pick_synopsis', side_effect=details) as fetch:
                self.window.setProperty('picksState', {'external': True, 'kind': 'anime'})
                self.app.navigate('picks')
                shelf = self.find('objectName', 'recommendation-shelf')
                self.wait_for(lambda: not shelf.property('loading'))
                provider.assert_not_called()
                self.window.resize(1400, 900)
                QTest.qWait(55)
                self.find('objectName', 'picks-anime').forceActiveFocus()
                panel = self.find('objectName', 'pick-preview')
                self.move(panel)
                fetch.assert_not_called()
                art = self.find('objectName', 'pick-art')
                description = self.find('objectName', 'pick-preview-description')
                # A pointer passing over an item must never start a request.
                self.move(art, QPointF(50, 50))
                self.move(panel)
                QTest.qWait(300)
                fetch.assert_not_called()
                self.move(art, QPointF(50, 50))
                self.wait_for(started.is_set)
                self.assertEqual(shelf.property('overviewStatus'), 'loading')
                self.assertFalse(shelf.property('loading'))
                release.set()
                self.wait_for(lambda: description.property('text') == 'Recovered synopsis.')
                self.move(panel)
                self.move(art, QPointF(50, 50))
                self.assertEqual(description.property('text'), 'Recovered synopsis.')
                fetch.assert_called_once()
                self.assertEqual(pc.read_page(self.app.tmdb, key)[1][0]['overview'],
                                 'Recovered synopsis.')
        finally:
            release.set()
            if self.app._picks_engine:
                self.app._picks_engine.close()
                self.wait_for(lambda: not self.app._picks_engine.overviews.running)
