from __future__ import annotations

import time

from app.services.quote_service import QuoteService, _elapsed_ms


def test_elapsed_ms_rejects_invalid_monotonic_origins():
    assert _elapsed_ms(0) is None
    assert _elapsed_ms(float("inf")) is None
    assert _elapsed_ms(time.perf_counter() + 10) is None
    assert _elapsed_ms(time.perf_counter()) is not None


def test_status_exposes_bounded_quote_latency_percentiles():
    service = QuoteService()
    service._interval = 0.05
    service._fetch_latency_samples.extend(float(value) for value in range(1, 301))
    service._fetch_outcomes.extend([True, False, False])
    service._fetch_ms = 300.0

    status = service.status()

    assert status["fetch_latency_sample_count"] == 256
    assert status["last_fetch_duration_ms"] == 300
    assert status["fetch_latency_p50_ms"] == 173
    assert status["fetch_latency_p95_ms"] == 287
    assert status["fetch_latency_p99_ms"] == 297
    assert status["fetch_over_interval_count"] == 250
    assert status["fetch_success_count"] == 1
    assert status["fetch_no_update_count"] == 2
