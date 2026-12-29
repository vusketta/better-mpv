"""The CI runner must fail even when unittest does not count a worker exception."""
import io
import threading
import unittest
from unittest.mock import patch

from suite_check import run_suite


class SuiteCheckTests(unittest.TestCase):
    def test_worker_failure_is_not_reported_as_success(self):
        class Synthetic(unittest.TestCase):
            def runTest(self):
                def fail():
                    raise RuntimeError("synthetic worker failure")
                worker = threading.Thread(target=fail, name="synthetic-failure")
                worker.start()
                worker.join(2)
                self.assertFalse(worker.is_alive())

        stream = io.StringIO()
        with patch("threading.excepthook") as original:
            self.assertFalse(run_suite(unittest.TestSuite([Synthetic()]), stream=stream))
            original.assert_called_once()
            self.assertIs(threading.excepthook, original)
        self.assertIn("Uncaught background-thread exceptions: 1", stream.getvalue())
        self.assertIn("synthetic-failure: RuntimeError", stream.getvalue())

    def test_clean_suite_succeeds(self):
        class Synthetic(unittest.TestCase):
            def runTest(self):
                pass

        stream = io.StringIO()
        self.assertTrue(run_suite(unittest.TestSuite([Synthetic()]), stream=stream))
        self.assertNotIn("Uncaught background-thread exceptions", stream.getvalue())
