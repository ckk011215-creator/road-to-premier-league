"""第一百零三輪：期滿仍然虧蝕，就等到不蝕才賣（俗稱等「返家鄉」）。規則在計算之前寫在 WIN_RATE.md。
用法：python win_wait.py real  --data 資料夾 --out 資料夾 --span old 或 new                       沽空比例最低的股票，以及同一方法的隨便買
      python win_wait.py crash --data 資料夾 --span 2000、2008 或 long                          隨機評分：兩次大跌市，以及 1996-07 至 2026
      python win_wait.py judge                                                                按登記的標準判斷
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_wait.json，只有統計數字。"""
import argparse, fcntl, heapq, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_rate as R, win_ruler as U, win_share as P, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); SIDE, BACK, STARTS, SPANS = .0005, U.BACK, U.STARTS, P.SPANS
PAIR, TEN, SHORT = "兩隻分開買，各持有約 60 日", "十隻分開買，各持有約 60 日", "十隻分開買，各持有約 20 日"
WAYS = {PAIR: (2, (55, 60, 65), (120, 250)), TEN: (10, (55, 60, 65), (120, 250)), SHORT: (10, (18, 20, 22), (60, 120))}                          # 隻數、期滿日數、最長日數
NOW = "期滿就賣"; WAIT = "期滿仍然虧蝕，就等到不蝕才賣，最長 {} 日".format


def merge(r):
    p = f"{HERE}/results/win_rate_wait.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def price(pn, d, i):
    return pn.AC[d, i] if np.isnan(pn.AO[d, i]) else pn.AO[d, i]


def leave(pn, t, i, hold, cap, side=SIDE):
    """在 t 開市買入的股票，應該在哪一日開市賣出（未計停牌及除牌）。由期滿前一日起，每日收市後看扣費後是否已經不蝕；不蝕就在下一日開市賣出，最遲在 t + cap 賣出。"""
    a, z = t + hold - 1, min(t + cap - 1, pn.T - 1, int(pn.last[i])); ok = np.flatnonzero(pn.AC[a:z + 1, i] * (1 - side) ** 2 >= price(pn, t, i)) if z >= a else []; return a + int(ok[0]) + 1 if len(ok) else t + cap


def plan(pn, score, can, start, step, k, hold, cap, side=SIDE):
    """與 win_share.plan 相同，只是每份資金何時賣出由 leave 決定；賣出的同一個開市再買排名最前、昨日收市時未持有的一隻。cap 等於 hold 時，與 win_share.plan 完全相同。"""
    todo, until, r = [(start + n * step, n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e = leave(pn, t, i, hold, cap, side)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone)); heapq.heappush(todo, (e + gone, n))
    return r


def path(pn, score, can, start, k, hold, cap, index=None):
    """一個戶口。由最後一份買入那日起計；勝率及每宗回報只計已經賣出的。"""
    step = hold // k; deals = plan(pn, score, can, start, step, k, hold, cap); a = step * (k - 1) - 1; v = P.account(pn, deals, start, 1., k, SIDE, pooled=False)[a:]; done = [x for x in deals if x[1] < pn.T]
    net = np.array([(1 - SIDE) * (pn.AC[e, i] if gone else (1 - SIDE) * price(pn, e, i)) / price(pn, t, i) - 1 for t, e, _, i, gone in done]); long = np.array([e - t for t, e, *_ in done]); late = long > hold + 5
    return U.later(v / v[0], net, index) | dict(net=float(net.mean()), worst=float(np.quantile(net, .05)), held=float(long.mean()), stuck=float(late.mean()), full=float((long >= cap).mean()) if cap > hold else 0., lose=float(net[net <= 0].mean()) if (net <= 0).any() else 0., deals=len(net))


def every(pn, scores, can, first, index, fresh=None):
    """傳回 {玩法: {賣法: 中位數}}。scores：每個計算日數的評分及可以選的公司；fresh：由第幾個結果得出評分，代替 scores 的評分。同一個設定的各種賣法用同一套評分。"""
    i0, r = int(np.searchsorted(pn.days, first)), {}
    for way, (k, holds, caps) in WAYS.items():
        x = {NOW: []} | {WAIT(c): [] for c in caps}
        for m, (hold, (s, ok), j) in enumerate(itertools.product(holds, scores, STARTS)):
            s = s if fresh is None else fresh(m)
            for n, c in zip(x, (hold, *caps)):
                x[n].append(path(pn, s, can & ok, i0 + j, k, hold, c, index))
        r[way] = {n: U.middle(v) for n, v in x.items()}
    return r


def load(data, span):
    first, until = SPANS[span]; pn = R.Panel(data, until); return first, pn, B.fair(data)(pn), pn.AC[:, pn.spy].astype(float)


def random(pn, q):
    return lambda m: np.random.default_rng([103, q, m]).random((pn.T, len(pn.names)))


def real(data, out, span):
    first, pn, can, m = load(data, span); X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); s = [(x, np.isfinite(x)) for x in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in BACK)]; ok = np.logical_and.reduce([x[1] for x in s])
    return dict(own=every(pn, s, can, first, m), random=every(pn, [(None, ok)] * len(BACK), can, first, m, random(pn, 0)))


def crash(data, span):
    first, pn, can, m = load(data, span); return every(pn, [(None, True)] * len(BACK), can, first, m, random(pn, 1))


def judge(r):
    """登記的標準，每種玩法的每種最長日數各自判斷。"""
    x, two = {}, ("real_old", "real_new")
    for way, (_, _, caps) in WAYS.items():
        for n in map(WAIT, caps):
            a, b = ([r[s]["own"][way][q] for s in two] for q in (n, NOW)); c, d = ([r[f"crash_{s}"][way][q] for s in ("2000", "2008")] for q in (n, NOW))
            checks = {"兩段時間的勝率都高最少 3 點": all(p["net_win"] >= q["net_win"] + .03 for p, q in zip(a, b)), "兩段時間的每年回報都不低多過 1 點": all(p["yearly"] >= q["yearly"] - .01 for p, q in zip(a, b)), "兩段時間的最大跌幅都不深多過 2 點": all(p["drawdown"] >= q["drawdown"] - .02 for p, q in zip(a, b)), "兩次大跌市的最大跌幅都不深多過 3 點": all(p["drawdown"] >= q["drawdown"] - .03 for p, q in zip(c, d))}
            x[f"{way}；{n}"] = dict(checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")
    return x


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "crash", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=list(SPANS)); a = ap.parse_args()
    if a.stage == "judge":
        r = dict(verdict=judge(json.load(open(f"{HERE}/results/win_rate_wait.json"))))
    else:
        r = {f"{a.stage}_{a.span}": real(a.data, a.out, a.span) if a.stage == "real" else crash(a.data, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
