"""Bounded connectivity probes, independent of catalogue/cache service state."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request


def probe_http(url: str, headers: dict[str, str] | None = None, accept_json: bool = True, *, user_agent, timeout) -> dict[str, Any]:
    started = time.monotonic()
    request_headers = {"User-Agent": user_agent, "Accept": "application/json" if accept_json else "*/*"}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(4096)
            code = response.status
        latency = int((time.monotonic() - started) * 1000)
        ok = 200 <= code < 300
        return {
            "ok": ok,
            "label": "Доступен" if ok else "Ошибка API",
            "status": "ok" if ok else f"http_{code}",
            "http_status": code,
            "latency_ms": latency,
            "detail": f"HTTP {code}",
        }
    except urllib.error.HTTPError as exc:
        latency = int((time.monotonic() - started) * 1000)
        code = int(exc.code)
        if code in (401, 403):
            label, status = "Ошибка авторизации", "unauthorized"
        else:
            label, status = "Ошибка API", f"http_{code}"
        return {
            "ok": False, "label": label, "status": status,
            "http_status": code, "latency_ms": latency, "detail": f"HTTP {code}",
        }
    except (TimeoutError, OSError, urllib.error.URLError) as exc:
        latency = int((time.monotonic() - started) * 1000)
        reason = getattr(exc, "reason", exc)
        is_timeout = isinstance(reason, TimeoutError) or "timed out" in str(reason).lower()
        return {
            "ok": False,
            "label": "Таймаут" if is_timeout else "Нет соединения",
            "status": "timeout" if is_timeout else "network",
            "http_status": None,
            "latency_ms": latency,
            "detail": "Сервер не ответил вовремя" if is_timeout else "Сетевая ошибка",
        }


def probe_providers(service, *, probe, read_token, base_url, timeout) -> dict[str, Any]:
    """Проверяет TMDB, TheIntroDB и AniSkip. Возвращает только статусы, без секретов."""

    def probe_tmdb() -> dict[str, Any]:
        token = service._token() if service is not None else read_token("")
        if not token:
            return {
                "ok": False, "label": "Нет токена", "status": "no_token",
                "http_status": None, "latency_ms": 0,
                "detail": "Файл intro_skip/.env не содержит TMDB_BEARER_TOKEN",
            }
        params = urllib.parse.urlencode({"language": service.locale if service is not None else "ru-RU"})
        result = probe(f"{base_url}/configuration?{params}", {"Authorization": "Bearer " + token})
        if result["status"] == "http_404":
            # Другой безопасный эндпоинт, если /configuration недоступен.
            result = probe(f"{base_url}/tv/1399?{params}", {"Authorization": "Bearer " + token})
        return result

    def probe_theintrodb() -> dict[str, Any]:
        params = urllib.parse.urlencode({
            "tmdb_id": 1399, "season": 2, "episode": 6, "duration_ms": 3239456,
        })
        return probe(f"https://api.theintrodb.org/v4/media?{params}")

    def probe_aniskip() -> dict[str, Any]:
        params = urllib.parse.urlencode([
            ("types[]", "op"), ("types[]", "ed"), ("types[]", "recap"), ("episodeLength", 1447),
        ])
        return probe(f"https://api.aniskip.com/v2/skip-times/16498/5?{params}")

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = {
            "tmdb": pool.submit(probe_tmdb),
            "theintrodb": pool.submit(probe_theintrodb),
            "aniskip": pool.submit(probe_aniskip),
        }
        providers: dict[str, Any] = {}
        for name, future in futures.items():
            try:
                providers[name] = future.result(timeout=timeout + 3)
            except Exception as exc:  # noqa: BLE001
                providers[name] = {
                    "ok": False, "label": "Нет соединения", "status": "network",
                    "http_status": None, "latency_ms": 0, "detail": type(exc).__name__,
                }
    return {"checked_at": int(time.time()), "providers": providers}
