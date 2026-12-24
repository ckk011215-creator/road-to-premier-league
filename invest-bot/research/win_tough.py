"""第一百零九輪：「賺 3% 就賣；第 60 日起，不蝕就賣，最長 120 日」的逆境測試。只作描述，規則在計算之前寫在 WIN_RATE.md。
用法：python win_tough.py cost   --data 資料夾 --out 資料夾 --span old、new 或 long     每邊收費 0.05% 至 0.42%
      python win_tough.py shape  --data 資料夾 --out 資料夾 --span old 或 new          目標、最長日數、每隔幾日看一次
      python win_tough.py worst  --data 資料夾 --out 資料夾 --span old、new 或 long     最差的買賣、連贏連輸、最久未返回高位
      python win_tough.py years  --data 資料夾 --out 資料夾                            逐個曆年的回報
      python win_tough.py part   --data 資料夾 --out 資料夾 --span new、all、2000、2008 或 long    只投入 50% 或 75%
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_tough.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np
import win_map as M, win_ruler as U, win_share as P, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); BASE, PICK, FAST = M.LONG, M.MIDDLE["甲"], M.MIDDLE["乙"]; SIDES = (.0005, .001, .002, .0042); K = M.K


def merge(r):
    p = f"{HERE}/results/win_rate_tough.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def settings(pn, data_scores, can, first, random=None):
    """逐個設定傳回（期滿日的第幾種, 評分, 可以選的公司, 開始日）。與 win_map.every 的次序相同。"""
    i0 = int(np.searchsorted(pn.days, first))
    for m, (h, (s, ok), j) in enumerate(itertools.product(range(3), data_scores, U.STARTS)):
        yield h, s if random is None else random(m), can & ok, i0 + j


def days(rule, h):
    g, hold, cap = rule; d = M.HOLDS[hold][h]; return g, d, d if cap == hold else cap


def load(data, out, span):
    first, pn, can, m = W.load(data, span); own = span in ("old", "new", "all"); return pn, can, first, m, M.scores(pn, out) if own else [(None, True)] * 3, None if own else M.random(pn, 4)


def cost(data, out, span):
    """目標及「不蝕」都是扣除同一收費之後計算，所以收費愈高，愈遲才賣。"""
    pn, can, first, m, scores, random = load(data, out, span); r = {f"每邊 {c:.2%}": {M.name(q): [] for q in (BASE, PICK, FAST)} for c in SIDES}
    for h, s, ok, i in settings(pn, scores, can, first, random):
        for c, q in itertools.product(SIDES, (BASE, PICK, FAST)):
            g, d, cap = days(q, h); r[f"每邊 {c:.2%}"][M.name(q)].append(M.tell(pn, M.plan(pn, s, ok, i, g, d, cap, side=c), i, d, cap, m, side=c))
    return {c: {n: U.middle(v) for n, v in x.items()} for c, x in r.items()}


def shape(data, out, span):
    """只改一項，其餘照舊。"""
    pn, can, first, m, scores, random = load(data, out, span); ways = {"原定": (PICK, 1)} | {f"目標改為 {g:.0%}": ((g, 60, 120), 1) for g in (.01, .02, .04, .05)} | {f"最長改為 {c} 日": ((.03, 60, c), 1) for c in (90, 150, 180)} | {"第 40 日起不蝕就賣": ((.03, 40, 120), 1)} | {f"每 {n} 日才看一次": (PICK, n) for n in (5, 10)}; r = {n: [] for n in ways}
    for h, s, ok, i in settings(pn, scores, can, first, random):
        for n, ((g, hold, cap), gap) in ways.items():
            d = M.HOLDS[60][h] - (60 - hold); r[n].append(M.tell(pn, M.plan(pn, s, ok, i, g, d, cap, gap=gap), i, d, cap, m))
    return {n: U.middle(v) for n, v in r.items()}


def run(x):
    """最長連續多少次。"""
    best = now = 0
    for q in x:
        now = now + 1 if q else 0; best = max(best, now)
    return best


def worst(data, out, span):
    """全部設定的買賣放在一起看最差的；連贏連輸按賣出日的次序計，取各設定的中位數。"""
    pn, can, first, m, scores, random = load(data, out, span); r = {}
    for q in (BASE, PICK, FAST):
        net, wins, loses, under, year = [], [], [], [], []
        for h, s, ok, i in settings(pn, scores, can, first, random):
            g, d, cap = days(q, h); deals = M.plan(pn, s, ok, i, g, d, cap); done = sorted((x for x in deals if x[1] < pn.T), key=lambda x: (x[1], x[2])); x = np.array([(1 - M.SIDE) * (pn.AC[e, k] if gone else (1 - M.SIDE) * W.price(pn, e, k)) / W.price(pn, t, k) - 1 for t, e, _, k, gone in done]); net.append(x); wins.append(run(x > 0)); loses.append(run(x <= 0)); a = d // K * (K - 1) - 1; v = P.account(pn, deals, i, 1., K, M.SIDE, pooled=False)[a:]; under.append(P.under(v)); year.append(float((v[252:] / v[:-252] - 1).min()))
        z = np.concatenate(net); r[M.name(q)] = dict(count=len(z), half=float(np.median(z)), one_in_20=float(np.quantile(z, .05)), one_in_100=float(np.quantile(z, .01)), worst=float(z.min()), more_than_20=float((z < -.2).mean()), more_than_30=float((z < -.3).mean()), wins=float(np.median(wins)), loses=float(np.median(loses)), under=float(np.median(under)), worst_year=float(np.median(year)))
    return r


def years(data, out):
    """逐個曆年的回報：108 個設定的中位數，以及標準普爾 500 指數（連股息）。首尾不足一年的不計。"""
    pn, can, first, m, scores, random = load(data, out, "all"); D = pn.days.astype("datetime64[Y]").astype(int) + 1970; last = {y: int(np.flatnonzero(D == y)[-1]) for y in range(2009, 2027) if (D == y).any()}; r = {M.name(q): {y: [] for y in range(2010, 2027)} for q in (BASE, PICK, FAST)}
    for h, s, ok, i in settings(pn, scores, can, first, random):
        for q in (BASE, PICK, FAST):
            g, d, cap = days(q, h); v = P.account(pn, M.plan(pn, s, ok, i, g, d, cap), i, 1., K, M.SIDE, pooled=False); a = i + d // K * (K - 1)
            for y in range(2010, 2027):
                if last[y - 1] >= a:
                    r[M.name(q)][y].append(v[last[y] - i] / v[last[y - 1] - i] - 1)
    return {n: {str(y): dict(middle=float(np.median(v)), low=float(np.quantile(v, .1)), high=float(np.quantile(v, .9))) for y, v in x.items() if v} for n, x in r.items()} | {"標準普爾 500（連股息）": {str(y): dict(middle=float(m[last[y]] / m[last[y - 1]] - 1)) for y in range(2010, 2027)}}


def part(data, out, span):
    """與第一百零六輪相同的做法及評分，只計「第 60 日賣」及這一輪的賣法。"""
    return M.safe(data, out, span, [BASE, PICK])


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["cost", "shape", "worst", "years", "part"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=list(M.SPANS)); a = ap.parse_args()
    r = {"years": years(a.data, a.out)} if a.stage == "years" else {f"{a.stage}_{a.span}": dict(cost=cost, shape=shape, worst=worst, part=part)[a.stage](a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
