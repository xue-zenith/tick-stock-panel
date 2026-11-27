"""build_market_overview 装配的黄金值回归 (builder 向量化重构的等价性锁定)。

背景: 装配从「全表 to_dicts + 多遍逐行扫描」改为「列式取值 + 单遍循环」。
本测试用同一合成帧 (含 NaN/null/停牌/涨跌停/创新高新低边界) 断言重构后输出
与重构前捕获的黄金值逐字段相等 (tests/fixtures/market_overview/golden.json)。

黄金值来源: 重构前的实现, 同一合成帧、同一 ext fixture。fixture 内容含
ext 概念表, 覆盖 _dimension_rank 的聚合与领涨股路径。
"""
from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
from types import SimpleNamespace

import polars as pl

from app.services import market_overview_builder as mob

FIXTURES = Path(__file__).parent / "fixtures" / "market_overview"
AS_OF = datetime.date(2026, 11, 20)


def synthetic_frame(n: int = 5500) -> pl.DataFrame:
    """合成 enriched 帧: 覆盖板块后缀 / NaN / null / 停牌 / 连板 / 信号旗边界。"""
    rows = []
    suffixes = [".SH", ".SZ", ".BJ"]
    for i in range(n):
        suffix = suffixes[i % 3]
        if i % 17 == 0:
            symbol = f"3001{i % 10}.SZ"
        elif i % 23 == 0:
            symbol = f"688{i % 10:02d}.SH"
        else:
            symbol = f"{600000 + i:06d}{suffix}"
        r = i % 97
        close = None if r == 5 else (float((i % 40) + 5) if r != 6 else math.nan)
        change = None if r == 7 else (round(((i % 200) - 95) / 10, 4) if r != 8 else math.nan)
        volume = 0 if r == 9 else 100000 + i * 137
        r_change = 0.0 if (change is None or (isinstance(change, float) and math.isnan(change))) else change
        if volume == 0 and r_change == 0.0:
            change = 0.0
        rows.append({
            "symbol": symbol,
            "name": f"股票{i}",
            "close": close,
            "change_pct": change,
            "amount": None if r == 10 else 1.0e7 + (i % 500) * 1.0e6,
            "turnover_rate": None if r == 11 else round((i % 300) / 10, 2),
            "volume": volume,
            "vol_ratio_5d": None if r == 12 else round(0.5 + (i % 30) / 10, 2),
            "consecutive_limit_ups": None if r == 13 else (i % 8),
            "signal_limit_up": (i % 50) == 1,
            "signal_broken_limit_up": (i % 70) == 1,
            "signal_limit_down": (i % 80) == 1,
            "ma5": None if r == 3 else float((i % 40) + 4),
            "ma20": None if r == 4 else float((i % 40) + 6),
            "ma60": float((i % 40) + 7),
            "high_60d": float((i % 40) + 9),
            "low_60d": float((i % 40) + 2),
            "signal_n_day_high": (i % 90) == 1,
            "signal_n_day_low": (i % 110) == 1,
            "extra_unused_col": i,
        })
    return pl.DataFrame(rows)


def _make_env(tmp_path: Path, monkeypatch) -> SimpleNamespace:
    """ext 概念表 fixture + 注入合成帧的 ScreenerService 桩。"""
    ext_id = "concept_fixture"
    ext_base = tmp_path / "ext_data" / ext_id
    ext_base.mkdir(parents=True, exist_ok=True)
    ext_syms = synthetic_frame(600)["symbol"].to_list()
    concepts = ["人工智能", "半导体", "新能源", "银行", "白酒"]
    pl.DataFrame({
        "symbol": ext_syms,
        "概念": [concepts[i % len(concepts)] for i in range(len(ext_syms))],
    }).write_parquet(ext_base / "data.parquet")
    (ext_base / "config.json").write_text(json.dumps({
        "id": ext_id, "label": "概念fixture", "mode": "snapshot",
        "fields": [{"name": "概念", "dtype": "string", "label": "概念"}],
    }, ensure_ascii=False))

    df = synthetic_frame()

    # monkeypatch 自动恢复类属性补丁 (直接赋值会污染同会话后续测试)
    monkeypatch.setattr(mob.ScreenerService, "_load_enriched_for_date", lambda self, td: df)
    return SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))


def test_overview_matches_golden(tmp_path, monkeypatch):
    # 模块级 ext 缓存按 mtime 签名 — tmp_path 每次新建, 缓存不会串味
    monkeypatch.setattr(mob, "_EXT_ROWS_CACHE", {})
    repo = _make_env(tmp_path, monkeypatch)
    out = mob.build_market_overview(repo, None, None, AS_OF)
    golden = json.loads((FIXTURES / "golden.json").read_text())
    assert json.loads(json.dumps(out, ensure_ascii=False, default=str)) == golden


def test_overview_empty_frame_matches_golden_defaults(tmp_path, monkeypatch):
    """空帧 → 全部默认聚合 (与旧实现 rows=[] 分支同输出)。"""
    monkeypatch.setattr(mob, "_EXT_ROWS_CACHE", {})
    repo = _make_env(tmp_path, monkeypatch)

    monkeypatch.setattr(
        mob.ScreenerService, "_load_enriched_for_date", lambda self, td: pl.DataFrame(),
    )
    out = mob.build_market_overview(repo, None, None, AS_OF)
    assert out["breadth"]["total"] == 0
    assert out["limit"]["max_boards"] == 0
    assert out["concept_rank"] == {"leading": [], "lagging": []}
    assert out["top_gainers"] == []
    assert out["distribution"][0]["count"] == 0
