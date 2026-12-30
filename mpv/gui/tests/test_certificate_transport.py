"""Offline keepalive transport and common HTTP injection-path regression tests."""
import io
import ssl
import http.client
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest
from unittest.mock import patch, Mock
import urllib.error

import certificate_transport as transport
import tmdb


URL = "https://api.themoviedb.org/3/tv/123/content_ratings"
MOVIE = "https://api.themoviedb.org/3/movie/456/release_dates"
HEADERS = {"Authorization": "Bearer synthetic-test", "Accept": "application/json"}


class Socket:
    def __init__(self):
        self.timeouts = []
        self.closed = False

    def settimeout(self, value):
        assert value > 0
        self.timeouts.append(value)

    def fileno(self):
        return -1 if self.closed else 1


class Response:
    def __init__(self, body=b'{"id":123}', *, status=200, will_close=False, length=None):
        self.body = io.BytesIO(body)
        self.length = len(body) if length is None else length
        self.status = status
        self.will_close = will_close

    def read1(self, size):
        block = self.body.read(size)
        self.length -= len(block)
        return block

    read = read1

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.body.close()


class Connection:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.sock = None
        self.requests = []
        self.closes = 0

    def request(self, method, path, headers):
        if self.sock is None:
            self.sock = Socket()
        self.requests.append((method, path, headers))

    def getresponse(self):
        result = next(self.responses)
        if isinstance(result, BaseException):
            raise result
        if result.will_close:
            self.sock.closed = True
            self.sock = None
        return result

    def close(self):
        self.closes += 1
        if self.sock is not None:
            self.sock.closed = True
            self.sock = None


class CertificateTransportTests(unittest.TestCase):
    def setUp(self):
        self.pool = transport.CertificatePool()
        self.addCleanup(self.pool.close)
        proxies = patch.object(transport.urllib.request, "getproxies", return_value={})
        self.proxies = proxies.start()
        self.addCleanup(proxies.stop)

    def get(self, url=URL, timeout=1, limit=1024, headers=None):
        return self.pool.read_json(url, HEADERS if headers is None else headers, timeout, limit)

    def test_exact_host_path_and_header_allowlist(self):
        with patch.object(transport.http.client, "HTTPSConnection") as constructor:
            for url in (URL + "?key=x", URL + "#fragment", URL.replace("https:", "http:"),
                        URL.replace("api.themoviedb.org", "api.themoviedb.org.evil"),
                        URL.replace("api.themoviedb.org", "api.themoviedb.org@evil"),
                        URL.replace("api.themoviedb.org", "api.themoviedb.org:443"),
                        URL.replace("/123/", "/0/"), URL.replace("/123/", "/01/"),
                        URL.replace("content_ratings", "release_dates"),
                        URL.replace("/123/", "/123/../"), URL + "\n"):
                self.assertFalse(transport.allowed(url), url)
                with self.assertRaises(transport.CertificateError):
                    self.get(url)
            for header in ("Host", "Proxy-Authorization", "Connection"):
                with self.assertRaises(transport.CertificateError):
                    self.get(headers={header: "not allowed"})
            constructor.assert_not_called()
        self.assertTrue(transport.allowed(URL))
        self.assertTrue(transport.allowed(MOVIE))

    def test_sequential_gets_reuse_one_verified_https_connection_to_same_host(self):
        conn = Connection([Response(), Response(b'{"id":456}'), Response()])
        with patch.object(transport.http.client, "HTTPSConnection", return_value=conn) as constructor:
            self.assertEqual(self.get(), {"id": 123})
            self.assertEqual(self.get(MOVIE), {"id": 456})
            self.assertEqual(self.get(), {"id": 123})
        constructor.assert_called_once()
        self.assertEqual(constructor.call_args.args, (transport.HOST,))
        self.assertNotIn("context", constructor.call_args.kwargs)  # Normal verified default context.
        self.assertEqual([r[:2] for r in conn.requests], [
            ("GET", "/3/tv/123/content_ratings"), ("GET", "/3/movie/456/release_dates"),
            ("GET", "/3/tv/123/content_ratings")])
        self.assertEqual(conn.closes, 0)
        self.assertTrue(all(0 < value <= 1 for value in conn.sock.timeouts))
        self.pool.close()
        self.assertEqual(conn.closes, 1)

    def test_reused_dropped_connection_retries_at_most_once(self):
        first = Connection([Response(), http.client.RemoteDisconnected()])
        second = Connection([Response()])
        with patch.object(transport.http.client, "HTTPSConnection", side_effect=[first, second]) as constructor:
            self.get()
            self.assertEqual(self.get(), {"id": 123})
        self.assertEqual(constructor.call_count, 2)
        self.assertEqual(first.closes, 1)
        self.assertEqual(len(second.requests), 1)
        # Fresh connection failures never retry.
        self.pool.close()
        self.pool = transport.CertificatePool()
        self.addCleanup(self.pool.close)
        broken = Connection([http.client.RemoteDisconnected()])
        with patch.object(transport.http.client, "HTTPSConnection", return_value=broken) as constructor:
            with self.assertRaisesRegex(transport.CertificateError, "RemoteDisconnected"):
                self.get()
        constructor.assert_called_once()
        self.assertEqual(broken.closes, 1)

    def test_no_retry_for_timeout_http_status_invalid_json_or_incomplete_response(self):
        failures = [
            (TimeoutError("secret-ish ignored"), "TimeoutError"),
            (Response(status=429), "HTTP 429"),
            (Response(status=302), "HTTP 302"),
            (Response(b"not-json"), "invalid JSON"),
            (Response(b'{"id":123}', length=999), "incomplete JSON response"),
            (Response(b"x" * 2048), "too large"),
        ]
        for failure, expected in failures:
            with self.subTest(expected=expected):
                pool = transport.CertificatePool()
                self.addCleanup(pool.close)
                conn = Connection([Response(), failure])
                with patch.object(transport.http.client, "HTTPSConnection", return_value=conn) as construct:
                    pool.read_json(URL, HEADERS, 1, 1024)
                    with self.assertRaisesRegex(transport.CertificateError, expected) as error:
                        pool.read_json(URL, HEADERS, 1, 1024)
                construct.assert_called_once()
                self.assertEqual(conn.closes, 1)
                self.assertNotIn("secret-ish", str(error.exception))
                self.assertNotIn("synthetic-test", str(error.exception))

    def test_server_connection_close_and_idle_expiry_open_fresh_socket(self):
        first = Connection([Response(will_close=True)])
        second = Connection([Response()])
        third = Connection([Response()])
        with patch.object(transport.http.client, "HTTPSConnection", side_effect=[first, second, third]) as constructor:
            self.get()
            self.get()
            with patch.object(transport, "IDLE_TTL", -1):
                self.get()
        self.assertEqual(constructor.call_count, 3)
        self.assertEqual(first.closes, 1)
        self.assertEqual(second.closes, 1)

    def test_proxy_configuration_rechecked_and_uses_standard_opener_no_direct_retry(self):
        conn = Connection([Response()])
        opener = Mock()
        opener.open.return_value = Response()
        with patch.object(transport.http.client, "HTTPSConnection", return_value=conn) as constructor, \
                patch.object(transport.urllib.request, "build_opener", return_value=opener) as factory:
            self.get()
            self.proxies.return_value = {"https": "http://proxy.invalid:8080"}
            self.get()
            self.assertEqual(conn.closes, 1)
            constructor.assert_called_once()
            self.assertEqual(factory.call_args.args, (transport._NoRedirect,))
            self.assertIsNone(transport._NoRedirect().redirect_request(None))
            self.assertEqual(opener.open.call_args.args[0].full_url, URL)
            opener.open.side_effect = urllib.error.HTTPError(URL, 302, "redirect", {}, io.BytesIO())
            with self.assertRaisesRegex(transport.CertificateError, "HTTP 302"):
                self.get()
            constructor.assert_called_once()

    def test_pool_peak_three_and_queued_request_respects_deadline(self):
        entered = threading.Semaphore(0)
        release = threading.Event()
        connections = []
        class Blocking(Connection):
            def getresponse(self):
                entered.release()
                if not release.wait(2):
                    raise TimeoutError()
                return Response()
        def create(*a, **k):
            conn = Blocking([])
            connections.append(conn)
            return conn
        with patch.object(transport.http.client, "HTTPSConnection", side_effect=create):
            with ThreadPoolExecutor(max_workers=4) as executor:
                futures = [executor.submit(self.get, timeout=1.5) for _ in range(3)]
                try:
                    for _ in futures:
                        self.assertTrue(entered.acquire(timeout=1))
                    start = time.monotonic()
                    with self.assertRaisesRegex(transport.CertificateError, "TimeoutError"):
                        self.get(timeout=.05)
                    self.assertLess(time.monotonic() - start, .3)
                    self.assertEqual(len(connections), transport.MAX_CONNECTIONS)
                finally:
                    release.set()
                self.assertEqual([f.result() for f in futures], [{"id": 123}] * 3)
        self.assertEqual(len(self.pool.idle), transport.MAX_CONNECTIONS)
        self.assertEqual(self.pool.leased, 0)

    def test_slow_stream_stops_at_deadline_and_does_not_reuse_socket(self):
        class SlowResponse(Response):
            def read1(self, size):
                time.sleep(.045)
                return super().read1(size)
        conn = Connection([SlowResponse()])
        with patch.object(transport.http.client, "HTTPSConnection", return_value=conn) as constructor:
            with self.assertRaisesRegex(transport.CertificateError, "TimeoutError"):
                self.get(timeout=.02)
        constructor.assert_called_once()
        self.assertEqual(conn.closes, 1)
        self.assertEqual(self.pool.idle, [])

    def test_stdlib_http_response_read1_handles_framing_and_truncation(self):
        class Wire:
            def __init__(self, data):
                self.data = data

            def makefile(self, mode):
                return io.BytesIO(self.data)

        def response(headers, body):
            result = http.client.HTTPResponse(Wire(
                b"HTTP/1.1 200 OK\r\n" + headers + b"\r\n\r\n" + body))
            result.begin()
            return result
        data = b'{"id":123}'
        for headers, body in (
                (b"Content-Length: 10", data),
                (b"Transfer-Encoding: chunked", b'A\r\n' + data + b'\r\n0\r\n\r\n'),
                (b"Connection: close", data)):
            with self.subTest(headers=headers), response(headers, body) as reply:
                self.assertEqual(self.pool._read_limited(reply, time.monotonic() + 1, 1024), data)
        with response(b"Content-Length: 12", data) as reply:
            with self.assertRaisesRegex(transport.CertificateError, "incomplete JSON response"):
                self.pool._read_limited(reply, time.monotonic() + 1, 1024)

    def test_stdlib_default_https_context_validates_server_identity_without_network(self):
        conn = http.client.HTTPSConnection(transport.HOST)
        try:
            self.assertTrue(conn._context.check_hostname)
            self.assertEqual(conn._context.verify_mode, ssl.CERT_REQUIRED)
            self.assertIsNone(conn.sock)
        finally:
            conn.close()

    def test_only_certificate_urls_use_pooled_transport_through_http_json(self):
        with patch.object(transport, "POOL") as pool, \
                patch.object(tmdb.urllib.request, "urlopen", return_value=Response(b'{"ordinary":true}')) as ordinary:
            pool.read_json.return_value = {"certificate": True}
            self.assertEqual(tmdb.http_json(URL, HEADERS), {"certificate": True})
            ordinary.assert_not_called()
            self.assertEqual(pool.read_json.call_args.args[0], URL)
            self.assertEqual(tmdb.http_json("https://api.themoviedb.org/3/discover/tv"), {"ordinary": True})
            ordinary.assert_called_once()
            pool.read_json.assert_called_once()
