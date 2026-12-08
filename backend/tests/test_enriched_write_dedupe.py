"""enriched 分区写入去重回归测试。

2026-12-08 实测: date=2026-12-04 / date=2026-12-08 分区各混入 1 条重复标的行
(同 quote_ts, 一行有 consecutive_limit_ups 一行为 null —— 两个写入者交错),
替换/增量写入路径缺少 (symbol, date) 去重, 指标读取端随后在矩阵构建时报
"requires unique date/symbol rows", 阻塞需要特殊字段集的回测 (near_limit_up)。

回归约定:
- EnrichedPublication.write_parquet 是所有 enriched 分区写入的单一漏斗,
  对含 (symbol, date) 重复行的帧必须在落盘前按 keep=last 去重并留 warning。
- replace_enriched_rows 的 merged (keep + incoming) 不得输出重复行。
- append (实时 upsert) 路径保持既有 unique(keep=last) 不变量。
"""
from __future__ import annotations

import logging
from datetime import date

import polars as pl

from app.enriched_generation import EnrichedPublication
from app.tickflow.repository import DataStore, KlineRepository

_SCHEMA = {"consecutive_limit_ups": pl.Int64}


def _row(symbol: str, day: str, close: float, consec: int | None) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": [symbol],
            "date": [date.fromisoformat(day)],
            "open": [close],
            "high": [close],
            "low": [close],
            "close": [close],
            "volume": [1_000.0],
            "consecutive_limit_ups": [consec],
        },
        schema_overrides=_SCHEMA,
    )


def _two_rows(day: str, consec_first: int | None, consec_second: int | None) -> pl.DataFrame:
    return pl.concat([
        _row("000877.SZ", day, 2.45, consec_first),
        _row("000877.SZ", day, 2.45, consec_second),
    ])


def test_publication_write_parquet_dedupes_duplicate_rows(tmp_path, caplog) -> None:
    """同帧内 (symbol, date) 重复: 落盘前去重, keep=last (后行覆盖前行)。"""
    publication = EnrichedPublication(tmp_path, recover=True)
    out = tmp_path / "kline_daily_enriched" / "date=2026-12-04" / "part.parquet"
    frame = pl.concat([
        _two_rows("2026-12-04", None, 0),  # 旧行(null)在前, 重算行在后
        _row("000001.SZ", "2026-12-04", 10.0, 2),
    ])
    with caplog.at_level(logging.WARNING, logger="app.enriched_generation"):
        publication.write_parquet(frame, out)

    df = pl.read_parquet(out)
    assert df.height == 2
    row = df.filter(pl.col("symbol") == "000877.SZ").to_dicts()[0]
    assert row["consecutive_limit_ups"] == 0  # keep=last: 后写重算行胜出
    assert any("去重" in r.message for r in caplog.records)


def test_publication_write_parquet_no_warning_when_unique(tmp_path, caplog) -> None:
    publication = EnrichedPublication(tmp_path, recover=True)
    out = tmp_path / "kline_daily_enriched" / "date=2026-12-04" / "part.parquet"
    frame = pl.concat([
        _row("000877.SZ", "2026-12-04", 2.45, 0),
        _row("000001.SZ", "2026-12-04", 10.0, 2),
    ])
    with caplog.at_level(logging.WARNING, logger="app.enriched_generation"):
        publication.write_parquet(frame, out)
    assert pl.read_parquet(out).height == 2
    assert not any("去重" in r.message for r in caplog.records)


def test_replace_enriched_rows_merges_without_duplicates(tmp_path) -> None:
    """修复路径 merged (keep + incoming) 不得产生重复 (symbol, date) 行。

    模拟上游补算 fan-out: incoming 对同一 (date, symbol) 携带两行。
    """
    repo = KlineRepository(DataStore(tmp_path))
    day = "2026-12-04"
    existing = pl.concat([
        _row("000877.SZ", day, 2.45, None),
        _row("600000.SH", day, 8.0, 1),
    ])
    repo.append_enriched(existing)

    incoming = _two_rows(day, None, 0)  # fan-out: 旧行(null)在前, 重算行在后
    publication = EnrichedPublication(tmp_path, recover=True)
    written = repo.replace_enriched_rows(
        "stock", incoming, start=date.fromisoformat(day),
        symbols=["000877.SZ"], publication=publication,
    )
    publication.commit()

    out = tmp_path / "kline_daily_enriched" / f"date={day}" / "part.parquet"
    df = pl.read_parquet(out)
    assert df.height == 2  # 000877.SZ 一行 + 600000.SH 保留
    assert sorted(df.group_by("symbol").len()["len"].to_list()) == [1, 1]
    row = df.filter(pl.col("symbol") == "000877.SZ").to_dicts()[0]
    assert row["consecutive_limit_ups"] == 0  # incoming 后行胜出
    assert written == 1


def test_append_upsert_keeps_single_row_per_symbol_date(tmp_path) -> None:
    """实时 upsert 不变量: 同 (symbol, date) 重复 append 只留最后一版。"""
    repo = KlineRepository(DataStore(tmp_path))
    repo.append_enriched(_row("000877.SZ", "2026-12-04", 2.45, None))
    repo.append_enriched(_row("000877.SZ", "2026-12-04", 2.45, 0))
    out = tmp_path / "kline_daily_enriched" / "date=2026-12-04" / "part.parquet"
    df = pl.read_parquet(out)
    assert df.height == 1
    assert df.to_dicts()[0]["consecutive_limit_ups"] == 0
