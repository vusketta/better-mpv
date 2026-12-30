import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import installation_size as sizes


class InstallationSizeTests(unittest.TestCase):
    def test_exact_owned_assets_and_runtime_exclude_personal_data(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / 'config'
            venv = root / 'private' / '.venv'
            runtime = root / 'private' / 'python-runtime'
            def put(path, content):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                return len(content)
            manifest = config / 'gui/installed-files.txt'
            expected = put(manifest, b'gui/main.py\ngui/alias.py\ngui/missing.py\ngui/cache/evil.py\nintro_skip/mappings.json\n../outside.py\n')
            expected += put(config / 'gui/main.py', b'abcd')
            os.link(config / 'gui/main.py', config / 'gui/alias.py')
            put(config / 'gui/cache/evil.py', b'cache' * 100)
            put(config / 'intro_skip/mappings.json', b'personal' * 100)
            put(config / 'watch.json', b'personal' * 100)
            put(root / 'outside.py', b'outside' * 100)
            expected += put(runtime / '.runtime-layout', b'2')
            expected += put(runtime / 'pythonw.exe', b'python')
            expected += put(runtime / 'Lib/site-packages/better-mpv-venv.pth', b'../../../.venv/Lib/site-packages\n')
            expected += put(venv / 'pyvenv.cfg', b'venv')
            expected += put(venv / 'Lib/site-packages/pkg.py', b'dependency')
            put(venv / 'Lib/__pycache__/cached.pyc', b'cache' * 100)
            try:
                (venv / 'linked').symlink_to(root, target_is_directory=True)
            except OSError:
                pass
            self.assertEqual(sizes.measure(config, runtime / 'pythonw.exe'), expected)
            self.assertIsNone(sizes.measure(root / 'missing', runtime / 'pythonw.exe'))
            orphan = root / 'orphan'
            put(orphan / 'gui/installed-files.txt', b'gui/missing.py')
            self.assertIsNone(sizes.measure(orphan, runtime / 'pythonw.exe'))
            self.assertEqual(sizes.measure(config, root / 'system/python.exe'), manifest.stat().st_size + 4)

    def test_legacy_portable_runtime_only_counts_exact_linked_sibling(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / 'config'
            runtime = root / 'release/python-runtime'
            site = root / 'release/.venv/Lib/site-packages'
            def put(path, content):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                return len(content)
            assets = put(config / 'gui/installed-files.txt', b'gui/main.py') + put(config / 'gui/main.py', b'code')
            runtime_bytes = sum(put(runtime / name, b'synthetic') for name in ('.runtime-source', 'python.exe', 'pythonw.exe', 'python313.dll'))
            deps = put(site / 'PySide6/qt.dll', b'qt')
            put(root / 'outside/.venv/Lib/site-packages/personal.dat', b'personal'*100)
            link = runtime / 'Lib/site-packages/better-mpv-venv.pth'
            link_bytes = put(link, b'../../../.venv/Lib/site-packages\n')
            self.assertEqual(sizes.measure(config, runtime / 'pythonw.exe'), assets + runtime_bytes + link_bytes + deps)
            put(link, b'../../../../outside/.venv/Lib/site-packages')
            self.assertEqual(sizes.measure(config, runtime / 'pythonw.exe'), assets)
            malicious = put(link, b'import os')
            self.assertEqual(sizes.measure(config, runtime / 'pythonw.exe'), assets)
            marker = put(runtime / '.runtime-layout', b'2')
            self.assertEqual(sizes.measure(config, runtime / 'pythonw.exe'), assets + runtime_bytes + malicious + marker)

    def test_no_manifest_no_runtime_walk(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(sizes.os, 'scandir', side_effect=AssertionError):
            self.assertIsNone(sizes.measure(Path(temp), Path(temp) / '.venv/Scripts/python.exe'))
