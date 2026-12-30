"""Bounded keep-alive for the two typed TMDB certificate GET endpoints only."""

import atexit
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request


HOST = "api.themoviedb.org"
URL_PREFIX = "https://" + HOST
_ENDPOINT = re.compile(r"https://api[.]themoviedb[.]org/3/(?:movie/[1-9][0-9]{0,15}/release_dates|tv/[1-9][0-9]{0,15}/content_ratings)")
MAX_CONNECTIONS = 3
IDLE_TTL = 30.
_CHUNK = 16384
_STALE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError,
          http.client.RemoteDisconnected, http.client.CannotSendRequest, http.client.NotConnected)


class CertificateError(Exception):
    """Sanitized transport message; never carries a response body or headers."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def allowed(url):
    return isinstance(url, str) and _ENDPOINT.fullmatch(url) is not None


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("certificate request deadline")
    return remaining


class CertificatePool:
    """Exclusive leases; idle + leased sockets never exceed MAX_CONNECTIONS."""

    def __init__(self):
        self.condition = threading.Condition()
        self.idle = []
        self.leased = 0
        self.closed = False

    @staticmethod
    def _close(connection):
        if connection is not None:
            try:
                connection.close()
            except (OSError, http.client.HTTPException):
                pass

    def close(self):
        with self.condition:
            self.closed = True
            for connection, _ in self.idle:
                self._close(connection)
            self.idle.clear()
            self.condition.notify_all()

    def _lease(self, deadline):
        with self.condition:
            while not self.closed and self.leased >= MAX_CONNECTIONS:
                self.condition.wait(_remaining(deadline))
            if self.closed:
                raise CertificateError("certificate transport closed")
            _remaining(deadline)
            self.leased += 1
            while self.idle:
                connection, stamp = self.idle.pop()
                if time.monotonic() - stamp <= IDLE_TTL and connection.sock is not None:
                    return connection
                self._close(connection)
            return None

    def _release(self, connection):
        with self.condition:
            if self.closed or connection is None or connection.sock is None:
                self._close(connection)
            else:
                self.idle.append((connection, time.monotonic()))
            self.leased -= 1
            self.condition.notify()

    @staticmethod
    def _read_limited(response, deadline, limit, sock=None):
        chunks = []
        size = 0
        length = getattr(response, "length", None)
        if isinstance(length, int) and length > limit:
            raise CertificateError("JSON response too large")
        # HTTPResponse.read1 performs at most one buffered read, letting us
        # check/update the remaining deadline between chunks. The urllib
        # proxy response also exposes read1; ordinary read is its fallback.
        read = getattr(response, "read1", None) or response.read
        while True:
            remaining = _remaining(deadline)
            if sock is not None and sock.fileno() >= 0:
                sock.settimeout(remaining)
            block = read(min(_CHUNK, limit - size + 1))
            if not block:
                if isinstance(getattr(response, "length", None), int) and response.length > 0:
                    raise CertificateError("incomplete JSON response")
                _remaining(deadline)
                return b"".join(chunks)
            size += len(block)
            if size > limit:
                raise CertificateError("JSON response too large")
            chunks.append(block)

    @staticmethod
    def _decode(body):
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except (ValueError, RecursionError):
            raise CertificateError("invalid JSON") from None

    def read_json(self, url, headers, timeout, limit):
        if not allowed(url):
            raise CertificateError("invalid certificate URL")
        # Never pass a caller's Host or proxy credentials into the direct
        # connection. Certificates need only the ordinary JSON and bearer
        # headers; the connection constructs its own fixed Host.
        if any(name.lower() not in ("authorization", "accept", "user-agent") for name in headers):
            raise CertificateError("invalid certificate headers")
        deadline = time.monotonic() + timeout
        connection = None
        leased = False
        keep = False
        try:
            connection = self._lease(deadline)
            leased = True
            # Re-evaluate the system/env proxy on every request. Any proxy
            # configuration goes through urllib's standard proxy machinery;
            # never open a direct socket to work around that setting.
            proxies = urllib.request.getproxies()
            if any(proxies.get(protocol) for protocol in ("https", "http", "all")):
                self._close(connection)
                connection = None
                request = urllib.request.Request(url, headers=headers)
                with urllib.request.build_opener(_NoRedirect).open(request, timeout=_remaining(deadline)) as response:
                    if response.status != 200:
                        raise CertificateError(f"HTTP {response.status}")
                    payload = self._decode(self._read_limited(response, deadline, limit))
                    _remaining(deadline)
                    return payload
            reused = connection is not None
            for attempt in range(2 if reused else 1):
                try:
                    if connection is None:
                        # The stdlib's default HTTPS context verifies the
                        # server certificate and the exact fixed hostname.
                        connection = http.client.HTTPSConnection(HOST, timeout=_remaining(deadline))
                    connection.timeout = _remaining(deadline)
                    if connection.sock is not None:
                        connection.sock.settimeout(connection.timeout)
                    connection.request("GET", url[len(URL_PREFIX):], headers=headers)
                    sock = connection.sock
                    if sock is not None:
                        sock.settimeout(_remaining(deadline))
                    with connection.getresponse() as response:
                        if response.status != 200:
                            raise CertificateError(f"HTTP {response.status}")
                        payload = self._decode(self._read_limited(response, deadline, limit, sock))
                        _remaining(deadline)
                        keep = not response.will_close and connection.sock is not None
                        return payload
                except _STALE:
                    self._close(connection)
                    connection = None
                    # A dropped *reused* idempotent GET may be repeated once.
                    # Never retry status failures, TLS or timed-out requests.
                    if attempt or not reused:
                        raise
                    _remaining(deadline)
        except urllib.error.HTTPError as error:
            error.close()
            raise CertificateError(f"HTTP {error.code}") from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
            raise CertificateError(f"network error: {type(error).__name__}") from None
        finally:
            if leased:
                if not keep:
                    self._close(connection)
                    connection = None
                self._release(connection)


POOL = CertificatePool()
atexit.register(POOL.close)
