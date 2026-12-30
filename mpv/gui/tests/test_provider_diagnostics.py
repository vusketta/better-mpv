"""Probe compatibility: synthetic inputs, no live credentials or provider requests."""
import urllib.error
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import tmdb


class ProviderDiagnosticsTests(unittest.TestCase):
    def test_legacy_probe_patch_point_and_tmdb_404_fallback(self):
        def probe(url, headers=None):
            if "/configuration?" in url:
                return {"status": "http_404", "ok": False}
            return {"status": "ok", "ok": True}
        with patch("tmdb._probe_http", side_effect=probe) as request, \
                patch("tmdb.read_token_file", return_value="offline-test"):
            result = tmdb.probe_providers(None)
        self.assertEqual(set(result["providers"]), {"tmdb", "theintrodb", "aniskip"})
        self.assertTrue(all(p["ok"] for p in result["providers"].values()))
        self.assertEqual(request.call_count, 4)
        tmdb_calls = [c for c in request.call_args_list if c.args[0].startswith(tmdb.TMDB_BASE)]
        self.assertEqual(len(tmdb_calls), 2)
        self.assertEqual([urlparse(c.args[0]).path for c in tmdb_calls],
                         ["/3/configuration", "/3/tv/1399"])
        for call in tmdb_calls:
            self.assertEqual(call.args[1], {"Authorization": "Bearer offline-test"})
            self.assertEqual(parse_qs(urlparse(call.args[0]).query)["language"], ["ru-RU"])
        self.assertTrue(all(len(c.args) == 1 for c in request.call_args_list
                            if c not in tmdb_calls))
        self.assertNotIn("offline-test", repr(result))

    def test_no_token_does_not_probe_tmdb_and_other_errors_remain_sanitized(self):
        def probe(url):
            if "aniskip" in url:
                raise RuntimeError("sensitive exception string")
            return {"status": "ok", "ok": True}
        service = SimpleNamespace(_token=lambda: "", locale="en-US")
        with patch("tmdb._probe_http", side_effect=probe) as request:
            result = tmdb.probe_providers(service)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(result["providers"]["tmdb"]["status"], "no_token")
        self.assertEqual(result["providers"]["aniskip"]["detail"], "RuntimeError")
        self.assertNotIn("sensitive exception string", repr(result))

    def test_http_probe_keeps_timeout_user_agent_status_and_error_contract(self):
        url = "https://example.invalid/probe"
        context = Mock()
        response = context.__enter__ = Mock(return_value=Mock(status=204))
        context.__exit__ = Mock(return_value=False)
        with patch("tmdb.urllib.request.urlopen", return_value=context) as get, \
                patch("tmdb.PROBE_TIMEOUT", 2.5):
            result = tmdb._probe_http(url, {"X-Synthetic": "value"}, accept_json=False)
        self.assertTrue(result["ok"])
        self.assertEqual((result["status"], result["http_status"], result["detail"]),
                         ("ok", 204, "HTTP 204"))
        self.assertGreaterEqual(result["latency_ms"], 0)
        response.return_value.read.assert_called_once_with(4096)
        request = get.call_args.args[0]
        self.assertEqual(request.get_header("User-agent"), tmdb.UA)
        self.assertEqual(request.get_header("Accept"), "*/*")
        self.assertEqual(get.call_args.kwargs["timeout"], 2.5)
        for error, status, code in (
                (urllib.error.HTTPError(url, 401, "not authorized", {}, None), "unauthorized", 401),
                (urllib.error.HTTPError(url, 429, "too many", {}, None), "http_429", 429),
                (urllib.error.URLError(TimeoutError("secret")), "timeout", None),
                (OSError("sensitive error"), "network", None)):
            with self.subTest(status=status), patch("tmdb.urllib.request.urlopen", side_effect=error):
                row = tmdb._probe_http(url)
                self.assertFalse(row["ok"])
                self.assertEqual((row["status"], row["http_status"]), (status, code))
                self.assertNotIn("secret", repr(row))
                self.assertNotIn("sensitive error", repr(row))
