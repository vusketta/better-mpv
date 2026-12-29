"""Run the offline unittest suite, treating uncaught worker errors as failures."""

from pathlib import Path
import sys
import threading
import unittest


def run_suite(suite, *, stream=None):
    """Preserve normal traceback reporting, including for errors off the test thread."""
    errors = []
    previous_hook = threading.excepthook

    def worker_error(args):
        # Do not keep exception values or thread references alive after the test.
        errors.append((args.thread.name if args.thread else "unknown", args.exc_type.__name__))
        previous_hook(args)

    threading.excepthook = worker_error
    try:
        runner = unittest.TextTestRunner(stream=stream, verbosity=2)
        result = runner.run(suite)
    finally:
        threading.excepthook = previous_hook
    if errors:
        print(f"Uncaught background-thread exceptions: {len(errors)}", file=runner.stream)
        for thread, error_type in errors:
            print(f"  {thread}: {error_type}", file=runner.stream)
        return False
    return result.wasSuccessful()


if __name__ == "__main__":
    gui = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(gui))
    suite = unittest.defaultTestLoader.discover(str(gui / "tests"), pattern="test_*.py")
    raise SystemExit(0 if run_suite(suite) else 1)
