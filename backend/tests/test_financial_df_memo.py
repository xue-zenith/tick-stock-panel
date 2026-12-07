"""get_financial_df memo 回归: 键必须含 data_dir。

7937cd3e 引入的 _FINANCIAL_DF_MEMO 原键仅为表名, 同进程出现第二个
data_dir 且两份 part.parquet 的 (mtime_ns, size) 相同 (测试用 copystat
复制夹具即如此) 时, 会跨目录串帧返回别处的数据。
"""
from __future__ import annotations

import os

import polars as pl

from app.services.financial_sync import _FINANCIAL_DF_MEMO, get_financial_df


def test_memo_distinguishes_data_dirs_with_same_stat(tmp_path):
    dirs = []
    for name, value in (("a", 1.0), ("b", 2.0)):
        table_dir = tmp_path / name / "financials" / "shares"
        table_dir.mkdir(parents=True)
        pl.DataFrame({"share": [value]}).write_parquet(table_dir / "part.parquet")
        dirs.append(tmp_path / name)

    # 强制两目录 (mtime_ns, size) 完全一致 (copystat/copytree 场景)
    for d in dirs:
        os.utime(d / "financials" / "shares" / "part.parquet", (1700000000, 1700000000))

    try:
        df_a = get_financial_df(dirs[0], "shares")
        df_b = get_financial_df(dirs[1], "shares")
        assert df_a["share"][0] == 1.0
        # 修复前此处命中目录 a 的缓存返回 1.0
        assert df_b["share"][0] == 2.0
    finally:
        _FINANCIAL_DF_MEMO.clear()
