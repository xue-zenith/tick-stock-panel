"""paper 账户级写锁回归: 账户间互不阻塞。

背景: 原实现单把全局 PAPER_LOCK 横跨全部账户 —— 一个账户的多日补结算/
净值空洞回填 (秒~十秒级持锁) 会饿死其他账户的盘中即时撮合与下单。
台账/订单/持仓全部落在 accounts/{id}/ 之下且无跨账户不变量, 互斥按
(data_dir, account_id) 粒度即可。
"""
import threading
import time
from pathlib import Path

from app.strategy import paper


def test_per_account_lock_independence(tmp_path: Path):
    """A 账户持锁 (模拟慢结算) 期间, B 账户下单不被阻塞。"""
    paper.create_account(tmp_path, 1_000_000, account_id="acc_a")
    paper.create_account(tmp_path, 1_000_000, account_id="acc_b")

    acquired = threading.Event()
    release = threading.Event()

    def _hold_a() -> None:
        with paper.account_lock(tmp_path, "acc_a"):
            acquired.set()
            release.wait(5)

    holder = threading.Thread(target=_hold_a, daemon=True)
    holder.start()
    assert acquired.wait(2), "持锁线程未就绪"

    t0 = time.monotonic()
    order, err = paper.create_order(
        tmp_path, "600000.SH", "buy",
        account_id="acc_b", qty=100, order_type="next_open", ref_price=10.0,
    )
    elapsed = time.monotonic() - t0

    release.set()
    holder.join(2)
    assert err is None and order is not None
    assert elapsed < 1.0, f"B 账户下单被 A 账户的锁阻塞 ({elapsed:.2f}s)"


def test_same_account_lock_is_reentrant(tmp_path: Path):
    """同账户锁可重入 (RLock): 自动跟单 → create_order 嵌套链不死锁。"""
    paper.create_account(tmp_path, 1_000_000, account_id="acc_r")
    with paper.account_lock(tmp_path, "acc_r"):
        order, err = paper.create_order(
            tmp_path, "600000.SH", "buy",
            account_id="acc_r", qty=100, order_type="next_open", ref_price=10.0,
        )
        assert err is None and order is not None
