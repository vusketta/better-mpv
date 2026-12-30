"""Recommendation filters are independent of saved taste and use actual results."""
import threading
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ui_fixture import WindowTests, walk
from i18n import set_language


class PickFilterTests(WindowTests):
    def named(self, name):
        return [v for v in walk(self.window.contentItem()) if v.objectName() == name]

    def titles(self):
        return {item.property('text') for item in self.named('pick-title')}

    def prepare(self):
        sample = self.app._all_views[0]
        entries = [
            ('Drama title', 'series', ['Драма', 'Drama'], '12+'),
            ('Other drama', 'series', ['Drama'], '18+'),
            ('Comedy title', 'series', ['Comedy'], '12+'),
            ('Mixed title', 'series', ['триллер', 'Комедия'], '16+'),
            ('Thriller title', 'series', ['Thriller'], ''),
            ('Movie title', 'movie', ['Action'], '6+'),
        ]
        self.app._all_views = [dict(sample, id=f'filter-{i}', linkedId='', kind=kind,
                                    displayTitle=title, manualWatched=False, watchedCount=0,
                                    posterUrl='', genres=genres, ageRating=age)
                               for i, (title, kind, genres, age) in enumerate(entries)]
        self.app._by_id = {row['id']: row for row in self.app._all_views}
        self.app.journal.save('favoriteGenres', ['Drama'])
        self.app.optionsChanged.emit()
        self.window.setProperty('picksState', {'external': False, 'kind': 'series'})
        self.app.navigate('picks')
        self.shelf = self.find('objectName', 'recommendation-shelf')
        self.wait_for(lambda: not self.shelf.property('loading'))

    def option(self, key):
        return next(v for v in self.named('pick-genre') if v.property('genreKey') == key)

    def genres(self):
        self.click(self.find('objectName', 'picks-genre-filter'))
        return [v.property('genreKey') for v in self.named('pick-genre')]

    def age(self, value):
        self.click(self.find('objectName', 'picks-age-filter'))
        self.click(self.find('objectName', 'pick-age-' + value))
        self.wait_for(lambda: not self.shelf.property('loading'))

    def test_multi_select_apply_cancel_and_combined_age_filter(self):
        self.prepare()
        initial = {'Drama title', 'Other drama', 'Comedy title', 'Mixed title', 'Thriller title'}
        self.assertEqual(self.titles(), initial)
        self.assertEqual(self.find('objectName', 'picks-genre-filter').property('text'), 'Жанры: Все')
        request = self.app._pick_request
        self.assertEqual(set(self.genres()), {'drama', 'comedy', 'thriller'})
        self.click(self.option('drama'))
        self.click(self.option('comedy'))
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(40)
        self.assertFalse(self.named('pick-genre'))
        self.assertEqual(self.app._pick_request, request)
        self.assertEqual(self.titles(), initial)
        self.assertTrue(self.find('objectName', 'picks-genre-filter').hasActiveFocus())
        self.genres()
        self.assertFalse(self.option('drama').property('checked'))
        self.option('drama').forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.click(self.option('comedy'))
        self.assertEqual(self.app._pick_request, request)
        self.click(self.find('objectName', 'pick-genre-apply'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        QTest.qWait(40)
        # Every request increments once for cancel and once for submit.
        self.assertEqual(self.app._pick_request, request + 2)
        self.assertEqual(self.titles(), initial - {'Thriller title'})
        self.assertEqual(self.find('objectName', 'picks-genre-filter').property('text'), 'Жанры: 2')
        self.assertEqual(self.app.favoriteGenres, ['Drama'])
        self.age('12+')
        self.assertEqual(self.titles(), {'Drama title', 'Comedy title'})
        self.assertTrue(self.find('objectName', 'picks-age-filter').property('checked'))
        self.assertEqual(self.find('objectName', 'picks-age-filter').property('text'), 'Возраст: 12+')
        # New scope cannot browse another filter's history.
        self.assertFalse(self.find('objectName', 'picks-back').isEnabled())
        self.genres()
        self.click(self.find('objectName', 'pick-genre-reset'))
        self.click(self.find('objectName', 'pick-genre-apply'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertFalse(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertEqual(self.titles(), {'Drama title', 'Comedy title'})
        self.age('unknown')
        self.assertEqual(self.titles(), {'Thriller title'})
        self.assertEqual(self.app.favoriteGenres, ['Drama'])

    def test_filter_state_per_kind_and_localized_popup_geometry(self):
        self.addCleanup(set_language, 'ru')
        self.prepare()
        self.genres()
        self.click(self.option('drama'))
        self.click(self.find('objectName', 'pick-genre-apply'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.age('18+')
        self.assertEqual(self.titles(), {'Other drama'})
        self.click(self.find('objectName', 'picks-movie'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertEqual(self.titles(), {'Movie title'})
        self.assertFalse(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertFalse(self.find('objectName', 'picks-age-filter').property('checked'))
        self.click(self.find('objectName', 'picks-series'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertTrue(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertTrue(self.find('objectName', 'picks-age-filter').property('checked'))
        # Online is another scope; the isolated fixture has no provider token.
        self.click(self.find('objectName', 'picks-online'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertFalse(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertFalse(self.find('objectName', 'picks-age-filter').property('checked'))
        self.click(self.find('objectName', 'picks-local'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertTrue(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertTrue(self.find('objectName', 'picks-age-filter').property('checked'))
        self.app.navigate('library')
        QTest.qWait(25)
        self.app.navigate('picks')
        self.shelf = self.find('objectName', 'recommendation-shelf')
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertTrue(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertTrue(self.find('objectName', 'picks-age-filter').property('checked'))
        # A language refresh can rebuild views in the real app. The canonical
        # filter key must survive that change even if labels are translated.
        for width, height in ((1020, 700), (1400, 900), (1920, 1080)):
            self.window.resize(width, height)
            QTest.qWait(50)
            self.genres()
            for choice in self.named('pick-genre'):
                self.assertGreaterEqual(choice.mapToScene(choice.boundingRect().topLeft()).x(), 0)
                self.assertLessEqual(choice.mapToScene(choice.boundingRect().bottomRight()).x(), width)
            self.click(self.find('objectName', 'pick-genre-cancel'))
        # Do not let a real rescan replace this intentionally synthetic DTO.
        # The real language/locale signals and genre options still update.
        with patch.object(self.app, '_language_changed'):
            self.app.setLanguage('en')
            self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertTrue(self.find('objectName', 'picks-age-filter').property('text').startswith('Age:'))
        self.assertEqual(self.find('objectName', 'picks-genre-filter').property('text'), 'Genres: Drama')
        self.genres()
        self.assertTrue(self.option('drama').property('checked'))
        self.assertEqual(self.find('objectName', 'pick-genre-apply').property('text'), 'Apply')
        self.click(self.find('objectName', 'pick-genre-cancel'))

    def test_empty_age_filter_offers_clear_without_losing_genre(self):
        self.prepare()
        self.genres()
        self.click(self.option('drama'))
        self.click(self.find('objectName', 'pick-genre-apply'))
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.age('0+')
        self.assertTrue(self.find('objectName', 'picks-empty').isVisible())
        self.assertIn('возрастом', self.find('objectName', 'picks-empty-title').property('text'))
        self.assertIn('не у всех', self.find('objectName', 'picks-empty-description').property('text'))
        reset = self.find('objectName', 'picks-empty-age-reset')
        self.assertTrue(reset.isVisible())
        self.click(reset)
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertFalse(self.find('objectName', 'picks-age-filter').property('checked'))
        self.assertTrue(self.find('objectName', 'picks-genre-filter').property('checked'))
        self.assertEqual(self.titles(), {'Drama title', 'Other drama'})

    def test_age_error_removes_stale_scope_and_reset_restores_normal_results(self):
        self.prepare()
        self.assertEqual(len(self.titles()), 5)
        with patch('picks.Engine._build', return_value=([], 'Synthetic age provider failure', 0)):
            self.age('12+')
            self.assertTrue(self.shelf.property('failed'))
            self.assertEqual(self.titles(), set())
            self.assertTrue(self.find('objectName', 'picks-empty').isVisible())
            self.assertEqual(self.find('objectName', 'picks-empty-description').property('text'),
                             'Synthetic age provider failure')
        reset = self.find('objectName', 'picks-age-reset')
        self.assertTrue(reset.isVisible())
        self.click(reset)
        self.wait_for(lambda: not self.shelf.property('loading'))
        self.assertFalse(self.shelf.property('failed'))
        self.assertEqual(len(self.titles()), 5)

    def test_age_partial_card_displays_approximation_and_clear(self):
        self.prepare()
        card = dict(identity='local:synthetic-age', key='synthetic-age',
                    title='International rating', kind='series', year='2021', genres='Drama',
                    url='', poster='', rating='', reason='', reasonGenre='', ageRating='16+',
                    ageRatingRegion='US', ageRatingLabel='TV-14')
        with patch('picks.Engine._build', return_value=([card], '', 2)):
            self.age('16+')
            self.assertEqual(self.titles(), {'International rating'})
            self.assertTrue(self.find('objectName', 'pick-meta').property('text').startswith('≈16+'))
            self.assertTrue(self.find('objectName', 'picks-age-reset').isVisible())
            self.assertTrue(self.find('objectName', 'picks-next').isEnabled())

    def test_partial_online_age_continuation_fills_shelf_without_recording_skips(self):
        self.check_partial_online_continuation('18+')

    def test_partial_online_unfiltered_continuation_fills_shelf_without_recording_skips(self):
        self.check_partial_online_continuation('')

    def check_partial_online_continuation(self, age):
        from pick_feedback import SKIP_OPTION
        from picks import BATCH, Engine
        rows = [dict(identity=f'tmdb:tv:{i + 1}', key='',
                     title=f'Age match {i + 1}', kind='series', year='2021',
                     genres='Drama', url=f'https://www.themoviedb.org/tv/{i + 1}',
                     poster='', posterSource='', rating='', reason='',
                     reasonGenre='', ageRating='18+', ageRatingRegion='US',
                     ageRatingLabel='TV-MA', overview='Synthetic description')
                for i in range(BATCH + 1)]
        self.app.settings['features']['online'] = True
        self.window.setProperty('picksState', {'external': True, 'kind': 'series',
                                'filters': {'online:series': {'age': age}}})
        calls = []

        def sparse(engine, req, **kwargs):
            if kwargs.get('warm'):
                return [], '', 0
            calls.append((req.page, req.limit, req.age))
            return {1: ([], '', 2), 2: (rows[:1], '', 3), 3: ([], '', 4),
                    4: (rows[1:BATCH], '', 5), 5: (rows[BATCH:], '', 0)}[req.page]

        with patch.object(Engine, '_build', autospec=True, side_effect=sparse):
            self.app.navigate('picks')
            self.shelf = self.find('objectName', 'recommendation-shelf')
            self.wait_for(lambda: not self.shelf.property('loading'))
            self.assertTrue(self.find('objectName', 'picks-empty').isVisible())
            QTest.qWait(50)  # Wait for the empty-state row to finish layout.
            button = self.find('objectName', 'picks-empty-retry')
            self.assertTrue(button.isEnabled())
            self.assertTrue(self.shelf.property('scopeReady'))
            self.assertEqual(self.shelf.property('nextPage'), 2)
            self.click(button)
            self.wait_for(lambda: len(calls) >= 2)
            self.wait_for(lambda: not self.shelf.property('loading'))
            self.assertEqual(self.titles(), {rows[0]['title']}, (calls, self.shelf.property('errorText')))
            self.assertTrue(self.shelf.property('canFillBatch'))
            self.assertIn(f'(1/{BATCH})', self.find('objectName', 'picks-status').property('text'))
            first = self.find('objectName', 'pick-title')
            # Even another empty provider page must retain the first match.
            self.click(self.find('objectName', 'picks-next'))
            self.wait_for(lambda: not self.shelf.property('loading'))
            self.assertEqual(self.titles(), {rows[0]['title']})
            self.assertTrue(self.shelf.property('emptyPage'))
            self.assertTrue(self.shelf.property('canFillBatch'))
            self.assertNotIn(SKIP_OPTION, self.app.journal.options)
            self.click(self.find('objectName', 'picks-next'))
            self.wait_for(lambda: not self.shelf.property('loading'))
            self.assertEqual(self.titles(), {row['title'] for row in rows[:BATCH]})
            self.assertEqual(self.named('pick-title')[0], first)
            self.assertFalse(self.find('objectName', 'picks-back').isEnabled())
            self.assertNotIn(SKIP_OPTION, self.app.journal.options)
            self.assertFalse(self.shelf.property('canFillBatch'))
            self.assertEqual(calls, [(1, BATCH, age), (2, BATCH, age),
                                     (3, BATCH - 1, age), (4, BATCH - 1, age)])
            # Once full, the existing explicit skip and normal pager remain.
            self.click(self.find('objectName', 'picks-next'))
            self.wait_for(lambda: not self.shelf.property('loading'))
            self.assertEqual(self.titles(), {rows[-1]['title']})
            self.assertTrue(self.find('objectName', 'picks-back').isEnabled())
            self.assertEqual(len(self.app.journal.options[SKIP_OPTION]), BATCH)
            self.assertEqual(calls[-1], (5, BATCH, age))

    def test_clear_age_while_loading_ignores_stale_provider_reply(self):
        self.prepare()
        from picks import Engine
        original = Engine._build
        entered, release = threading.Event(), threading.Event()

        def delayed(engine, req, **kwargs):
            if req.age:
                entered.set()
                release.wait(5)
                return [], 'Late synthetic age failure', 0
            return original(engine, req, **kwargs)

        try:
            with patch.object(Engine, '_build', autospec=True, side_effect=delayed):
                self.click(self.find('objectName', 'picks-age-filter'))
                self.click(self.find('objectName', 'pick-age-12+'))
                self.wait_for(lambda: entered.is_set())
                self.assertTrue(self.shelf.property('loading'))
                self.assertIn('возрастные рейтинги', self.find('objectName', 'picks-status').property('text'))
                self.assertFalse(any(t for t in self.titles()))
                reset = self.find('objectName', 'picks-age-reset')
                self.assertTrue(reset.isEnabled())
                self.click(reset)
                release.set()
                self.wait_for(lambda: not self.shelf.property('loading'))
                QTest.qWait(80)
                self.assertFalse(self.shelf.property('failed'))
                self.assertFalse(self.shelf.property('ageFilter'))
                self.assertEqual(len(self.titles()), 5)
        finally:
            release.set()

    def test_long_genre_menu_reveals_keyboard_focus_above_footer(self):
        sample = self.app._all_views[0]
        row = dict(sample, id='long-genre-list', kind='series', displayTitle='Genre sample',
                   linkedId='', watchedCount=0, manualWatched=False, posterUrl='',
                   genres=['Драма', 'Комедия', 'Фантастика', 'Приключения', 'Детектив',
                           'Боевик', 'Вестерн', 'Семейный', 'Документальный', 'История',
                           'Ужасы', 'Триллер', 'Криминал', 'Мелодрама', 'Фэнтези', 'Мультфильм'])
        self.app._all_views = [row]
        self.app._by_id = {row['id']: row}
        self.window.setProperty('picksState', {'external': False, 'kind': 'series'})
        self.window.resize(1020, 700)
        self.app.navigate('picks')
        shelf = self.find('objectName', 'recommendation-shelf')
        self.wait_for(lambda: not shelf.property('loading'))
        self.genres()
        scroller = self.find('objectName', 'pick-genre-scroll')
        options = self.named('pick-genre')
        self.assertGreater(len(options), 10)
        self.assertGreater(scroller.property('contentHeight'), scroller.height())
        last = options[-1]
        last.forceActiveFocus(Qt.TabFocusReason)
        QTest.qWait(35)
        self.assertGreater(scroller.property('contentY'), 0)
        bottom = last.mapToScene(last.boundingRect().bottomLeft()).y()
        self.assertLessEqual(bottom, scroller.mapToScene(scroller.boundingRect().bottomLeft()).y() + 1)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.assertTrue(last.property('checked'))
        QTest.keyClick(self.window, Qt.Key_Escape)
        QTest.qWait(25)
        self.assertFalse(self.find('objectName', 'picks-genre-filter').property('checked'))
