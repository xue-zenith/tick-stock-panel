"""矩阵策略声明 price_limit_pct 时的字段保留回归测试。

根因: price_limit_pct 是引擎物化列 (write_numpy_price_limit_matrix), 不属于
ENRICHED_STORAGE_COLS, _resolve_matrix_native 的 required_features 在
_resolve_base_columns 的存储列交集处被丢弃, 矩阵构建器收不到该字段,
compute_signals 运行期抛 "unsupported matrix feature: price_limit_pct"。
矩阵构建器本身有覆盖 (test_price_limits.py 直接喂 field_columns),
此处补 resolver 映射路径: 声明必须进入 ResolvedFeaturePlan.matrix_columns,
并能沿 field_columns 流到 build_market_data_matrix 产出可用字段。
"""
from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from app.backtest.matrix import build_market_data_matrix
from app.backtest.strategy import StrategyDependencyResolver


class _StubMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "price_limit_pct"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 60

    def compute_signals(self, market, params):  # pragma: no cover - 未走到信号计算
        raise AssertionError


def _stub_strategy(*, required_fields: frozenset[str] | None = None):
    import types

    matrix_strategy = _StubMatrixStrategy()
    if required_fields is not None:
        matrix_strategy.required_fields = lambda: required_fields
    return types.SimpleNamespace(
        matrix_strategy=matrix_strategy,
        required_features=frozenset(),
        meta={"id": "stub", "scoring": {}, "order_by": "score"},
    )


def test_resolver_keeps_declared_price_limit_pct():
    plan = StrategyDependencyResolver._resolve_matrix_native(
        _stub_strategy(),
        params={},
        basic_filter={},
        overrides={},
    )
    assert "price_limit_pct" in plan.matrix_columns


def test_resolver_omits_price_limit_pct_when_not_declared():
    plan = StrategyDependencyResolver._resolve_matrix_native(
        _stub_strategy(required_fields=frozenset({"close"})),
        params={},
        basic_filter={},
        overrides={},
    )
    assert "price_limit_pct" not in plan.matrix_columns


def test_declared_price_limit_pct_flows_into_built_matrix():
    plan = StrategyDependencyResolver._resolve_matrix_native(
        _stub_strategy(),
        params={},
        basic_filter={},
        overrides={},
    )
    rows = []
    start = date(2026, 1, 5)
    for offset in range(12):
        d = start + timedelta(days=offset)
        close = 10.0 + offset * 0.1
        rows.append({
            "symbol": "000001.SZ",
            "date": d,
            "open": close - 0.05,
            "high": close + 0.15,
            "low": close - 0.15,
            "close": close,
            "volume": 1000.0,
            "raw_close": close,
            "name": "平安银行",
        })
    market = build_market_data_matrix(
        pl.DataFrame(rows),
        field_columns=set(plan.matrix_columns),
    )
    limit_pct = market.field("price_limit_pct")
    assert limit_pct.shape == market.shape
    # 非创业板主板 10%: 收盘价推不出涨停即为有限 sentinel/比例值, 不应全 NaN 崩溃
    assert limit_pct.size > 0
