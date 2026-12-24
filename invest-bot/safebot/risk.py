"""風險閘門：每張訂單送出之前都要通過。原則是「有懷疑就不做」。"""
import math

from .config import CRYPTO, MAX_CRYPTO


class RiskError(Exception):
    """訂單違反安全規則：整批取消，並暫停交易等人檢查。"""


def need(ok, msg):
    if not ok:
        raise RiskError(msg)


def drawdown(equity, peak):
    return max(0.0, 1 - equity / peak) if peak > 0 else 0.0


def check_orders(orders, equity, cash, qty, prices, cfg, orders_today=0, traded_today=0.0):
    """逐項檢查：白名單、不沽空、不借錢、單一資產上限、加密貨幣上限、每日金額及次數上限。"""
    st, rk = cfg["strategy"], cfg["risk"]
    park, budgets = st["cash_symbol"], st["budgets"]
    need(equity > 0 and math.isfinite(equity), "資產值不正常")
    after, fees, spent = dict(qty), 0.0, 0.0
    for s, n in orders:
        need(s in budgets or s == park, f"{s} 不在白名單")
        need(math.isfinite(n) and n != 0 and prices.get(s, 0) > 0, f"{s} 的股數或價格不正常")
        after[s] = after.get(s, 0) + n
        need(after[s] >= -1e-6, f"{s} 會變成沽空")
        spent += n * prices[s]
        fees += abs(n) * prices[s] * cfg["costs"].get(s, cfg["costs"]["default"])
    need(cash - spent - fees >= 0, "現金不足，會變成借錢買入")
    bought = {s for s, n in orders if n > 0}
    for s in bought - {park}:
        need(after[s] * prices[s] <= budgets[s] * equity * 1.01, f"{s} 會超過上限 {budgets[s]:.1%}")
    if bought & CRYPTO:
        need(sum(after.get(s, 0) * prices[s] for s in CRYPTO & set(budgets)) <= MAX_CRYPTO * equity * 1.01, "加密貨幣會超過上限")
    traded = traded_today + sum(abs(n) * prices[s] for s, n in orders if s != park)
    need(traded <= rk["max_daily_turnover"] * equity, f"今日交易額會達到資產的 {traded / equity:.0%}，超過上限")
    need(orders_today + len(orders) <= rk["max_orders_per_day"], "今日訂單數目會超過上限")
