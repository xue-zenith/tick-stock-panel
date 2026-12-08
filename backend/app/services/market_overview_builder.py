"""市场总览数据装配(与 HTTP Request 解耦)。

本模块由 `app.api.overview._build_overview` 抽离而来,目的是让「大盘复盘」
等无 Request 的调用方(定时任务、复盘服务)也能复用同一套聚合逻辑。

行为与原 `_build_overview` 完全一致,仅把对 `request.app.state.{repo,
quote_service,depth_service}` 的依赖改为显式参数。

公共入口:
    build_market_overview(repo, quote_service, depth_service, as_of)
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date
from typing import Any

import polars as pl

from app.services.ext_data import ExtConfig, ExtConfigStore
from app.services.index_const import CORE_INDEX_NAMES, CORE_INDEX_SYMBOLS
from app.services.screener import ScreenerService

# ================================================================
# 常量(核心指数清单单一权威: app.services.index_const)
# ================================================================

_DIMENSION_SEP = re.compile(r"[、,，;；|/\s]+")


# ================================================================
# 通用工具
# ================================================================

def _finite(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _board(symbol: str) -> str:
    if symbol.endswith(".BJ"):
        return "北交所"
    if symbol.startswith(("300", "301", "302")):
        return "创业板"
    if symbol.startswith(("688", "689")):
        return "科创板"
    if symbol.endswith(".SH"):
        return "沪主板"
    if symbol.endswith(".SZ"):
        return "深主板"
    return "其他"


# 注: 原 _score(value, low, high) 已迁至 app.services.emotion_score.score_of ——
# 情绪评分的区间与权重现由用户可配置, 归一化函数须与配置同处一个模块。
# regime_builder 保留同名实现 (其区间是 A 股分位数校准的另一套口径, 不共用)。


# ================================================================
# 指数行情(实时 quote_service 优先,回退 kline_index_daily SQL)
# ================================================================

def _quote_status(quote_service) -> dict:
    qs = quote_service
    if not qs:
        return {"enabled": False, "running": False, "quote_age_ms": None, "is_trading_hours": False}
    return qs.status()


def _index_quotes(repo, quote_service, as_of: date | None = None) -> list[dict]:
    rows: list[dict] = []
    if quote_service and as_of is None:
        df = quote_service.get_index_quotes(list(CORE_INDEX_SYMBOLS))
        if not df.is_empty():
            rows = df.to_dicts()

    if not rows and repo:
        placeholders = ", ".join("?" for _ in CORE_INDEX_SYMBOLS)
        try:
            db_rows = repo.execute_all(
                f"""
                WITH ranked AS (
                    SELECT symbol, date, close,
                           row_number() OVER (PARTITION BY symbol ORDER BY date DESC) AS rn
                    FROM kline_index_daily
                    WHERE symbol IN ({placeholders})
                      AND (? IS NULL OR date <= ?)
                ), latest AS (
                    SELECT symbol,
                           max(CASE WHEN rn = 1 THEN date END) AS date,
                           max(CASE WHEN rn = 1 THEN close END) AS last_price,
                           max(CASE WHEN rn = 2 THEN close END) AS prev_close
                    FROM ranked
                    WHERE rn <= 2
                    GROUP BY symbol
                )
                SELECT symbol, date, last_price, prev_close
                FROM latest
                """,
                [*CORE_INDEX_SYMBOLS, as_of, as_of],
            )
        except Exception:  # noqa: BLE001
            db_rows = []
        for symbol, dt, last_price, prev_close in db_rows:
            change_amount = None
            change_pct = None
            lp = _finite(last_price)
            pc = _finite(prev_close)
            if lp is not None and pc not in (None, 0):
                change_amount = lp - pc
                change_pct = change_amount / pc * 100
            rows.append({
                "symbol": symbol,
                "name": CORE_INDEX_NAMES.get(symbol),
                "date": str(dt) if dt else None,
                "last_price": lp,
                "close": lp,
                "prev_close": pc,
                "change_amount": change_amount,
                "change_pct": change_pct,
            })

    by_symbol = {r.get("symbol"): r for r in rows}
    out = []
    for symbol in CORE_INDEX_SYMBOLS:
        r = by_symbol.get(symbol, {"symbol": symbol})
        out.append({
            "symbol": symbol,
            "name": r.get("name") or CORE_INDEX_NAMES[symbol],
            "last_price": _finite(r.get("last_price") if r.get("last_price") is not None else r.get("close")),
            "change_pct": _finite(r.get("change_pct")),
            "change_amount": _finite(r.get("change_amount")),
        })
    return out


# ================================================================
# 扩展数据(行业 / 概念)维度聚合
# ================================================================

def _dimension_field(config: ExtConfig, kind: str) -> str | None:
    candidates = ["概念", "concept", "theme"] if kind == "concept" else ["行业", "industry", "sector"]
    for candidate in candidates:
        needle = candidate.lower()
        for field in config.fields:
            haystack = f"{field.name} {field.label}".lower()
            if needle in haystack:
                return field.name
    return None


def _ext_files(data_dir, config: ExtConfig) -> list[str]:
    base = data_dir / "ext_data" / config.id
    if config.mode == "timeseries":
        root = base / "timeseries"
        return [str(p) for p in sorted(root.rglob("*.parquet")) if p.is_file()]
    return [str(p) for p in sorted(base.glob("*.parquet")) if p.is_file()]


# (文件集+mtime 签名, 维度字段) → 解析结果缓存 — 总览每次重建都重读 ext parquet,
# 与 api/screener._load_ext_value_maps 同模式; 新导入/覆盖文件因 mtime 变化自动失效
_EXT_ROWS_CACHE: dict[tuple, list[dict]] = {}
_EXT_ROWS_CACHE_MAX = 64


def _read_ext_rows(data_dir, config: ExtConfig, dimension_field: str) -> list[dict]:
    files = _ext_files(data_dir, config)
    if not files:
        return []
    try:
        sig = (
            tuple((f, os.stat(f).st_mtime_ns) for f in files),
            config.mode,
            json.dumps(config.symbol_map, sort_keys=True, default=str),
            json.dumps(config.code_map, sort_keys=True, default=str),
            dimension_field,
        )
    except OSError:
        sig = None
    if sig is not None:
        cached = _EXT_ROWS_CACHE.get(sig)
        if cached is not None:
            # 直接返回缓存引用: 调用方 (_dimension_rank) 只读不突变, 每次重建
            # 对整表 (数千行) deepcopy 是纯浪费。
            return cached
    try:
        df = pl.read_parquet(files, glob=False, hive_partitioning=True)
    except TypeError:
        try:
            df = pl.read_parquet(files, glob=False)
        except Exception:  # noqa: BLE001
            return []
    except Exception:  # noqa: BLE001
        return []
    if df.is_empty() or dimension_field not in df.columns:
        return []

    if config.mode == "timeseries" and "date" in df.columns:
        latest = df.get_column("date").max()
        if latest is not None:
            df = df.filter(pl.col("date") == latest)

    symbol_cols = ["symbol", "code", "股票代码", "代码"]
    for mapping in (config.symbol_map, config.code_map):
        if isinstance(mapping, dict) and mapping.get("type") == "mapped" and mapping.get("col"):
            symbol_cols.append(str(mapping["col"]))
    cols = []
    for col in [dimension_field, *symbol_cols]:
        if col in df.columns and col not in cols:
            cols.append(col)
    rows = df.select(cols).to_dicts()
    if sig is not None:
        if len(_EXT_ROWS_CACHE) >= _EXT_ROWS_CACHE_MAX:
            _EXT_ROWS_CACHE.clear()
        _EXT_ROWS_CACHE[sig] = rows
    return rows


def _dimension_values(raw: Any) -> list[str]:
    if raw is None:
        return []
    values = [
        v.strip()
        for v in _DIMENSION_SEP.split(str(raw).strip())
        if v.strip() and v.strip().casefold() not in {"nan", "none", "null"}
    ]
    return values


def _symbol_keys(row: dict, config: ExtConfig) -> list[str]:
    fields = ["symbol", "code", "股票代码", "代码"]
    for mapping in (config.symbol_map, config.code_map):
        if isinstance(mapping, dict) and mapping.get("type") == "mapped" and mapping.get("col"):
            fields.append(str(mapping["col"]))

    keys: list[str] = []
    for field in fields:
        raw = row.get(field)
        if raw is None:
            continue
        text = str(raw).strip().upper()
        if not text:
            continue
        keys.append(text)
        if "." in text:
            keys.append(text.split(".", 1)[0])
    return keys


def _leader_sort_key(row: dict) -> float:
    """领涨股排序键: 缺涨跌幅的成分股排最后。

    0.00% 是有效涨跌幅, 不能与"无行情"合并成同一个哨兵值 —— 板块整体下跌时
    平盘股就是领涨股。
    """
    value = _finite(row.get("change_pct"))
    return value if value is not None else float("-inf")


def _dimension_rank(rows: list[dict], repo, kind: str, limit: int = 5, level: int | None = None) -> dict:
    if not rows:
        return {"leading": [], "lagging": []}

    quote_map: dict[str, dict] = {}
    for row in rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        quote_map[symbol] = row
        quote_map[symbol.split(".", 1)[0]] = row

    store = ExtConfigStore(repo.store.data_dir)
    groups: dict[str, dict[str, dict]] = {}
    group_source: dict[str, str] = {}  # 组名 → 首个命中的扩展字段 "configId.field" (看板成分股弹窗用)
    for config in store.load_all():
        field = _dimension_field(config, kind)
        if not field:
            continue
        source_field = f"{config.id}.{field}"
        for ext_row in _read_ext_rows(repo.store.data_dir, config, field):
            quote = None
            for key in _symbol_keys(ext_row, config):
                quote = quote_map.get(key)
                if quote:
                    break
            if not quote:
                continue
            symbol = str(quote.get("symbol") or "")
            for value in _dimension_values(ext_row.get(field)):
                # 行业按 "-" 拆分级: "银行-银行-股份制银行" → level=2 取"银行"(二级)
                if level is not None and "-" in value:
                    parts = value.split("-")
                    value = parts[level - 1] if level <= len(parts) else parts[-1]
                groups.setdefault(value, {})[symbol] = quote
                group_source.setdefault(value, source_field)

    items = []
    for name, by_symbol in groups.items():
        stocks = list(by_symbol.values())
        changes = [_finite(s.get("change_pct")) for s in stocks]
        changes = [v for v in changes if v is not None]
        if not changes:
            continue
        leader = max(stocks, key=_leader_sort_key)
        items.append({
            "name": name,
            "count": len(stocks),
            "avg_pct": sum(changes) / len(changes),
            "up_count": sum(1 for v in changes if v > 0),
            "down_count": sum(1 for v in changes if v < 0),
            "amount": sum(_finite(s.get("amount")) or 0 for s in stocks),
            "source_field": group_source.get(name),
            "leader": {
                "symbol": leader.get("symbol"),
                "name": leader.get("name"),
                "change_pct": _finite(leader.get("change_pct")),
            },
        })

    leading = sorted(items, key=lambda x: x["avg_pct"], reverse=True)[:limit]
    lagging = sorted(items, key=lambda x: x["avg_pct"])[:limit]
    return {"leading": leading, "lagging": lagging}


# ================================================================
# Top 行 / 涨跌幅分桶
# ================================================================

def _top_rows_from_frame(df: pl.DataFrame, key: str, descending: bool, limit: int = 8) -> list[dict]:
    """Top N 行 (按 key 排序): 直接在帧上排序取头部, 不物化全表 dict。

    以行号作次级排序键, 平手时保持原行序 (与旧 list 稳定排序同结果)。
    """
    if df.is_empty() or key not in df.columns:
        return []
    filtered = df.filter(pl.col(key).is_not_null())
    if filtered.is_empty():
        return []
    ordered = (
        filtered.with_row_index("_row")
        .sort([key, "_row"], descending=[descending, False])
        .head(limit)
    )
    return [
        {
            "symbol": r.get("symbol"),
            "name": r.get("name"),
            "close": _finite(r.get("close")),
            "change_pct": _finite(r.get("change_pct")),
            "amount": _finite(r.get("amount")),
            "turnover_rate": _finite(r.get("turnover_rate")),
            "board": _board(str(r.get("symbol") or "")),
        }
        for r in ordered.to_dicts()
    ]


def _pct_band_rows(values: list[float]) -> list[dict]:
    bands = [
        ("<-5%", None, -0.05),
        ("-5~-3%", -0.05, -0.03),
        ("-3~-1%", -0.03, -0.01),
        ("-1~0%", -0.01, 0),
        ("0~1%", 0, 0.01),
        ("1~3%", 0.01, 0.03),
        ("3~5%", 0.03, 0.05),
        (">5%", 0.05, None),
    ]
    total = len(values) or 1
    out = []
    for label, low, high in bands:
        count = 0
        for v in values:
            if (low is None and v < high) or (high is None and v >= low) or (low is not None and high is not None and low <= v < high):
                count += 1
        out.append({"label": label, "count": count, "pct": count / total * 100})
    return out


# ================================================================
# 主装配入口
# ================================================================

def build_market_overview(
    repo,
    quote_service=None,
    depth_service=None,
    as_of: date | None = None,
) -> dict:
    """装配市场总览(与原 overview._build_overview 行为一致)。

    Args:
        repo: KlineRepository(必填)。
        quote_service: QuoteService(可选;实时指数行情来源)。
        depth_service: DepthService(可选;五档封板修正)。
        as_of: 指定日期,None 则取最新有数据日。
    """
    svc = ScreenerService(repo)
    # 调用方未指定日期时视为"最新"请求: 指数行情走实时缓存 (quote_service),
    # 其余装配仍以解析出的真实日期为准。显式指定日期(历史复盘)时才回退数据库。
    explicit_as_of = as_of is not None
    as_of = as_of or svc.latest_date()
    status = _quote_status(quote_service)
    indices = _index_quotes(repo, quote_service, None if not explicit_as_of else as_of)

    if not as_of:
        return {
            "as_of": None,
            "quote_status": status,
            "indices": indices,
            "breadth": {"total": 0, "up": 0, "down": 0, "flat": 0, "up_pct": 0, "down_pct": 0},
            "amount": {"total": 0, "avg": 0},
            "boards": [],
            "limit": {"limit_up": 0, "broken": 0, "failed": 0, "limit_down": 0, "max_boards": 0, "tiers": []},
            "distribution": [],
            "trend": {"above_ma5": 0, "above_ma20": 0, "above_ma60": 0, "above_ma5_pct": 0, "above_ma20_pct": 0, "above_ma60_pct": 0, "new_high": 0, "new_low": 0},
            "activity": {"avg_turnover": 0, "high_turnover": 0, "high_vol_ratio": 0, "vol_ratio": 1},
            "radar": [],
            "emotion": {"score": 50, "label": "暂无"},
            "top_gainers": [],
            "top_losers": [],
            "turnover_leaders": [],
            "active_leaders": [],
            "concept_rank": {"leading": [], "lagging": []},
            "industry_rank": {"leading": [], "lagging": []},
        }

    df = svc._load_enriched_for_date(as_of)
    empty = df.is_empty()
    if not empty:
        cols = [
            "symbol", "name", "close", "change_pct", "amount", "turnover_rate", "volume",
            "vol_ratio_5d", "consecutive_limit_ups", "signal_limit_up", "signal_broken_limit_up", "signal_limit_down",
            "ma5", "ma20", "ma60", "high_60d", "low_60d", "signal_n_day_high", "signal_n_day_low",
        ]
        df = df.select([c for c in cols if c in df.columns])
        # NaN → null: 对齐 _finite 的 "非有限值按缺失" 口径 (NaN 在 IEEE 比较里的
        # 行为与 Python 侧 None 分支不同, 不归一会产生错误计数)
        float_cols = [c for c, dt in df.schema.items() if dt.is_float()]
        df = df.with_columns([pl.col(c).fill_nan(None) for c in float_cols])
        # 过滤真停牌（volume=0 且 change_pct=0），保留有涨跌幅的浮点误差股以对齐同花顺口径
        if "volume" in df.columns:
            df = df.filter(
                (pl.col("volume") > 0) | (pl.col("change_pct") != 0)
            )

    total = df.height
    # 列式取值: 不做全表 to_dicts (5500 行 × 19 列 ≈ 10 万 dict 物化), 只把
    # 聚合用到的列各转一次 Python list; 下面的单遍循环与旧多遍实现逐行同序,
    # 浮点累加结果完全一致。缺列按全 None/False 补齐 (与旧 .get() 缺键同语义)。
    def _col(name: str, default: Any) -> list:
        if empty or name not in df.columns:
            return [default] * total
        return df[name].to_list()

    def _fcol(name: str) -> list:
        if empty or name not in df.columns:
            return [None] * total
        return df[name].fill_nan(None).to_list()

    col_symbol = _col("symbol", None)
    col_name = _col("name", None)
    col_change = _fcol("change_pct")
    col_amount = _fcol("amount")
    col_close = _fcol("close")
    col_turnover = _fcol("turnover_rate")
    col_vol_ratio = _fcol("vol_ratio_5d")
    col_consec = _fcol("consecutive_limit_ups")
    col_ma5 = _fcol("ma5")
    col_ma20 = _fcol("ma20")
    col_ma60 = _fcol("ma60")
    col_high60 = _fcol("high_60d")
    col_low60 = _fcol("low_60d")
    col_signal_up = _col("signal_limit_up", False)
    col_signal_broken = _col("signal_broken_limit_up", False)
    col_signal_down = _col("signal_limit_down", False)
    col_sig_high = _col("signal_n_day_high", False)
    col_sig_low = _col("signal_n_day_low", False)

    up = down = 0
    total_amount = 0.0
    pct_values: list[float] = []
    limit_up = broken = limit_down = 0
    max_boards = 0
    above_ma5 = above_ma20 = above_ma60 = 0
    new_high = new_low = 0
    turnovers: list[float] = []
    vol_ratios: list[float] = []
    boards_map: dict[str, dict] = {}
    tiers_map: dict[int, int] = {}
    tiers_stocks: dict[int, list] = {}
    for i in range(total):
        change = col_change[i]
        if change is not None:
            pct_values.append(change)
            if change > 0:
                up += 1
            elif change < 0:
                down += 1
        amount = _finite(col_amount[i]) or 0
        total_amount += amount
        consec = _finite(col_consec[i])
        if bool(col_signal_up[i]) or (consec or 0) > 0:
            limit_up += 1
        if bool(col_signal_broken[i]):
            broken += 1
        if bool(col_signal_down[i]):
            limit_down += 1
        c = int(consec or 0)
        if c > max_boards:
            max_boards = c
        close = col_close[i]
        # 均线上方家数: 收盘价与均线均非缺失才比较 (与旧实现一致)
        if close is not None:
            ma = col_ma5[i]
            if ma is not None and close >= ma:
                above_ma5 += 1
            ma = col_ma20[i]
            if ma is not None and close >= ma:
                above_ma20 += 1
            ma = col_ma60[i]
            if ma is not None and close >= ma:
                above_ma60 += 1
        # 创新高/低: 信号旗单独生效 (不要求 close 非缺失); 数值分支要求双非缺失
        if bool(col_sig_high[i]) or (close is not None and col_high60[i] is not None and close >= col_high60[i]):
            new_high += 1
        if bool(col_sig_low[i]) or (close is not None and col_low60[i] is not None and close <= col_low60[i]):
            new_low += 1
        tv = _finite(col_turnover[i])
        if tv is not None:
            turnovers.append(tv)
        vr = _finite(col_vol_ratio[i])
        if vr is not None:
            vol_ratios.append(vr)
        b = _board(str(col_symbol[i] or ""))
        item = boards_map.setdefault(b, {"board": b, "count": 0, "up": 0, "down": 0, "amount": 0.0})
        item["count"] += 1
        ch = change if change is not None else 0
        if ch > 0:
            item["up"] += 1
        elif ch < 0:
            item["down"] += 1
        item["amount"] += amount
        if c > 0:
            tiers_map[c] = tiers_map.get(c, 0) + 1
            sym = str(col_symbol[i] or "")
            if sym:
                tiers_stocks.setdefault(c, []).append({
                    "symbol": sym,
                    "name": col_name[i] or "",
                    "amount": amount,
                })

    flat = max(0, total - up - down)
    up_pct = up / total * 100 if total else 0
    down_pct = down / total * 100 if total else 0
    avg_amount = total_amount / total if total else 0
    avg_pct = sum(pct_values) / len(pct_values) if pct_values else 0
    median_pct = sorted(pct_values)[len(pct_values) // 2] if pct_values else 0
    strong_up = sum(1 for v in pct_values if v >= 0.03)
    strong_down = sum(1 for v in pct_values if v <= -0.03)

    # 五档 sealed 修正: 假涨停/假跌停不计入(需 Pro+ depth5.batch 能力)
    sealed_ready = False
    fake_up = 0
    fake_down = 0
    if depth_service:
        up_map = depth_service.get_sealed_map(as_of, is_down=False)
        down_map = depth_service.get_sealed_map(as_of, is_down=True)
        sealed_ready = bool(up_map or down_map) and depth_service.is_sealed_ready(as_of)
        if up_map:
            fake_up = sum(1 for v in up_map.values() if v.get("sealed") is False)
        if down_map:
            fake_down = sum(1 for v in down_map.values() if v.get("sealed") is False)
    if sealed_ready:
        limit_up = max(0, limit_up - fake_up)
        limit_down = max(0, limit_down - fake_down)

    seal_rate = limit_up / (limit_up + broken) * 100 if (limit_up + broken) > 0 else 0

    avg_turnover = sum(turnovers) / len(turnovers) if turnovers else 0
    high_turnover = sum(1 for v in turnovers if v >= 5)

    boards = sorted(boards_map.values(), key=lambda x: x["amount"], reverse=True)
    for b in boards:
        count = b["count"] or 1
        b["up_pct"] = b["up"] / count * 100

    tiers = [
        {
            "boards": k,
            "count": v,
            "stocks": sorted(tiers_stocks.get(k, []), key=lambda x: x["amount"], reverse=True)[:5],
        }
        for k, v in sorted(tiers_map.items(), key=lambda item: -item[0])
    ]

    index_changes = [_finite(r.get("change_pct")) for r in indices]
    index_changes = [v for v in index_changes if v is not None]
    avg_index_pct = sum(index_changes) / len(index_changes) if index_changes else 0
    avg_vol_ratio = sum(vol_ratios) / len(vol_ratios) if vol_ratios else 1
    high_vol_ratio = sum(1 for v in vol_ratios if v >= 1.5)

    # 维度排名只需要 symbol/name/change_pct/amount 四个键 (leader 与聚合口径),
    # 不再物化全行 dict —— 与旧 rows 引用同值。
    quote_rows: list[dict] = [
        {
            "symbol": col_symbol[i],
            "name": col_name[i],
            "change_pct": col_change[i],
            "amount": _finite(col_amount[i]) or 0,
        }
        for i in range(total)
    ]

    concept_rank = _dimension_rank(quote_rows, repo, "concept")
    industry_rank = _dimension_rank(quote_rows, repo, "industry", level=2)

    strong_diff_pct = (strong_up - strong_down) / total * 100 if total else 0
    high_vol_pct = high_vol_ratio / total * 100 if total else 0
    strong_down_pct = strong_down / total * 100 if total else 0
    tier2_count = sum(t["count"] for t in tiers if t["boards"] >= 2)
    mainline_items = [*concept_rank["leading"][:3], *industry_rank["leading"][:3]]
    mainline_avg = max([_finite(item.get("avg_pct")) or 0 for item in mainline_items], default=0)
    mainline_cover_pct = max([(_finite(item.get("count")) or 0) / total * 100 for item in mainline_items], default=0) if total else 0

    # 情绪评分 (维度/权重/区间/档位) 走可配置口径: 定义在 app.services.emotion_score,
    # 用户可在看板「情绪雷达」卡片上改权重与区间。指标名即该模块的 term.key。
    from app.services import preferences
    from app.services.emotion_score import compute as compute_emotion

    emotion = compute_emotion({
        "avg_index_pct": avg_index_pct,
        "up_pct": up_pct,
        "avg_pct": avg_pct,
        "median_pct": median_pct,
        "strong_diff_pct": strong_diff_pct,
        "avg_vol_ratio": avg_vol_ratio,
        "high_vol_pct": high_vol_pct,
        "limit_up": limit_up,
        "seal_rate": seal_rate,
        "max_boards": max_boards,
        "tier2_count": tier2_count,
        "down_pct": down_pct,
        "strong_down_pct": strong_down_pct,
        # 主线仅在有条目时才有意义: 无条目时该维度取中性 50 (与历史实现一致)
        **({"mainline_avg": mainline_avg, "mainline_cover_pct": mainline_cover_pct} if mainline_items else {}),
    }, preferences.get_emotion_score_config())

    radar = emotion["radar"]
    emotion_score = emotion["score"]
    emotion_label = emotion["label"]

    return _json_safe({
        "as_of": str(as_of),
        "quote_status": status,
        "indices": indices,
        "breadth": {
            "total": total,
            "up": up,
            "down": down,
            "flat": flat,
            "up_pct": up_pct,
            "down_pct": down_pct,
            "avg_pct": avg_pct,
            "median_pct": median_pct,
            "strong_up": strong_up,
            "strong_down": strong_down,
        },
        "amount": {"total": total_amount, "avg": avg_amount},
        "boards": boards,
        "limit": {"limit_up": limit_up, "broken": broken, "failed": 0, "limit_down": limit_down, "max_boards": max_boards, "seal_rate": seal_rate, "tiers": tiers, "sealed_ready": sealed_ready, "fake_up": fake_up, "fake_down": fake_down},
        "distribution": _pct_band_rows(pct_values),
        "trend": {
            "above_ma5": above_ma5,
            "above_ma20": above_ma20,
            "above_ma60": above_ma60,
            "above_ma5_pct": above_ma5 / total * 100 if total else 0,
            "above_ma20_pct": above_ma20 / total * 100 if total else 0,
            "above_ma60_pct": above_ma60 / total * 100 if total else 0,
            "new_high": new_high,
            "new_low": new_low,
        },
        "activity": {
            "avg_turnover": avg_turnover,
            "high_turnover": high_turnover,
            "high_vol_ratio": high_vol_pct,
            "vol_ratio": avg_vol_ratio,
        },
        "radar": radar,
        "emotion": {"score": emotion_score, "label": emotion_label},
        "top_gainers": _top_rows_from_frame(df, "change_pct", True),
        "top_losers": _top_rows_from_frame(df, "change_pct", False),
        "turnover_leaders": _top_rows_from_frame(df, "amount", True),
        "active_leaders": _top_rows_from_frame(df, "turnover_rate", True),
        "concept_rank": concept_rank,
        "industry_rank": industry_rank,
    })
