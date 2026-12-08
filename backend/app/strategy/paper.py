"""虚拟账户(模拟盘)域模块 — 虚拟资金 + 真实行情价格的模拟撮合, 不接券商不做实盘。

设计文档: docs/paper-trading-plan.md。与回测互补: 回测重放历史, 模拟盘实时向前。

账务正确性原则: fills.jsonl 成交台账是唯一事实源 (append-only), 持仓/现金/净值
全部可由台账重放推导; 修复一律以追加记录表达 (除权 corp_action / 冲正), 不改历史行。

价格口径: 全程不复权 raw 价 (与真实交易一致)。费用参数与回测引擎
(app/backtest/engine.py) 同名同默认值: commission_pct 双边佣金 / stamp_tax_pct
卖出印花税 / slippage_bps 滑点。

多账户 (V2): 数据目录 data/paper/accounts/{account_id}/, 账户间完全隔离
(订单/台账/持仓/净值/自动规则均按账户存放)。所有域函数带 account_id 参数
(默认 "default", 即迁移前的单账户)。旧版 data/paper/ 单账户布局首次访问时
自动迁移到 accounts/default/, 一次性且幂等。

撮合规则:
  - 即时单: 盘中由行情轮询钩子按最新快照价成交 (evaluate_intraday);
  - next_open / close 单: 盘后管道 settle_day 按当日 raw_open / raw_close 成交;
  - T+1: 当日买入次一交易日方可卖 (lots 按 buy_date 记账, available = date < today);
  - 涨跌停: 触及涨停的买单 / 跌停的卖单默认拒单 (expired 留痕); 账户开启
    queue_limit_orders 后转「排队次日重试」(转 next_open, 计顺延, 超限过期);
  - 停牌/缺行情: 顺延, 连续顺延超过 max_postpone 日自动过期;
  - 除权: 按 ex_factor 调整持仓数量(乘 factor)与成本(除以 factor), 台账记 corp_action;
    现金分红金额不在因子数据中, 不处理。
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections import OrderedDict
from copy import deepcopy
from datetime import date as _date
from datetime import datetime
from datetime import time as _time
from datetime import timedelta as _timedelta
from pathlib import Path

import polars as pl

from app.market_time import CN_TZ, cn_now, cn_today
from app.parquet import parquet_glob, scan_daily_parquet
from app.services.fs_utils import atomic_write_text

logger = logging.getLogger(__name__)

# ── 账户级写互斥 ─────────────────────────────────────────
# 全部台账/订单/持仓数据都落在 accounts/{id}/ 之下, 账户间无共享不变量:
# 互斥按 (data_dir, account_id) 粒度 —— 不同账户的盘中撮合/盘后结算互不阻塞,
# 一个慢账户 (多日补结算、空洞回填) 不再饿死其他账户的行情 tick 撮合。
# RLock 保持既有重入语义 (on_rule_events → create_order、settle → _fill_order
# 等嵌套链)。键含 data_dir, 测试的临时目录与真实数据目录不串锁。
_PAPER_ACCOUNT_LOCKS: dict[tuple[str, str], threading.RLock] = {}
_PAPER_ACCOUNT_LOCKS_GUARD = threading.Lock()


def account_lock(data_dir: Path, account_id: str | None = None) -> threading.RLock:
    """返回该账户的进程内写锁 (域内全部写路径与外部执行器共用同一把)。"""
    if account_id is None:
        account_id = DEFAULT_ACCOUNT_ID
    key = (str(data_dir), str(account_id))
    with _PAPER_ACCOUNT_LOCKS_GUARD:
        lock = _PAPER_ACCOUNT_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PAPER_ACCOUNT_LOCKS[key] = lock
        return lock

# 费用默认值 — 与回测 engine.py 一致
DEFAULT_COMMISSION_PCT = 0.00025   # 双边佣金 万2.5
MIN_COMMISSION = 5.0               # 佣金最低 5 元
DEFAULT_STAMP_TAX_PCT = 0.001      # 印花税, 仅卖出
DEFAULT_SLIPPAGE_BPS = 5.0         # 滑点 (bps, 万分之5)

MAX_POSTPONE_DAYS = 3             # 顺延上限: 连续 N 个交易日无法成交自动过期
# 结算价格的打印时刻 (北京墙钟): 开盘价 09:30 / 收盘价 15:00。下单晚于该时刻的单
# 不能按当日这个价成交 (下单时价格已知), 留到下一交易日结算
_SESSION_OPEN = _time(9, 30)
_SESSION_CLOSE = _time(15, 0)
LOT_SIZE = 100                     # 一手 100 股 (股票/ETF 同)
MAX_POSITION_SYMBOLS = 50          # 持仓标的数上限 (防误操作)
DEFAULT_ACCOUNT_ID = "default"
_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

_MIGRATION_DONE = False
_ORDER_CACHE_LOCK = threading.Lock()
_ORDER_CACHE: OrderedDict[tuple[str, str], tuple[int, list[dict]]] = OrderedDict()
_ORDER_CACHE_MAX_ACCOUNTS = 128

# 最近收盘价缓存: 估值回退价 (overview 缺实时快照时用), 全账户共享。
# 键 = (data_dir, asset_type); 值 = (分区指纹, {symbol: close}, 到期 monotonic)。
# 指纹含最新分区名 + 分区数 + 分区内文件最新 mtime, 任一分区被改写即失效,
# 因此日K落盘后第一次估值就会重新扫描 (校验本身只 stat 目录项, 实测 2.6ms)。
_LAST_CLOSE_LOCK = threading.Lock()
_LAST_CLOSE_CACHE: dict[
    tuple[str, str], tuple[tuple[str, int, int], dict[str, float], float]
] = {}
_LAST_CLOSE_TTL_S = 300.0


# ── 路径与账户目录 ──────────────────────────────────────
def validate_account_id(account_id: str) -> str:
    """账户 ID 只允许字母/数字/下划线/短横线 (防路径穿越), 非法抛 ValueError。"""
    if not isinstance(account_id, str) or not _ACCOUNT_ID_RE.match(account_id or ""):
        raise ValueError(f"账户 ID 非法 (仅限字母数字下划线短横线, ≤32 字符): {account_id!r}")
    return account_id


def accounts_base(data_dir: Path) -> Path:
    return Path(data_dir) / "paper" / "accounts"


def _migrate_legacy(data_dir: Path) -> None:
    """旧单账户布局 data/paper/* → data/paper/accounts/default/* (一次性, 幂等)。

    仅当旧 account.json 存在且 accounts/ 尚不存在时迁移; 移动失败只留痕不阻断
    (下次访问重试), 避免迁移异常导致模拟盘整体不可用。
    """
    legacy = Path(data_dir) / "paper"
    base = accounts_base(data_dir)
    if not (legacy / "account.json").exists() or base.exists():
        return
    dest = base / DEFAULT_ACCOUNT_ID
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for name in ("account.json", "orders", "fills.jsonl", "positions.json", "nav", "auto_rules"):
            src = legacy / name
            if src.exists():
                shutil.move(str(src), str(dest / name))
        logger.info("paper: 旧单账户数据已迁移到 %s", dest)
    except Exception as e:  # noqa: BLE001
        logger.warning("paper 旧数据迁移失败 (下次重试): %s", e)
        # 迁移半途而废时目标目录已建立, 会跳过后续重试 — 清掉半成品目录保证可重试
        try:
            if dest.exists() and not (dest / "account.json").exists():
                shutil.rmtree(dest, ignore_errors=True)
                if not any(base.iterdir()):
                    base.rmdir()
        except Exception:  # noqa: BLE001
            pass


def _root(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> Path:
    global _MIGRATION_DONE
    if not _MIGRATION_DONE:
        _migrate_legacy(data_dir)
        _MIGRATION_DONE = True
    d = accounts_base(data_dir) / validate_account_id(account_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _orders_dir(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> Path:
    d = _root(data_dir, account_id) / "orders"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _nav_dir(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> Path:
    d = _root(data_dir, account_id) / "nav"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now_iso() -> str:
    return cn_now().isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"


def _order_sort_key(order: dict) -> tuple:
    """撮合顺序: created_at 先到先得; 同刻则按 id (内含毫秒戳+随机后缀, 稳定)。"""
    return (order.get("created_at", ""), order.get("id", ""))


# ── 账户 ────────────────────────────────────────────────
def get_account(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> dict | None:
    return _read_account(data_dir, account_id)


def _read_account(data_dir: Path, account_id: str) -> dict | None:
    p = _root(data_dir, account_id) / "account.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning("paper account load failed: %s", e)
        return None


def create_account(
    data_dir: Path,
    initial_cash: float,
    *,
    account_id: str = DEFAULT_ACCOUNT_ID,
    name: str | None = None,
    commission_pct: float = DEFAULT_COMMISSION_PCT,
    stamp_tax_pct: float = DEFAULT_STAMP_TAX_PCT,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
    queue_limit_orders: bool = False,
) -> dict:
    """创建账户 (同 id 已存在则原样返回, 不覆盖 — 幂等)。"""
    validate_account_id(account_id)
    with account_lock(data_dir, account_id):
        existing = get_account(data_dir, account_id)
        if existing is not None:
            return existing
        if isinstance(initial_cash, bool) or not isinstance(initial_cash, (int, float)) or initial_cash <= 0:
            raise ValueError("初始资金必须是正数")
        acc = {
            "id": account_id,
            "name": (name or "").strip() or account_id,
            "initial_cash": float(initial_cash),
            "cash": float(initial_cash),
            "commission_pct": float(commission_pct),
            "stamp_tax_pct": float(stamp_tax_pct),
            "slippage_bps": float(slippage_bps),
            "queue_limit_orders": bool(queue_limit_orders),
            "status": "active",  # active / frozen
            "created_at": _now_iso(),
        }
        atomic_write_text(_root(data_dir, account_id) / "account.json", json.dumps(acc, ensure_ascii=False, indent=2))
        return acc


def save_account(data_dir: Path, acc: dict, account_id: str = DEFAULT_ACCOUNT_ID) -> None:
    atomic_write_text(
        _root(data_dir, account_id) / "account.json",
        json.dumps(acc, ensure_ascii=False, indent=2),
    )


def list_account_ids(data_dir: Path) -> list[str]:
    """全部账户 id (按创建时间; 供钩子/结算遍历)。

    目录名与 account.json 的 id 可能不一致 (账户曾被改名或复制), 同一 id 会在
    多个目录各有一份 account.json。这里按 id 去重并保留目录名与 id 一致的那份:
    读写都按目录名定位 (_root), 只有目录名 == id 的才是真正可用的账户,
    另一份读出来的数据会指向同一目录, 造成重复行/重复结算。
    """
    base = accounts_base(data_dir)
    if not base.exists():
        return []
    out: list[tuple[str, str]] = []
    for p in base.glob("*/account.json"):
        try:
            acc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        dir_name = p.parent.name
        acc_id = acc.get("id", dir_name)
        if not isinstance(acc_id, str) or not acc_id:
            continue
        # 排序键: 目录名与 id 一致优先 (0), 否则靠后; 同优先级按创建时间
        matches_dir = 0 if acc_id == dir_name else 1
        out.append((f"{matches_dir}\x00{acc.get('created_at', '')}", acc_id))
    seen: set[str] = set()
    ordered: list[str] = []
    for _, acc_id in sorted(out):
        if acc_id in seen:
            continue
        seen.add(acc_id)
        ordered.append(acc_id)
    return ordered


def list_accounts(data_dir: Path) -> list[dict]:
    """账户列表 (带最新净值摘要, 供切换器展示)。"""
    out: list[dict] = []
    for aid in list_account_ids(data_dir):
        acc = get_account(data_dir, aid)
        if acc is None:
            continue
        nav = load_nav(data_dir, aid)
        out.append({
            "id": acc["id"],
            "name": acc.get("name", acc["id"]),
            "status": acc.get("status", "active"),
            "initial_cash": acc.get("initial_cash"),
            "cash": acc.get("cash"),
            "latest_nav": nav[-1]["nav"] if nav else acc.get("cash"),
            "created_at": acc.get("created_at"),
        })
    return out


def update_settings(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID, **fields) -> dict:
    """更新账户设置 (涨跌停排队 / 费用三参数); 未知字段忽略。返回更新后账户。

    费用只影响之后的新成交 (与回测费用模型同口径), 已有台账不重算。
    """
    with account_lock(data_dir, account_id):
        acc = get_account(data_dir, account_id)
        if acc is None:
            raise ValueError("尚未创建模拟账户")
        if fields.get("frozen") is not None:
            acc["status"] = "frozen" if fields["frozen"] else "active"
        if "queue_limit_orders" in fields and fields["queue_limit_orders"] is not None:
            acc["queue_limit_orders"] = bool(fields["queue_limit_orders"])
        for key, lo, hi in (
            ("commission_pct", 0.0, 0.01),    # 佣金率 ≤1% (100‱)
            ("stamp_tax_pct", 0.0, 0.05),     # 印花税 ≤5% (仅卖出)
            ("slippage_bps", 0.0, 200.0),     # 滑点 ≤200bps
        ):
            v = fields.get(key)
            if v is None:
                continue
            v = float(v)
            if not (lo <= v <= hi):
                raise ValueError(f"{key} 超出合理范围 ({lo}~{hi})")
            acc[key] = v
        save_account(data_dir, acc, account_id)
        return acc


def set_account_status(data_dir: Path, account_id: str, status: str) -> dict:
    """冻结/解冻账户 (带账户锁的读改写 —— 与成交现金回写互斥, 防后写覆盖)。"""
    if status not in ("active", "frozen"):
        raise ValueError(f"非法账户状态: {status!r}")
    with account_lock(data_dir, account_id):
        acc = get_account(data_dir, account_id)
        if acc is None:
            raise ValueError("尚未创建模拟账户")
        acc["status"] = status
        save_account(data_dir, acc, account_id)
        return acc


def delete_account(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID, *, force: bool = False) -> tuple[dict | None, str | None]:
    """删除账户及其全部数据 (台账/持仓/净值/规则, 不可恢复)。

    fail-closed: 账户仍有持仓标的或待成交订单时拒绝删除, 调用方显式 force=True
    才强删。目录删除限定在 accounts/{account_id} (id 校验只允许字母数字下划线
    短横线, 无路径穿越面)。返回 (统计, None) 或 (None, 拒绝原因)。
    """
    with account_lock(data_dir, account_id):
        acc = get_account(data_dir, account_id)
        if acc is None:
            return None, "账户不存在"
        positions = load_positions(data_dir, account_id)
        holdings = sum(1 for p in positions.values() if p["qty"] > 0)
        pending = sum(1 for o in load_orders(data_dir, account_id) if o["status"] == "pending")
        if (holdings or pending) and not force:
            detail = " 与 ".join(
                s for s in (
                    f"{holdings} 个持仓标的" if holdings else "",
                    f"{pending} 张待成交订单" if pending else "",
                ) if s
            )
            return None, f"账户仍有 {detail}, 确认删除需 force=true"
        root = accounts_base(data_dir) / validate_account_id(account_id)
        if root.exists():
            shutil.rmtree(root)
        _invalidate_orders_cache(data_dir, account_id)
        return {"holdings": holdings, "pending_orders": pending}, None


# ── 费用 (纯函数) ───────────────────────────────────────
def apply_slippage(price: float, side: str, slippage_bps: float) -> float:
    """买入向上滑、卖出向下滑 (对成交价不利方向)。"""
    adj = price * (1 + slippage_bps / 10000.0) if side == "buy" else price * (1 - slippage_bps / 10000.0)
    return round(max(adj, 0.01), 4)


def buy_fee(qty: int, price: float, commission_pct: float) -> float:
    return round(max(qty * price * commission_pct, MIN_COMMISSION), 2)


def sell_fee(qty: int, price: float, commission_pct: float, stamp_tax_pct: float) -> float:
    return round(max(qty * price * commission_pct, MIN_COMMISSION) + qty * price * stamp_tax_pct, 2)


# ── 涨跌停 (纯函数, 金融口径须测试) ─────────────────────
def limit_pct(symbol: str, asset_type: str) -> float:
    """涨跌停幅度。V1 简化: ST 未识别 (无名称数据), 基金统一 10%。

    股票: 创业板 300/301/302 与科创板 688/689 → 20%; 北交所 43/83/87/92 开头 → 30%; 其余 10%。
    """
    if asset_type == "etf":
        return 0.10
    code = symbol.split(".")[0]
    if code.startswith(("300", "301", "302", "688", "689")):
        return 0.20
    if code.startswith(("43", "83", "87", "92")):
        return 0.30
    return 0.10


def limit_prices(prev_close: float, symbol: str, asset_type: str) -> tuple[float, float]:
    """(涨停价, 跌停价)。股票 2 位小数, 基金 3 位小数。"""
    pct = limit_pct(symbol, asset_type)
    digits = 3 if asset_type == "etf" else 2
    return round(prev_close * (1 + pct), digits), round(prev_close * (1 - pct), digits)


# ── 数量 (纯函数) ───────────────────────────────────────
def normalize_qty(qty: int) -> int:
    """下取整到百股整数倍。"""
    return int(qty // LOT_SIZE) * LOT_SIZE


def qty_from_amount(amount: float, ref_price: float) -> int:
    """按金额估算数量: 金额 / 参考价 向下取整到百股 (未计费用, 手续费从现金扣)。"""
    if ref_price <= 0:
        return 0
    return normalize_qty(int(amount / ref_price))


# ── 订单 ────────────────────────────────────────────────
def load_orders(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> list[dict]:
    order_dir = _orders_dir(data_dir, account_id)
    key = (str(Path(data_dir).resolve()), account_id)
    try:
        signature = order_dir.stat().st_mtime_ns
    except OSError:
        signature = -1
    with _ORDER_CACHE_LOCK:
        cached = _ORDER_CACHE.get(key)
        if cached is not None and cached[0] == signature:
            _ORDER_CACHE.move_to_end(key)
            cached_orders = cached[1]
        else:
            cached_orders = None
    if cached_orders is not None:
        return deepcopy(cached_orders)

    out: list[dict] = []
    for f in sorted(order_dir.glob("order_*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception as e:  # noqa: BLE001
            logger.warning("paper order load failed %s: %s", f.name, e)
    try:
        after_read_signature = order_dir.stat().st_mtime_ns
    except OSError:
        after_read_signature = -1
    if signature == after_read_signature:
        cached_snapshot = deepcopy(out)
        with _ORDER_CACHE_LOCK:
            _ORDER_CACHE[key] = (signature, cached_snapshot)
            _ORDER_CACHE.move_to_end(key)
            while len(_ORDER_CACHE) > _ORDER_CACHE_MAX_ACCOUNTS:
                _ORDER_CACHE.popitem(last=False)
    return out


def save_order(data_dir: Path, order: dict, account_id: str = DEFAULT_ACCOUNT_ID) -> None:
    p = _orders_dir(data_dir, account_id) / f"{order['id']}.json"
    atomic_write_text(p, json.dumps(order, ensure_ascii=False, indent=2))
    _invalidate_orders_cache(data_dir, account_id)


def _invalidate_orders_cache(data_dir: Path, account_id: str) -> None:
    key = (str(Path(data_dir).resolve()), account_id)
    with _ORDER_CACHE_LOCK:
        _ORDER_CACHE.pop(key, None)


def get_order(data_dir: Path, order_id: str, account_id: str = DEFAULT_ACCOUNT_ID) -> dict | None:
    p = _orders_dir(data_dir, account_id) / f"{order_id}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def create_order(
    data_dir: Path,
    symbol: str,
    side: str,
    *,
    account_id: str = DEFAULT_ACCOUNT_ID,
    qty: int | None = None,
    amount: float | None = None,
    order_type: str = "market",
    asset_type: str | None = None,
    ref_price: float | None = None,
    source: str = "manual",
) -> tuple[dict | None, str | None]:
    """创建订单并校验。qty 与 amount 二选一 (amount 按参考价折算百股)。

    order_type: market(即时, 盘中钩子撮合) / next_open / close。
    ETF 即时单自动转 next_open (盘中钩子只喂股票快照)。
    返回 (order, None) 或 (None, 错误信息)。
    """
    with account_lock(data_dir, account_id):
        acc = get_account(data_dir, account_id)
        if acc is None:
            raise ValueError("尚未创建模拟账户")
        if acc.get("status") != "active":
            return None, "账户已冻结, 拒绝新订单"
        if side not in ("buy", "sell"):
            return None, f"side 非法: {side!r}"
        if order_type not in ("market", "next_open", "close"):
            return None, f"order_type 非法: {order_type!r}"
        symbol = (symbol or "").strip()
        if not symbol:
            return None, "symbol 不能为空"
        if asset_type is None:
            asset_type = "etf" if symbol.endswith((".SH", ".SZ")) and symbol.split(".")[0].startswith(("51", "56", "58", "15")) else "stock"

        # ETF 即时单 → 次日开盘 (盘中钩子只喂股票快照)
        if order_type == "market" and asset_type == "etf":
            order_type = "next_open"

        if qty is None and amount is None:
            return None, "qty 与 amount 必须提供一个"
        if qty is None:
            if ref_price is None or ref_price <= 0:
                return None, "amount 模式需要参考价 ref_price"
            qty = qty_from_amount(float(amount), ref_price)
            if qty <= 0:
                return None, f"金额不足以买一手 (参考价 {ref_price})"
        qty = int(qty)
        if qty <= 0 or qty % LOT_SIZE != 0:
            return None, f"数量必须是 {LOT_SIZE} 的整数倍"

        acc_cash = float(acc["cash"])
        if side == "buy":
            # 买入资金预检 (按参考价上界估算, 撮合时二次校验)
            est_price = float(ref_price) if ref_price else 0.0
            if est_price > 0 and qty * est_price * (1 + acc["slippage_bps"] / 10000) + buy_fee(qty, est_price, acc["commission_pct"]) > acc_cash:
                return None, f"可用资金不足 (需约 {qty * est_price:.0f}, 可用 {acc_cash:.0f})"
        else:
            held = sell_capacity(data_dir, symbol, account_id)
            if held is None:
                return None, f"无 {symbol} 持仓, 不能卖出"
            available, pending_sell = held
            if qty > available:
                return None, f"可卖数量不足 (T+1): 可卖 {available}, 请求数量 {qty}"
            if pending_sell + qty > available:
                return None, (
                    f"可卖数量不足 (T+1): 可卖 {available}, "
                    f"已有待成交卖出 {pending_sell}, 请求数量 {qty}"
                )

        # 持仓标的数上限 (仅新开仓的买入; 加仓已有持仓不受限)
        positions = load_positions(data_dir, account_id)
        if (
            side == "buy"
            and symbol not in positions
            and len([p for p in positions.values() if p["qty"] > 0]) >= MAX_POSITION_SYMBOLS
        ):
            return None, f"持仓标的数已达上限 {MAX_POSITION_SYMBOLS}, 不能再开新仓"

        order = {
            "id": _new_id("order"),
            "symbol": symbol,
            "asset_type": asset_type,
            "side": side,
            "qty": qty,
            "order_type": order_type,
            "status": "pending",   # pending / filled / cancelled / expired
            "ref_price": float(ref_price) if ref_price else None,
            "postponed": 0,        # 顺延交易日计数 (停牌顺延 / 涨跌停排队共用)
            "source": source,      # manual / auto:{rule_id}
            "created_at": _now_iso(),
            "filled_at": None,
            "fill_price": None,
            "fees": None,
            "reason": None,
        }
        save_order(data_dir, order, account_id)
        return order, None


def cancel_order(data_dir: Path, order_id: str, account_id: str = DEFAULT_ACCOUNT_ID) -> tuple[dict | None, str | None]:
    """撤销 pending 订单; 已成交/已过期不可撤。"""
    with account_lock(data_dir, account_id):
        order = get_order(data_dir, order_id, account_id)
        if order is None:
            return None, f"订单不存在: {order_id}"
        if order["status"] != "pending":
            return None, f"订单状态为 {order['status']}, 不可撤销"
        order["status"] = "cancelled"
        order["reason"] = "manual cancel"
        save_order(data_dir, order, account_id)
        return order, None


# ── 成交台账与持仓 ──────────────────────────────────────
def _fills_path(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> Path:
    return _root(data_dir, account_id) / "fills.jsonl"


def load_fills(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> list[dict]:
    p = _fills_path(data_dir, account_id)
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception as e:  # noqa: BLE001
            logger.warning("paper fill line skipped: %s", e)
    return out


def load_positions(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> dict[str, dict]:
    """读物化持仓 (无文件时从台账重建)。"""
    p = _root(data_dir, account_id) / "positions.json"
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data.get("positions", {})
        except Exception as e:  # noqa: BLE001
            logger.warning("paper positions load failed, rebuilding: %s", e)
    return replay_positions(data_dir, account_id=account_id)[0]


def replay_positions(
    data_dir: Path,
    fills: list[dict] | None = None,
    account_id: str = DEFAULT_ACCOUNT_ID,
) -> tuple[dict[str, dict], float]:
    """由台账重放推导 (持仓, 现金)。纯函数 — 重建与校验的唯一权威实现。

    持仓结构: {symbol: {asset_type, qty, avg_cost, available_qty,
                        lots: [{date: 'YYYY-MM-DD', qty}]}}
    corp_action 行: 数量乘 factor、成本除以 factor、日期归属保持原 buy_date。
    """
    acc = _read_account(data_dir, account_id)
    cash = float(acc["initial_cash"]) if acc else 0.0
    positions: dict[str, dict] = {}
    for f in fills if fills is not None else load_fills(data_dir, account_id):
        kind = f.get("kind", "fill")
        symbol = f["symbol"]
        if kind == "corp_action":
            pos = positions.get(symbol)
            if pos is None:
                continue
            factor = float(f["factor"])
            for lot in pos["lots"]:
                lot["qty"] = round(lot["qty"] * factor, 6)
            pos["qty"] = round(pos["qty"] * factor, 6)
            pos["avg_cost"] = round(pos["avg_cost"] / factor, 6) if factor else 0.0
            pos["available_qty"] = round(sum(lot["qty"] for lot in pos["lots"]), 6)
            continue
        side, qty, price, fee = f["side"], int(f["qty"]), float(f["price"]), float(f.get("fee", 0))
        if side == "buy":
            cash -= qty * price + fee
            pos = positions.setdefault(symbol, {
                "asset_type": f.get("asset_type", "stock"),
                "qty": 0, "avg_cost": 0.0, "available_qty": 0, "lots": [],
            })
            total_cost = pos["avg_cost"] * pos["qty"] + qty * price + fee
            pos["qty"] += qty
            pos["avg_cost"] = round(total_cost / pos["qty"], 6) if pos["qty"] else 0.0
            pos["lots"].append({"date": f.get("date", ""), "qty": qty})
        else:
            cash += qty * price - fee
            pos = positions.get(symbol)
            if pos is None:
                logger.warning("replay: sell without position %s (台账异常)", symbol)
                pos = positions.setdefault(symbol, {
                    "asset_type": f.get("asset_type", "stock"),
                    "qty": 0, "avg_cost": 0.0, "available_qty": 0, "lots": [],
                })
            remain = qty
            # FIFO 消耗批次; 台账正常时不会透支, 防御性 clamp
            for lot in pos["lots"]:
                if remain <= 0:
                    break
                take = min(lot["qty"], remain)
                lot["qty"] -= take
                remain -= take
            pos["lots"] = [lot for lot in pos["lots"] if lot["qty"] > 1e-9]
            pos["qty"] = max(0, pos["qty"] - qty)
            if pos["qty"] == 0:
                pos["avg_cost"] = 0.0
        pos["available_qty"] = _available_of(pos)
    return positions, round(cash, 2)


def sell_capacity(
    data_dir: Path, symbol: str, account_id: str = DEFAULT_ACCOUNT_ID,
) -> tuple[int, int] | None:
    """(T+1 可卖数量, 同 symbol 已挂 pending 卖出合计); 无持仓返回 None。

    可卖数量按当前交易日现算 (与 _fill_order / overview 同口径): 物化文件里的
    available_qty 是上次重建时的 T+1 口径, 跨日后不会更新, 次日仍会是 0。
    pending 卖出单占用可卖额度, 否则多张单各自通过校验、成交时逐张扣减会超额。
    """
    pos = load_positions(data_dir, account_id).get(symbol)
    if pos is None or pos["qty"] <= 0:
        return None
    available = _available_of(pos, cn_today().isoformat())
    pending_sell = sum(
        int(o["qty"]) for o in load_orders(data_dir, account_id)
        if o["status"] == "pending" and o["side"] == "sell" and o["symbol"] == symbol
    )
    return available, pending_sell


def _available_of(pos: dict, today: str | None = None) -> int:
    """T+1 可卖数量: buy_date < today 的批次之和。today 为空则全部可卖 (重建口径)。"""
    if today is None:
        return int(sum(lot["qty"] for lot in pos["lots"]))
    return int(sum(lot["qty"] for lot in pos["lots"] if lot["date"] < today))


def _append_fill(data_dir: Path, fill: dict, account_id: str = DEFAULT_ACCOUNT_ID) -> None:
    p = _fills_path(data_dir, account_id)
    record = json.dumps(fill, ensure_ascii=False).encode("utf-8") + b"\n"
    with account_lock(data_dir, account_id), p.open("a+b") as stream:
        if stream.tell():
            stream.seek(-1, 2)
            if stream.read(1) != b"\n":
                # 上次追加只留下半行; 保留原始字节, 让新成交仍可独立重放。
                record = b"\n" + record
        stream.write(record)


def _materialize(
    data_dir: Path,
    account_id: str = DEFAULT_ACCOUNT_ID,
    settle_day: str | None = None,
) -> None:
    """由台账重建 positions.json (每次成交后调用, 保持物化缓存与台账一致)。

    settle_day: 撮合日期 (YYYY-MM-DD)。传入时用该日期计算 T+1 可卖数量,
    否则用 cn_today()。盘后管道在凌晨运行时 cn_today() 可能已跨日,
    传入 settle_day 可避免错误解锁当日买入的股票。
    """
    positions, _cash = replay_positions(data_dir, account_id=account_id)
    acc = get_account(data_dir, account_id)
    if acc is not None:
        today = settle_day or cn_today().isoformat()
        for pos in positions.values():
            pos["available_qty"] = _available_of(pos, today)
    atomic_write_text(
        _root(data_dir, account_id) / "positions.json",
        json.dumps({"updated_at": _now_iso(), "positions": positions}, ensure_ascii=False, indent=2),
    )


def rebuild_positions(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> dict[str, dict]:
    """修复兜底: 强制由台账重建物化持仓。"""
    with account_lock(data_dir, account_id):
        positions, cash = replay_positions(data_dir, account_id=account_id)
        acc = get_account(data_dir, account_id)
        if acc is not None:
            acc["cash"] = cash
            save_account(data_dir, acc, account_id)
        today = cn_today().isoformat()
        for pos in positions.values():
            pos["available_qty"] = _available_of(pos, today)
        atomic_write_text(
            _root(data_dir, account_id) / "positions.json",
            json.dumps({"updated_at": _now_iso(), "positions": positions}, ensure_ascii=False, indent=2),
        )
        return positions


# ── 撮合 ────────────────────────────────────────────────
def _fill_order(
    data_dir: Path,
    order: dict,
    raw_price: float,
    day: str,
    account_id: str = DEFAULT_ACCOUNT_ID,
    *,
    orders_snapshot: list[dict] | None = None,
) -> dict | None:
    """按指定 raw 价成交一笔订单 (费用/滑点/资金与持仓校验), 返回 fill 或 None。

    调用方持锁。涨跌停按账户 queue_limit_orders 开关: 关 → expired 留痕;
    开 → 转 next_open 排队次日重试 (计顺延, 超限过期)。资金/可卖不足直接过期。
    """
    acc = get_account(data_dir, account_id)
    symbol, side, qty = order["symbol"], order["side"], int(order["qty"])
    asset_type = order.get("asset_type", "stock")
    price = apply_slippage(raw_price, side, float(acc["slippage_bps"]))

    # 涨跌停检查 (基于上一交易日 raw close; 无上日收盘则跳过检查 — 新股/数据缺失)
    prev = _prev_close(data_dir, symbol, asset_type, day)
    if prev is not None:
        up, down = limit_prices(prev, symbol, asset_type)
        if side == "buy" and price >= up:
            _queue_or_expire(data_dir, order, acc, f"触及涨停 {up} 买不进 (模拟)", account_id)
            return None
        if side == "sell" and price <= down:
            _queue_or_expire(data_dir, order, acc, f"触及跌停 {down} 卖不出 (模拟)", account_id)
            return None

    fee = buy_fee(qty, price, acc["commission_pct"]) if side == "buy" else sell_fee(qty, price, acc["commission_pct"], acc["stamp_tax_pct"])
    gross = qty * price
    if side == "buy":
        if gross + fee > float(acc["cash"]) + 1e-6:
            _expire(data_dir, order, f"资金不足 (需 {gross + fee:.2f}, 可用 {acc['cash']:.2f})", account_id)
            return None
        # 资金占用兜底: 只计入 created_at 早于本单的其他 pending 买入 (先到先得,
        # 早单优先成交, 晚单不占早单的额度) — 防止多张 pending 买入各自通过预检、
        # 成交时逐张扣现金而穿透。
        current_orders = orders_snapshot if orders_snapshot is not None else load_orders(data_dir, account_id)
        earlier_cash = sum(
            int(o["qty"]) * float(o["ref_price"] or 0)
            for o in current_orders
            if o["status"] == "pending" and o["side"] == "buy"
            and o["id"] != order["id"]
            and _order_sort_key(o) < _order_sort_key(order)
        )
        if earlier_cash and gross + fee + earlier_cash > float(acc["cash"]) + 1e-6:
            _expire(data_dir, order, f"资金被更早的待成交买入单占用 (约 {earlier_cash:.0f}, 可用 {acc['cash']:.0f})", account_id)
            return None
    if side == "sell":
        pos = load_positions(data_dir, account_id).get(symbol)
        avail = _available_of(pos, day) if pos else 0
        if pos is None or pos["qty"] < qty or avail < qty:
            _expire(data_dir, order, f"可卖数量不足 (T+1): 可卖 {avail}", account_id)
            return None
        # 超卖防护 (撮合侧兜底): 只计入 created_at 早于本单的其他 pending 卖出 —
        # 先到先得, 早单优先成交; 剩余额度不足则本单拒 (而非成交出负持仓)。
        current_orders = orders_snapshot if orders_snapshot is not None else load_orders(data_dir, account_id)
        pending_sell = sum(
            int(o["qty"]) for o in current_orders
            if o["status"] == "pending" and o["side"] == "sell" and o["symbol"] == symbol
            and o["id"] != order["id"]
            and _order_sort_key(o) < _order_sort_key(order)
        )
        if pending_sell + qty > avail:
            _expire(data_dir, order, f"可卖数量被更早的待成交卖出单占用: 可卖 {avail}, 先到 {pending_sell}", account_id)
            return None

    fill = {
        "seq": int(datetime.now().timestamp() * 1000),
        "ts": _now_iso(),
        "date": day,
        "order_id": order["id"],
        "symbol": symbol,
        "asset_type": asset_type,
        "side": side,
        "qty": qty,
        "price": price,
        "fee": fee,
        "kind": "fill",
    }
    _append_fill(data_dir, fill, account_id)

    order["status"] = "filled"
    order["filled_at"] = fill["ts"]
    order["fill_price"] = price
    order["fees"] = fee
    save_order(data_dir, order, account_id)

    # 现金按台账重放结果定版 (重放是权威, 避免双写不一致)
    _cash = replay_positions(data_dir, account_id=account_id)[1]
    acc["cash"] = _cash
    save_account(data_dir, acc, account_id)
    _materialize(data_dir, account_id, settle_day=day)

    # 成交落告警记录 (监控中心触发历史可见; source=paper 走前端通用渲染)
    try:
        label = "模拟盘" if account_id == DEFAULT_ACCOUNT_ID else f"模拟盘[{acc.get('name') or account_id}]"
        from app.services import alert_store
        alert_store.append_many(data_dir, [{
            "ts": int(datetime.now().timestamp() * 1000),
            "source": "paper",
            "type": "paper_fill",
            "rule_id": None,
            "rule_name": "",
            "strategy_id": None,
            "symbol": symbol,
            "name": "",
            "message": f"{label}{'买入' if side == 'buy' else '卖出'} {symbol} {qty}股 @ {price:.3f} (费 {fee:.2f})",
            "price": price,
            "change_pct": 0,
            "signals": [],
            "severity": "info",
            "conditions": [],
            "logic": "and",
        }])
    except Exception as e:  # noqa: BLE001
        logger.warning("paper 成交告警落盘失败 (不影响账务): %s", e)

    logger.info("paper filled: %s %s %d x %.3f fee %.2f", side, symbol, qty, price, fee)
    return fill


def _expire(data_dir: Path, order: dict, reason: str, account_id: str = DEFAULT_ACCOUNT_ID) -> None:
    """拒单置 expired 并立即落盘 (撮合拒绝必须留痕, 不允许静默丢弃)。"""
    order["status"] = "expired"
    order["reason"] = reason
    save_order(data_dir, order, account_id)


def _queue_or_expire(data_dir: Path, order: dict, acc: dict, reason: str, account_id: str = DEFAULT_ACCOUNT_ID) -> None:
    """涨跌停拒单处理: 排队开启 → 转 next_open 次日重试 (计顺延, 超限过期); 关 → 过期。"""
    if order.get("strategy_id") == "short_blade":
        _expire(data_dir, order, f"{reason}; 短刀分钟单不转次日开盘成交", account_id)
        return
    postponed = int(order.get("postponed", 0))
    if acc.get("queue_limit_orders"):
        if postponed < MAX_POSTPONE_DAYS:
            order["order_type"] = "next_open"
            order["postponed"] = postponed + 1
            order["reason"] = f"{reason}; 排队次日重试 ({postponed + 1}/{MAX_POSTPONE_DAYS})"
            # 排队时刻: 盘中排队的单不能按当日 (排队之前已打印的) 开盘价成交
            order["queued_at"] = _now_iso()
            save_order(data_dir, order, account_id)
            return
        reason = f"{reason}; 排队 {MAX_POSTPONE_DAYS} 日未成交, 过期"
    _expire(data_dir, order, reason, account_id)


def day_fill_events(data_dir: Path, day: str, account_id: str = DEFAULT_ACCOUNT_ID) -> list[dict]:
    """指定交易日的全部成交 → 推送事件。

    盘后结算路径 (daily_pipeline paper_settle) 用它把结算成交留痕到告警中心;
    盘中即时成交走 evaluate_intraday 返回值, 不经过本函数。
    """
    return [
        _fill_event(f, account_id)
        for f in load_fills(data_dir, account_id)
        if f.get("date") == day and f.get("kind") == "fill"
    ]


def _fill_event(fill: dict, account_id: str) -> dict:
    """成交台账行 → 推送事件。字段对齐监控告警 (AlertEvent), 供 SSE toast /
    语音播报 / 系统通知 / alert_store 留痕 / Webhook 复用, 前端无需新管道。
    ts 用 fill.seq (毫秒), 与 alert_store 的 ts 口径一致; 文案用中文可读措辞。
    """
    side_label = "买入" if fill["side"] == "buy" else "卖出"
    return {
        "source": "paper",
        "type": "fill",
        "severity": "info",
        "ts": int(fill["seq"]),
        "symbol": fill["symbol"],
        "side": fill["side"],
        "qty": fill["qty"],
        "price": fill["price"],
        "account_id": account_id,
        "message": f"模拟盘{side_label}成交 {fill['qty']}股 @ {fill['price']:.2f}",
    }


def evaluate_intraday(data_dir: Path, snapshot: dict[str, float], account_id: str = DEFAULT_ACCOUNT_ID) -> list[dict]:
    """盘中钩子: 用最新快照价撮合 pending 即时单。返回本次成交事件列表。

    snapshot: {symbol: raw 最新价} (来自 enriched raw_close)。仅处理 market 单;
    调用方 (quote_service) 已保证交易时段。ETF 不在快照内自然顺延。
    事件由调用方广播 (SSE/语音/系统通知/留痕/Webhook), 域模块只产出不投递。
    """
    events: list[dict] = []
    with account_lock(data_dir, account_id):
        today = cn_today().isoformat()
        orders_snapshot = load_orders(data_dir, account_id)
        pending_orders = sorted(
            (o for o in orders_snapshot if o["status"] == "pending" and o["order_type"] == "market"),
            key=_order_sort_key,
        )
        for order in pending_orders:
            price = snapshot.get(order["symbol"])
            if price is None or price <= 0:
                continue  # 无快照顺延
            fill = _fill_order(
                data_dir, order, float(price), today, account_id,
                orders_snapshot=orders_snapshot,
            )
            if fill is not None:
                events.append(_fill_event(fill, account_id))
    return events


# ── 行情读取 (结算用, 与账户无关) ───────────────────────
def _daily_path(data_dir: Path, asset_type: str) -> Path:
    sub = "kline_etf_daily" if asset_type == "etf" else "kline_daily"
    return data_dir / sub


# 单日行情缓存: 结算每笔单都要读「当日 bar + 昨收」, 原先每单都扫全库
# (实测 read_daily_bar 16.4ms / _prev_close 21.2ms, 55 笔单 ≈ 2.1s)。
# 只读 date=D/part.parquet 仅 1.5ms, 再按整日字典缓存后单笔摊薄到微秒级。
# 键含分区文件 mtime, 日K落盘覆写后自动失效。
_DAY_BARS_LOCK = threading.Lock()
_DAY_BARS_CACHE: OrderedDict[
    tuple[str, str, str], tuple[int, dict[str, tuple[float, float]]]
] = OrderedDict()
_DAY_BARS_MAX_KEYS = 128
_DAY_LIST_LOCK = threading.Lock()
_DAY_LIST_CACHE: dict[tuple[str, str], tuple[int, list[str]]] = {}
# 昨收最多回溯的交易日数: 超过视为退市/长期停牌, 返回 None (跳过涨跌停检查,
# 与「无上日收盘则跳过检查」的既有口径一致), 避免为极少数标的扫完整历史。
_PREV_CLOSE_MAX_LOOKBACK = 30


def _daily_partition_days(data_dir: Path, asset_type: str) -> list[str]:
    """该资产类型全部 date= 分区名 (升序), 按目录 mtime 缓存。"""
    base = _daily_path(data_dir, asset_type)
    if not base.exists():
        return []
    try:
        signature = base.stat().st_mtime_ns
    except OSError:
        return []
    key = (str(Path(data_dir).resolve()), asset_type)
    with _DAY_LIST_LOCK:
        cached = _DAY_LIST_CACHE.get(key)
        if cached is not None and cached[0] == signature:
            return cached[1]
    days = sorted(
        p.name[len("date="):]
        for p in base.iterdir()
        if p.name.startswith("date=") and p.is_dir()
    )
    with _DAY_LIST_LOCK:
        _DAY_LIST_CACHE[key] = (signature, days)
    return days


def _day_bars(data_dir: Path, asset_type: str, day: str) -> dict[str, tuple[float, float]]:
    """某日全部标的 (open, close); 只读 date=day 分区, 按分区文件 mtime 缓存。"""
    part = _daily_path(data_dir, asset_type) / f"date={day}"
    files = sorted(part.glob("*.parquet"))
    if not files:
        return {}
    try:
        signature = max(f.stat().st_mtime_ns for f in files)
    except OSError:
        return {}
    key = (str(Path(data_dir).resolve()), asset_type, day)
    with _DAY_BARS_LOCK:
        cached = _DAY_BARS_CACHE.get(key)
        if cached is not None and cached[0] == signature:
            _DAY_BARS_CACHE.move_to_end(key)
            return cached[1]
    try:
        df = pl.read_parquet([str(f) for f in files], columns=["symbol", "open", "close"])
    except Exception as e:  # noqa: BLE001
        logger.warning("paper day bars read failed %s %s: %s", asset_type, day, e)
        return {}
    bars = {
        str(s): (float(o), float(c))
        for s, o, c in zip(
            df["symbol"].to_list(), df["open"].to_list(), df["close"].to_list(), strict=False,
        )
        if o is not None and c is not None
    }
    with _DAY_BARS_LOCK:
        _DAY_BARS_CACHE[key] = (signature, bars)
        _DAY_BARS_CACHE.move_to_end(key)
        while len(_DAY_BARS_CACHE) > _DAY_BARS_MAX_KEYS:
            _DAY_BARS_CACHE.popitem(last=False)
    return bars


def read_daily_bar(data_dir: Path, symbol: str, asset_type: str, day: str) -> dict | None:
    """读某标的某日 raw OHLC (不复权); 无数据返回 None。"""
    bar = _day_bars(data_dir, asset_type, day).get(symbol)
    if bar is None:
        return None
    return {"open": bar[0], "close": bar[1]}


def _prev_close(data_dir: Path, symbol: str, asset_type: str, day: str) -> float | None:
    """day 之前最近一个有数据的交易日 raw close (不复权, 空仓/停牌则继续往前)。"""
    days = _daily_partition_days(data_dir, asset_type)
    looked = 0
    for d in reversed(days):
        if d >= day:
            continue
        if looked >= _PREV_CLOSE_MAX_LOOKBACK:
            return None
        looked += 1
        bar = _day_bars(data_dir, asset_type, d).get(symbol)
        if bar is not None:
            return bar[1]
    return None


# 基准指数收盘按日 memo: 历史分区一经定版不可变, 结算/空洞回填对同一日期
# 反复调用 (每账户 × 每空洞日); 此前每次都 scan 整棵 kline_index_daily 树
# (~276 个 date= 分区), 持账户锁秒级。仅缓存严格早于今天的日期 (当日分区
# 仍可能被实时写入)。键含分区目录签名 (存在性 + mtime): 历史分区可能滞后
# 回补, 裸 (data_dir, day) 键会把"分区未建"的 None 永久缓存成空洞。
_INDEX_CLOSE_MEMO: dict[tuple[str, str, bool, int], float | None] = {}


def _index_close(data_dir: Path, day: str) -> float | None:
    """沪深300 当日 raw close (基准对比); 指数日K缺失返回 None。"""
    today = cn_today().isoformat()
    memo_key = (str(data_dir), day)
    if day < today:
        part = data_dir / "kline_index_daily" / f"date={day}"
        try:
            st = part.stat()
            memo_key = (str(data_dir), day, True, st.st_mtime_ns)
        except OSError:
            memo_key = (str(data_dir), day, False, 0)
        cached = _INDEX_CLOSE_MEMO.get(memo_key, _MISS)
        if cached is not _MISS:
            return cached
    result = _index_close_uncached(data_dir, day)
    if day < today and len(_INDEX_CLOSE_MEMO) > 4096:
        _INDEX_CLOSE_MEMO.clear()
    if day < today:
        _INDEX_CLOSE_MEMO[memo_key] = result
    return result


_MISS = object()


def _index_close_uncached(data_dir: Path, day: str) -> float | None:
    base = data_dir / "kline_index_daily"
    base / f"date={day}"
    try:
        df = (
            scan_daily_parquet(parquet_glob(base))
            .filter((pl.col("symbol") == "000300.SH") & (pl.col("date") == _date.fromisoformat(day)))
            .select("close")
            .collect()
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("paper index close read failed: %s", e)
        return None
    if df.is_empty() or df["close"][0] is None:
        return None
    return float(df["close"][0])


# 除权因子按 (文件签名, symbol, day) memo: 结算一次会对每个持仓标的各查一次,
# 此前每次都 scan 整个 adj_factor/all.parquet。因子文件仅在同步时重写
# (mtime 变化自动失效); None 也缓存 (绝大多数标的绝大多数日期无事件)。
_FACTOR_ON_MEMO: dict[tuple[str, int, int, str, str], float | None] = {}


def _factor_on(data_dir: Path, symbol: str, asset_type: str, day: str) -> float | None:
    """symbol 在 day 的除权因子 (无因子文件/无当日事件返回 None)。"""
    sub = "adj_factor_etf" if asset_type == "etf" else "adj_factor"
    p = data_dir / sub / "all.parquet"
    if not p.exists():
        return None
    try:
        st = p.stat()
    except OSError:
        return None
    memo_key = (str(p), st.st_mtime_ns, symbol, day)
    if memo_key in _FACTOR_ON_MEMO:
        return _FACTOR_ON_MEMO[memo_key]
    result = _factor_on_uncached(p, symbol, day)
    if len(_FACTOR_ON_MEMO) > 8192:
        _FACTOR_ON_MEMO.clear()
    _FACTOR_ON_MEMO[memo_key] = result
    return result


def _factor_on_uncached(p: Path, symbol: str, day: str) -> float | None:
    try:
        df = (
            pl.scan_parquet(p.as_posix(), glob=False)
            .filter((pl.col("symbol") == symbol) & (pl.col("trade_date") == _date.fromisoformat(day)))
            .select("ex_factor")
            .collect()
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("paper factor read failed %s: %s", symbol, e)
        return None
    if df.is_empty() or df["ex_factor"][0] is None:
        return None
    f = float(df["ex_factor"][0])
    return f if f > 0 else None


# ── 盘后结算 ────────────────────────────────────────────
def _placed_after_price_time(order: dict, day: str) -> bool:
    """订单 (盘中排队的按排队时刻) 是否晚于 day 结算价格的打印时刻。

    next_open 用当日 09:30 开盘价, close / market 兜底用当日 15:00 收盘价。下单或
    排队发生在同一交易日该时刻之后, 说明这个价格在下单时已经打印过, 按它成交等于
    拿已知价格回填 (次日开盘单的口径是次一交易日 raw_open), 应留到下一交易日结算。
    更早日期的订单不受影响; 时间戳缺失或无法解析时不拦截 (沿用原行为)。

    下单日**晚于** day 也必须拦: 补结算历史日期时, 若把之后才创建的订单按更早那天的
    价格成交, 就是拿未来信息回填 (时间穿越)。两者都归为「该价格对这张单不可用」。
    """
    stamp = order.get("queued_at") or order.get("created_at")
    try:
        ts = datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return False
    if ts.tzinfo is not None:
        ts = ts.astimezone(CN_TZ)
    stamp_day = ts.date().isoformat()
    if stamp_day > day:
        return True  # 下单日在结算日之后: 未来订单, 禁止用当日价成交
    if stamp_day != day:
        return False  # 更早下单: 当日价对该单是未知价, 正常撮合
    price_time = _SESSION_OPEN if order.get("order_type") == "next_open" else _SESSION_CLOSE
    return ts.time() >= price_time


def settle_day(
    data_dir: Path,
    day: str,
    account_id: str = DEFAULT_ACCOUNT_ID,
    *,
    strategy_engine=None,
) -> dict:
    """盘后管道阶段: 撮合顺延单 → 除权调整 → 定版净值。幂等 (重跑同日安全)。

    撮合顺序: close 单用 raw_close; next_open 单用 raw_open; 仍 pending 的
    market 单 (当日无快照) 也按 raw_close 兜底成交 — 避免停牌外无限顺延。
    当日开盘后才下 / 排队的 next_open 单, 以及收盘后才下的 close / market 单,
    当日不成交也不计顺延, 留到下一交易日 (见 _placed_after_price_time)。

    strategy_engine: 策略引擎 (可选)。传入时在撮合前执行风控平仓:
    paper_auto.apply_risk_exits 按 auto_rule 的 stop_loss/max_hold_days
    对 auto 仓位生成 close 卖单, 由下方既有撮合循环按 raw_close 成交。
    缺省 None 时不跑风控 (向后兼容)。
    """
    summary = {"filled": 0, "expired": 0, "corp_actions": 0, "nav": None, "account": account_id}
    with account_lock(data_dir, account_id):
        acc = get_account(data_dir, account_id)
        if acc is None:
            return summary
        # 风控平仓: 在 pending 撮合前生成 close 卖单, 同一 settle_day 内成交
        if strategy_engine is not None:
            try:
                from app.strategy import paper_auto
                paper_auto.apply_risk_exits(data_dir, day, account_id, strategy_engine)
            except Exception as e:  # noqa: BLE001
                logger.warning("paper risk_exits failed (soft): %s", e)
        orders_snapshot = load_orders(data_dir, account_id)
        pending_orders = sorted(
            (o for o in orders_snapshot if o["status"] == "pending"),
            key=_order_sort_key,
        )
        for order in pending_orders:
            if order.get("strategy_id") == "short_blade":
                # 专属分钟单只能由后续盘中有效快照撮合。禁止日线 settle_day
                # 用收盘价兜底成交；入场单收盘仍未成交则过期，隔日退出单保留待撮状态。
                if order.get("side") == "buy":
                    _expire(
                        data_dir, order,
                        "当日未获后续有效行情快照成交; 禁止日线收盘价替代分钟撮合",
                        account_id,
                    )
                else:
                    order["reason"] = "等待后续有效盘中行情快照; 持仓仍保留, 禁止日线价格替代撮合"
                    save_order(data_dir, order, account_id)
                continue
            bar = read_daily_bar(data_dir, order["symbol"], order.get("asset_type", "stock"), day)
            if bar is None:
                order["postponed"] = int(order.get("postponed", 0)) + 1
                if order["postponed"] > MAX_POSTPONE_DAYS:
                    order["status"] = "expired"
                    order["reason"] = f"连续 {MAX_POSTPONE_DAYS} 个交易日无行情, 自动过期"
                    save_order(data_dir, order, account_id)
                    summary["expired"] += 1
                else:
                    save_order(data_dir, order, account_id)
                continue
            if _placed_after_price_time(order, day):
                continue  # 下单/排队时该价已打印, 留到下一交易日 (不计顺延)
            # next_open 用开盘价; close 与 market 兜底用收盘价
            raw = bar["open"] if order["order_type"] == "next_open" else bar["close"]
            before = order["status"]
            if _fill_order(
                data_dir, order, raw, day, account_id,
                orders_snapshot=orders_snapshot,
            ) is not None:
                summary["filled"] += 1
            elif before == "pending" and order["status"] == "expired":
                summary["expired"] += 1

        # 除权调整 (仅持仓标的; 幂等: 同一 symbol 同日只应用一次 — 重跑结算不二次乘因子)
        positions = load_positions(data_dir, account_id)
        applied = {
            (f["symbol"], f["date"])
            for f in load_fills(data_dir, account_id)
            if f.get("kind") == "corp_action"
        }
        for symbol, pos in positions.items():
            if pos["qty"] <= 0:
                continue
            factor = _factor_on(data_dir, symbol, pos.get("asset_type", "stock"), day)
            if factor is None or factor == 1.0 or (symbol, day) in applied:
                continue
            before_qty, before_cost = pos["qty"], pos["avg_cost"]
            _append_fill(data_dir, {
                "seq": int(datetime.now().timestamp() * 1000),
                "ts": _now_iso(),
                "date": day,
                "order_id": None,
                "symbol": symbol,
                "asset_type": pos.get("asset_type", "stock"),
                "side": "corp_action",
                "kind": "corp_action",
                "factor": factor,
                "qty_before": before_qty,
                "cost_before": before_cost,
            }, account_id)
            summary["corp_actions"] += 1
        if summary["corp_actions"]:
            _materialize(data_dir, account_id, settle_day=day)

        # 定版净值 (幂等: 重写当日行); 顺带记录沪深300 收盘作基准对比
        nav = daily_nav(data_dir, day, account_id=account_id)
        if nav is not None:
            benchmark = _index_close(data_dir, day)
            if benchmark is not None:
                nav["benchmark_close"] = benchmark
            _write_nav_line(data_dir, day, nav, account_id)
            summary["nav"] = nav
    return summary


# ── 净值与总览 ──────────────────────────────────────────
def latest_prices_from_daily(data_dir: Path, day: str, account_id: str = DEFAULT_ACCOUNT_ID) -> dict[str, float]:
    """day 收盘后各持仓标的 raw_close (定版用)。"""
    out: dict[str, float] = {}
    for symbol, pos in load_positions(data_dir, account_id).items():
        if pos["qty"] <= 0:
            continue
        bar = read_daily_bar(data_dir, symbol, pos.get("asset_type", "stock"), day)
        if bar is not None:
            out[symbol] = bar["close"]
    return out


def _daily_partition_signature(base: Path) -> tuple[str, int, int] | None:
    """日K分区指纹 (最新分区名, 分区数, 分区内文件最新 mtime_ns); 无分区返回 None。

    只 stat 目录项不读 parquet (实测 2.6ms / 273 分区), 用于判断缓存是否失效。
    """
    latest: str | None = None
    count = 0
    newest = 0
    try:
        with os.scandir(base) as entries:
            for entry in entries:
                if not entry.name.startswith("date="):
                    continue
                count += 1
                if latest is None or entry.name > latest:
                    latest = entry.name
                try:
                    with os.scandir(entry.path) as files:
                        for f in files:
                            mtime = f.stat().st_mtime_ns
                            if mtime > newest:
                                newest = mtime
                except OSError:
                    continue
    except OSError:
        return None
    if latest is None:
        return None
    return (latest, count, newest)


def latest_close_prices(data_dir: Path, asset_type: str = "stock") -> dict[str, float]:
    """各标的最新一根日K的 raw close (估值回退用), 按分区指纹缓存。

    返回 {symbol: close}; 无行情返回空 dict。调用方必须容忍缺 key (停牌/退市/
    从未有行情的标的), 自行决定缺价时的回退。
    返回值是缓存内部的只读快照, 调用方不得修改 (全量 5000+ 标的)。
    """
    base = _daily_path(data_dir, asset_type)
    if not base.exists():
        return {}
    key = (str(Path(data_dir).resolve()), asset_type)
    signature = _daily_partition_signature(base)
    if signature is None:
        return {}
    now = time.monotonic()
    with _LAST_CLOSE_LOCK:
        cached = _LAST_CLOSE_CACHE.get(key)
        if cached is not None and cached[0] == signature and cached[2] > now:
            return cached[1]

    try:
        df = (
            scan_daily_parquet((base / "**" / "*.parquet").as_posix())
            .filter(pl.col("close").is_not_null())
            .select(["symbol", "date", "close"])
            .sort(["symbol", "date"])
            .group_by("symbol", maintain_order=True)
            .agg(pl.col("close").last())
            .collect()
        )
    except Exception as e:  # noqa: BLE001 — 估值回退是软依赖, 失败降级成本价
        logger.warning("paper latest_close_prices failed %s: %s", asset_type, e)
        return {}
    prices = {str(s): float(c) for s, c in zip(df["symbol"].to_list(), df["close"].to_list(), strict=False)}
    with _LAST_CLOSE_LOCK:
        _LAST_CLOSE_CACHE[key] = (signature, prices, now + _LAST_CLOSE_TTL_S)
    return prices


def _invalidate_last_close_cache() -> None:
    with _LAST_CLOSE_LOCK:
        _LAST_CLOSE_CACHE.clear()


def daily_nav(
    data_dir: Path,
    day: str,
    price_map: dict[str, float] | None = None,
    account_id: str = DEFAULT_ACCOUNT_ID,
) -> dict | None:
    """某日定版净值 {date, cash, mv, nav}; 缺行情的持仓按成本计 (保守, 留痕调用方)。"""
    acc = get_account(data_dir, account_id)
    if acc is None:
        return None
    positions = load_positions(data_dir, account_id)
    prices = price_map if price_map is not None else latest_prices_from_daily(data_dir, day, account_id)
    missing = [s for s, p in positions.items() if p["qty"] > 0 and s not in prices]
    if missing:
        logger.warning("paper nav %s: 缺行情按成本计: %s", day, missing)
    mv = 0.0
    for symbol, pos in positions.items():
        if pos["qty"] <= 0:
            continue
        price = prices.get(symbol, pos["avg_cost"])
        mv += pos["qty"] * price
    return {"date": day, "cash": round(float(acc["cash"]), 2), "mv": round(mv, 2), "nav": round(float(acc["cash"]) + mv, 2)}


def _write_nav_line(data_dir: Path, day: str, nav: dict, account_id: str = DEFAULT_ACCOUNT_ID) -> None:
    p = _nav_dir(data_dir, account_id) / "daily.jsonl"
    lines: list[str] = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                if json.loads(line).get("date") != day:
                    lines.append(line)
            except Exception:  # noqa: BLE001
                continue
    lines.append(json.dumps(nav, ensure_ascii=False))
    lines.sort(key=lambda s: json.loads(s)["date"])
    atomic_write_text(p, "\n".join(lines) + "\n")


def load_nav(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> list[dict]:
    p = _nav_dir(data_dir, account_id) / "daily.jsonl"
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except Exception:  # noqa: BLE001
            continue
    return out


# ── 断点续跑: 补结算遗漏交易日 ──────────────────────────
SETTLE_LOOKBACK_DAYS = 10  # 补结算回溯窗口 (自然日)


def _partition_quote_ts_ms(part: Path) -> int | None:
    """分区 max(quote_ts) 毫秒; 无该列/无统计/读失败 → None (按历史批次数据)。"""
    import pyarrow.parquet as pq

    values: list[int] = []
    for p in sorted(part.glob("*.parquet")):
        try:
            meta = pq.read_metadata(p)
            names = [meta.schema.column(i).name for i in range(meta.num_columns)]
            if "quote_ts" not in names:
                return None
            idx = names.index("quote_ts")
            for rg in range(meta.num_row_groups):
                stats = meta.row_group(rg).column(idx).statistics
                if stats is not None and stats.max is not None:
                    values.append(int(stats.max))
        except Exception as e:  # noqa: BLE001
            logger.warning("paper quote_ts scan failed %s: %s", p, e)
            return None
    return max(values) if values else None


def _is_settleable_day(data_dir: Path, day: str) -> bool:
    """day 的股票日K能否用于结算: 分区存在且为收盘口径 (非盘中快照)。

    盘中快照 (11:30 等) 会让结算把没走完的价格当成定版价; 收盘价 15:00 打印, 故
    quote_ts 早于 15:00 一律判快照。batch 历史数据无 quote_ts, 视为已定稿。
    """
    part = _daily_path(data_dir, "stock") / f"date={day}"
    if not part.is_dir() or not any(part.glob("*.parquet")):
        return False
    ts_ms = _partition_quote_ts_ms(part)
    if ts_ms is None:
        return True
    try:
        ts = datetime.fromtimestamp(ts_ms / 1000, tz=CN_TZ)
    except (OverflowError, OSError, ValueError):
        return True
    return ts.date().isoformat() != day or (ts.hour, ts.minute) >= (15, 0)


def settle_missed_days(
    data_dir: Path,
    day: str,
    *,
    lookback_days: int = SETTLE_LOOKBACK_DAYS,
    include_today: bool = False,
    strategy_engine=None,
) -> dict:
    """补结算 day 之前 (可选含 day 当日) 遗漏的交易日, 返回补算摘要。

    结算原本只在盘后管道 Step 2.8 对「今天」跑一次。日K同步阶段硬失败 (ReadTimeout
    等) 会让整轮管道在到达结算前中断, 那天的定版净值和顺延单撮合就此永久缺失 ——
    挂在 pending 的 next_open/close 单会一直滞留到手工处理 (2026-11-23 实证: 18 笔
    11-20 建单卡死 5 天; 2026-11-25 实证: 管道 Step 1 ConnectError, 36 小时后 nav 仍停在前一日)。

    include_today: 当日管道崩在结算之前时, 「今天」本身也需要补 —— 否则下一次
    调度要等到明天, 且当天建单会白等一个交易日。仅当当日日K已是收盘口径才会计入。

    补算范围: 各账户最新已定版净值日之后、day 之前 (含 day), 且日K已落盘为收盘口径
    的日子, 逐日升序结算。已定版日期不重写 —— daily_nav 用当前持仓估值, 重算历史日
    会把后来的成交回填到旧日期 (净值序列失真)。
    strategy_engine 默认不接: 历史日补算不应再生成风控平仓单 (那是当日的职责)。
    """
    summary: dict = {"days": [], "accounts": {}, "filled": 0, "expired": 0, "corp_actions": 0}
    today = _date.fromisoformat(day)
    earliest = today - _timedelta(days=lookback_days)
    base = _daily_path(data_dir, "stock")
    if not base.exists():
        return summary
    candidates: list[str] = []
    with os.scandir(base) as entries:
        for entry in entries:
            name = entry.name
            if not name.startswith("date="):
                continue
            raw = name[len("date="):]
            try:
                d = _date.fromisoformat(raw)
            except ValueError:
                continue
            upper_ok = d <= today if include_today else d < today
            if earliest <= d and upper_ok and _is_settleable_day(data_dir, raw):
                candidates.append(raw)
    candidates.sort()
    if not candidates:
        return summary
    logger.info("paper settle 补算候选: %s", candidates)

    for account_id in list_account_ids(data_dir):
        nav_days = [str(n.get("date", "")) for n in load_nav(data_dir, account_id)]
        if not nav_days:
            continue  # 无净值历史 (新建账户): 交给当日常规结算, 不回补
        last = max(nav_days)
        todo = [d for d in candidates if d > last]
        if not todo:
            continue
        row = {"days": todo, "filled": 0, "expired": 0, "corp_actions": 0}
        for d in todo:
            s = settle_day(data_dir, d, account_id=account_id, strategy_engine=strategy_engine)
            for key in ("filled", "expired", "corp_actions"):
                row[key] += s.get(key, 0)
                summary[key] += s.get(key, 0)
        summary["accounts"][account_id] = row
        summary["days"] = sorted(set(summary["days"]) | set(todo))
    return summary


# ── 中间空洞: 只补净值, 不重放交易 ──────────────────────
NAV_HOLE_LOOKBACK_TRADING_DAYS = 60


def _daily_closes(data_dir: Path, day: str, asset_type: str = "stock") -> dict[str, float]:
    """day 分区的全部 raw close (只读当天文件, 不扫全库)。"""
    files = sorted((_daily_path(data_dir, asset_type) / f"date={day}").glob("*.parquet"))
    if not files:
        return {}
    try:
        df = (
            pl.scan_parquet([str(f) for f in files])
            .select(["symbol", "close"])
            .collect()
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("paper daily closes failed %s %s: %s", asset_type, day, e)
        return {}
    return {
        str(s): float(c)
        for s, c in zip(df["symbol"].to_list(), df["close"].to_list(), strict=False)
        if c is not None
    }


def _nav_as_of(
    data_dir: Path,
    day: str,
    account_id: str,
    closes: dict[str, float],
    fills: list[dict],
) -> dict:
    """按「date <= day 的台账前缀」重放, 用 day 收盘价估值 → 该日真实净值。

    补写历史日必须用前缀重放: daily_nav 读的是当前(最新)持仓, 直接拿它估历史日会把
    之后才发生的成交回填到旧日期上 (净值序列失真)。
    """
    prefix = [f for f in fills if str(f.get("date") or "")[:10] <= day]
    positions, cash = replay_positions(data_dir, fills=prefix, account_id=account_id)
    mv = 0.0
    for symbol, pos in positions.items():
        qty = pos["qty"]
        if qty <= 0:
            continue
        mv += qty * float(closes.get(symbol, pos["avg_cost"]))
    return {
        "date": day,
        "cash": round(float(cash), 2),
        "mv": round(mv, 2),
        "nav": round(float(cash) + mv, 2),
    }


def fill_nav_holes(
    data_dir: Path,
    *,
    today: str | None = None,
    lookback_days: int = NAV_HOLE_LOOKBACK_TRADING_DAYS,
) -> dict:
    """补写序列中间空洞日的定版净值。只写 nav 行, 不动订单/成交/持仓。

    settle_missed_days 只能往前接续。一旦多日停机后又有新净值落盘 (11-09~11-12 实证),
    停机那几天就成了中间空洞 —— 这些日期不能重跑结算 (会把后来的成交回填到旧日期),
    但净值本身可以精确重建: 现金由 date<=D 的成交前缀重放得出 (与当日已有记录值逐分钱
    一致), 市值用当日收盘价。

    代价: 空洞日的净值只反映「该日已入账的部分」, 那天本该成交却被拖到次日的单不计入
    (一天偏差)。交易本身仍落在它实际发生的交易日 —— 回填交易要冲正已入账的成交, 属于
    改账, 不做。

    只补严格位于该账户首末净值日之间的空洞, 末值日不变, 因此不会与尾部补结算抢跑。
    """
    end = _date.fromisoformat(today) if today else cn_today()
    base = _daily_path(data_dir, "stock")
    if not base.exists():
        return {"days": [], "written": 0, "accounts": {}}
    days = sorted(p.name[len("date="):] for p in base.iterdir() if p.name.startswith("date="))
    days = [d for d in days if d <= end.isoformat()][-lookback_days:]
    summary: dict = {"days": [], "written": 0, "accounts": {}}
    if not days:
        return summary
    close_cache: dict[str, dict[str, float]] = {}
    bench_cache: dict[str, float | None] = {}
    # 锁粒度 = 单账户: 重 IO (_is_settleable_day 分区探测 / 全 nav 文件重写)
    # 只阻塞该账户的撮合, 不再横跨全部账户 (原全局锁持有时长可达秒~十秒级)
    for account_id in list_account_ids(data_dir):
        with account_lock(data_dir, account_id):
            nav_days = {str(n.get("date", "")) for n in load_nav(data_dir, account_id)}
            if not nav_days:
                continue
            lo, hi = min(nav_days), max(nav_days)
            holes = [d for d in days if lo < d < hi and d not in nav_days]
            if not holes:
                continue
            fills = load_fills(data_dir, account_id)
            written: list[str] = []
            for day in holes:
                if not _is_settleable_day(data_dir, day):
                    continue
                if day not in close_cache:
                    close_cache[day] = _daily_closes(data_dir, day)
                closes = close_cache[day]
                if not closes:
                    continue
                nav = _nav_as_of(data_dir, day, account_id, closes, fills)
                if day not in bench_cache:
                    bench_cache[day] = _index_close(data_dir, day)
                if bench_cache[day] is not None:
                    nav["benchmark_close"] = bench_cache[day]
                _write_nav_line(data_dir, day, nav, account_id)
                written.append(day)
                summary["written"] += 1
            if written:
                summary["accounts"][account_id] = written
                summary["days"] = sorted(set(summary["days"]) | set(written))
                logger.info("paper nav 空洞回填 %s: %s", account_id, written)
    return summary


def overview(data_dir: Path, price_map: dict[str, float] | None = None, account_id: str = DEFAULT_ACCOUNT_ID) -> dict:
    """总览: 现金 + 持仓市值 + 估算净值。

    估值优先级: price_map (盘中实时快照 / 调用方指定) → 该标的最新日K收盘价
    (与定版净值同口径) → 成本价 (无任何行情的兜底, 仅停牌/退市/新建仓才走到)。
    price_map 缺某个标的时同样按此逐级回退, 不再直接落到成本价 —— 成本价回退
    会让未实现盈亏整体消失 (买入后总资产恒等于买入前), 使累计收益看起来不动。
    """
    return _overview(data_dir, price_map, account_id, {})


def overview_many(
    data_dir: Path,
    account_ids: list[str],
    price_map: dict[str, float] | None = None,
) -> dict[str, dict]:
    """批量 overview: 最近收盘价每资产类型只取一次, 供 /compare 逐账户循环使用。

    结果与逐个调用 overview 完全一致, 只是共享已预取的 close_maps, 避免 N 个
    账户各校验一遍分区指纹 (39 账户 90ms → 单次)。
    """
    close_maps: dict[str, dict[str, float]] = {}
    return {
        account_id: _overview(data_dir, price_map, account_id, close_maps)
        for account_id in account_ids
    }


def _overview(
    data_dir: Path,
    price_map: dict[str, float] | None,
    account_id: str,
    close_maps: dict[str, dict[str, float]],
) -> dict:
    """overview 实现; close_maps 由调用方持有, 跨账户复用已扫描的收盘价。"""
    acc = get_account(data_dir, account_id)
    if acc is None:
        return {"initialized": False}
    positions = load_positions(data_dir, account_id)
    today = cn_today().isoformat()
    # 最近收盘价按资产类型懒加载: 全部持仓都能从 price_map 取到时一次都不扫描日K
    holdings = []
    mv = 0.0
    for symbol, pos in sorted(positions.items()):
        if pos["qty"] <= 0:
            continue
        asset_type = pos.get("asset_type", "stock")
        # price_map 为 None 时 .get 必然返回 None, 直接进入收盘价回退分支
        price = (price_map or {}).get(symbol)
        if price is not None:
            source = "live"
        else:
            if asset_type not in close_maps:
                close_maps[asset_type] = latest_close_prices(data_dir, asset_type)
            price = close_maps[asset_type].get(symbol)
            source = "close" if price is not None else "cost"
            if price is None:
                price = pos["avg_cost"]
        last = float(price)
        mv += pos["qty"] * last
        holdings.append({
            "symbol": symbol,
            "asset_type": asset_type,
            "qty": pos["qty"],
            "avg_cost": pos["avg_cost"],
            "last_price": round(last, 4),
            "market_value": round(pos["qty"] * last, 2),
            "pnl": round(pos["qty"] * (last - pos["avg_cost"]), 2),
            "pnl_pct": round((last / pos["avg_cost"] - 1) * 100, 2) if pos["avg_cost"] else 0.0,
            "available_qty": _available_of(pos, today),
            # 估值来源 (加法扩展): live 实时快照 / close 最新收盘 / cost 成本兜底
            "price_source": source,
        })
    return {
        "initialized": True,
        "account_id": account_id,
        "account_name": acc.get("name", account_id),
        "status": acc["status"],
        "queue_limit_orders": bool(acc.get("queue_limit_orders")),
        "cash": round(float(acc["cash"]), 2),
        "market_value": round(mv, 2),
        "total": round(float(acc["cash"]) + mv, 2),
        "total_pnl": round(float(acc["cash"]) + mv - float(acc["initial_cash"]), 2),
        "initial_cash": float(acc["initial_cash"]),
        "estimating": price_map is not None,
        "holdings": holdings,
    }


# ── 回合统计 (FIFO) ─────────────────────────────────────
def round_trips(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> list[dict]:
    """FIFO 配对的开→平回合: 入场价含买入费, 出场净额扣卖出费。"""
    fills = [f for f in load_fills(data_dir, account_id) if f.get("kind", "fill") == "fill"]
    lots: dict[str, list[dict]] = {}
    rounds: list[dict] = []
    for f in fills:
        symbol = f["symbol"]
        if f["side"] == "buy":
            lots.setdefault(symbol, []).append({
                "date": f["date"], "qty": int(f["qty"]),
                "cost": float(f["price"]) * int(f["qty"]) + float(f.get("fee", 0)),
            })
            continue
        remain = int(f["qty"])
        proceeds_unit = float(f["price"]) - float(f.get("fee", 0)) / max(int(f["qty"]), 1)
        pool = lots.get(symbol, [])
        while remain > 0 and pool:
            lot = pool[0]
            take = min(lot["qty"], remain)
            cost_part = lot["cost"] * take / lot["qty"]
            pnl = proceeds_unit * take - cost_part
            rounds.append({
                "symbol": symbol,
                "open_date": lot["date"],
                "close_date": f["date"],
                "qty": take,
                "pnl": round(pnl, 2),
                "pnl_pct": round(pnl / cost_part * 100, 2) if cost_part else 0.0,
                "holding_days": _days_between(lot["date"], f["date"]),
            })
            lot["qty"] -= take
            lot["cost"] -= cost_part
            if lot["qty"] <= 0:
                pool.pop(0)
            remain -= take
    return rounds


def max_drawdown(nav_values: list[float]) -> float | None:
    """定版净值序列的最大回撤 (0~1 小数; 空序列返回 None, 单点为 0)。"""
    peak: float | None = None
    mdd: float | None = None
    for v in nav_values:
        if v <= 0:
            continue
        peak = v if peak is None else max(peak, v)
        dd = (peak - v) / peak
        mdd = dd if mdd is None else max(mdd, dd)
    return mdd


def stats(data_dir: Path, account_id: str = DEFAULT_ACCOUNT_ID) -> dict:
    """回合汇总: 胜率/盈亏比/平均持有天数/已实现盈亏/最大回撤(定版净值)。"""
    rounds = round_trips(data_dir, account_id)
    wins = [r for r in rounds if r["pnl"] > 0]
    losses = [r for r in rounds if r["pnl"] <= 0]
    avg_win = sum(r["pnl"] for r in wins) / len(wins) if wins else 0.0
    avg_loss = abs(sum(r["pnl"] for r in losses) / len(losses)) if losses else 0.0
    mdd = max_drawdown([n["nav"] for n in load_nav(data_dir, account_id)])
    return {
        "rounds": len(rounds),
        "win_rate": round(len(wins) / len(rounds) * 100, 2) if rounds else 0.0,
        "profit_loss_ratio": round(avg_win / avg_loss, 2) if avg_loss else None,
        "avg_holding_days": round(sum(r["holding_days"] for r in rounds) / len(rounds), 1) if rounds else 0.0,
        "realized_pnl": round(sum(r["pnl"] for r in rounds), 2),
        "max_drawdown": round(mdd * 100, 2) if mdd is not None else None,
    }


def _days_between(d1: str, d2: str) -> int:
    try:
        return (_date.fromisoformat(d2) - _date.fromisoformat(d1)).days
    except Exception:  # noqa: BLE001
        return 0
