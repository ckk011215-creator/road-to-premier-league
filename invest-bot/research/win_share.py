"""第九十八輪：只投入一部分資金，每次買入時按戶口總值計算金額。規則在計算之前寫在 WIN_RATE.md。
用法：python win_share.py real --data 資料夾 --out 資料夾 --span old、new 或 all            沽空比例最低的股票
      python win_share.py luck --data 資料夾 --out 資料夾 --span 2000、2008 或 long         隨機評分：兩次大跌市，以及 1996-07 至 2026
      python win_share.py judge --data 資料夾 --out 資料夾                                  按登記的標準判斷
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_share.json，只有統計數字。"""
import argparse, fcntl, heapq, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_luck as L, win_rate as R, win_ruler as U, win_safe as S, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, HOLDS, BACK, STARTS = 10, .0005, (55, 60, 65), U.BACK, U.STARTS
SPANS = {"old": H.SPLIT["old"], "new": H.SPLIT["new"], "all": (H.FIRST, H.LAST), "2000": S.CRASH["2000"], "2008": S.CRASH["2008"], "long": ("1996-07-01", H.LAST)}
PARTS, KEPT, TOPPED = (.5, .75, 1.), "開始時留起現金", "每次買入按戶口總值計算"


def merge(r):
    p = f"{HERE}/results/win_rate_share.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def plan(pn, score, can, start, step, k=K, hold=60):
    """買賣次序，與金額無關：第 n 份在 start + n × step 那日開市買入，持有 hold 日後在開市賣出，同一個開市再買排名最前、昨日收市時未持有的一隻。揀股及停牌、除牌的處理與 win_steady.ladder 相同。
    傳回 [(買入日, 賣出日, 份, 公司, 是否除牌)]；賣出日不早於 pn.T 的，代表完結時仍持有。"""
    todo, until, r = [(start + n * step, n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e = t + hold
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone)); heapq.heappush(todo, (e + gone, n))
    return r


def account(pn, deals, start, part=1., k=K, side=SIDE, pooled=True):
    """按買賣次序計算戶口。pooled：全部現金放在一起，每次買入用去總值的 part ÷ k（不多於現金）；否則每份資金各自滾存，1 − part 一直是現金。傳回每日總值（由 start 起，開始時是 1）。"""
    price = lambda d, i: pn.AC[d, i] if np.isnan(pn.AO[d, i]) else pn.AO[d, i]; V = np.full(pn.T - start, 1.); have, cash = {}, {n: part / k for n in range(k)} | {-1: 1 - part}
    line = sorted([(t, n, 1, i, False) for t, e, n, i, gone in deals] + [(e, n, 0, i, gone) for t, e, n, i, gone in deals if e < pn.T])                                                # 同一日按份的次序，每份先賣後買
    for j, (t, n, buy, i, gone) in enumerate(line):
        if not buy:
            q = have.pop(n)[1]; cash[n] = cash.get(n, 0.) + q * (pn.AC[t, i] if gone else price(t, i) * (1 - side))
        else:
            if pooled:
                free = sum(cash.values()); spend = min(free, part / k * (free + sum(q * price(t, x) for x, q in have.values()))); cash = {-1: free - spend}
            else:
                spend, cash[n] = cash[n], 0.
            have[n] = i, spend * (1 - side) / price(t, i)
        z = line[j + 1][0] if j + 1 < len(line) else pn.T
        if z > t:
            V[t - start:z - start] = sum(cash.values()) + (pn.AC[t:z][:, [x for x, _ in have.values()]] @ np.array([q for _, q in have.values()]) if have else 0.)
    return V


def under(v):
    """最長要多少個交易日才返回之前的最高位；完結時仍未返回的，計至完結那日。"""
    top = np.maximum.accumulate(v); k = np.flatnonzero(v >= top); return int(np.diff(np.append(k, len(v))).max())


def every(pn, scores, can, first, index, fresh=None):
    """scores：每個計算日數的評分及可以選的公司。fresh：由第幾個結果得出評分，代替 scores 的評分。由最後一份買入那日起計。傳回 {投入比例: {做法: 全部結果}}。"""
    i0, r = int(np.searchsorted(pn.days, first)), {w: {KEPT: [], TOPPED: []} for w in PARTS}; price = lambda d, i: pn.AC[d, i] if np.isnan(pn.AO[d, i]) else pn.AO[d, i]
    for m, (hold, (s, ok), j) in enumerate(itertools.product(HOLDS, scores, STARTS)):
        step, start = hold // K, i0 + j; deals = plan(pn, s if fresh is None else fresh(m), can & ok, start, step, K, hold); net = np.array([(1 - SIDE) * (pn.AC[e, i] if gone else (1 - SIDE) * price(e, i)) / price(t, i) - 1 for t, e, _, i, gone in deals if e < pn.T]); a = step * (K - 1) - 1
        for w in PARTS:
            for way in (KEPT, TOPPED):
                v = account(pn, deals, start, w, pooled=way == TOPPED)[a:]; v = v / v[0]; r[w][way].append(U.later(v, net, index) | dict(under=under(v)))
    return r


def tidy(r):
    return {f"投入 {w:.0%}": {way: U.middle(x) for way, x in v.items()} for w, v in r.items()}


def load(data, out, span):
    first, until = SPANS[span]; pn = R.Panel(data, until); return first, pn, B.fair(data)(pn), pn.AC[:, pn.spy].astype(float)


def real(data, out, span):
    first, pn, can, m = load(data, out, span); X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); s = [(x, np.isfinite(x)) for x in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in BACK)]; return tidy(every(pn, s, can, first, m))


def luck(data, out, span):
    """每一個結果都用新的一套隨機評分。"""
    first, pn, can, m = load(data, out, span); return tidy(every(pn, [(None, True)] * len(BACK), can, first, m, lambda k: np.random.default_rng([98, k]).random((pn.T, len(pn.names)))))


def judge(r):
    """登記的標準，50% 及 75% 各自判斷。"""
    x = {}
    for w in ("投入 50%", "投入 75%"):
        a, b = (r["real_all"][w][n] for n in (TOPPED, KEPT)); c, d = (r["real_new"][w][n] for n in (TOPPED, KEPT)); checks = {"2009-09 至 2026，最大跌幅淺最少 3 點": a["drawdown"] >= b["drawdown"] + .03, "每年回報 ÷ 最大跌幅，不低於現有": a["yearly"] / -a["drawdown"] >= b["yearly"] / -b["drawdown"], "2018-08 至 2026，最大跌幅不深多過 1 點": c["drawdown"] >= d["drawdown"] - .01}; x[w] = dict(checks={k: bool(v) for k, v in checks.items()}, result="採用" if all(checks.values()) else "不採用")
    return x


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "luck", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=list(SPANS)); a = ap.parse_args()
    if a.stage == "judge":
        r = dict(verdict=judge(json.load(open(f"{HERE}/results/win_rate_share.json"))))
    else:
        r = {f"{a.stage}_{a.span}": dict(real=real, luck=luck)[a.stage](a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
