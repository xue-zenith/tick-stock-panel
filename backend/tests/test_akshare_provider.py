from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from app.data_providers.base import ProviderRequestError
from app.plugins.akshare import provider


def test_stock_minute_is_normalized_to_canonical_beijing_frame(monkeypatch):
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame({
            "时间": ["2026-11-19 14:51:00"],
            "开盘": [10.0], "最高": [10.2], "最低": [9.9], "收盘": [10.1],
            "成交量": [1200], "成交额": [1212000],
        })

    monkeypatch.setitem(__import__("sys").modules, "akshare", SimpleNamespace(stock_zh_a_hist_min_em=fetch))
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    result = provider.AKShareProvider().get_minute(
        ["600000.SH"], datetime(2026, 11, 19, 14, 50), datetime(2026, 11, 19, 15),
    )

    assert result.columns == provider.CANONICAL_MINUTE_COLS
    assert result["symbol"].to_list() == ["600000.SH"]
    assert result["datetime"].to_list() == [datetime(2026, 11, 19, 14, 51)]
    assert result["volume"].to_list() == [1200.0]
    assert calls[0]["symbol"] == "600000"
    assert calls[0]["adjust"] == ""


def test_index_minute_uses_index_api_and_exchange_suffix_is_removed(monkeypatch):
    calls = []

    def fetch(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame({
            "时间": ["2026-11-19 14:51:00"],
            "开盘": [3000.0], "最高": [3001.0], "最低": [2999.0], "收盘": [3000.5],
            "成交量": [100], "成交额": [1000000],
        })

    monkeypatch.setitem(__import__("sys").modules, "akshare", SimpleNamespace(index_zh_hist_min_em=fetch))
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    result = provider.AKShareProvider().get_minute(
        ["000001.SH"], None, None, asset_type="index",
    )

    assert result["symbol"].to_list() == ["000001.SH"]
    assert calls[0]["symbol"] == "000001"
    assert "adjust" not in calls[0]


def test_missing_required_field_fails_closed(monkeypatch):
    monkeypatch.setitem(
        __import__("sys").modules,
        "akshare",
        SimpleNamespace(stock_zh_a_hist_min_em=lambda **_: pd.DataFrame({"时间": ["2026-11-19 14:51:00"]})),
    )
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)

    with pytest.raises(ProviderRequestError, match="缺少必需字段"):
        provider.AKShareProvider().get_minute(["600000.SH"], None, None)


def test_upstream_error_is_reported_as_provider_error(monkeypatch):
    def fail(**_):
        raise RuntimeError("temporarily rate limited")

    monkeypatch.setitem(__import__("sys").modules, "akshare", SimpleNamespace(stock_zh_a_hist_min_em=fail))
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)

    with pytest.raises(ProviderRequestError, match="分钟请求失败"):
        provider.AKShareProvider().get_minute(["600000.SH"], None, None)


def test_non_one_minute_frequency_is_rejected():
    with pytest.raises(ProviderRequestError, match="只支持 1m"):
        provider.AKShareProvider().get_minute(["600000.SH"], None, None, freq="5m")


def test_short_blade_snapshot_normalizes_vendor_fields_without_global_realtime(monkeypatch):
    def fetch():
        return pd.DataFrame({
            "代码": ["600000"], "名称": ["浦发银行"], "最新价": [10.2], "今开": [10.0],
            "昨收": [10.0], "量比": [1.6], "换手率": [7.1], "流通市值": [10_000_000_000],
        })

    monkeypatch.setitem(__import__("sys").modules, "akshare", SimpleNamespace(stock_zh_a_spot_em=fetch))
    values = provider.AKShareProvider().get_short_blade_snapshot()

    assert "realtime" not in provider.AKShareProvider().config.datasets
    assert values["600000.SH"]["volume_ratio"] == 1.6
    assert values["600000.SH"]["turnover_pct"] == 7.1
    assert values["600000.SH"]["float_market_cap"] == 10_000_000_000
    assert values["600000.SH"]["open_price"] == 10.0
    assert "+08:00" in values["600000.SH"]["observed_at"]


def test_short_blade_snapshot_fails_closed_when_required_supplier_field_missing(monkeypatch):
    monkeypatch.setitem(
        __import__("sys").modules,
        "akshare",
        SimpleNamespace(stock_zh_a_spot_em=lambda: pd.DataFrame({"代码": ["600000"]})),
    )

    with pytest.raises(ProviderRequestError, match="短刀快照缺少字段"):
        provider.AKShareProvider().get_short_blade_snapshot()
