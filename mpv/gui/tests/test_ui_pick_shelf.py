"""Regression coverage for the native shelf. No real catalogue, artwork or media."""
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from picks import BATCH, identity
from tmdb import MissingPickToken
from ui_fixture import WindowTests, walk


class PickShelfTests(WindowTests):
    def shelf(self):
        return self.find('objectName', 'recommendation-shelf')

    def visible_named(self, name):
        return [v for v in walk(self.window.contentItem()) if v.objectName() == name]

    def rows(self, count):
        sample = self.app._all_views[0]
        self.app._all_views = [
            dict(sample, kind='series', id='shelf-' + str(i), linkedId='', watchedCount=0,
                 manualWatched=False, genres=['Drama'], yearText='2024', posterUrl='',
                 displayTitle='Очень длинное название сериала для проверки экранной полки ' + str(i))
            for i in range(count)
        ]
        self.app._by_id = {row["id"]: row for row in self.app._all_views}

    def open(self, online=False):
        self.window.setProperty('picksState', {'external': online, 'kind': 'series'})
        self.app.navigate('picks')

    def test_art_updates_do_not_rebuild_cards_or_steal_focus(self):
        self.rows(0)
        source = 'https://image.tmdb.org/t/p/w342/shelf-original.jpg'
        old_source = 'https://image.tmdb.org/t/p/w342/shelf-other-language.jpg'
        row = dict(displayTitle='Synthetic', genres=[], yearText='', posterUrl=source,
                   url='https://www.themoviedb.org/tv/912')
        # Supply controlled poster completions; nothing contacts the CDN.
        with patch.object(self.app.tmdb, 'discover_picks', return_value=([row], 0)), \
                patch('pick_cache.PosterQueue.schedule'):
            self.open(online=True)
            self.wait_for(lambda: not self.shelf().property('loading'))
            book = self.find('objectName', 'pick-bookmark')
            art = self.find('objectName', 'pick-art')
            book.forceActiveFocus()
            self.assertEqual(art.property('path'), '')
            path = self.root / 'offline-poster.png'
            image = QImage(120, 180, QImage.Format_RGB32)
            image.fill(Qt.blue)
            self.assertTrue(image.save(str(path)))
            self.app.pickPosterReady.emit('not-this-title', source, path.as_uri())
            self.app.pickPosterReady.emit(identity(row), old_source, path.as_uri())
            self.assertEqual(art.property('path'), '')
            self.app.pickPosterReady.emit(identity(row), source, path.as_uri())
            self.wait_for(lambda: art.property('path') == path.as_uri())
            self.assertTrue(book.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key_Space)
            self.assertTrue(self.app.watchlist)
            self.assertFalse(self.visible_named('pick-title'))

    def test_explicit_replay_small_local_library_keeps_bookmark(self):
        self.rows(1)
        self.open()
        self.wait_for(lambda: not self.shelf().property('loading'))
        book = self.find('objectName', 'pick-bookmark')
        book.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key_Space)
        self.assertIn(self.app._all_views[0]['id'], self.app.watchlist)
        # Replaying a tiny, exhausted collection is an explicit action.
        self.click(self.find('objectName', 'picks-restart'))
        self.wait_for(lambda: not self.shelf().property('loading'))
        self.assertEqual(len(self.visible_named('pick-title')), 1)
        self.assertTrue(self.find('objectName', 'pick-bookmark').property('checked'))

    def test_native_shelf_fits_long_titles_and_keyboard_reveals_next_row(self):
        self.rows(BATCH)
        self.open()
        self.wait_for(lambda: not self.shelf().property('loading'))
        for width, height in ((1020, 700), (1400, 900)):
            self.window.resize(width, height)
            scroller = self.find('objectName', 'picks-scroll')
            scroller.setProperty('contentY', 0)
            QTest.qWait(40)
            covers = self.visible_named('pick-art')
            self.assertEqual(len(covers), BATCH)
            self.assertTrue(all(abs(p.height() - 1.5 * p.width()) <= 1 for p in covers))
            cols = self.shelf().property('columns')
            self.assertGreaterEqual(cols, 4)
            self.assertLess(cols, BATCH)
            top = self.visible_named('pick-primary')[0]
            top.forceActiveFocus()
            self.assertLess(top.mapToScene(top.boundingRect().bottomLeft()).y(), height)
            target = self.visible_named('pick-more')[-1]
            target.forceActiveFocus()
            QTest.qWait(35)
            self.assertGreater(scroller.property('contentY'), 0)
            self.assertLessEqual(target.mapToScene(target.boundingRect().bottomLeft()).y(), height)
            QTest.keyClick(self.window, Qt.Key_Space)
            self.assertTrue(self.find('objectName', 'pick-watched').hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key_Escape)
            self.wait_for(target.hasActiveFocus)

    def test_explicit_error_retries_with_keyboard_and_filters_survive_navigation(self):
        self.rows(0)
        row = dict(displayTitle='Synthetic discovery', genres=[], yearText='',
                   url='https://www.themoviedb.org/tv/912')
        with patch.object(self.app.tmdb, 'discover_picks', side_effect=MissingPickToken('missing')):
            self.open(online=True)
            self.wait_for(lambda: self.shelf().property('failed'))
            self.assertTrue(self.find('objectName', 'picks-empty').isVisible())
            self.assertEqual(self.shelf().property('errorText'), 'Токен TMDB не найден')
        # Failed provider cursors back off briefly before retrying.
        QTest.qWait(1100)
        with patch.object(self.app.tmdb, 'discover_picks', return_value=([row], 0)):
            retry = self.find('objectName', 'picks-empty-retry')
            retry.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Space)
            self.wait_for(lambda: not self.shelf().property('loading'))
            self.assertEqual(self.find('objectName', 'pick-title').property('text'), row['displayTitle'])
            self.assertTrue(self.find('objectName', 'pick-primary').isEnabled())
            self.assertEqual(self.find('objectName', 'pick-art').property('path'), '')
        self.click(self.find('objectName', 'picks-local'))
        self.click(self.find('objectName', 'picks-anime'))
        self.app.navigate('library'); QTest.qWait(25)
        self.app.navigate('picks')
        self.wait_for(lambda: not self.shelf().property('loading'))
        self.assertTrue(self.find('objectName', 'picks-local').property('checked'))
        self.assertTrue(self.find('objectName', 'picks-anime').property('checked'))
        self.assertFalse(self.shelf().property('exhausted'))
        self.assertFalse(self.visible_named('picks-empty-retry'))

    def test_empty_provider_page_is_not_a_repeat_or_exhaustion(self):
        def card(tag):
            return dict(identity='local:' + tag, key=tag, title=tag, kind='series', year='',
                        genres='', url='', poster='', rating='', reason='', reasonGenre='')
        # A provider cursor may move past multiple pages of already-known items.
        result = {1: ([], '', 2), 2: ([card('first')], '', 3),
                  3: ([], '', 4), 4: ([card('last')], '', 0)}
        with patch('picks.Engine._build', side_effect=lambda req, **kw: result[req.page]):
            self.open()
            self.wait_for(lambda: not self.shelf().property('loading'))
            self.assertTrue(self.shelf().property('emptyPage'))
            self.assertFalse(self.shelf().property('exhausted'))
            continuation = self.find('objectName', 'picks-empty-retry')
            self.assertEqual(continuation.property('text'), 'Показать ещё')
            continuation.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Space)
            self.wait_for(lambda: any(t.property('text') == 'first' for t in self.visible_named('pick-title')))
            forward = self.find('objectName', 'picks-next')
            forward.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Space)
            self.wait_for(lambda: self.shelf().property('emptyPage'))
            self.assertEqual(self.find('objectName', 'pick-title').property('text'), 'first')
            self.assertIn('нет новых', self.find('objectName', 'picks-status').property('text'))
            forward.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key_Space)
            self.wait_for(lambda: any(t.property('text') == 'last' for t in self.visible_named('pick-title')))

    def test_missing_token_falls_back_only_on_unselected_first_visit(self):
        self.rows(2)
        with patch.object(self.app.tmdb, 'discover_picks', side_effect=MissingPickToken('missing')) as provider:
            self.app.navigate('picks')
            self.wait_for(lambda: not self.shelf().property('loading') and not self.shelf().property('external'))
            self.assertTrue(provider.called)
            self.assertFalse(self.shelf().property('failed'))
            self.assertEqual(len(self.visible_named('pick-title')), 2)
