"""Exercise the extracted projection through the actual manual-entry dialog."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from ui_fixture import WindowTests, walk


class ProjectionWindowTests(WindowTests):
    def test_native_manual_title_suggestions_use_local_results(self):
        app = self.app
        app.setFeature('online', False)
        app.navigate('library')
        app.setSearch('Missing synthetic title')
        QTest.qWait(70)
        self.click(self.find('objectName','library-add-missing'))
        title = self.find('placeholderText','Название')
        self.click(title)
        QTest.keyClick(self.window, Qt.Key_A, Qt.ControlModifier)
        for key in (Qt.Key_S,Qt.Key_A,Qt.Key_M,Qt.Key_P,Qt.Key_L,Qt.Key_E):
            QTest.keyClick(self.window,key)
        def present():
            return any(item.property('text') == 'Sample 00' for item in walk(self.window.contentItem()))
        self.wait_for(present)
        self.find('text','Sample 03')
        QTest.keyClick(self.window, Qt.Key_Down)
        QTest.keyClick(self.window, Qt.Key_Return)
        self.assertEqual(title.property('text'),'Sample 01')
        self.assertFalse(app.journal.manual_entries())
