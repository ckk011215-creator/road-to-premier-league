"""第一百二十及一百二十五輪：開市還是收市落單；大市回落才買。規則在計算之前寫在 WIN_RATE.md。
用法：python win_clock.py clock --data 資料夾 --out 資料夾 --span old、new 或 fresh      第一百二十輪
      python win_clock.py dip   --data 資料夾 --out 資料夾 --span old、new 或 fresh      第一百二十五輪
      python win_clock.py judge                                                       兩輪的判斷
資料夾由 win_data.py 及 win_short.py 產生。old、new 用沽空比例；fresh（1996-07 至 2009-08）用隨機評分。結果寫入 results/win_rate_clock.json，只有統計數字。"""
import argparse, fcntl, heapq, json, os, warnings
import numpy as np
import win_map as M, win_order as X, win_ruler as U, win_shelter as Z, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, PICK, BASE = M.K, M.SIDE, X.PICK, X.BASE; NOW = "開市買，開市賣（現有）"; WAYS = {NOW: (0, 0), "開市買，收市賣": (0, 1), "收市買，開市賣": (1, 0), "收市買，收市賣": (1, 1)}
FEES = {"": (SIDE, SIDE), "；開市每邊 0.10%": (2 * SIDE, SIDE)}; SOON = (5, 10, 20, 60); ANY = "任何時候都買"; DIPS = ("甲：標普 500 過去 5 日下跌", "乙：標普 500 當日下跌", "丙：標普 500 低於 10 日平均線")


def merge(r):
    p = f"{HERE}/results/win_rate_clock.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def price(pn, d, i, close):
    return pn.AC[d, i] if close else W.price(pn, d, i)


def leave(pn, t, i, goal, hold, cap, paid, keep):
    """應該在哪一日賣出（開市或收市成交由 plan 決定）。與 win_map.leave 相同，只是買入價 paid 可以是收市價；keep：扣除兩邊收費後剩下多少。"""
    z = min(t + cap - 1, pn.T - 1, int(pn.last[i])); net = pn.AC[t:z + 1, i] * keep / paid - 1; hit = net >= 0; hit[:hold - 1] = False
    if goal is not None:
        hit |= net >= goal
    return t + int(hit.argmax()) + 1 if hit.any() else t + cap


def plan(pn, score, can, start, goal, hold, cap, buy=0, sell=0, side=(SIDE, SIDE), k=K):
    """與 win_map.plan 相同，只是買入及賣出可以在開市（0）或收市（1）成交；兩者都用前一日收市的資料決定。時間以半日計算：第 t 日開市是 2t，收市是 2t + 1。剛賣出的一隻，不可以在半日之內買回。side：開市及收市的收費。
    傳回 [(買入時間, 賣出時間, 份, 公司, 是否除牌)]。"""
    todo, until, r = [(2 * (start + n * (hold // k)) + buy, n) for n in range(k)], {}, []
    while todo:
        b, n = heapq.heappop(todo); t = b // 2
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= b - 1]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (b + 2, n)); continue
        e = leave(pn, t, i, goal, hold, cap, price(pn, t, i, buy), (1 - side[buy]) * (1 - side[sell]))
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; x = 2 * e + sell; until[i] = x; r.append((b, x, n, i, gone)); heapq.heappush(todo, (2 * (e + 1) + buy if gone else x + (buy != sell), n))
    return r


def account(pn, deals, start, side=(SIDE, SIDE), k=K):
    """每日收市後的戶口總值，由 start 起，開始時是 1。每份資金各自滾存。"""
    V = np.full(pn.T - start, 1.); have, cash = {}, {n: 1 / k for n in range(k)}
    line = sorted([(b, n, 1, i, False) for b, _, n, i, _ in deals] + [(x, n, 0, i, gone) for _, x, n, i, gone in deals if x < 2 * pn.T])                                   # 同一時間按份的次序，每份先賣後買
    for j, (b, n, buy, i, gone) in enumerate(line):
        t, s = divmod(b, 2)
        if not buy:
            q = have.pop(n)[1]; cash[n] = cash.get(n, 0.) + q * (pn.AC[t, i] if gone else price(pn, t, i, s) * (1 - side[s]))
        else:
            spend, cash[n] = cash[n], 0.; have[n] = i, spend * (1 - side[s]) / price(pn, t, i, s)
        z = line[j + 1][0] // 2 if j + 1 < len(line) else pn.T
        if z > t:
            V[t - start:z - start] = sum(cash.values()) + (pn.AC[t:z][:, [x for x, _ in have.values()]] @ np.array([q for _, q in have.values()]) if have else 0.)
    return V


def tell(pn, deals, start, hold, cap, index, side=(SIDE, SIDE), k=K):
    """與 win_map.tell 相同，另加：已賣出的買賣之中，持有不多於 5、10、20、60 個交易日的比例。"""
    a = hold // k * (k - 1) - 1; v = account(pn, deals, start, side, k)[a:]; done = [x for x in deals if x[1] < 2 * pn.T]; stuck = sum(pn.T - b // 2 > hold for b, x, *_ in deals if x >= 2 * pn.T)
    net = np.array([(1 - side[b % 2]) * (pn.AC[x // 2, i] if gone else (1 - side[x % 2]) * price(pn, x // 2, i, x % 2)) / price(pn, b // 2, i, b % 2) - 1 for b, x, _, i, gone in done]); held = np.array([(x - b) / 2 for b, x, *_ in done])
    return U.later(v / v[0], net, index) | dict(net=float(net.mean()), strict=float((net > 0).sum() / (len(net) + stuck)), held=float(held.mean()), lose=float(net[net <= 0].mean()) if (net <= 0).any() else 0., gain=float(net[net > 0].mean()) if (net > 0).any() else 0., **{f"within_{n}": float((held <= n).mean()) for n in SOON})


def clocks(data, out, span):
    """第一百二十輪。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 12); r = {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for q in (PICK, BASE):
            g, d, c = X.days(q, h)
            for n, (buy, sell) in WAYS.items():
                for f, side in FEES.items():
                    r.setdefault(f"{M.name(q)}；{n}{f}", []).append(tell(pn, plan(pn, s, ok, i, g, d, c, buy, sell, side), i, d, c, m, side))
    return {n: U.middle(v) for n, v in r.items()}


def gates(m):
    """第一百二十五輪的三個條件：每日收市後，下一個開市可不可以買入。"""
    fell = lambda n: np.concatenate([np.zeros(n, bool), m[n:] < m[:-n]]); return dict(zip(DIPS, (fell(5), fell(1), Z.below(m, 10))))


def dips(data, out, span):
    """第一百二十五輪。open：這段時間有多少比例的日子可以買入。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 15); ways, r = {ANY: None} | gates(m), {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        g, d, c = X.days(PICK, h)
        for n, gate in ways.items():
            r.setdefault(n, []).append(X.tell(pn, X.plan(pn, s, ok, i, g, d, c, gate=gate), i, d, c, m))
    return {n: U.middle(v) | ({} if ways[n] is None else dict(open=float(ways[n][i0:].mean()))) for n, v in r.items()}


def decide(old, new, fresh, now, others, slack):
    """登記的標準。只看 old 揀每年回報最高的一種；四項都要符合。slack：勝率可以低多少。"""
    a = max(others, key=lambda n: old[n]["yearly"]); two = (old, new); c = {"兩段時間的每年回報都高最少 0.5 點": all(v[a]["yearly"] >= v[now]["yearly"] + .005 for v in two), "兩段時間的勝率都不低過現有" + (f"多過 {slack:.0%}" if slack else ""): all(v[a]["net_win"] >= v[now]["net_win"] - slack for v in two), "兩段時間的最大跌幅都不深多過 1.5 點": all(v[a]["drawdown"] >= v[now]["drawdown"] - .015 for v in two), "1996-07 至 2009-08，每年回報不低過現有": fresh[a]["yearly"] >= fresh[now]["yearly"]}
    return dict(chosen=a, checks={k: bool(v) for k, v in c.items()}, result="合格" if all(c.values()) else "不合格")


def judge(r):
    three = lambda stage: (r[f"{stage}_{s}"] for s in ("old", "new", "fresh")); name = lambda n: f"{M.name(PICK)}；{n}"
    return {"第一百二十輪": decide(*three("clock"), name(NOW), [name(n) for n in WAYS if n != NOW], .01), "第一百二十五輪": decide(*three("dip"), ANY, DIPS, 0)}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["clock", "dip", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new", "fresh"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_clock.json")))} if a.stage == "judge" else {f"{a.stage}_{a.span}": dict(clock=clocks, dip=dips)[a.stage](a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
