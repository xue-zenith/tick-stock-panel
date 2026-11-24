"""短线快刀策略 — 日线研究筛选。

此日线实现不能模拟文档的 14:50 成交与 T+1 早盘退出；必须依赖分钟撮合
的严格版本接入后，才能用于自动跟单。缺少流通股本/换手率时拒绝信号。
"""

import numpy as np

from app.backtest.matrix import (
    MarketDataMatrix,
    SignalMatrix,
    make_signal_matrix,
    matrix_feature,
)

META = {
    "id": "short_blade",
    "name": "短线快刀策略",
    "description": "仅供日线研究筛选；不等价于14:50买入和T+1 10:30前退出，严格隔夜自动交易需分钟级成交与退出执行。",
    "tags": ["短线", "隔夜", "研究"],
    "asset_types": ["stock"],
    "timeframes": ["1d"],
    "basic_filter": {
        "float_cap_min": 50e8,
        "float_cap_max": 200e8,
        "amount_min": 1e8,
        "exclude_st": True,
        "exclude_new_days": 60,
        "boards": ["沪主板", "深主板"],
    },
    "params": [
        {"id": "change_min", "label": "最低涨幅%", "type": "float", "default": 3.0, "min": 0.0, "max": 10.0, "step": 0.5},
        {"id": "change_max", "label": "最高涨幅%", "type": "float", "default": 5.0, "min": 1.0, "max": 15.0, "step": 0.5},
        {"id": "turnover_min", "label": "最低换手率%", "type": "float", "default": 5.0, "min": 0.0, "max": 20.0, "step": 0.5},
        {"id": "turnover_max", "label": "最高换手率%", "type": "float", "default": 10.0, "min": 1.0, "max": 30.0, "step": 0.5},
        {"id": "volume_ratio_min", "label": "最低量比", "type": "float", "default": 1.0, "min": 0.1, "max": 10.0, "step": 0.1},
    ],
    "scoring": {"change_pct": 0.4, "amount_mean_20d": 0.4, "turnover_mean_20d": 0.2},
    "order_by": "score",
    "descending": True,
    "limit": 3,
}

EXECUTION_BACKEND = "matrix_native"
ENTRY_SIGNALS = []
EXIT_SIGNALS = []
STOP_LOSS = -0.03
MAX_HOLD_DAYS = 1


class ShortBladeMatrixStrategy:
    def required_fields(self) -> frozenset[str]:
        return frozenset({"close", "volume", "amount", "turnover_rate", "float_shares"})

    def required_warmup_bars(self, params: dict) -> int:
        del params
        return 21

    def compute_signals(self, market: MarketDataMatrix, params: dict) -> SignalMatrix:
        change = matrix_feature(market, "change_pct")
        turnover = matrix_feature(market, "turnover_rate")
        volume_ratio = matrix_feature(market, "vol_ratio_5d")
        prior_limit_up = market.limit_up_locked
        float_shares = market.fields.get("float_shares")
        if float_shares is None:
            # 缺失流通股本时无法证明流通市值边界，fail closed。
            return make_signal_matrix(
                market.shape,
                entry=np.zeros(market.shape, dtype=np.uint8),
                exit=np.zeros(market.shape, dtype=np.uint8),
                entry_signal_code=np.full(market.shape, -1, dtype=np.int16),
                exit_signal_code=np.full(market.shape, -1, dtype=np.int16),
            )
        float_cap = market.close * (
            float_shares.reshape(1, -1) if float_shares.ndim == 1 else float_shares
        )
        # 显式逐日移位，避免 np.roll 把序列尾部环绕到开头形成未来数据。
        recent_limit_up = np.zeros(market.shape, dtype=bool)
        for offset in range(1, 21):
            recent_limit_up[offset:] |= prior_limit_up[:-offset]

        entry = (
            np.isfinite(change)
            & np.isfinite(turnover)
            & np.isfinite(volume_ratio)
            & np.isfinite(float_cap)
            & (float_cap >= 50e8)
            & (float_cap <= 200e8)
            & (change >= float(params.get("change_min", 3.0)) / 100.0)
            & (change <= float(params.get("change_max", 5.0)) / 100.0)
            & (turnover >= float(params.get("turnover_min", 5.0)))
            & (turnover <= float(params.get("turnover_max", 10.0)))
            & (volume_ratio > float(params.get("volume_ratio_min", 1.0)))
            & recent_limit_up
        )
        exit_ = np.zeros(market.shape, dtype=bool)
        exit_[1:] = entry[:-1]
        return make_signal_matrix(
            market.shape,
            entry=entry.astype(np.uint8),
            exit=exit_.astype(np.uint8),
            entry_signal_code=np.where(entry, 0, -1).astype(np.int16),
            exit_signal_code=np.where(exit_, 0, -1).astype(np.int16),
        )


MATRIX_STRATEGY = ShortBladeMatrixStrategy()
