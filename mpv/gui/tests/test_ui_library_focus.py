"""Real native keyboard, mouse, and popup navigation of the virtualized library."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest

from ui_fixture import WindowTests, walk


def all_items(item):
    yield item
    for child in item.childItems():
        yield from all_items(child)


class LibraryFocusTests(WindowTests):
    def grid(self):
        return self.find('objectName', 'library-grid')

    def seed_rows(self, count=72):
        app = self.app
        app.setFeature('online', False)
        app.navigate('library')
        template = dict(app._all_views[1])
        app._publish_views([
            dict(template, id=f'fake-{i}', linkedId='', folder=f'Fiction {i:03d}',
                 displayTitle=f'Fiction {i:03d}', canContinue=False,
                 watchedCount=0, hasProgress=False, completed=False)
            for i in range(count)
        ])
        QTest.qWait(70)

    def focus_row(self):
        item = self.window.activeFocusItem()
        row = item
        while row and row.objectName() != 'library-poster-row':
            row = row.parentItem()
        return item, row

    def inside(self):
        item, row = self.focus_row()
        if not item or not row or row.property('pooled'):
            return False
        grid = self.grid()
        viewport = grid.mapRectToScene(grid.boundingRect()).adjusted(-1, -1, 1, 1)
        return viewport.contains(item.mapRectToScene(item.boundingRect()))

    def tab(self, reverse=False):
        old = self.window.activeFocusItem()
        QTest.keyClick(self.window, Qt.Key_Tab, Qt.ShiftModifier if reverse else Qt.NoModifier)
        self.wait_for(lambda: self.window.activeFocusItem() is not old and self.inside())
        item, row = self.focus_row()
        self.assertTrue(item.isEnabled())
        self.assertFalse(row.property('pooled'))
        return row.property('index')

    def test_tab_backtab_and_resize_reveal_without_replacing_focused_item(self):
        self.seed_rows()
        self.window.resize(1020, 700)
        QTest.qWait(40)
        grid = self.grid()
        first = next(v for v in walk(self.window.contentItem())
                     if v.objectName() == 'poster-card' and v.property('title') == 'Fiction 000')
        first.forceActiveFocus(Qt.TabFocusReason)
        self.assertTrue(self.inside())
        start = grid.property('contentY')
        forward = [self.tab() for _ in range(70)]
        self.assertEqual(forward, sorted(forward))
        self.assertGreater(max(forward), 10)
        self.assertGreater(grid.property('contentY'), start)
        target, _ = self.focus_row()

        for width, height in ((1400, 900), (1920, 1080), (1020, 700)):
            self.window.resize(width, height)
            # Let the native polish pass reposition recycled delegates.
            QTest.qWait(70)
            self.wait_for(self.inside)
            self.assertIs(self.window.activeFocusItem(), target)

        before = grid.property('contentY')
        backward = [self.tab(reverse=True) for _ in range(45)]
        self.assertEqual(backward, sorted(backward, reverse=True))
        self.assertLess(grid.property('contentY'), before)

        # A wide viewport still has many rows in this synthetic catalogue.
        self.window.resize(1920, 1080)
        QTest.qWait(70)
        self.wait_for(self.inside)
        wide = [self.tab() for _ in range(70)]
        self.assertGreater(max(wide), grid.property('columns'))
        self.assertTrue(self.inside())

    def test_short_window_reveals_buttons_on_oversized_cards(self):
        # Reproduce the logical window of an 800px offscreen display at 150%.
        self.window.resize(1020, 485)
        self.seed_rows(60)
        grid = self.grid()
        viewport = grid.mapRectToScene(grid.boundingRect())
        first = self.find('title', 'Fiction 000')
        self.assertGreater(first.height(), viewport.height())
        first.forceActiveFocus(Qt.TabFocusReason)

        def revealed():
            item, row = self.focus_row()
            if not row or row.property('pooled') or not item.isEnabled():
                return False
            if item.objectName() != 'poster-card':
                return self.inside()
            rect = item.mapRectToScene(item.boundingRect())
            return (rect.left() >= viewport.left() - 1 and rect.right() <= viewport.right() + 1
                    and rect.top() <= viewport.top() + 1 and rect.bottom() >= viewport.bottom() - 1)

        for _ in range(36):
            old = self.window.activeFocusItem()
            QTest.keyClick(self.window, Qt.Key_Tab)
            self.wait_for(lambda: self.window.activeFocusItem() is not old and revealed())
        self.assertGreater(grid.property('contentY'), 0)

    def test_filter_removes_pooled_cards_from_focus_and_accessibility(self):
        # Full-card containment needs a viewport taller than a poster.
        self.window.resize(1020, 700)
        self.seed_rows(60)
        first = next(v for v in walk(self.window.contentItem())
                     if v.objectName() == 'poster-card' and v.property('title') == 'Fiction 000')
        first.forceActiveFocus(Qt.TabFocusReason)
        for _ in range(36):
            self.tab()
        search = self.find('placeholderText', 'Поиск по библиотеке')
        search.forceActiveFocus(Qt.TabFocusReason)
        for char in 'Fiction 004':
            QTest.keyClick(self.window, Qt.Key(ord(char.upper())))
        def visible_titles():
            return [v.property('title') for v in walk(self.window.contentItem())
                    if v.objectName() == 'poster-card']

        # The model count changes synchronously; GridView withdraws pooled
        # delegates on the next polish. Wait for the actual on-screen result.
        self.wait_for(lambda: self.app.librarySize == 1 and self.grid().property('atYBeginning')
                      and visible_titles() == ['Fiction 004'])
        self.assertTrue(search.hasActiveFocus())
        rows = [v for v in all_items(self.grid()) if v.objectName() == 'library-poster-row']
        for row in rows:
            if row.property('pooled'):
                self.assertFalse(row.isVisible())
                self.assertFalse(row.isEnabled())
        cards = [v for v in walk(self.window.contentItem()) if v.objectName() == 'poster-card']
        self.assertEqual([v.property('title') for v in cards], ['Fiction 004'])
        card, = cards
        self.assertTrue(card.property('activeFocusOnTab'))
        accessible = QAccessible.queryAccessibleInterface(card)
        self.assertEqual(accessible.role(), QAccessible.Role.Button)
        self.assertIn('Fiction 004', accessible.text(QAccessible.Text.Name))
        card.forceActiveFocus(Qt.TabFocusReason)
        self.wait_for(self.inside)
        self.tab()

        # Empty and reset filters must leave no stale keyboard-focusable title.
        search.forceActiveFocus(Qt.TabFocusReason)
        self.app.setFilter('status', 'Просмотрено')
        self.wait_for(lambda: self.app.librarySize == 0 and not any(
            v.objectName() == 'poster-card' for v in walk(self.window.contentItem())
        ))
        self.app.setFilter('', '')
        self.app.clearSearch()
        self.wait_for(lambda: self.app.librarySize == 60 and self.grid().property('atYBeginning'))
        first = next(v for v in walk(self.window.contentItem())
                     if v.objectName() == 'poster-card' and v.property('title') == 'Fiction 000')
        first.forceActiveFocus(Qt.TabFocusReason)
        self.tab()

    def test_mouse_and_priority_popup_do_not_scroll_grid(self):
        app = self.app
        app.setFeature('online', False)
        app.navigate('library')
        self.window.resize(1020, 700)
        QTest.qWait(60)
        grid = self.grid()
        key = app.libraryCard(grid.property('columns'))['id']
        bookmark = self.find('objectName', 'bookmark-' + key)
        bottom = grid.mapRectToScene(grid.boundingRect()).bottom()
        # Click the visible part of a button at the bottom edge of the viewport.
        current = bookmark.mapRectToScene(bookmark.boundingRect())
        grid.setProperty('contentY', grid.property('contentY') + current.center().y() - (bottom - 7))
        QTest.qWait(60)
        before = grid.property('contentY')
        self.click(bookmark)
        self.assertIn(key, app.watchlist)
        self.assertFalse(bookmark.property('visualFocus'))
        app.optionsChanged.emit()
        QTest.qWait(50)
        self.assertAlmostEqual(grid.property('contentY'), before, delta=1)

        # Priority menus live in the application overlay. Their keyboard focus
        # must not be interpreted as a card focus or make the grid jump.
        app.journal.save('watchlist', [row['id'] for row in app._all_views])
        app.optionsChanged.emit()
        app.navigate('watchlist')
        QTest.qWait(65)
        key = app.libraryCard(grid.property('columns'))['id']
        priority = self.find('objectName', 'backlog-priority-' + key)
        priority.forceActiveFocus(Qt.TabFocusReason)
        self.wait_for(self.inside)
        old_scroll = grid.property('contentY')
        QTest.keyClick(self.window, Qt.Key_Space)
        choice = self.find('objectName', 'backlog-set-high')
        choice.forceActiveFocus(Qt.TabFocusReason)
        QTest.qWait(35)
        self.assertAlmostEqual(grid.property('contentY'), old_scroll, delta=1)
        QTest.keyClick(self.window, Qt.Key_Space)
        self.wait_for(lambda: app.watchlistPriorities.get(key) == 'high')
        self.assertAlmostEqual(grid.property('contentY'), old_scroll, delta=1)
