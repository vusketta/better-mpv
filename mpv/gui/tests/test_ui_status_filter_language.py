"""Check the real status popup in both interface languages, including its selection."""
from PySide6.QtTest import QTest

import i18n
from ui_fixture import WindowTests, walk


class StatusFilterLanguageTests(WindowTests):
    def open_status(self):
        facet = next(v for v in walk(self.window.contentItem()) if v.property('field') == 'status')
        self.click(facet)

    def option(self, index):
        return self.find('objectName', f'library-filter-option-status-{index}')

    def test_select_and_clear_watch_status_in_both_languages(self):
        app = self.app
        self.addCleanup(i18n.set_language, 'ru')
        app.setFeature('online', False)
        app.navigate('library')
        # Fixture contains 18 series, one in progress. Complete a different one.
        app.markProgress(app.libraryCard(1)['id'], '', -1, True)
        self.assertEqual(app.librarySize, 18)
        for language, labels in (('ru', ['Не начато', 'В процессе', 'Просмотрено']),
                                 ('en', ['Not started', 'In progress', 'Watched'])):
            app.setLanguage(language)
            QTest.qWait(60)
            for index, (label, count) in enumerate(zip(labels, (16, 1, 1)), 1):
                self.open_status()
                choice = self.option(index)
                self.assertEqual(choice.property('text'), label)
                self.click(choice)
                self.assertEqual(app.filters.get('status'), label)
                self.assertEqual(app.librarySize, count)
                self.open_status()
                self.assertTrue(self.option(index).property('checked'))
                self.click(self.option(0))
                self.assertEqual(app.filters, {})
                self.assertEqual(app.librarySize, 18)

    def test_active_status_survives_language_switch_and_checked_row_matches(self):
        app = self.app
        self.addCleanup(i18n.set_language, 'ru')
        app.setFeature('online', False)
        app.navigate('library')
        app.markProgress(app.libraryCard(1)['id'], '', -1, True)
        self.open_status()
        self.click(self.option(3))
        self.assertEqual(app.librarySize, 1)
        key = app.libraryCard(0)['id']

        for language, label in (('en', 'Watched'), ('ru', 'Просмотрено')):
            app.setLanguage(language)
            QTest.qWait(75)
            self.assertEqual(app.filters['status'], label)
            self.assertEqual(app.librarySize, 1)
            self.assertEqual(app.libraryCard(0)['id'], key)
            self.open_status()
            self.assertEqual(self.option(3).property('text'), label)
            self.assertTrue(self.option(3).property('checked'))
            self.assertFalse(self.option(1).property('checked'))
            self.assertFalse(self.option(2).property('checked'))
            # Close by reselecting the same status, keeping the filter active.
            self.click(self.option(3))
        self.click(self.find('hint', 'Сбросить фильтры'))
        self.assertEqual(app.filters, {})
        self.assertEqual(app.librarySize, 18)
