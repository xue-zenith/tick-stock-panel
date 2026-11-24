"""AKShare 东方财富分钟行情 Provider。

只提供 minute 数据集，不改变其他数据集和账户的来源路由。AKShare 的分钟接口
按标的查询，且公开行情源存在限流，因此这里串行拉取、失败显式报错。
"""
from __future__ import annotations

import importlib.util
import logging
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from zoneinfo import ZoneInfo

import polars as pl

from app.data_providers.base import ProviderRequestError
from app.data_providers.minute_normalizer import CANONICAL_MINUTE_COLS, _normalize_minute

logger = logging.getLogger(__name__)

_REQUEST_INTERVAL_S = 0.3
_STOCK_API = "stock_zh_a_hist_min_em"
_INDEX_API = "index_zh_hist_min_em"
_COLUMN_MAP = {
    "时间": "datetime",
    "日期": "datetime",
    "开盘": "open",
    "最高": "high",
    "最低": "low",
    "收盘": "close",
    "成交量": "volume",
    "成交额": "amount",
}
_BEIJING = ZoneInfo("Asia/Shanghai")


def _finite_float(value) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def availability() -> tuple[bool, str]:
    """插件依赖未安装时灰显插件，不影响应用启动。"""
    try:
        installed = importlib.util.find_spec("akshare") is not None
    except (ImportError, ValueError):
        installed = False
    if not installed:
        return False, "AKShare 未安装；可在数据源设置中安装插件依赖"
    return True, "ok"


def _bare_symbol(symbol: str) -> str:
    code = str(symbol).strip().upper()
    if "." in code:
        code, exchange = code.rsplit(".", 1)
        expected = {"SH": "SH", "SZ": "SZ", "BJ": "BJ"}
        if exchange not in expected:
            raise ProviderRequestError(f"AKShare 不支持的交易所代码: {symbol}")
    if not code.isdigit():
        raise ProviderRequestError(f"AKShare 股票/指数代码非法: {symbol}")
    return code.zfill(6)


def _canonical_frame(raw, symbol: str) -> pl.DataFrame:
    if raw is None or len(raw) == 0:
        return pl.DataFrame()
    try:
        frame = pl.from_pandas(raw)
    except Exception as exc:  # upstream pandas frame shape/conversion may change
        raise ProviderRequestError(f"AKShare 返回数据无法转换 ({symbol}): {exc}") from exc
    rename = {key: value for key, value in _COLUMN_MAP.items() if key in frame.columns}
    frame = frame.rename(rename)
    if "datetime" not in frame.columns:
        raise ProviderRequestError(f"AKShare 分钟数据缺少时间列 ({symbol})")
    frame = frame.with_columns(pl.lit(symbol).alias("symbol"))
    required = {"datetime", "open", "high", "low", "close", "volume"}
    missing = required.difference(frame.columns)
    if missing:
        raise ProviderRequestError(f"AKShare 分钟数据缺少必需字段 ({symbol}): {sorted(missing)}")
    if "amount" not in frame.columns:
        frame = frame.with_columns(pl.lit(None, dtype=pl.Float64).alias("amount"))
    return _normalize_minute(
        frame.select(CANONICAL_MINUTE_COLS),
        source="akshare",
    )


class AKShareProvider:
    name = "akshare"
    builtin = True

    def __init__(self) -> None:
        self.config = type("AKShareConfig", (), {"datasets": {"minute": True}})()
        self._last_request_at = 0.0

    def close(self) -> None:
        return None

    def get_short_blade_snapshot(self) -> dict[str, dict]:
        """短刀账户专用快照补充，不声明/接管全局 realtime 数据集。

        量比、换手率和流通市值由东方财富快照直接提供。供应商未返回源端时间戳，
        因而只记录本机接收时间，调用方必须把它作为接收时间而非行情时间。
        """
        try:
            import akshare as ak
        except ImportError as exc:
            raise ProviderRequestError("AKShare 未安装；短刀分钟纸面流程暂不可用") from exc
        api = getattr(ak, "stock_zh_a_spot_em", None)
        if not callable(api):
            raise ProviderRequestError("当前 AKShare 版本未提供 stock_zh_a_spot_em")
        try:
            raw = api()
            frame = pl.from_pandas(raw) if raw is not None else pl.DataFrame()
        except Exception as exc:  # upstream/network failures are isolated here
            logger.warning("AKShare short_blade spot request failed: %s", exc)
            raise ProviderRequestError(f"AKShare 短刀快照请求失败: {exc}") from exc
        required = {"代码", "名称", "最新价", "今开", "昨收", "量比", "换手率", "流通市值"}
        missing = required.difference(frame.columns)
        if missing:
            raise ProviderRequestError(f"AKShare 短刀快照缺少字段: {sorted(missing)}")
        observed_at = datetime.now(_BEIJING).isoformat()
        out: dict[str, dict] = {}
        for row in frame.select(sorted(required)).to_dicts():
            try:
                code = str(row["代码"]).strip().zfill(6)
                if not code.isdigit():
                    continue
                exchange = "BJ" if code.startswith(("4", "8", "92")) else "SH" if code.startswith(("6", "9")) else "SZ"
                symbol = f"{code}.{exchange}"
                out[symbol] = {
                    "symbol": symbol,
                    "name": str(row["名称"] or ""),
                    "last_price": _finite_float(row["最新价"]),
                    "open_price": _finite_float(row["今开"]),
                    "prev_close": _finite_float(row["昨收"]),
                    "volume_ratio": _finite_float(row["量比"]),
                    "turnover_pct": _finite_float(row["换手率"]),
                    "float_market_cap": _finite_float(row["流通市值"]),
                    "observed_at": observed_at,
                }
            except (TypeError, ValueError):
                continue
        return out

    def _pace(self) -> None:
        delay = _REQUEST_INTERVAL_S - (time.monotonic() - self._last_request_at)
        if delay > 0:
            time.sleep(delay)
        self._last_request_at = time.monotonic()

    def iter_minute(
        self,
        symbols: list[str],
        start_time: datetime | None,
        end_time: datetime | None,
        asset_type: str = "stock",
        freq: str = "1m",
        on_chunk_done: Callable[[int, int], None] | None = None,
    ) -> Iterator[pl.DataFrame]:
        if not symbols:
            return
        if asset_type not in {"stock", "index"}:
            raise ProviderRequestError(f"AKShare 分钟接口不支持资产类型: {asset_type}")
        if freq != "1m":
            raise ProviderRequestError("AKShare 分钟插件目前只支持 1m")

        try:
            import akshare as ak
        except ImportError as exc:
            raise ProviderRequestError("AKShare 未安装；请先在数据源设置中安装插件依赖") from exc

        api_name = _STOCK_API if asset_type == "stock" else _INDEX_API
        api = getattr(ak, api_name, None)
        if not callable(api):
            raise ProviderRequestError(f"当前 AKShare 版本未提供 {api_name}")

        start = start_time.strftime("%Y-%m-%d %H:%M:%S") if start_time else "1979-09-01 09:30:00"
        end = end_time.strftime("%Y-%m-%d %H:%M:%S") if end_time else "2222-01-01 15:00:00"
        for index, symbol in enumerate(symbols, start=1):
            self._pace()
            try:
                kwargs = {
                    "symbol": _bare_symbol(symbol),
                    "period": "1",
                    "start_date": start,
                    "end_date": end,
                }
                if asset_type == "stock":
                    kwargs["adjust"] = ""
                raw = api(**kwargs)
                frame = _canonical_frame(raw, symbol)
            except ProviderRequestError:
                raise
            except Exception as exc:  # isolate upstream/network errors at provider boundary
                logger.warning("AKShare minute request failed (%s, %s): %s", asset_type, symbol, exc)
                raise ProviderRequestError(f"AKShare 分钟请求失败 ({symbol}): {exc}") from exc
            if not frame.is_empty():
                yield frame
            if on_chunk_done:
                on_chunk_done(index, len(symbols))

    def get_minute(
        self,
        symbols: list[str],
        start_time: datetime | None,
        end_time: datetime | None,
        asset_type: str = "stock",
        freq: str = "1m",
        on_chunk_done: Callable[[int, int], None] | None = None,
    ) -> pl.DataFrame:
        frames = list(self.iter_minute(
            symbols, start_time, end_time, asset_type, freq, on_chunk_done,
        ))
        return pl.concat(frames, how="vertical_relaxed") if frames else pl.DataFrame()
