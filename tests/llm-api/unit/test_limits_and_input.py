from __future__ import annotations

import asyncio
import json
import sys
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr
from io import StringIO
from ipaddress import ip_address, ip_network
from typing import Any

from support import clean_env

from llm_api.client_address import client_address, is_allowed_host
from llm_api.errors import ApiError, ClientDisconnected, Reason, ServiceError
from llm_api.limits import Capacity, CircuitBreaker, CircuitOpen, ClientRateLimiter, TokenBuckets
from llm_api.request_body import check_content_headers, parse_query, read_body
from llm_api.settings import SettingsError, load_settings

BOUNDS: dict[str, tuple[int, int]] = {
    "LLM_API_MAX_LLM_CALLS": (2, 6),
    "LLM_API_MAX_SEARCHES": (1, 5),
    "LLM_API_MAX_TERMS_PER_STEP": (1, 5),
    "LLM_API_MAX_CANDIDATES_PER_STEP": (1, 20),
    "LLM_API_MAX_OUTPUT_TOKENS": (256, 4096),
    "LLM_API_MAX_RESULTS": (1, 50),
    "LLM_API_LLM_READ_TIMEOUT_SECONDS": (1, 30),
    "LLM_API_WEB_API_TIMEOUT_SECONDS": (1, 10),
    "LLM_API_MAX_OPEN_REQUESTS": (1, 512),
    "LLM_API_WEB_API_CONNECTIONS": (1, 32),
    "LLM_API_CLIENT_RATE_PER_MINUTE": (1, 6000),
    "LLM_API_CLIENT_RATE_BURST": (1, 1000),
    "LLM_API_GLOBAL_RATE_PER_MINUTE": (1, 6000),
    "LLM_API_GLOBAL_RATE_BURST": (1, 1000),
    "LLM_API_BREAKER_FAILURES": (1, 50),
    "LLM_API_BREAKER_SECONDS": (1, 300),
}


class Clock:
    def __init__(self) -> None:
        self.now: float = 0.0

    def __call__(self) -> float:
        return self.now


class SettingsTests(unittest.TestCase):
    def test_defaults_equal_design(self) -> None:
        settings: Any = load_settings(clean_env())
        self.assertEqual(
            (settings.max_llm_calls, settings.max_searches, settings.max_terms_per_step,
             settings.max_candidates_per_step, settings.max_results, settings.body_timeout_seconds, settings.request_timeout_seconds),
            (4, 4, 3, 20, 20, 5, 25),
        )

    def test_missing_required_setting_is_named(self) -> None:
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"):
            with self.subTest(name=name), self.assertRaisesRegex(SettingsError, name):
                load_settings(clean_env({name: ""}))

    def test_numbers_outside_bounds_warn_and_bounds_are_accepted(self) -> None:
        for name, (low, high) in BOUNDS.items():
            for value in (low, high):
                with self.subTest(name=name, value=value):
                    load_settings(clean_env({name: str(value)}))
            for text in (
                str(low - 1), str(high + 1), "x", "1.5", "-1", "+1", " 1", "٣",
                "1234567", str(sys.maxsize + 1),
            ):
                with self.subTest(name=name, text=text):
                    stderr = StringIO()
                    with redirect_stderr(stderr):
                        load_settings(clean_env({name: text}))
                    self.assertIn(f"WARNING: {name}: ", stderr.getvalue())

    def test_invalid_texts_are_refused_without_echoing_the_value(self) -> None:
        cases: dict[str, str] = {
            "ANTHROPIC_API_KEY": "Secret Region!",
            "ANTHROPIC_MODEL": "secret model",
            "WEB_API_BASE_URL": "http://secret:pw@host",
            "LLM_PROVIDER": "secret-provider",
            "LLM_API_ALLOWED_HOSTS": "*.secret",
            "LLM_API_TRUSTED_PROXIES": "0.0.0.0/0",
        }
        for name, value in cases.items():
            with self.subTest(name=name), self.assertRaises(SettingsError) as caught:
                load_settings(clean_env({name: value}))
            self.assertIn(name, str(caught.exception))
            self.assertNotIn(value, str(caught.exception))

class LimitTests(unittest.TestCase):
    def test_bucket_allows_burst_then_waits_then_refills(self) -> None:
        clock: Clock = Clock()
        buckets: TokenBuckets = TokenBuckets(2, 60, 3, clock)
        self.assertEqual([buckets.take(0) for _ in range(4)], [0, 0, 0, 1])
        self.assertEqual(buckets.take(1), 0)
        clock.now = 1.0
        self.assertEqual([buckets.take(0), buckets.take(0)], [0, 1])

    def test_client_limiter_groups_ipv6_by_64_and_mapped_as_ipv4(self) -> None:
        limiter: ClientRateLimiter = ClientRateLimiter(1, 1, Clock(), b"k" * 32)
        self.assertEqual(limiter.take(ip_address("2001:db8::1")), 0)
        self.assertGreater(limiter.take(ip_address("2001:db8::ffff")), 0)
        self.assertEqual(limiter.take(ip_address("192.0.2.7")), 0)
        self.assertGreater(limiter.take(ip_address("::ffff:192.0.2.7")), 0)

    def test_capacity_refuses_beyond_limit(self) -> None:
        capacity: Capacity = Capacity(2)
        self.assertEqual([capacity.try_acquire() for _ in range(3)], [True, True, False])
        capacity.release()
        self.assertTrue(capacity.try_acquire())

    def test_breaker_opens_probes_and_closes(self) -> None:
        clock: Clock = Clock()
        breaker: CircuitBreaker = CircuitBreaker(2, 10, clock)
        for _ in range(2):
            self._fail(breaker, counted=True)
        with self.assertRaises(CircuitOpen), breaker.guard():
            pass
        clock.now = 10.0
        self._fail(breaker, counted=True)
        with self.assertRaises(CircuitOpen), breaker.guard():
            pass
        clock.now = 20.0
        with breaker.guard():
            with self.assertRaises(CircuitOpen), breaker.guard():
                pass
        with breaker.guard():
            pass

    def test_breaker_ignores_uncounted_failures(self) -> None:
        breaker: CircuitBreaker = CircuitBreaker(1, 10, Clock())
        for _ in range(5):
            self._fail(breaker, counted=False)
        with breaker.guard():
            pass

    def _fail(self, breaker: CircuitBreaker, *, counted: bool) -> None:
        with self.assertRaises(ServiceError), breaker.guard():
            raise ServiceError(Reason.LLM_UNAVAILABLE, counts_for_breaker=counted)


class AddressTests(unittest.TestCase):
    def test_host_must_be_single_and_allowed(self) -> None:
        allowed: frozenset[str] = frozenset({"localhost"})
        for value in (b"localhost", b"LOCALHOST:8000"):
            self.assertTrue(is_allowed_host([(b"host", value)], allowed))
        for headers in ([], [(b"host", b"evil")], [(b"host", b"localhost")] * 2, [(b"host", b"localhost.evil")], [(b"host", b"\xff")], [(b"host", b"a" * 256)]):
            self.assertFalse(is_allowed_host(headers, allowed), headers)

    def test_forwarded_address_counts_only_from_trusted_proxy(self) -> None:
        headers: list[tuple[bytes, bytes]] = [(b"x-forwarded-for", b"203.0.113.9, 198.51.100.4")]
        trusted = [ip_network("10.0.0.0/8")]
        self.assertEqual(client_address("192.0.2.1", headers, trusted), ip_address("192.0.2.1"))
        self.assertEqual(client_address("192.0.2.1", headers, []), ip_address("192.0.2.1"))
        self.assertEqual(client_address("10.1.1.1", headers, trusted), ip_address("198.51.100.4"))

    def test_malformed_forwarded_address_gives_peer(self) -> None:
        trusted = [ip_network("10.0.0.0/8")]
        for value in (b"x", b"1.2.3.4, x", b"1" * 1025, b",".join([b"1.2.3.4"] * 21), b"10.2.2.2"):
            got = client_address("10.1.1.1", [(b"x-forwarded-for", value)], trusted)
            self.assertEqual(got, ip_address("10.1.1.1"), value)


class BodyTests(unittest.TestCase):
    def test_accepted_content_headers(self) -> None:
        for value in (b"application/json", b"Application/JSON; charset=utf-8", b'application/json; charset="UTF-8"'):
            check_content_headers([(b"content-type", value), (b"content-length", b"4096")])

    def test_refused_content_headers_have_documented_status(self) -> None:
        json_type: tuple[bytes, bytes] = (b"content-type", b"application/json")
        cases: list[tuple[list[tuple[bytes, bytes]], int]] = [
            ([], 415), ([json_type, json_type], 415), ([(b"content-type", b"text/plain")], 415),
            ([(b"content-type", b"application/json; charset=latin-1")], 415),
            ([json_type, (b"content-encoding", b"gzip")], 415),
            ([json_type, (b"content-length", b"4097")], 413),
            ([json_type, (b"content-length", b"9" * 5000)], 413),
            ([json_type, (b"content-length", b"-1")], 422),
            ([json_type, (b"content-length", b"1"), (b"content-length", b"1")], 422),
        ]
        for headers, status in cases:
            with self.subTest(headers=headers), self.assertRaises(ApiError) as caught:
                check_content_headers(headers)
            self.assertEqual(caught.exception.outcome.status, status)

    def test_body_over_limit_stops_reading_at_once(self) -> None:
        calls: list[int] = []

        async def receive() -> dict[str, Any]:
            calls.append(1)
            return {"type": "http.request", "body": b"x" * 1024, "more_body": True}

        with self.assertRaises(ApiError) as caught:
            self._read(receive)
        self.assertEqual((caught.exception.outcome.status, len(calls)), (413, 5))

    def test_slow_body_is_408_and_disconnect_is_signalled(self) -> None:
        async def silent() -> dict[str, Any]:
            await asyncio.sleep(60)
            return {}

        async def gone() -> dict[str, Any]:
            return {"type": "http.disconnect"}

        with self.assertRaises(ApiError) as caught:
            self._read(silent)
        self.assertEqual(caught.exception.outcome.status, 408)
        with self.assertRaises(ClientDisconnected):
            self._read(gone)

    def test_parse_query_accepts_up_to_200_code_points(self) -> None:
        for text in ("", "a" * 200, "\U0001f600" * 200, "שלום"):
            self.assertEqual(parse_query(json.dumps({"q": text}).encode()), text)

    def test_parse_query_refuses_everything_else_with_422(self) -> None:
        cases: list[bytes] = [
            b"", b"{", b"[]", b"null", b'"q"', b"{}", b'{"q":1}', b'{"q":null}', b'{"q":["a"]}',
            b'{"q":"a","q":"b"}', b'{"q":"a","x":1}', b'{"q":"\\ud800"}', b'{"q":NaN}',
            b'\xff', b'\xef\xbb\xbf{"q":"a"}', b"[" * 4000, b'{"q":"' + b"a" * 201 + b'"}',
        ]
        for body in cases:
            with self.subTest(body=body[:30]), self.assertRaises(ApiError) as caught:
                parse_query(body)
            self.assertEqual(caught.exception.outcome.status, 422)

    def _read(self, receive: Callable[[], Any]) -> bytes:
        async def run() -> bytes:
            return await read_body(receive, asyncio.get_running_loop().time() + 0.05)

        return asyncio.run(run())
