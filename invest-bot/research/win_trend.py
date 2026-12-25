"""第一百五十輪：順勢交易。股價創歷史新高才買，由高位回落到一定幅度才賣，中間不設目標。規則在計算之前寫在 WIN_RATE.md。
用法：python win_trend.py real  --data 資料夾 --out 資料夾 --span old、new 或 fresh
      python win_trend.py judge
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_trend.json，只有統計數字。"""
import argparse, fcntl, heapq, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_core as C, win_map as M, win_match as A, win_order as X, win_ruler as U, win_short as H, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, GAP, LEAST, SKIP = X.K, X.SIDE, 6, 250, 21; STOPS, BACK, NEAR = (.15, .25, .35), (210, 252, 294), (-.025, 0., .025); RANDOM, STRONG = "隨便揀一隻", "揀過去一年升得最多的"; RULES = {f"創歷史新高，{pick}；由高位回落 {s:.0%} 就賣": (pick, s) for pick in (RANDOM, STRONG) for s in STOPS}
FIXED, ANY = "現有做法：沽空比例最低，各持有 60 日", {s: f"不理是否新高，隨便買；由高位回落 {s:.0%} 就賣" for s in STOPS}


def merge(r):
    p = f"{HERE}/results/win_rate_trend.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def highs(AC):
    """當日收市價是不是有紀錄以來最高（最少要有 250 日紀錄）。"""
    x = np.where(np.isfinite(AC), AC, -np.inf); return (x >= np.maximum.accumulate(x, 0)) & (np.isfinite(AC).cumsum(0) >= LEAST)


def rise(AC, back):
    """過去 back 日至 21 日前的升幅，加負號，令升得最多的先買。"""
    s = np.full(AC.shape, np.nan); s[back:] = -(AC[back - SKIP:-SKIP] / AC[:-back] - 1); return s


def leave(pn, t, i, stop, chunk=250):
    """在 t 開市買入。收市價低過買入後的最高收市價（連買入價計）的 1 − stop，就在下一個開市賣出；一直未跌穿就一直持有。"""
    top, a, end = W.price(pn, t, i), t, min(pn.T, int(pn.last[i]) + 1)
    while a < end:
        c = pn.AC[a:min(a + chunk, end), i]; high = np.maximum.accumulate(np.r_[top, c])[1:]; hit = c < (1 - stop) * high
        if hit.any():
            return a + int(hit.argmax()) + 1
        top, a = high[-1], a + len(c)
    return pn.T


def plan(pn, score, can, start, stop, k=K):
    """十份資金，每隔 6 日開始用一份；有空位而又有合格的股票就買，否則留現金。"""
    todo, until, r = [(start + n * GAP, n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e = leave(pn, t, i, stop)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone, None)); heapq.heappush(todo, (e + gone, n))
    return r


def tell(pn, deals, start, m, wait=GAP * (K - 1) - 1):
    v = X.account(pn, deals, start)[wait:]; done = [x for x in deals if x[1] < pn.T]; net = np.array([(1 - SIDE) * X.money(pn, e, i, gone, p) / W.price(pn, t, i) - 1 for t, e, _, i, gone, p in done]); used = sum(min(e, pn.T) - t for t, e, *_ in deals) / (K * (pn.T - start))
    return C.against(v, net, m) | dict(net=float(net.mean()), gain=float(net[net > 0].mean()), lose=float(net[net <= 0].mean()), best=float(net.max()), held=float(np.mean([e - t for t, e, *_ in done])), monthly=len(net) / (len(v) / 21), used=float(used))


def real(data, out, span):
    pn, can, i0, m, scores, random = X.load(data, out, span, 37); every = B.whole(pn).full & H.moving(pn.AC); new = every & highs(pn.AC); strong = [rise(pn.AC, b) for b in BACK]; random = M.random(pn, 37); r = {n: [] for n in (*RULES, *ANY.values())}
    for q, (d, b, j) in enumerate(itertools.product(range(3), range(3), U.STARTS)):
        for n, (pick, s) in RULES.items():
            r[n].append(tell(pn, plan(pn, random(q) if pick == RANDOM else strong[b], new, i0 + j, s + NEAR[d]), i0 + j, m))
        for s, n in ANY.items():
            r[n].append(tell(pn, plan(pn, random(q), every, i0 + j, s + NEAR[d]), i0 + j, m))
    if span != "fresh":
        r[FIXED] = []
        for h, s, ok, i in X.settings(scores, can, i0, None):
            g, d, c = X.days(X.BASE, h); r[FIXED].append(tell(pn, X.plan(pn, s, ok, i, g, d, c), i, m, d // K * (K - 1) - 1))
    return {n: A.total(x) for n, x in r.items()}


def judge(r):
    """只看 2009-09 至 2018-07 的每年回報，揀一種；再用其餘兩段時間確認。"""
    n = max(RULES, key=lambda x: r["old"][x]["yearly"]); x, f = r["new"][n], r["fresh"][n]; s = RULES[n][1]
    checks = {"2018-08 至 2026，每年高過標普 500 指數最少 1 點": x["extra"] >= .01, "2018-08 至 2026，每年回報高過現有做法": x["yearly"] > r["new"][FIXED]["yearly"], "2018-08 至 2026，最大跌幅不深過指數多過 5 點": x["drawdown"] >= x["market_low"] - .05, "1996-07 至 2009-08，每年高過標普 500 指數最少 1 點": f["extra"] >= .01, "三段時間，每年回報都高過不理是否新高的隨便買": all(r[k][n]["yearly"] > r[k][ANY[s]]["yearly"] for k in ("old", "new", "fresh"))}
    return dict(name=n, checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new", "fresh"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_trend.json")))} if a.stage == "judge" else {a.span: real(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
