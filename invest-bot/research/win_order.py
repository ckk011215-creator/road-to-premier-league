"""第一百一十至一百一十二輪：把「賺 3% 就賣；第 60 日起，不蝕就賣，最長 120 日」變成容易執行的步驟。規則在計算之前寫在 WIN_RATE.md。
用法：python win_order.py order --data 資料夾 --out 資料夾 --span old、new、fresh、2000 或 2008    第一百一十輪：買入後即時放限價賣單
      python win_order.py gate  --data 資料夾 --out 資料夾 --span old、new、2000、2008 或 long     第一百一十一輪：大市低於 200 日線就停止買入
      python win_order.py size  --data 資料夾 --out 資料夾 --span old、new、2000 或 2008          第一百一十二輪：買多少隻
      python win_order.py judge                                                               第一百一十及一百一十一輪的判斷
資料夾由 win_data.py 及 win_short.py 產生。old、new 用沽空比例；其餘時段用隨機評分。結果寫入 results/win_rate_order.json，只有統計數字。"""
import argparse, fcntl, heapq, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_map as M, win_rate as R, win_ruler as U, win_safe as S, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE = M.K, M.SIDE; BASE, PICK, FAST = M.LONG, M.MIDDLE["甲"], M.MIDDLE["乙"]
CLOSE, LIMIT, HARD = "每日收市後才看", "買入後即時放限價賣單", "限價賣單，最高價要高過限價 0.1% 才算成交"; ORDERS = {CLOSE: None, LIMIT: 0., HARD: .001}; DEAR = .002            # DEAR：每次都兌換英鎊的收費
ALWAYS, STOP = "任何時候都買", "標普 500 低於 200 日線就停止買入"; SIZES = (2, 3, 5, 10, 20)


def merge(r):
    p = f"{HERE}/results/win_rate_order.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def order(pn, t, i, goal, hold, cap, side=SIDE, miss=0.):
    """在 t 開市買入之後即時放限價賣單：限價是扣除兩邊收費後賺夠 goal 的股價；第 hold 日收市後，限價改為剛好不蝕；到 t + cap 仍未賣出，就在開市賣出。
    傳回（賣出日, 成交價）。成交價已調整股息；None 代表在該日開市賣出。開市價不低於限價就用開市價成交，否則當日最高價要高過限價（miss：要高多少），以限價成交。限價按股價計算，不計期間的股息。"""
    d = np.arange(t, min(t + cap, pn.T, int(pn.last[i]) + 1)); k = pn.PX[d, i] / pn.AC[d, i]; first = np.where(np.isnan(pn.AO[d, i]), pn.AC[d, i], pn.AO[d, i]) * k; ask = first[0] / (1 - side) ** 2 * np.where(d - t < hold, 1 + goal, 1.)
    opened = first >= ask; opened[0] = False; hit = pn.trade[d, i] & (opened | (pn.AH[d, i] * k > ask * (1 + miss)))
    if not hit.any():
        return t + cap, None
    j = int(hit.argmax()); return t + j, float((first[j] if opened[j] else ask[j]) / k[j])


def plan(pn, score, can, start, goal, hold, cap, k=K, side=SIDE, miss=None, gate=None):
    """與 win_map.plan 相同，另外加兩個選擇。miss 不是 None：用限價賣單，盤中賣出之後，下一個開市才再買，而且不買剛賣出的一隻。gate：該日收市後，下一個開市可不可以買入。
    傳回 [(買入日, 賣出日, 份, 公司, 是否除牌, 盤中成交價或 None)]。"""
    todo, until, r = [(start + n * (hold // k), n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i] or (gate is not None and not gate[t - 1]):
            heapq.heappush(todo, (t + 1, n)); continue
        e, p = (M.leave(pn, t, i, goal, hold, cap, side), None) if miss is None else order(pn, t, i, goal, hold, cap, side, miss); gone = False
        if p is None:
            while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
                e += 1
            gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e
        until[i] = e + (p is not None); r.append((t, e, n, i, gone, p)); heapq.heappush(todo, (e + (gone or p is not None), n))
    return r


def money(pn, e, i, gone, p, side=SIDE):
    """每一股賣出後收到的錢。"""
    return pn.AC[e, i] if gone else (1 - side) * (W.price(pn, e, i) if p is None else p)


def account(pn, deals, start, part=1., k=K, side=SIDE, pooled=False):
    """與 win_share.account 相同，另外容許盤中成交：同一日先處理開市的買賣，再處理盤中的賣出。"""
    V = np.full(pn.T - start, 1.); have, cash = {}, {n: part / k for n in range(k)} | {-1: 1 - part}
    line = sorted([(t, 0, n, 1, i, False, None) for t, _, n, i, _, _ in deals] + [(e, int(p is not None), n, 0, i, gone, p) for _, e, n, i, gone, p in deals if e < pn.T], key=lambda x: x[:4])
    for j, (t, _, n, buy, i, gone, p) in enumerate(line):
        if not buy:
            q = have.pop(n)[1]; cash[n] = cash.get(n, 0.) + q * money(pn, t, i, gone, p, side)
        else:
            if pooled:
                free = sum(cash.values()); spend = min(free, part / k * (free + sum(q * W.price(pn, t, x) for x, q in have.values()))); cash = {-1: free - spend}
            else:
                spend, cash[n] = cash[n], 0.
            have[n] = i, spend * (1 - side) / W.price(pn, t, i)
        z = line[j + 1][0] if j + 1 < len(line) else pn.T
        if z > t:
            V[t - start:z - start] = sum(cash.values()) + (pn.AC[t:z][:, [x for x, _ in have.values()]] @ np.array([q for _, q in have.values()]) if have else 0.)
    return V


def tell(pn, deals, start, hold, cap, index, part=1., pooled=False, k=K, side=SIDE):
    """與 win_map.tell 相同；另加 idle：由最後一份買入那日起，平均有多少比例的資金份數沒有持股。"""
    a = hold // k * (k - 1) - 1; v = account(pn, deals, start, part, k, side, pooled)[a:]; done = [x for x in deals if x[1] < pn.T]; stuck = sum(pn.T - t > hold for t, e, *_ in deals if e >= pn.T)
    net = np.array([(1 - side) * money(pn, e, i, gone, p, side) / W.price(pn, t, i) - 1 for t, e, _, i, gone, p in done]); days = np.array([e - t for t, e, *_ in done]); full = sum(max(0, min(e, pn.T) - max(t, start + a)) for t, e, *_ in deals) / (k * len(v))
    return U.later(v / v[0], net, index) | dict(net=float(net.mean()), strict=float((net > 0).sum() / (len(net) + stuck)), held=float(days.mean()), late=float((days > hold + 5).mean()), full=float((days >= cap).mean()), lose=float(net[net <= 0].mean()) if (net <= 0).any() else 0., gain=float(net[net > 0].mean()) if (net > 0).any() else 0., monthly=float(len(net) / (len(v) / 21)), idle=float(1 - full))


def load(data, out, span, q):
    """沽空比例由 2009-09 才有；其餘時段用隨機評分，每個結果用新的一套。q：每一輪用不同的隨機數。"""
    first, until = M.FRESH if span == "fresh" else M.SPANS[span]; pn = R.Panel(data, until); can = B.fair(data)(pn); own = span in ("old", "new"); return pn, can, int(np.searchsorted(pn.days, first)), pn.AC[:, pn.spy].astype(float), M.scores(pn, out) if own else [(None, True)] * 3, None if own else M.random(pn, q)


def settings(scores, can, i0, random):
    """逐個設定：（期滿日的第幾種, 評分, 可以選的公司, 開始日）。次序與 win_map.every 相同。"""
    for m, (h, (s, ok), j) in enumerate(itertools.product(range(3), scores, U.STARTS)):
        yield h, s if random is None else random(m), can & ok, i0 + j


def days(rule, h):
    g, hold, cap = rule; d = M.HOLDS[hold][h]; return g, d, d if cap == hold else cap


def orders(data, out, span):
    """第一百一十輪。"""
    pn, can, i0, m, scores, random = load(data, out, span, 5); cases = [(f"{M.name(q)}；{n}", q, miss, SIDE) for q in (PICK, FAST) for n, miss in ORDERS.items()] + [(f"{M.name(PICK)}；{n}；每邊 0.20%", PICK, ORDERS[n], DEAR) for n in (CLOSE, LIMIT)]; r = {n: [] for n, *_ in cases}
    for h, s, ok, i in settings(scores, can, i0, random):
        for n, q, miss, side in cases:
            g, d, c = days(q, h); r[n].append(tell(pn, plan(pn, s, ok, i, g, d, c, side=side, miss=miss), i, d, c, m, side=side))
    return {n: U.middle(v) for n, v in r.items()}


def gates(data, out, span):
    """第一百一十一輪。同時列出只投入 75% 及 50%（每次買入按戶口總值計算），用來比較哪一種方法較划算。"""
    pn, can, i0, m, scores, random = load(data, out, span, 6); high = ~S.under(pn); r = {}
    for h, s, ok, i in settings(scores, can, i0, random):
        for q in (BASE, PICK):
            g, d, c = days(q, h); always = plan(pn, s, ok, i, g, d, c)
            for n, deals, part in [(ALWAYS, always, 1.), (STOP, plan(pn, s, ok, i, g, d, c, gate=high), 1.)] + [(f"投入 {w:.0%}", always, w) for w in (.75, .5) if q == PICK]:
                r.setdefault(f"{M.name(q)}；{n}", []).append(tell(pn, deals, i, d, c, m, part, part < 1))
    return {n: U.middle(v) for n, v in r.items()}


def sizes(data, out, span):
    """第一百一十二輪。隨便買的對照只在 old、new 計算，公司範圍與沽空比例的相同。"""
    pn, can, i0, m, scores, random = load(data, out, span, 7); own = random is None; other = M.random(pn, 8); same, r = can, {}
    for _, known in scores:
        same = same & known
    for x, (h, s, ok, i) in enumerate(settings(scores, can, i0, random)):
        g, d, c = days(PICK, h)
        for k in SIZES:
            for n, score, allowed in [("own", s, ok)] + ([("random", other(x), same)] if own else []):
                r.setdefault(f"{k} 隻", {}).setdefault(n, []).append(tell(pn, plan(pn, score, allowed, i, g, d, c, k), i, d, c, m, k=k))
    return {k: {n: U.middle(v) for n, v in x.items()} for k, x in r.items()}


def judge(r):
    """登記的標準。"""
    x = {}
    for q in (PICK, FAST):
        a, b, c = (f"{M.name(q)}；{n}" for n in (LIMIT, CLOSE, HARD)); two = [r["order_old"], r["order_new"]]; checks = {"兩段時間的勝率都不低於收市後才看": all(v[a]["net_win"] >= v[b]["net_win"] for v in two), "兩段時間的每年回報都不低多過 0.5 點": all(v[a]["yearly"] >= v[b]["yearly"] - .005 for v in two), "兩段時間的最大跌幅都不深多過 1.5 點": all(v[a]["drawdown"] >= v[b]["drawdown"] - .015 for v in two), "要高過限價 0.1% 才成交，每年回報仍不低多過 1 點": all(v[c]["yearly"] >= v[b]["yearly"] - .01 for v in two), "1996-07 至 2009-08，勝率不低、每年回報不低多過 0.5 點": r["order_fresh"][a]["net_win"] >= r["order_fresh"][b]["net_win"] and r["order_fresh"][a]["yearly"] >= r["order_fresh"][b]["yearly"] - .005, "兩次大跌市的最大跌幅都不深多過 2 點": all(r[f"order_{s}"][a]["drawdown"] >= r[f"order_{s}"][b]["drawdown"] - .02 for s in ("2000", "2008"))}; x[f"第一百一十輪：{M.name(q)}"] = dict(checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")
    a, b, c = (f"{M.name(PICK)}；{n}" for n in (STOP, ALWAYS, "投入 75%")); two, long = [r["gate_old"], r["gate_new"]], r["gate_long"]; checks = {"兩次大跌市的最大跌幅都淺最少 8 點": all(r[f"gate_{s}"][a]["drawdown"] >= r[f"gate_{s}"][b]["drawdown"] + .08 for s in ("2000", "2008")), "1996-07 至 2026，每年回報不低多過 0.5 點": long[a]["yearly"] >= long[b]["yearly"] - .005, "2009-09 之後兩段時間，每年回報都不低多過 1.5 點": all(v[a]["yearly"] >= v[b]["yearly"] - .015 for v in two), "2009-09 之後兩段時間，勝率都不低多過 1 點": all(v[a]["net_win"] >= v[b]["net_win"] - .01 for v in two), "1996-07 至 2026，每年回報 ÷ 最大跌幅高過只投入 75%": long[a]["yearly"] / -long[a]["drawdown"] > long[c]["yearly"] / -long[c]["drawdown"]}
    return x | {"第一百一十一輪": dict(checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["order", "gate", "size", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["fresh", *M.SPANS]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_order.json")))} if a.stage == "judge" else {f"{a.stage}_{a.span}": dict(order=orders, gate=gates, size=sizes)[a.stage](a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
