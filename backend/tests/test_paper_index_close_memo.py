"""_index_close 基准指数 memo 回归: 历史分区滞后回补必须失效缓存。

22fc6ad3 引入的 _INDEX_CLOSE_MEMO 用裸 (data_dir, day) 键, 把「分区未建」
的 None 永久缓存, 之后回补指数历史也读不到基准值, 直到进程重启。
"""
from __future__ import annotations

from datetime import date

import polars as pl

from app.strategy import paper


def test_index_close_memo_invalidates_when_partition_backfilled(tmp_path):
    day = "2024-06-03"  # 严格早于今天, 走 memo 路径

    # 分区未建: 读不到 → None
    assert paper._index_close(tmp_path, day) is None

    # 滞后回补指数历史分区
    target = tmp_path / "kline_index_daily" / f"date={day}"
    target.mkdir(parents=True)
    pl.DataFrame({
        "symbol": ["000300.SH"],
        "date": [date.fromisoformat(day)],
        "close": [4123.45],
    }).write_parquet(target / "part.parquet")

    # 回补后不得再返回 stale None (修复前裸键 memo 命中缓存空洞)
    assert paper._index_close(tmp_path, day) == 4123.45
