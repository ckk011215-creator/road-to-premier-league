"""第七十五至七十七輪：沽空比例的另外兩種計法、一套「AI 買賣系統」的選股規則、不用每日看市。規則在計算之前寫在 WIN_RATE.md。
用法：python win_easy.py low  --data 資料夾 --out 資料夾                      第七十五輪
      python win_easy.py rise --data 資料夾                                  第七十六輪，只作描述
      python win_easy.py lazy --data 資料夾 --out 資料夾 --span old 或 new      第七十七輪，只作描述
      python win_easy.py luck --data 資料夾 --out 資料夾 --span old 或 new      第七十七輪的補充：純粹運氣的範圍
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_easy.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import win_basket as B, win_flow as F, win_goal as G, win_next as N, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW, MARKET, SIDE = N.OLD, N.NEW, N.NOW, B.MARKET, .0005
FEW, MIXED = NEWER = ("甲：最低 5 日", "乙：五種長度平均"); WINDOWS = (5, 10, 20, 40, 60)                                                                        # 第七十五輪
TEN, ALL = "過去一個月及三個月升得最多的 10 隻", "平均買入全部成分股"; BACK, STEP, LONG = (21, 63), 5, 118; PAPER = ("2026-03-11", "2026-08-28"); SPANS = {"1996-07 至 2026": ("1996-07-01", "2100-01-01"), OLD: (H.FIRST, H.MIDDLE), NEW: N.TWO[NEW]}      # 第七十六輪
LOOK, SIZES, HOLD, GOAL = {"每日檢查": 1, "每 5 日檢查一次": 5, "每 10 日檢查一次": 10, "不檢查，持有滿 60 日": 0}, (2, 3, 5, 10, 20), 60, .03; LIMIT, QUICK, TAKE = "預先放好限價單（現有）", 20, .04      # 第七十七輪


def merge(r):
    p = f"{HERE}/results/win_rate_easy.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 第七十五輪

def lowest(one, n=20, need=15, few=5):
    """過去 n 日之中，每日沽空比例最低的 few 日的平均；最少要有 need 日數據。"""
    r = np.full(one.shape, np.nan)
    for t in range(n - 1, len(one)):
        w = one[t - n + 1:t + 1]; ok = np.isfinite(w).sum(0) >= need
        if ok.any():
            r[t, ok] = np.sort(w[:, ok], axis=0)[:few].mean(0)
    return r


def blend(S, full, windows=WINDOWS):
    """各種長度的沽空比例，各自轉為當日全部成分股之中的名次，再取平均。缺少任何一種就不計。"""
    return np.mean([H.place(H.ratio(S, n, int(np.ceil(.75 * n))), full) for n in windows], axis=0)


def low(p):
    X = {FEW: lowest(F.daily(p.S)), MIXED: blend(p.S, p.b.full)}; r = F.together(p, {NOW: p.short} | X); ok = p.can & np.isfinite(X[FEW]) & np.isfinite(X[MIXED]); only = lambda v: np.where(ok, v, np.nan)
    return r | dict(alike={n: F.alike(only(p.short), only(v), ok.any(1)) for n, v in X.items()}, verdict=F.sharper(r, NEWER))


# ---------------------------------------------------------------- 第七十六輪

def strength(AC, ok, back=BACK):
    """過去 21 日及 63 日回報的名次平均，愈大升得愈多。"""
    r = [np.vstack([np.full((n, AC.shape[1]), np.nan), AC[n:] / AC[:-n] - 1]) for n in back]; ok = ok & np.logical_and.reduce([np.isfinite(x) for x in r]); return np.where(ok, np.mean([H.place(x, ok) for x in r], axis=0), np.nan)


def rotate(pn, score, start, k=10, step=STEP, side=SIDE):
    """由 start 開始，每 step 日：用前一日收市的評分，在開市時換成評分最高的 k 隻（k 是 None 就全部買入），每隻金額相同。收費按實際買賣的金額計算。傳回每日總值（開始時是 1）。"""
    (T, n), cash = pn.AC.shape, 1.; v, q = np.ones(T - start), np.zeros(n)                                                       # q：每隻持有的股數
    for t in range(start, T, step):
        c = np.flatnonzero(np.isfinite(score[t - 1]) & pn.trade[t]); pick = c if k is None else c[np.argsort(-score[t - 1, c], kind="stable")[:k]]; p = np.where(np.isnan(pn.AO[t]), pn.AC[t], pn.AO[t]); have = np.where(q > 0, q * np.nan_to_num(p), 0.); total = cash + have.sum()
        aim = np.zeros(n); aim[pick] = total / max(len(pick), 1); keep = 1 - side * np.abs(aim - have).sum() / total; q = np.zeros(n); q[pick] = aim[pick] * keep / p[pick]; cash = 0. if len(pick) else total * keep; e = min(t + step, T); j = np.flatnonzero(q); v[t - start:e - start] = cash + pn.AC[t:e][:, j] @ q[j]
    return v


def paint(v, m):
    """v、m：做法及指數的每日總值（同一批日子）。只作描述。"""
    drop = lambda x: float((x / np.maximum.accumulate(x) - 1).min()); up = lambda x, n: x[n:] / x[:-n] - 1; r = dict(yearly=float((v[-1] / v[0]) ** (252 / (len(v) - 1)) - 1), drawdown=drop(v), good_month=float((up(v, 20) > 0).mean()), good_year=float((up(v, 252) > 0).mean())); d = up(v, LONG) - up(m, LONG); return r | dict(win_big=float((d >= .2).mean()), lose_big=float((d <= -.2).mean()), beat=float((d > 0).mean()))


def rise(data):
    pn = R.Panel(data); s = strength(pn.AC, pn.ok); m = pn.AC[:, pn.spy]; i0 = int(np.searchsorted(pn.days, SPANS["1996-07 至 2026"][0])); out = {}; put = lambda x, a, b: slice(max(int(np.searchsorted(pn.days, a)) - x, 0), int(np.searchsorted(pn.days, b)) - x)
    with ThreadPoolExecutor(4) as pool:
        every = {(n, j): pool.submit(rotate, pn, s, i0 + j, k) for n, k in ((TEN, 10), (ALL, None)) for j in range(STEP)}
        runs = {n: [(i0 + j, every[n, j].result()) for j in range(STEP)] for n in (TEN, ALL)} | {MARKET: [(i0, m[i0:])]}
    for n, x in runs.items():
        mean = lambda q: {k: float(np.mean([v[k] for v in q])) for k in q[0]}; out[n] = {name: mean([paint(v[put(a, lo, hi)], m[a:][put(a, lo, hi)]) for a, v in x]) for name, (lo, hi) in SPANS.items()}
        for y, (lo, hi) in list(S.CRASH.items())[:2]:
            out[n][f"{y} 年大跌市的最大跌幅"] = float(np.mean([(lambda w: (w / np.maximum.accumulate(w) - 1).min())(v[put(a, lo, hi)]) for a, v in x]))
        ends = [[int(np.searchsorted(pn.days, d)) - a for d in PAPER] for a, _ in x]; out[n]["論文那段日子"] = dict(gain=float(np.mean([v[q] / v[p] - 1 for (p, q), (_, v) in zip(ends, x)])), drawdown=float(np.mean([(lambda w: (w / np.maximum.accumulate(w) - 1).min())(v[p:q + 1]) for (p, q), (_, v) in zip(ends, x)])))
    return out


# ---------------------------------------------------------------- 第七十七輪

def ladder_of(step, goal=GOAL, hold=HOLD):
    """每 step 日收市後才檢查一次的目標；step 是 0 就從不檢查。第 5、10、15……日收市檢查。"""
    d = np.arange(1, hold + 1); return np.where((d % step == 0) if step else False, goal, 9.)


def closing(step, take=TAKE):
    """每 step 日收市後檢查，升夠 take 就在下一個開市賣出。以下一個開市的價錢記入檢查當日，所以下一個開市就可以買另一隻，與整籃的做法一樣。"""
    def ways(pn, t, e, i, p):
        d = np.arange(t, min(e, pn.T) - 1); hit = np.flatnonzero((pn.AC[d, i] / p - 1 >= take) & ((d - t + 1) % step == 0)); return [] if not len(hit) else [(int(d[hit[0]]), float(pn.AC[d[hit[0]] + 1, i] if np.isnan(pn.AO[d[hit[0]] + 1, i]) else pn.AO[d[hit[0]] + 1, i]), 1.)]
    return ways


def lazy(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); keep = ("yearly", "drawdown", "good_year", "net_win", "net", "trades"); cut = lambda x: {k: x[k] for k in keep}
    jobs = {("檢查次數", n): lambda q=q: G.account(pn, s, can, first, goal=ladder_of(q), side=SIDE) for n, q in LOOK.items()} | {("隻數", f"{k} 隻"): lambda k=k: G.account(pn, s, can, first, goal=GOAL, k=k, side=SIDE) for k in SIZES}
    short = lambda **w: Y.look(pn, s, can, None, first, 10, False, hold=QUICK, fee=(SIDE, 0.), **w); jobs |= {("短炒", LIMIT): lambda: short(take=TAKE), ("短炒", "每日檢查"): lambda: short(ways=closing(1)), ("短炒", "每 5 日檢查一次"): lambda: short(ways=closing(5))}
    with ThreadPoolExecutor(3) as pool:
        x = {k: pool.submit(f) for k, f in jobs.items()}; r = {}
        for (a, b), f in x.items():
            r.setdefault(a, {})[b] = cut(f.result())
    return r | {MARKET: Y.index(pn, first)}


def fortune(data, out, span, seeds=60, shifts=6):
    """看過第七十七輪結果之後補充：同一範圍隨便買，不同隻數的一籃，純粹因為運氣，每年回報及最大跌幅可以相差多少。每個隨機組合由 shifts 個相鄰日子開始，取平均。"""
    first, until = H.SPLIT[span]; pn, _, can = B.prepare(data, out, until); r = {}
    with ThreadPoolExecutor(3) as pool:
        for k in SIZES:
            x = list(pool.map(lambda q: G.account(pn, np.random.default_rng(q).random(can.shape), can, first, shifts, goal=GOAL, k=k, side=SIDE), range(seeds))); r[f"{k} 隻"] = {m: [float(np.quantile([v[m] for v in x], z)) for z in (.1, .5, .9)] for m in ("yearly", "drawdown", "net_win", "good_year")}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["low", "rise", "lazy", "luck"]); ap.add_argument("--data", required=True); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args()
    r = {"low": low(N.Pool(a.data, a.out, fix=B.whole))} if a.stage == "low" else {"rise": rise(a.data)} if a.stage == "rise" else {f"{a.stage}_{a.span}": (lazy if a.stage == "lazy" else fortune)(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
