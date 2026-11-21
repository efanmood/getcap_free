"""
P0 市场指标改进的单元验证（合成数据 + 手算精确断言）

覆盖：
  P0-1 剔除进行中 K 线（当前小时未收盘的根不参与指标）
  P0-2 buy_effect/sell_effect 分母取绝对值；|涨跌幅|<0.05% 时为 None
  P0-3 netflow_ratio = 4h 净流入 ÷ 最新流通市值 × 100

运行（任意目录）:
    python tests/test_p0_market_metrics.py
"""
import asyncio
import os
import sys
import tempfile
import time

# 必须在导入 app 前指定独立测试库（环境变量优先于 .env 文件）
_TMPDIR = tempfile.mkdtemp(prefix="p0test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMPDIR}/test.db"

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from app.database import Base, KlineData, Symbol, engine, SessionLocal  # noqa: E402
from app.services.data_service import data_service  # noqa: E402

HOUR_MS = 3600_000
H = int(time.time() // 3600) * 3600 * 1000  # 当前小时起点（进行中 K 线的 timestamp）

# ---------- 构造合成数据 ----------
# S1：5 根已收盘 + 1 根进行中（必须被剔除）。
#     最后 4 根收盘（h-4..h-1）手算期望值：
#     close [100,110,90,105] → price_change = 100*(105-100)/100 = 5.0%
#     buy   [50,60,40,55]    → Σ=205 → buy_effect  = 205/5 = 41
#     amount[120,130,80,110] → sell = [70,70,40,55] → Σ=235 → sell_effect = 47
#     delta = buy-sell = [-20,-10,0,0] → delta_4h = -30 → effect_delta = -150
#     supply=1000 → 最新市值 value = 105*1000 = 105000 → netflow_ratio = -30/105000*100
#     yinli = 205/(100000+110000+90000+105000) * 1000
S1_CLOSED = [  # (hour_offset, close, amount, buy_amount)
    # 较老的 22 根程序化生成（volume_24h 需要 ≥24 根；不影响最后 4 根窗口的指标）
    *[(off, 95.0, 100, 60) for off in range(-27, -5)],
    # 手调的最后 5 根
    (-5, 95.0, 100, 60),
    (-4, 100.0, 120, 50),
    (-3, 110.0, 130, 60),
    (-2, 90.0, 80, 40),
    (-1, 105.0, 110, 55),
]
# volume_24h = 最后 24 根收盘的 Σamount = 19×100 + (100+120+130+80+110) = 2440
S1_EXPECT_VOLUME = 2440

# S2：涨跌幅 < 0.05% → buy/sell_effect 必须为 None
S2_CLOSED = [
    (-3, 100.00, 100, 50),
    (-2, 100.01, 100, 50),
    (-1, 99.99, 100, 50),
    (0 - 0, 0, 0, 0),  # 占位，实际在下面单独生成 4 根收盘
]
# S3：只有 3 根已收盘 → 整个币种被跳过
S3_CLOSED = [(-3, 10.0, 10, 5), (-2, 11.0, 10, 5), (-1, 12.0, 10, 5)]


def add_symbol(db, symbol, supply, rows, partial=True):
    if db.query(Symbol).filter(Symbol.symbol == symbol).first():
        return
    db.add(Symbol(symbol=symbol, price_precision=2, quantity_precision=3,
                  supply=supply, status="ACTIVE"))
    for off, close, amount, buy in rows:
        db.add(KlineData(
            symbol=symbol, timestamp=H + off * HOUR_MS,
            open=close, high=close, low=close, close=close,
            volume=amount / close, end_time=H + off * HOUR_MS + HOUR_MS - 1,
            amount=amount, count=100, buy_volume=buy / close,
            buy_amount=buy, date=f"t{off}", supply=supply,
            value=close * supply, sell_amount=amount - buy,
            delta=buy - (amount - buy),
        ))
    if partial:
        off, close, amount, buy = 0, 999999.0, 99999.0, 99999.0
        db.add(KlineData(
            symbol=symbol, timestamp=H,
            open=close, high=close, low=close, close=close,
            volume=1, end_time=H + HOUR_MS - 1,
            amount=amount, count=1, buy_volume=1,
            buy_amount=buy, date="partial", supply=supply,
            value=close * supply, sell_amount=amount - buy,
            delta=buy - (amount - buy),
        ))
    db.commit()


def main():
    Base.metadata.create_all(engine)
    db = SessionLocal()
    add_symbol(db, "S1USDT", 1000, S1_CLOSED, partial=True)
    # S2：4 根收盘，涨跌幅 100*(100.005-100)/100 = 0.005% < 0.05%
    add_symbol(db, "S2USDT", 1000, [
        (-4, 100.00, 100, 50), (-3, 100.01, 100, 50),
        (-2, 99.99, 100, 50), (-1, 100.005, 100, 50)], partial=True)
    add_symbol(db, "S3USDT", 1000, S3_CLOSED, partial=True)
    db.close()

    result = asyncio.run(data_service.calculate_market_metrics())
    metrics = {m["symbol"]: m for m in result["metrics"]}

    # ---- 结构断言 ----
    assert "S1USDT" in metrics and "S2USDT" in metrics, f"应为2个币种: {list(metrics)}"
    assert "S3USDT" not in metrics, "只有3根收盘K线的币种必须被跳过"

    s1 = metrics["S1USDT"]
    s2 = metrics["S2USDT"]

    # ---- P0-1：进行中 K 线被剔除（手算精确值） ----
    assert abs(s1["price_change"] - 5.0) < 1e-9, f"P0-1 失败: price_change={s1['price_change']}"
    assert s1["current_price"] == 105.0, f"current_price 应为最后收盘价: {s1['current_price']}"
    assert abs(s1["delta_4h"] - (-30)) < 1e-9, f"delta_4h={s1['delta_4h']}"
    assert abs(s1["effect_delta"] - (-150)) < 1e-9, f"effect_delta={s1['effect_delta']}"
    assert abs(s1["volume_24h"] - S1_EXPECT_VOLUME) < 1e-9, f"volume_24h={s1['volume_24h']}"

    # ---- P0-2：分母绝对值化 ----
    assert abs(s1["buy_effect"] - 41.0) < 1e-9, f"buy_effect={s1['buy_effect']}"
    assert abs(s1["sell_effect"] - 47.0) < 1e-9, f"sell_effect={s1['sell_effect']}"
    assert s1["buy_effect"] > 0 and s1["sell_effect"] > 0, "效果指标恒为正"
    assert s2["buy_effect"] is None and s2["sell_effect"] is None, \
        f"|涨跌幅|<0.05% 应为 None: {s2['buy_effect']}, {s2['sell_effect']}"

    # ---- P0-3：市值归一化净流 ----
    expect_ratio = -30 / (105.0 * 1000) * 100
    assert abs(s1["netflow_ratio"] - expect_ratio) < 1e-9, f"netflow_ratio={s1['netflow_ratio']}"

    # ---- yinli 原口径不变（回归保护） ----
    expect_yinli = 205 / 405000 * 1000
    assert abs(s1["yinli"] - expect_yinli) < 1e-9, f"yinli={s1['yinli']}"

    # ---- 排序：delta_4h 升序 ----
    order = [m["symbol"] for m in result["metrics"]]
    assert order == sorted(order, key=lambda s: metrics[s]["delta_4h"]), f"排序错误: {order}"

    print("全部断言通过 ✅")
    print(f"  S1: pc={s1['price_change']}% buy_effect={s1['buy_effect']} "
          f"sell_effect={s1['sell_effect']} netflow_ratio={s1['netflow_ratio']:.6f}%")
    print(f"  S2: buy_effect={s2['buy_effect']} sell_effect={s2['sell_effect']} (期望 None)")


if __name__ == "__main__":
    main()
