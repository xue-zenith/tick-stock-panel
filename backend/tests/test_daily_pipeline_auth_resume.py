"""鉴权间歇拒绝的等待续跑语义测试 (daily_pipeline._sync_with_auth_resume)。

tdxquant 服务端按时间窗口摆动拒绝凭据: 管线在 sync_daily/sync_adj 中途被
ProviderRequestError 打断时, 应等熔断冷却后按差量只补缺失标的, 连续多轮
仍被拒才 fail-closed 上抛; 分区已完整时立即上抛, 不空转。
"""

from __future__ import annotations

import pytest

from app.data_providers.base import ProviderRequestError
from app.jobs import daily_pipeline as dp

SYMBOLS = ["000001.SZ", "000002.SZ", "000003.SZ"]
MISSING = ["000002.SZ", "000003.SZ"]


class _Emitter:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def __call__(self, stage, pct, msg, **_kw) -> None:
        self.messages.append(msg)


def test_resume_second_round_only_missing_symbols(monkeypatch):
    """首轮被拒 → 冷却等待(虚拟化) → 第二轮只拉缺失标的并返回其结果。"""
    monkeypatch.setattr(dp.time, "sleep", lambda _s: None)
    calls: list[list[str]] = []

    def run_round(todo: list[str]) -> int:
        calls.append(list(todo))
        if len(calls) == 1:
            raise ProviderRequestError("TokenKey Insufficient Or Key Error")
        return len(todo)

    emitter = _Emitter()
    written = dp._sync_with_auth_resume(
        run_round, symbols=SYMBOLS, emit=emitter,
        stage="sync_daily", progress_pct=45,
        missing_fn=lambda: MISSING,
    )
    assert calls[0] == SYMBOLS
    assert calls[1] == MISSING  # 差量续跑只拉缺失标的
    assert written == len(MISSING)
    assert any("冷却等待" in m for m in emitter.messages)  # 心跳保持任务活跃


def test_resume_exhausts_rounds_then_raises(monkeypatch):
    """连续 _AUTH_RESUME_ROUNDS 轮重试仍被拒 → fail-closed 上抛。"""
    monkeypatch.setattr(dp.time, "sleep", lambda _s: None)
    calls: list[list[str]] = []

    def run_round(todo: list[str]) -> int:
        calls.append(list(todo))
        raise ProviderRequestError("TokenKey Insufficient")

    with pytest.raises(ProviderRequestError):
        dp._sync_with_auth_resume(
            run_round, symbols=SYMBOLS, emit=_Emitter(),
            stage="sync_daily", progress_pct=45,
            missing_fn=lambda: MISSING,
        )
    assert len(calls) == 1 + dp._AUTH_RESUME_ROUNDS


def test_missing_empty_raises_immediately(monkeypatch):
    """分区已完整仍报错 → 不空转重试, 立即上抛。"""
    monkeypatch.setattr(dp.time, "sleep", lambda _s: None)
    calls: list[list[str]] = []

    def run_round(todo: list[str]) -> int:
        calls.append(list(todo))
        raise ProviderRequestError("rejected")

    with pytest.raises(ProviderRequestError):
        dp._sync_with_auth_resume(
            run_round, symbols=SYMBOLS, emit=_Emitter(),
            stage="sync_daily", progress_pct=45,
            missing_fn=lambda: [],
        )
    assert len(calls) == 1


def test_no_error_single_call(monkeypatch):
    """无异常时单次调用直通。"""
    monkeypatch.setattr(dp.time, "sleep", lambda _s: None)
    calls: list[list[str]] = []

    def run_round(todo: list[str]) -> int:
        calls.append(list(todo))
        return 42

    assert dp._sync_with_auth_resume(
        run_round, symbols=SYMBOLS, emit=_Emitter(),
        stage="sync_adj", progress_pct=50,
    ) == 42
    assert calls == [SYMBOLS]
