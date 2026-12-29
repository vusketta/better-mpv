"""The priority menu is lazy and its full bookmark map is shared by the native UI."""
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import backlog
from ui_fixture import WindowTests, walk


def all_items(item):
    yield item
    for child in item.childItems():
        yield from all_items(child)


class BacklogCacheTests(WindowTests):
    def priority_controls(self):
        return [v for v in all_items(self.window.contentItem())
                if v.objectName().startswith('backlog-priority-')]

    def test_library_never_builds_hidden_priority_menus_or_full_map(self):
        app = self.app
        app.setFeature('online', False)
        app.navigate('library')
        self.window.resize(1400, 900)
        QTest.qWait(70)
        real_keys = [row['id'] for row in app._all_views]
        members = real_keys + [f'synthetic-{i}' for i in range(500)]
        app.journal.save_options({'watchlist': members,
                                  backlog.OPTION: {key: 'high' for key in members[::2]}})
        with patch.object(backlog, 'resolved', wraps=backlog.resolved) as builds:
            app.optionsChanged.emit()
            QTest.qWait(50)
            self.assertEqual(builds.call_count, 0)
        self.assertFalse(self.priority_controls())
        button = self.find('objectName', 'bookmark-' + real_keys[0])
        self.assertTrue(button.property('checked'))
        button.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.assertFalse(button.property('checked'))
        self.assertFalse(self.priority_controls())

    def test_watchlist_and_detail_share_live_priorities_and_keyboard_menu(self):
        app = self.app
        app.setFeature('online', False)
        app.navigate('library')
        keys = [row['id'] for row in app._all_views]
        app.journal.save_options({'watchlist': keys,
                                  backlog.OPTION: {keys[0]: 'low'}})
        app.optionsChanged.emit()
        app.navigate('watchlist')
        QTest.qWait(60)
        key = app.libraryCard(0)['id']
        with patch.object(backlog, 'resolved', wraps=backlog.resolved) as builds:
            app.optionsChanged.emit()
            QTest.qWait(50)
            # PySide's QML binding may fetch a QVariantMap twice on notify,
            # but this is constant, not proportional to the visible posters.
            self.assertGreater(builds.call_count, 0)
            self.assertLessEqual(builds.call_count, 2)
        priority = self.find('objectName', 'backlog-priority-' + key)
        self.assertEqual(priority.property('priority'), app.watchlistPriorities[key])
        self.assertTrue(self.priority_controls())
        priority.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        option = self.find('objectName', 'backlog-set-high')
        option.forceActiveFocus(Qt.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.wait_for(lambda: priority.property('priority') == 'high')
        self.assertTrue(priority.isVisible())
        # Priority changes update the same control and must not tear down the
        # card, its menu or bookmark just because the shared map was refreshed.
        self.assertIs(self.find('objectName', 'backlog-priority-' + key), priority)
        self.wait_for(priority.hasActiveFocus)
        self.assertIn(key, app.watchlist)
        app.openShow(key)
        QTest.qWait(65)
        detail = self.find('objectName', 'backlog-priority-' + key)
        self.assertEqual(detail.property('priority'), 'high')
        bookmark = self.find('objectName', 'bookmark-' + key)
        self.click(bookmark)
        self.assertNotIn(key, app.watchlist)
        self.wait_for(lambda: not self.priority_controls())
        self.click(bookmark)
        self.assertIn(key, app.watchlist)
        self.assertEqual(self.find('objectName', 'backlog-priority-' + key).property('priority'), 'normal')
