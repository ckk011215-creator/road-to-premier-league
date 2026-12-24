"""策略核心：純計算，不連網、不落單。回放、模擬盤及實盤都用同一份程式。"""
import math

DUST = 1.0  # 價值低於這個金額（美元）的零碎持倉當作沒有


def trend_votes(closes, lookbacks):
    """每條平均線一票：最新收市價高於平均線就投贊成票。數據不足當作反對票。"""
    return [len(closes) >= n and closes[-1] > math.fsum(closes[-n:]) / n for n in lookbacks]


def target_weights(closes, strategy):
    """closes：{代號: 由舊至新、已調整股息的收市價}。傳回 {代號: 目標比例}；餘下的錢放短期國庫券。"""
    lb = strategy["lookbacks"]
    return {s: b * sum(trend_votes(closes[s], lb)) / len(lb) for s, b in strategy["budgets"].items()}


def plan_orders(equity, cash, qty, prices, targets, strategy, min_order=1.0):
    """計算由現況走到目標所需的訂單 [(代號, 股數)]：正數買入，負數賣出，先賣後買。

    偏離目標超過 band，或者目標歸零，才會交易。閒置現金停泊在短期國庫券 ETF；買入資產不夠現金時先賣出它。
    """
    band, park, keep = strategy["band"] * equity, strategy["cash_symbol"], strategy["cash_reserve"] * equity
    value = {s: qty.get(s, 0) * prices[s] for s in [*targets, park]}
    fit = min(1.0, (1 - strategy["cash_reserve"]) / max(sum(targets.values()), 1e-9))  # 全數投資時仍要留少量現金
    move = {}
    for s, w in targets.items():
        gap = w * fit * equity - value[s]
        if abs(gap) > band or (w == 0 and value[s] >= DUST):
            move[s] = gap
    have = cash + value[park] - sum(v for v in move.values() if v < 0) - keep / 2
    buys = sum(v for v in move.values() if v > 0)
    if buys > have:  # 其他資產高於目標但未到 band，令現金不足：按比例少買
        move = {s: v if v < 0 else v * max(have, 0) / buys for s, v in move.items()}
    spare = cash - sum(move.values()) - keep
    if spare > band or spare < -keep / 2:
        move[park] = max(spare, -value[park])
    unit = 1.0 if strategy["whole_shares"] else 1e-4
    out = []
    for s, v in move.items():
        n = abs(v) / prices[s] / unit
        if v == 0:
            continue
        if v > 0:
            n = math.floor(n + 1e-9) * unit                       # 買入向下取整：絕不超支
        elif targets.get(s) == 0 or -v >= value[s]:
            n = -qty[s]                                           # 清倉：賣出全部，不留零碎
        else:
            n = -min(math.ceil(n - 1e-9) * unit, qty[s])          # 賣出向上取整：確保有足夠現金
        if abs(n) * prices[s] >= min_order or n == -qty.get(s, 0) != 0:
            out.append((s, n))
    return sorted(out, key=lambda x: x[1] * prices[x[0]])
