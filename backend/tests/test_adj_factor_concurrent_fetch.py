"""sync_adj_factor 并发取数语义回归 (令牌桶 + 有界线程池)。

背景: 原实现按 sleep_between_batches 纯串行分块, 全市场 ~110 批 × 2.5s 间隔
≈ 每日固定 4-5 分钟网络纯等待。现与 sync_daily_batch 同机制: 令牌桶保证实际
发包节奏不超 rpm, 少量 worker 并发存活重叠 RTT。

覆盖: 发包节奏不超 rpm / 心跳序号严格单调 / 失败分块收集且不拖垮其余分块 /
RTT 重叠使总耗时显著低于串行等价。纯桩, 不触网。
"""
from __future__ import annotations

import itertools
import time
from datetime import date
from types import SimpleNamespace

import polars as pl
import pytest

from app.services import kline_sync
from app.tickflow import rate_limits
from app.tickflow.repository import DataStore, KlineRepository

SYMBOLS = [f"60000{i}.SH" for i in range(6)]
EX_DATE = date(2026, 3, 3)
EX_FACTOR = 1.25
# rpm=240 → 令牌桶间隔 0.25s; RTT 模拟 0.25s。
RPM = 240
INTERVAL = 60.0 / RPM
RTT = 0.25


def _limit():
    return SimpleNamespace(batch=1, rpm=RPM)


@pytest.fixture()
def _patched(monkeypatch, tmp_path):
    monkeypatch.setattr(rate_limits, "_next_slot", {})  # 进程级槽表隔离
    monkeypatch.setattr(kline_sync, "resolve_limit", lambda *a, **k: _limit())
    monkeypatch.setattr(kline_sync.preferences, "get_adj_factor_provider", lambda: "tickflow")
    return KlineRepository(DataStore(tmp_path))


def _mk_klines(fail_symbol: str | None = None, calls: list | None = None):
    """ex_factors 桩: 记录调用时刻, 模拟固定 RTT, 可对指定 symbol 抛错。"""

    class _Klines:
        def ex_factors(self, symbols, **kwargs):
            started = time.monotonic()
            calls.append(started)
            time.sleep(RTT)
            if fail_symbol and fail_symbol in symbols:
                raise RuntimeError(f"simulated failure: {symbols}")
            return {
                s: [{"trade_date": EX_DATE, "ex_factor": EX_FACTOR}]
                for s in symbols
            }

    return SimpleNamespace(klines=_Klines())


def test_pacing_heartbeat_and_merge(_patched, monkeypatch):
    calls: list[float] = []
    monkeypatch.setattr(kline_sync, "get_client", lambda: _mk_klines(calls=calls))
    heartbeats: list[tuple[int, int]] = []

    written, affected = kline_sync.sync_adj_factor(
        SYMBOLS, _patched, SimpleNamespace(has=lambda cap: True),
        on_chunk_done=lambda done, total: heartbeats.append((done, total)),
    )

    assert written == len(SYMBOLS)
    assert sorted(affected) == sorted(SYMBOLS)
    # 心跳严格单调 [1..total] (批次失败也推进, 与串行版一致)
    assert heartbeats == [(i + 1, len(SYMBOLS)) for i in range(len(SYMBOLS))]
    # 令牌桶: 相邻发包间隔 >= interval - 时钟误差 (不超 rpm)
    gaps = [b - a for a, b in itertools.pairwise(calls)]
    assert all(g >= INTERVAL - 0.05 for g in gaps), gaps
    # RTT 重叠: 总耗时显著低于串行等价 (N*(interval+rtt))
    total_s = time.monotonic() - calls[0] + RTT
    serial_equivalent = len(SYMBOLS) * (INTERVAL + RTT)
    assert total_s < serial_equivalent * 0.75, (total_s, serial_equivalent)
    stored = pl.read_parquet(_patched.store.data_dir / "adj_factor" / "all.parquet")
    assert stored.height == len(SYMBOLS)


def test_failed_chunk_collected_without_aborting_rest(_patched, monkeypatch):
    fail_sym = SYMBOLS[1]
    monkeypatch.setattr(kline_sync, "get_client", lambda: _mk_klines(fail_symbol=fail_sym, calls=[]))
    heartbeats: list[tuple[int, int]] = []

    written, affected = kline_sync.sync_adj_factor(
        SYMBOLS, _patched, SimpleNamespace(has=lambda cap: True),
        on_chunk_done=lambda done, total: heartbeats.append((done, total)),
    )

    assert written == len(SYMBOLS) - 1
    assert fail_sym not in affected
    # 失败批次心跳照常推进 (reap 不会误判卡死)
    assert heartbeats == [(i + 1, len(SYMBOLS)) for i in range(len(SYMBOLS))]
    stored = pl.read_parquet(_patched.store.data_dir / "adj_factor" / "all.parquet")
    assert fail_sym not in stored["symbol"].to_list()
    assert stored.height == len(SYMBOLS) - 1
