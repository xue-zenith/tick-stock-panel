from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import polars as pl

from app.strategy import paper, paper_auto
from app.strategy import short_blade_live as short_blade

DAY = date(2026, 11, 19)
BJ = ZoneInfo("Asia/Shanghai")
ACCOUNT = short_blade.ACCOUNT_ID
SYMBOL = "600000.SH"


def _minute_frames():
    times = [datetime(2026, 11, 19, 9, 30) + timedelta(minutes=i) for i in range(120)]
    times += [datetime(2026, 11, 19, 13, 0) + timedelta(minutes=i) for i in range(111)]
    rows = []
    for stamp in times:
        close = 100.0
        if stamp == datetime(2026, 11, 19, 14, 50):
            close = 104.0
        rows.append({
            "symbol": SYMBOL, "datetime": stamp, "open": close, "high": close,
            "low": close, "close": close, "volume": 1000 / len(times),
            "amount": 10_200_000 / len(times),
        })
    return pl.DataFrame(rows)


def _app_state():
    stock_minutes = _minute_frames()
    history = pl.DataFrame({
        "date": [DAY - timedelta(days=i) for i in range(20, 0, -1)],
        "symbol": [SYMBOL] * 20,
        "signal_limit_up": [True] + [False] * 19,
        "amount": [200_000_000.0] * 20,
    })
    quotes = pl.DataFrame({
        "symbol": [SYMBOL], "name": ["浦发银行"], "prev_close": [100.0],
        "raw_close": [104.0], "close": [104.0], "limit_up_price": [110.0],
    })
    repo = SimpleNamespace(
        get_minute_batch=lambda *_: stock_minutes,
        get_enriched_history=lambda *_: history,
    )
    quote_service = SimpleNamespace(get_enriched_today=lambda: (quotes, DAY))
    return SimpleNamespace(
        repo=repo, quote_service=quote_service,
        minute_refresh=SimpleNamespace(is_healthy=lambda: True),
        capabilities=object(),
    )


def _ak_snapshot(now, **overrides):
    row = {
        "symbol": SYMBOL, "name": "浦发银行", "last_price": 104.0,
        "open_price": 100.0, "prev_close": 100.0, "volume_ratio": 1.5,
        "turnover_pct": 7.0, "float_market_cap": 10_000_000_000.0,
        "observed_at": now.isoformat(),
    }
    row.update(overrides)
    return {SYMBOL: row}


def test_signal_uses_same_stock_index_timestamps_and_required_fields(monkeypatch):
    now = datetime(2026, 11, 19, 14, 51, 15, tzinfo=BJ)
    index = pl.DataFrame({
        "symbol": ["000001.SH", "000001.SH"],
        "datetime": [datetime(2026, 11, 19, 14, 30), datetime(2026, 11, 19, 14, 50)],
        "close": [100.0, 101.0],
    })
    monkeypatch.setattr(short_blade, "_short_blade_snapshot", lambda: _ak_snapshot(now))
    monkeypatch.setattr(
        "app.services.kline_sync.fetch_minute_single",
        lambda *args, **kwargs: index,
    )
    # 决策日来自域模块自己的北京时钟; 不钉住就会拿真实今天比对测试快照的 DAY
    monkeypatch.setattr(short_blade, "cn_today", lambda: DAY)
    diagnostic = {}

    signals = short_blade._minute_signal(_app_state(), now, diagnostic)

    assert len(signals) == 1
    assert signals[0]["signal_time"] == "2026-11-19T14:50:00"
    assert signals[0]["reference_market"]["index_minute_price"] == 101.0
    assert signals[0]["reference_market"]["float_market_cap"] == 10_000_000_000.0
    assert signals[0]["reference_market"]["volume_ratio"] == 1.5
    assert diagnostic["orderbook_capacity_verified"] is False


def test_signal_fails_closed_and_records_missing_supplier_volume_ratio(monkeypatch):
    now = datetime(2026, 11, 19, 14, 51, 15, tzinfo=BJ)
    index = pl.DataFrame({
        "symbol": ["000001.SH", "000001.SH"],
        "datetime": [datetime(2026, 11, 19, 14, 30), datetime(2026, 11, 19, 14, 50)],
        "close": [100.0, 101.0],
    })
    monkeypatch.setattr(
        short_blade, "_short_blade_snapshot",
        lambda: _ak_snapshot(now, volume_ratio=None),
    )
    monkeypatch.setattr(
        "app.services.kline_sync.fetch_minute_single",
        lambda *args, **kwargs: index,
    )
    monkeypatch.setattr(short_blade, "cn_today", lambda: DAY)
    diagnostic = {}

    signals = short_blade._minute_signal(_app_state(), now, diagnostic)

    assert signals == []
    assert diagnostic["reason"] == "无带有效接收时间的 AKShare 供应商字段"
    assert diagnostic["data_skips"]["AKShare快照必需字段为空"] == 1


def test_short_blade_entry_order_never_uses_daily_close_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "_MIGRATION_DONE", True)
    paper.create_account(tmp_path, 100_000, account_id=ACCOUNT)
    order, error = paper.create_order(
        tmp_path, SYMBOL, "buy", account_id=ACCOUNT, qty=100,
        order_type="market", ref_price=100, source="short_blade_entry",
    )
    assert error is None
    order.update({"strategy_id": short_blade.STRATEGY_ID, "short_blade_role": "entry"})
    paper.save_order(tmp_path, order, ACCOUNT)
    monkeypatch.setattr(paper, "read_daily_bar", lambda *args: {"open": 100.0, "close": 105.0})

    paper.settle_day(tmp_path, DAY.isoformat(), account_id=ACCOUNT)

    result = paper.get_order(tmp_path, order["id"], ACCOUNT)
    assert result["status"] == "expired"
    assert "禁止日线收盘价替代分钟撮合" in result["reason"]
    assert paper.load_fills(tmp_path, ACCOUNT) == []


def test_short_blade_next_day_gap_stop_creates_next_snapshot_exit(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "_MIGRATION_DONE", True)
    paper.create_account(tmp_path, 100_000, account_id=ACCOUNT)
    paper_auto.create_auto_rule(tmp_path, {
        "name": "短刀", "match_kind": "strategy", "match_id": "short_blade",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10,
        "order_type": "next_open", "cooldown_days": 0, "max_positions": 3,
        "enabled": True,
    }, account_id=ACCOUNT)
    paper._append_fill(tmp_path, {
        "seq": 1, "ts": "2026-11-18T14:55:00+08:00", "date": "2026-11-18",
        "order_id": "prior-fill", "symbol": SYMBOL, "asset_type": "stock",
        "side": "buy", "qty": 100, "price": 100.0, "fee": 5.0, "kind": "fill",
    }, ACCOUNT)
    paper._materialize(tmp_path, ACCOUNT, settle_day="2026-11-18")
    monkeypatch.setattr(short_blade, "_short_blade_snapshot", lambda: _ak_snapshot(
        datetime(2026, 11, 19, 10, 15, tzinfo=BJ), open_price=94.0,
    ))
    state = _app_state()
    state.repo.store = SimpleNamespace(data_dir=tmp_path)
    state.quote_service.get_enriched_today = lambda: (
        pl.DataFrame({"symbol": [SYMBOL], "open": [94.0]}), DAY,
    )

    events = short_blade.run_cycle(
        state, {SYMBOL: 94.0}, now=datetime(2026, 11, 19, 10, 15, tzinfo=BJ),
    )

    orders = paper.load_orders(tmp_path, ACCOUNT)
    sell = next(order for order in orders if order["side"] == "sell")
    assert sell["status"] == "pending"
    assert sell["short_blade_role"] == "exit"
    assert sell["exit_reason"] == "next_day_open_gap_stop"
    assert sell["fill_model"] == "next_quote_snapshot"
    assert events


def test_entry_order_waits_for_next_quote_snapshot_and_fills_with_costs(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "_MIGRATION_DONE", True)
    paper.create_account(tmp_path, 100_000, account_id=ACCOUNT)
    paper_auto.create_auto_rule(tmp_path, {
        "name": "短刀", "match_kind": "strategy", "match_id": "short_blade",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10,
        "order_type": "next_open", "cooldown_days": 0, "max_positions": 3,
        "enabled": True,
    }, account_id=ACCOUNT)
    now = datetime(2026, 11, 19, 14, 52, tzinfo=BJ)
    monkeypatch.setattr(short_blade, "_short_blade_snapshot", lambda: _ak_snapshot(now))
    monkeypatch.setattr(short_blade, "_minute_signal", lambda *_args, **_kwargs: [{
        "symbol": SYMBOL, "price": 10.0, "reference_price": 10.0,
        "signal_time": "2026-11-19T14:51:00", "signal_version": "short_blade_v1",
        "reference_market": {"minute_time": "2026-11-19T14:51:00"},
    }])
    state = SimpleNamespace(repo=SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path)))

    short_blade.run_cycle(state, {SYMBOL: 10.0}, now=now)
    order = next(o for o in paper.load_orders(tmp_path, ACCOUNT) if o["side"] == "buy")
    assert order["status"] == "pending"
    assert order["fill_model"] == "next_quote_snapshot"
    assert order["signal_time"] == "2026-11-19T14:51:00"
    assert paper.load_fills(tmp_path, ACCOUNT) == []

    monkeypatch.setattr(paper, "_prev_close", lambda *_args: 10.0)
    fills = paper.evaluate_intraday(tmp_path, {SYMBOL: 10.1}, account_id=ACCOUNT)

    assert len(fills) == 1
    assert fills[0]["price"] > 10.1  # account slippage is applied
    assert paper.get_order(tmp_path, order["id"], ACCOUNT)["status"] == "filled"
    assert paper.load_positions(tmp_path, ACCOUNT)[SYMBOL]["qty"] == order["qty"]


def test_account_pinned_provider_route_does_not_use_global_minute_setting(monkeypatch):
    from app.services import kline_sync

    stamp = datetime(2026, 11, 19, 14, 50)
    frame = pl.DataFrame({
        "symbol": ["000001.SH"], "datetime": [stamp], "open": [100.0],
        "high": [101.0], "low": [99.0], "close": [100.5],
        "volume": [100.0], "amount": [1_000_000.0],
    })
    calls = []
    source = SimpleNamespace(
        config=SimpleNamespace(datasets={"minute": True}),
        get_minute=lambda symbols, start, end, **kwargs: calls.append((symbols, kwargs)) or frame,
    )
    monkeypatch.setattr(kline_sync, "_resolve_minute_provider", lambda _name: (source, False, None))

    result = kline_sync._fetch_minute_single(
        "000001.SH", DAY, "index", capset=object(), raw_basis=False,
        provider_name="akshare",
    )

    assert result["symbol"].to_list() == ["000001.SH"]
    assert calls[0][0] == ["000001.SH"]
    assert calls[0][1]["asset_type"] == "index"


def test_short_blade_account_rule_does_not_trigger_from_generic_strategy_event(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "_MIGRATION_DONE", True)
    paper.create_account(tmp_path, 100_000, account_id=ACCOUNT)
    paper.create_account(tmp_path, 100_000, account_id="other")
    rule = {
        "name": "短刀", "match_kind": "strategy", "match_id": "short_blade",
        "side": "buy", "size_mode": "fixed_amount", "size_value": 5_000,
        "order_type": "next_open", "cooldown_days": 0, "max_positions": 3,
        "enabled": True,
    }
    paper_auto.create_auto_rule(tmp_path, rule, account_id=ACCOUNT)
    paper_auto.create_auto_rule(tmp_path, rule, account_id="other")
    event = [{
        "source": "strategy", "strategy_id": "short_blade", "type": "buy_signal",
        "symbol": SYMBOL, "price": 10.0,
    }]

    assert paper_auto.on_rule_events(tmp_path, event, account_id=ACCOUNT) == []
    assert len(paper_auto.on_rule_events(tmp_path, event, account_id="other")) == 1


def test_entry_create_save_window_holds_account_lock(tmp_path, monkeypatch):
    """回归: create → 注记 → save 必须全程持有账户锁。

    若 save 在锁外, create 与 save 的窗口里行情线程可插入 evaluate_intraday
    撮合该 market 单, 随后被 stale pending 写回, 下一 tick 双重撮合。
    观察者在窗口期内尝试非阻塞获取账户锁, 拿到即判违规。
    """
    import threading
    import time

    monkeypatch.setattr(paper, "_MIGRATION_DONE", True)
    paper.create_account(tmp_path, 100_000, account_id=ACCOUNT)
    paper_auto.create_auto_rule(tmp_path, {
        "name": "短刀", "match_kind": "strategy", "match_id": "short_blade",
        "side": "auto", "size_mode": "pct_equity", "size_value": 10,
        "order_type": "next_open", "cooldown_days": 0, "max_positions": 3,
        "enabled": True,
    }, account_id=ACCOUNT)
    now = datetime(2026, 11, 19, 14, 52, tzinfo=BJ)
    monkeypatch.setattr(short_blade, "_short_blade_snapshot", lambda: _ak_snapshot(now))
    monkeypatch.setattr(short_blade, "_minute_signal", lambda *_args, **_kwargs: [{
        "symbol": SYMBOL, "price": 10.0, "reference_price": 10.0,
        "signal_time": "2026-11-19T14:51:00", "signal_version": "short_blade_v1",
        "reference_market": {"minute_time": "2026-11-19T14:51:00"},
    }])

    window = threading.Event()
    breach = threading.Event()
    real_create, real_save = paper.create_order, paper.save_order

    def create_then_open_window(*args, **kwargs):
        result = real_create(*args, **kwargs)
        window.set()
        time.sleep(0.02)  # 拉宽可观测窗口; 修复后锁被本线程持有, 观察者拿不到
        return result

    def save_then_close_window(*args, **kwargs):
        result = real_save(*args, **kwargs)
        window.clear()
        return result

    monkeypatch.setattr(paper, "create_order", create_then_open_window)
    monkeypatch.setattr(paper, "save_order", save_then_close_window)
    account_mutex = paper.account_lock(tmp_path, ACCOUNT)

    def observer():
        if not window.wait(timeout=3.0):
            return
        while window.is_set() and not breach.is_set():
            if account_mutex.acquire(blocking=False):
                breach.set()
                account_mutex.release()

    observer_thread = threading.Thread(target=observer, daemon=True)
    observer_thread.start()
    try:
        state = SimpleNamespace(repo=SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path)))
        short_blade.run_cycle(state, {SYMBOL: 10.0}, now=now)
    finally:
        window.clear()
        observer_thread.join(timeout=2.0)

    assert not breach.is_set(), "create→save 窗口内账户锁被并发获取, 行情线程可插入撮合"
    order = next(o for o in paper.load_orders(tmp_path, ACCOUNT) if o["side"] == "buy")
    assert order["status"] == "pending"
    assert order["short_blade_role"] == "entry"
