"""short_blade 账户专属分钟纸面执行器。必需行情缺失时 fail closed。"""
from __future__ import annotations

import json
import logging
import threading
import time as monotonic_time
from collections import Counter, deque
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

from app.market_time import cn_now, cn_today
from app.services.fs_utils import atomic_write_text

logger = logging.getLogger(__name__)
ACCOUNT_ID = "short_blade_20261119"
STRATEGY_ID = "short_blade"
BENCHMARK = "000001.SH"
MINUTE_PROVIDER = "akshare"  # 仅该账户调用, 不改变全局 minute_data_provider
ENTRY_AFTER = time(14, 50)
EXIT_SUBMIT = time(10, 15)
EXIT_TARGET = time(10, 30)
STOP_LOSS = 0.03
TAKE_PROFIT = 0.03
MAX_POSITIONS = 3
POSITION_PCT = 0.10
_BEIJING = ZoneInfo("Asia/Shanghai")
_WORKER_INTERVAL_S = 30.0


def _skip(reason: str, diagnostic: dict | None = None) -> list[dict]:
    logger.info("short_blade skipped: %s", reason)
    if diagnostic is not None:
        diagnostic["reason"] = reason
    return []


def _akshare_provider():
    from app.data_providers import custom as custom_sources

    provider = custom_sources.get_provider(MINUTE_PROVIDER)
    snapshot = getattr(provider, "get_short_blade_snapshot", None)
    if not callable(snapshot):
        raise RuntimeError("AKShare Provider 未提供短刀专用快照接口")
    return provider


def _short_blade_snapshot() -> dict[str, dict]:
    return _akshare_provider().get_short_blade_snapshot()


def _minute_signal(
    app_state, now, diagnostic: dict | None = None,
    source_snapshot: dict[str, dict] | None = None,
) -> list[dict]:
    repo = app_state.repo
    refresh = getattr(app_state, "minute_refresh", None)
    if refresh is None or not refresh.is_healthy():
        return _skip("全市场股票分钟刷新未就绪", diagnostic)
    day = cn_today()
    quotes, quote_day = app_state.quote_service.get_enriched_today()
    if quotes.is_empty() or quote_day != day:
        return _skip("当日实时股票快照不可用", diagnostic)
    required_quote = {"symbol", "prev_close", "raw_close", "close", "limit_up_price"}
    if required_quote.difference(quotes.columns):
        return _skip("快照缺少前收盘/原始价/流通市值候选/涨停价", diagnostic)
    if source_snapshot is None:
        try:
            source_snapshot = _short_blade_snapshot()
        except Exception as exc:  # noqa: BLE001 — isolated provider failure; never trade on fallback data
            return _skip(f"AKShare 量比/换手率/流通市值不可用: {exc}", diagnostic)
    if not source_snapshot:
        return _skip("AKShare 未返回可用股票快照", diagnostic)

    symbols = quotes["symbol"].cast(pl.Utf8).to_list()
    stocks = repo.get_minute_batch(symbols, day, "stock")
    minute_cols = {"symbol", "datetime", "close", "volume", "amount"}
    if stocks.is_empty() or minute_cols.difference(stocks.columns):
        return _skip("股票分钟数据缺失或缺少成交量/成交额", diagnostic)
    try:
        from app.services import kline_sync

        index = kline_sync.fetch_minute_single(
            BENCHMARK, day, asset_type="index", capset=app_state.capabilities,
            provider_name=MINUTE_PROVIDER,
        )
    except Exception as exc:  # noqa: BLE001 — index is mandatory and account-pinned
        return _skip(f"AKShare 基准指数分钟数据不可用: {exc}", diagnostic)
    if index.is_empty() or {"datetime", "close"}.difference(index.columns):
        return _skip("基准指数分钟数据缺失", diagnostic)

    # 只使用已经结束的分钟K；两组价格在14:30和信号时刻都必须精确同时间戳。
    now_bj = now.astimezone(_BEIJING) if now.tzinfo else now.replace(tzinfo=_BEIJING)
    cutoff = now_bj.replace(second=0, microsecond=0, tzinfo=None)
    stocks = stocks.filter(pl.col("datetime") < cutoff)
    index = index.filter(pl.col("datetime") < cutoff)
    common = set(stocks["datetime"].unique().to_list()) & set(index["datetime"].unique().to_list())
    start_candidates = sorted(t for t in common if t.hour == 14 and t.minute == 30)
    current_times = sorted(t for t in common if t.time() >= ENTRY_AFTER and t < cutoff)
    if not start_candidates or not current_times:
        return _skip("股票/指数分钟时间戳未同步或尚未到14:50", diagnostic)
    start_ts, now_ts = start_candidates[-1], current_times[-1]
    if (cutoff - now_ts).total_seconds() > 90:
        return _skip("同步分钟行情超过90秒", diagnostic)
    # 股票侧可能比指数侧多返回一根;累计成交额/成交量严格截到公共信号时刻。
    stocks = stocks.filter(pl.col("datetime") <= now_ts)
    index = index.filter(pl.col("datetime") <= now_ts)

    idx = {
        row["datetime"]: float(row["close"])
        for row in index.filter(pl.col("datetime").is_in([start_ts, now_ts])).to_dicts()
        if row["close"] is not None and float(row["close"]) > 0
    }
    if start_ts not in idx or now_ts not in idx:
        return _skip("基准指数同步截面无有效价格", diagnostic)
    idx_return = idx[now_ts] / idx[start_ts] - 1

    # 流通市值、供应商量比和换手率来自同一次 AKShare 快照; 缺字段或过期即不入选。
    quote_rows = quotes.select(
        ["symbol", "prev_close", "raw_close", "close", "limit_up_price", "name"]
    ).to_dicts()
    ak_rows = []
    observed_times = []
    data_skips: Counter[str] = Counter()
    for row in quote_rows:
        value = source_snapshot.get(row["symbol"])
        if not value:
            data_skips["AKShare快照未覆盖标的"] += 1
            continue
        observed_at = value.get("observed_at")
        try:
            received_at = datetime.fromisoformat(observed_at)
        except (TypeError, ValueError):
            data_skips["AKShare快照缺少有效接收时间"] += 1
            continue
        age = (now_bj - received_at.astimezone(_BEIJING)).total_seconds()
        if age < -2 or age > 90:
            data_skips["AKShare快照超过90秒或时间在未来"] += 1
            continue
        if any(value.get(field) is None for field in (
            "last_price", "open_price", "prev_close", "volume_ratio", "turnover_pct", "float_market_cap",
        )):
            data_skips["AKShare快照必需字段为空"] += 1
            continue
        try:
            invalid = any(float(value[field]) <= 0 for field in (
                "last_price", "open_price", "prev_close", "float_market_cap",
            )) or float(value["volume_ratio"]) < 0 or float(value["turnover_pct"]) < 0
        except (TypeError, ValueError):
            invalid = True
        if invalid:
            data_skips["AKShare快照必需字段数值无效"] += 1
            continue
        observed_times.append(received_at)
        ak_rows.append({
            **row,
            "ak_name": value.get("name"),
            "float_market_cap": value.get("float_market_cap"),
            "volume_ratio": value.get("volume_ratio"),
            "turnover_pct": value.get("turnover_pct"),
        })
    if not ak_rows:
        if diagnostic is not None:
            diagnostic["data_skips"] = dict(data_skips)
        return _skip("无带有效接收时间的 AKShare 供应商字段", diagnostic)

    hist = repo.get_enriched_history(day, 61)
    if hist is None or hist.is_empty() or {"date", "symbol", "signal_limit_up", "amount"}.difference(hist.columns):
        return _skip("近20日日线涨停/成交额历史缺失", diagnostic)
    hist = hist.filter(pl.col("date") < day).sort(["symbol", "date"])
    hist = hist.group_by("symbol").agg(
        pl.col("signal_limit_up").tail(20).sum().alias("_limitups"),
        pl.col("signal_limit_up").tail(20).count().alias("_limitup_days"),
        pl.col("amount").tail(20).mean().alias("_amount20"),
        pl.col("amount").tail(20).count().alias("_history_days"),
    )

    at_start = stocks.filter(pl.col("datetime") == start_ts).select(
        "symbol", pl.col("close").alias("_p1430"),
    )
    at_now = stocks.filter(pl.col("datetime") == now_ts).select(
        "symbol", pl.col("close").alias("_last"),
    )
    cumulative = stocks.group_by("symbol").agg(
        pl.col("amount").sum().alias("_amount"),
        pl.col("volume").sum().alias("_volume"),
        pl.col("amount").null_count().alias("_null_amounts"),
        pl.len().alias("_minute_count"),
        pl.col("datetime").min().alias("_first_minute"),
    )
    stock_frame = (
        pl.DataFrame(ak_rows)
        .join(hist, on="symbol", how="left")
        .join(at_start, on="symbol", how="inner")
        .join(at_now, on="symbol", how="inner")
        .join(cumulative, on="symbol", how="inner")
    )
    candidates = []
    expected_minutes = (
        min(120, max(0, (now_ts.hour * 60 + now_ts.minute) - (9 * 60 + 30)))
        if now_ts.time() <= time(11, 30)
        else 120 + min(120, max(0, (now_ts.hour * 60 + now_ts.minute) - (13 * 60)))
    )
    minimum_minutes = max(60, int(expected_minutes * 0.90))
    for row in stock_frame.iter_rows(named=True):
        symbol = str(row["symbol"])
        code = symbol.split(".")[0]
        name = str(row.get("name") or row.get("ak_name") or "")
        if not code.startswith(("60", "00")) or "ST" in name.upper() or "退" in name:
            continue
        try:
            prev = float(row["prev_close"])
            adjusted_close = float(row["close"])
            raw_close = float(row["raw_close"])
            factor = adjusted_close / raw_close
            minute_last = float(row["_last"])
            p1430 = float(row["_p1430"])
            cap = float(row["float_market_cap"])
            turnover = float(row["turnover_pct"])
            volume_ratio = float(row["volume_ratio"])
            amount = float(row["_amount"])
            volume = float(row["_volume"])
            amount20 = float(row["_amount20"])
            limit_up = float(row["limit_up_price"])
        except (TypeError, ValueError, KeyError):
            continue
        if (
            factor <= 0 or prev <= 0 or p1430 <= 0 or volume <= 0
            or row.get("_null_amounts", 1) != 0
            or row.get("_history_days", 0) < 20
            or row.get("_limitup_days", 0) < 20
            or row.get("_minute_count", 0) < minimum_minutes
            or row.get("_first_minute") is None
            or row["_first_minute"].time() > time(9, 32)
            or row.get("_limitups", 0) < 1
            or cap <= 0 or limit_up <= 0
        ):
            if row.get("_null_amounts", 1) != 0 or volume <= 0:
                data_skips["分钟成交量/成交额不完整"] += 1
            if row.get("_history_days", 0) < 20:
                data_skips["不足20个交易日日线历史"] += 1
            if row.get("_limitup_days", 0) < 20:
                data_skips["涨停历史字段不完整"] += 1
            if row.get("_minute_count", 0) < minimum_minutes:
                data_skips["当日分钟覆盖不足90%"] += 1
            if row.get("_first_minute") is None or row["_first_minute"].time() > time(9, 32):
                data_skips["分钟数据缺少开盘起始覆盖"] += 1
            if cap <= 0 or limit_up <= 0:
                data_skips["流通市值或涨停价无效"] += 1
            continue
        last_raw = minute_last / factor
        p1430_raw = p1430 / factor
        change = last_raw / prev - 1
        stock_return = last_raw / p1430_raw - 1
        vwap = amount / (volume * 100)
        if vwap <= 0:
            continue
        if not (
            5e9 <= cap <= 2e10
            and amount20 >= 1e8
            and 0.03 <= change <= 0.05
            and 5 <= turnover <= 10
            and volume_ratio > 1
            and last_raw < limit_up
            and last_raw > vwap
            and stock_return > idx_return
        ):
            continue
        candidates.append((
            stock_return - idx_return, last_raw / vwap - 1,
            amount20, -abs(turnover - 7.5), symbol, last_raw, name, change,
            {
                "minute_time": now_ts.isoformat(), "stock_minute_price": last_raw,
                "index_minute_price": idx[now_ts], "index_return_since_1430": idx_return,
                "vwap": vwap, "float_market_cap": cap,
                "turnover_pct": turnover, "volume_ratio": volume_ratio,
                "limit_up_price": limit_up, "amount_20d_avg": amount20,
            },
        ))
    if diagnostic is not None:
        diagnostic.update({
            "reason": "规则已评估; 无满足全部条件的标的" if not candidates else "signal_ready",
            "signal_time": now_ts.isoformat(),
            "aligned_index_time": now_ts.isoformat(),
            "minute_provider": MINUTE_PROVIDER,
            "minute_rows": stocks.height,
            "eligible_snapshot_rows": len(ak_rows),
            "source_received_at": max(observed_times).isoformat(),
            "candidate_count": len(candidates),
            "minimum_intraday_minute_count": minimum_minutes,
            "data_skips": dict(data_skips),
            "orderbook_capacity_verified": False,
        })
    return [
        {
            "symbol": item[4], "price": item[5], "name": item[6],
            "change_pct": item[7], "signals": ["short_blade_1450"],
            "source": "strategy", "strategy_id": STRATEGY_ID,
            "short_blade_runtime": True, "signal_time": now_ts.isoformat(),
            "reference_price": item[5], "signal_version": "short_blade_v1",
            "reference_market": item[8],
            "event_type": "buy_signal",
        }
        for item in sorted(candidates, reverse=True)[:MAX_POSITIONS]
    ]


def _status_path(data_dir: Path) -> Path:
    from app.strategy import paper

    return paper._root(data_dir, ACCOUNT_ID) / "short_blade_runtime.json"


def _write_status(data_dir: Path, status: dict) -> None:
    atomic_write_text(_status_path(data_dir), json.dumps(status, ensure_ascii=False, indent=2))


def _load_status(data_dir: Path) -> dict:
    try:
        value = json.loads(_status_path(data_dir).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def run_cycle(app_state, snapshot: dict[str, float], *, now=None) -> list[dict]:
    """仅目标模拟账户运行；信号单等后续有效股票快照成交。"""
    from app.strategy import paper, paper_auto

    now = now or cn_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=_BEIJING)
    wall_time = now.astimezone(_BEIJING).timetz().replace(tzinfo=None)
    data_dir = Path(app_state.repo.store.data_dir)
    account = paper.get_account(data_dir, ACCOUNT_ID)
    if account is None or account.get("status") != "active":
        return []
    rules = [
        rule for rule in paper_auto.load_auto_rules(data_dir, ACCOUNT_ID, enabled_only=True)
        if rule.get("match_id") == STRATEGY_ID and rule.get("match_kind") == "strategy"
    ]
    if not rules:
        _write_status(data_dir, {
            "enabled": False, "evaluated_at": now.isoformat(),
            "reason": "短刀账户自动跟单规则未启用", "orderbook_capacity_verified": False,
        })
        return []

    events: list[dict] = []
    orders = paper.load_orders(data_dir, ACCOUNT_ID)
    positions = paper.load_positions(data_dir, ACCOUNT_ID)
    day = cn_today().isoformat()
    state = _load_status(data_dir)
    exit_state = state.get("exits", {}) if isinstance(state.get("exits"), dict) else {}
    has_t1_position = any(
        position.get("qty", 0) > 0 and any(
            lot.get("date", "") < day and lot.get("qty", 0) > 0
            for lot in position.get("lots", [])
        )
        for position in positions.values()
    )
    during_entry = ENTRY_AFTER <= wall_time < time(15, 0)
    during_exit = time(9, 30) <= wall_time <= EXIT_TARGET
    source_snapshot: dict[str, dict] = {}
    snapshot_error = None
    if during_entry or (has_t1_position and during_exit):
        try:
            source_snapshot = _short_blade_snapshot()
        except Exception as exc:  # noqa: BLE001 — exit rules still use platform quote snapshots
            snapshot_error = str(exc)

    # 卖出只基于当前快照，不用日线收盘价代替可执行行情；未成交仓位继续保留。
    for symbol, position in positions.items():
        if position.get("qty", 0) <= 0 or not any(
            lot.get("date", "") < day and lot.get("qty", 0) > 0
            for lot in position.get("lots", [])
        ):
            continue
        pending = next((
            order for order in orders
            if order.get("symbol") == symbol and order.get("side") == "sell"
            and order.get("status") == "pending" and order.get("strategy_id") == STRATEGY_ID
        ), None)
        market_snapshot = source_snapshot.get(symbol, {})
        try:
            observed_at = datetime.fromisoformat(market_snapshot.get("observed_at"))
            age = (now.astimezone(_BEIJING) - observed_at.astimezone(_BEIJING)).total_seconds()
        except (TypeError, ValueError):
            age = float("inf")
        try:
            vendor_price = float(market_snapshot.get("last_price"))
        except (TypeError, ValueError):
            vendor_price = None
        price = vendor_price if vendor_price and 0 <= age <= 90 else snapshot.get(symbol)
        if pending:
            if wall_time >= EXIT_TARGET:
                exit_state[symbol] = {
                    "state": "exit_pending_after_target", "order_id": pending["id"],
                    "reason": "10:30目标时间已到; 等待有效快照, 持仓仍保留",
                    "updated_at": now.isoformat(),
                }
            continue
        prior = exit_state.get(symbol, {})
        if prior.get("attempt_day") == day:
            continue  # 跌停/无效快照失败后当日不重复刷单，下一交易日继续评估
        if price is None or price <= 0:
            exit_state[symbol] = {
                "state": "holding", "reason": "缺少有效退出快照; 持仓保留",
                "updated_at": now.isoformat(),
            }
            continue
        average_cost = float(position.get("avg_cost") or 0)
        if average_cost <= 0:
            continue
        open_price = None
        if market_snapshot.get("open_price") is not None:
            try:
                open_price = float(market_snapshot["open_price"])
            except (TypeError, ValueError):
                open_price = None
        gap_stop = open_price is not None and open_price <= average_cost * (1 - STOP_LOSS)
        pnl = price / average_cost - 1
        trigger = "next_day_open_gap_stop" if gap_stop else (
            "stop_loss" if pnl <= -STOP_LOSS else "take_profit" if pnl >= TAKE_PROFIT
            else "time_exit" if wall_time >= EXIT_SUBMIT else None
        )
        if trigger is None:
            exit_state[symbol] = {
                "state": "holding", "reason": "持仓监控中", "pnl": pnl,
                "updated_at": now.isoformat(),
            }
            continue
        qty = paper.normalize_qty(int(position["qty"]))
        if qty <= 0:
            continue
        # create → 注记 → save 必须在同一账户锁临界区内完成: 行情线程的
        # evaluate_intraday 与本路径抢同一批订单文件, 若 save 在锁外, create
        # 与 save 的窗口里 market 单可能已被撮合成 filled, 随后被本处的 stale
        # pending 写回, 下一 tick 二次撮合 (双重成交/双倍扣现)
        with paper.account_lock(data_dir, ACCOUNT_ID):
            order, error = paper.create_order(
                data_dir, symbol, "sell", account_id=ACCOUNT_ID, qty=qty,
                order_type="market", ref_price=float(price), source="short_blade_exit",
            )
            if order and not error:
                order.update({
                    "strategy_id": STRATEGY_ID, "short_blade_role": "exit",
                    "exit_reason": trigger, "signal_time": now.isoformat(),
                    "signal_reference": {
                        "market_price": float(price), "avg_cost": average_cost,
                        "pnl": pnl, "open_price": open_price,
                    },
                    "fill_model": "next_quote_snapshot", "capacity_verified": False,
                })
                paper.save_order(data_dir, order, ACCOUNT_ID)
                exit_state[symbol] = {
                    "state": "exit_pending", "order_id": order["id"],
                    "attempt_day": day, "reason": trigger,
                    "updated_at": now.isoformat(),
                }
                events.extend(paper_auto.auto_order_events([order], ACCOUNT_ID))
            else:
                exit_state[symbol] = {
                    "state": "holding", "attempt_day": day,
                    "reason": f"退出单被拒, 持仓保留: {error or '未知原因'}",
                    "updated_at": now.isoformat(),
                }

    diagnostic = {"enabled": True, "evaluated_at": now.isoformat(), "exits": exit_state}
    if wall_time < ENTRY_AFTER or wall_time >= time(15, 0):
        diagnostic["reason"] = "非14:50至15:00入场评估时段"
        _write_status(data_dir, diagnostic)
        return events

    if snapshot_error:
        _skip(f"AKShare 短刀快照不可用: {snapshot_error}", diagnostic)
        _write_status(data_dir, diagnostic)
        return events
    signals = _minute_signal(app_state, now, diagnostic, source_snapshot)
    occupied = {symbol for symbol, pos in positions.items() if pos.get("qty", 0) > 0}
    occupied.update(
        order["symbol"] for order in orders
        if order.get("side") == "buy" and order.get("status") == "pending"
        and order.get("strategy_id") == STRATEGY_ID
    )
    for event in signals:
        if len(occupied) >= MAX_POSITIONS:
            break
        symbol, price = event["symbol"], float(event["reference_price"])
        if symbol in occupied:
            continue
        qty = paper.qty_from_amount(float(account.get("cash", 0)) * POSITION_PCT, price)
        # 同退出路径: create → 注记 → save 全程持账户锁, 防行情线程窗口期撮合
        with paper.account_lock(data_dir, ACCOUNT_ID):
            order, error = paper.create_order(
                data_dir, symbol, "buy", account_id=ACCOUNT_ID, qty=qty,
                order_type="market", ref_price=price, source="short_blade_entry",
            )
            if order and not error:
                order.update({
                    "strategy_id": STRATEGY_ID, "short_blade_role": "entry",
                    "signal_time": event["signal_time"], "signal_ref_price": price,
                    "signal_version": event["signal_version"],
                    "signal_reference": event["reference_market"],
                    "fill_model": "next_quote_snapshot", "capacity_verified": False,
                })
                paper.save_order(data_dir, order, ACCOUNT_ID)
                occupied.add(symbol)
                events.extend(paper_auto.auto_order_events([order], ACCOUNT_ID))
    diagnostic["orderbook_capacity_verified"] = False
    diagnostic["pending_entry_symbols"] = sorted(
        order["symbol"] for order in paper.load_orders(data_dir, ACCOUNT_ID)
        if order.get("side") == "buy" and order.get("status") == "pending"
        and order.get("strategy_id") == STRATEGY_ID
    )
    _write_status(data_dir, diagnostic)
    return events


class _PaperWorker:
    """隔离慢速 AKShare 请求，不让策略数据拉取阻塞全平台行情回调线程。"""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._pending = None
        self._events: deque[dict] = deque(maxlen=100)
        self._last_submit = 0.0
        self._thread: threading.Thread | None = None

    def submit(self, app_state, snapshot: dict[str, float], now) -> None:
        with self._condition:
            instant = monotonic_time.monotonic()
            if instant - self._last_submit < _WORKER_INTERVAL_S:
                return
            self._last_submit = instant
            self._pending = (app_state, dict(snapshot), now)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="short-blade-paper", daemon=True,
                )
                self._thread.start()
            self._condition.notify()

    def _run(self) -> None:
        while True:
            with self._condition:
                while self._pending is None:
                    self._condition.wait()
                args = self._pending
                self._pending = None
            try:
                result = run_cycle(args[0], args[1], now=args[2])
                with self._condition:
                    self._events.extend(result)
            except Exception:  # worker failures must not affect quote polling
                logger.exception("short_blade paper worker failed")

    def drain(self) -> list[dict]:
        with self._condition:
            items = list(self._events)
            self._events.clear()
            return items


_worker: _PaperWorker | None = None
_worker_lock = threading.Lock()


def submit_cycle(app_state, snapshot: dict[str, float], *, now=None) -> None:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = _PaperWorker()
        worker = _worker
    worker.submit(app_state, snapshot, now or cn_now())


def drain_events() -> list[dict]:
    with _worker_lock:
        worker = _worker
    return worker.drain() if worker else []
