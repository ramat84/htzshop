from __future__ import annotations

import statistics
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

from support import Reply, Service, StandIn, search_then_select, web_api

from llm_api.limits import ClientRateLimiter
from llm_api.text import filter_text

PRODUCT: dict[str, Any] = {"id": "P1", "name": "one", "price": 1, "image_url": "/placeholder"}


def resident_mb(service: Service) -> float:
    status: str = Path(f"/proc/{service.process.pid}/status").read_text()
    line: str = next(item for item in status.splitlines() if item.startswith("VmRSS"))
    return int(line.split()[1]) / 1024


def median_ms(service: Service, query: str, count: int, status: int) -> float:
    values: list[float] = []
    for _ in range(count):
        started: float = time.perf_counter()
        reply: Reply = service.search(query)
        values.append((time.perf_counter() - started) * 1000)
        assert reply.status == status, f"expected {status}, got {reply.status}"
    return statistics.median(values)


class ServicePerformanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.llm: StandIn = StandIn(search_then_select(["one"], ["P1"]))
        self.addCleanup(self.llm.close)
        self.web: StandIn = StandIn(web_api(PRODUCT))
        self.addCleanup(self.web.close)

    def start(self, **settings: str) -> Service:
        service: Service = Service(self.llm.url, self.web.url, settings)
        self.addCleanup(service.stop)
        return service

    def test_medians_meet_the_design_targets(self) -> None:
        service: Service = self.start()
        median_ms(service, "!", 50, 400)
        median_ms(service, "a", 10, 200)
        empty: float = median_ms(service, "!", 200, 400)
        full: float = median_ms(service, "a", 100, 200)
        print(f"median ms: no LLM call {empty:.2f}, two-call search {full:.2f}")
        self.assertLess(empty, 20)
        self.assertLess(full, 100)

    def test_flood_of_refused_requests_keeps_memory_within_20_mb(self) -> None:
        service: Service = self.start(LLM_API_CLIENT_RATE_PER_MINUTE="60", LLM_API_CLIENT_RATE_BURST="20")
        for _ in range(300):
            service.search("!")
        before: float = resident_mb(service)
        for number in range(4000):
            service.search("!", {"X-Forwarded-For": f"10.{number >> 8}.{number & 255}.1"})
        after: float = resident_mb(service)
        print(f"resident MB under refused flood: {before:.1f} to {after:.1f}")
        self.assertLess(after - before, 20)

    def test_concurrent_searches_stay_within_the_limit_and_answer_correctly(self) -> None:
        lock: threading.Lock = threading.Lock()
        active: list[int] = [0, 0]
        answer = search_then_select(["one"], ["P1"])

        def llm(request: Any) -> Any:
            with lock:
                active[0] += 1
                active[1] = max(active)
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            return answer(request)

        self.llm.answer = llm
        service: Service = self.start(LLM_API_MAX_CONCURRENT_SEARCHES="4")
        with ThreadPoolExecutor(16) as pool:
            replies: list[Reply] = list(pool.map(lambda _: service.search("a"), range(80)))
        self.assertLessEqual(active[1], 4)
        self.assertTrue({reply.status for reply in replies} <= {200, 503})
        self.assertIn(200, {reply.status for reply in replies})
        for reply in replies:
            self.assertEqual(reply.json["results"], [PRODUCT] if reply.status == 200 else [])


class UnitPerformanceTests(unittest.TestCase):
    def test_100000_addresses_do_not_grow_the_limiter(self) -> None:
        limiter: ClientRateLimiter = ClientRateLimiter(60, 20, time.monotonic, b"k" * 32)
        arrays: list[Any] = [limiter._buckets._levels, limiter._buckets._updated]
        before: list[int] = [len(item) for item in arrays]
        for number in range(100_000):
            limiter.take(IPv4Address(number))
        self.assertEqual([len(item) for item in arrays], before)

    def test_filter_time_grows_linearly(self) -> None:
        for piece in ("a", "'", "a'", "e\u0301", "\u0301", "\u202e", " "):
            times: list[float] = []
            for size in (4000, 32000):
                text: str = piece * (size // len(piece))
                times.append(min(_timed(text) for _ in range(5)))
            with self.subTest(piece=ascii(piece)):
                self.assertLess(times[1], max(times[0], 0.0005) * 8 * 4)


def _timed(text: str) -> float:
    started: float = time.perf_counter()
    filter_text(text)
    return time.perf_counter() - started
