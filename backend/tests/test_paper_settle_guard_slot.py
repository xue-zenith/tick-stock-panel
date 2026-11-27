"""paper_settle_guard 与重任务执行槽的互斥回归测试。

背景: guard 原先只检查 job_store.active_id(), 与手动启动的数据任务存在
TOCTOU 窗口 —— 检查通过后用户立即手动启动同步, 结算读会与管道的分区写并发。
现在 guard 必须占用重任务执行槽 (与 _run_tracked 同一纪律), 拿不到即跳过。
"""
import types

import pytest

from app.jobs import daily_pipeline as dp
from app.services.pipeline_jobs import (
    release_run_slot,
    try_acquire_run_slot,
)


def _make_scheduler(monkeypatch, settle_calls, app_state):
    monkeypatch.setattr(
        dp, "settle_paper_catch_up", lambda repo: settle_calls.append(repo) or {},
    )
    monkeypatch.setattr(dp, "_get_app_state", lambda: app_state)
    repo = types.SimpleNamespace(store=types.SimpleNamespace(data_dir=None))
    return dp.start_scheduler(repo, None)


@pytest.mark.asyncio
async def test_guard_skips_when_run_slot_held(tmp_path, monkeypatch):
    settle_calls: list = []
    app_state = types.SimpleNamespace(repo=object())
    sched = _make_scheduler(monkeypatch, settle_calls, app_state)
    try:
        guard = sched.get_job("paper_settle_guard").func
        assert try_acquire_run_slot("simulated_pipeline_job") is True
        try:
            guard()
            assert settle_calls == []
        finally:
            release_run_slot("simulated_pipeline_job")
    finally:
        sched.shutdown(wait=False)


@pytest.mark.asyncio
async def test_guard_runs_and_releases_slot(tmp_path, monkeypatch):
    settle_calls: list = []
    repo = object()
    app_state = types.SimpleNamespace(repo=repo)
    sched = _make_scheduler(monkeypatch, settle_calls, app_state)
    try:
        guard = sched.get_job("paper_settle_guard").func
        guard()
        assert settle_calls == [repo]
        # finally 必须释放槽, 否则后续所有数据任务永远拿不到执行资格
        assert try_acquire_run_slot("next_job") is True
        release_run_slot("next_job")
    finally:
        release_run_slot("paper_settle_guard")
        sched.shutdown(wait=False)
