import os
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QObject, QPointF
from PySide6.QtTest import QTest
from ui_fixture import WindowTests
import i18n


class ProgramSizeUI(WindowTests):
    def test_program_size_and_credits(self):
        self.addCleanup(i18n.set_language, 'ru')
        self.app.setFeature('online', False)
        with patch('installation_size.installed_bytes', return_value=8*1024*1024):
            for lang, size in (('ru', '8.0 МБ'), ('en', '8.0 MB')):
                self.app.setLanguage(lang)
                self.app.navigate('status')
                QTest.qWait(70)
                label = self.window.findChild(QObject, 'programSize')
                self.assertIsNotNone(label)
                self.assertEqual(label.property('text'), size)
                notice = self.window.findChild(QObject, 'tmdbCreditNotice')
                self.assertIn('not endorsed', notice.property('text'))
                for width, height in ((1020, 700), (1400, 900)):
                    self.window.resize(width, height)
                    QTest.qWait(80)
                    node = label.parentItem()
                    while node and node.property('contentHeight') is None:
                        node = node.parentItem()
                    if node:
                        node.setProperty('contentY', node.property('contentY') + label.mapToScene(QPointF()).y() - 350)
                    QTest.qWait(50)
                    output = os.environ.get('PROGRAM_SIZE_SCREENSHOTS')
                    if output:
                        self.window.grabWindow().save(str(Path(output) / f'{lang}-{width}.png'))
        with patch('installation_size.installed_bytes', return_value=None):
            self.app.setLanguage('ru')
            self.app.navigate('status')
            self.assertEqual(self.window.findChild(QObject, 'programSize').property('text'), 'Размер неизвестен')
