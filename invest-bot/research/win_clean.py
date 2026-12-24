"""第九十三至九十五輪及第九十七輪：分開兩個成交報告設施、扣除其他因素、量度長期少人沽空、公開 AI 組合與簡單規則比較。規則在計算之前寫在 WIN_RATE.md。
用法：python win_clean.py venue --data 資料夾 --out 資料夾 --filings 資料夾      第九十三輪，先由每日檔案抽出 2018-08 之前兩個設施的數字
      python win_clean.py strip --data 資料夾 --out 資料夾 --filings 資料夾      第九十四輪
      python win_clean.py long  --data 資料夾 --out 資料夾                      第九十五輪
      python win_clean.py arena --data 資料夾 --out 資料夾                      第九十七輪，只作描述
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_clean.json，只有統計數字。"""
import argparse, fcntl, gzip, json, os, warnings
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
import win_basket as B, win_data as D, win_easy as E, win_filings as S, win_filings_test as T, win_flow as F, win_luck as L, win_next as N, win_rate as R, win_short as H, win_sift as W

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW, NEED = N.OLD, N.NEW, N.NOW, W.NEED
MARKS = ("Q", "N"); NASDAQ, NYSE, BOTH = VENUES = ("甲：只用 Nasdaq 設施", "乙：只用 NYSE 設施", "丙：兩者的名次平均")                                                      # 第九十三輪；檔案最後一欄是設施
LIGHT, MORE, TRADE = STRIPS = ("甲：扣除過去 5 日及 20 日回報", "乙：再扣除一年回報、波動及 beta", "丙：再扣除行業平均")                                                    # 第九十四輪
THREE, MEDIAN, SURE = LONGS = ("甲：20 日、60 日及 250 日的名次平均", "乙：過去 60 日每日比例的中位數", "丙：過去 60 日平均加一個標準誤")                                       # 第九十五輪
PAPER, UNTIL, CLAIM, DRAWS, SIZE = ("2025-11-21", "2025-12-05"), "2026-12-18", .63, 10_000, 10; RISE, ALL, APART, BASKET, RANDOM = "買過去一個月及三個月升得最多的 10 隻", "平均買全部成分股", "低沽空版：10 隻分開買，各持有 60 日", "低沽空版：10 隻一籃，升 3% 就全部賣", "隨機揀 10 隻，一直持有"      # 第九十七輪


def merge(r):
    p = f"{HERE}/results/win_rate_clean.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def compare(p, X, can):
    """每種計法與現有做法，用同一批公司及日子比較。"""
    return {n: dict(fifth=W.fifth(W.group(p, 20, can, v)), two=W.two(W.group(p, 60, can, v))) for n, v in ({NOW: p.short} | X).items()} | dict(alike={n: {k: F.alike(np.where(can, p.short, np.nan), np.where(can, v, np.nan), z & can.any(1)) for k, z in N.inside(p.b.days, N.TWO).items() if (z & can.any(1)).any()} for n, v in X.items()})


def judge(r, names):
    """第九十三至九十五輪登記的標準。"""
    best = max(names, key=lambda n: r[n]["fifth"][OLD]["t"]); x, y = r[best], r[NOW]; a, b = x["two"][NEW], y["two"][NEW]
    return N.decide(best, NOW, {"t 值達到 2.5": x["fifth"][NEW]["t"] >= 2.5, "t 值高於現有": x["fifth"][NEW]["t"] > y["fifth"][NEW]["t"], "2 隻、60 日的勝率及每宗平均都高於現有": a["net_win"] > b["net_win"] and a["net"] > b["net"]})


# ---------------------------------------------------------------- 第九十三輪

def split_day(job):
    """一日的檔案，分開兩個設施。傳回（設施, 沽空量或總成交量, 公司）。"""
    path, day, names = job; v, count = {m: {} for m in MARKS}, 0
    for line in gzip.open(path, "rt"):
        q = line.rstrip().split("|")
        if len(q) >= 5 and q[0].isdigit():
            count += 1
            if q[-1] in v:
                x = v[q[-1]].get(q[1], (0., 0.)); v[q[-1]][q[1]] = x[0] + float(q[2]), x[1] + float(q[-2])
    r = np.full((len(MARKS), 2, len(names)), np.nan, np.float32)
    for i, n in enumerate(names) if count > 1000 else ():
        s = next((s for s in S.symbols(n, day) if any(s in x for x in v.values())), None)                                  # 與合併計法用同一個代號
        for m, k in enumerate(MARKS) if s else ():
            r[m, :, i] = v[k].get(s, (np.nan, np.nan))
    return r


def split(days, names, folder, until=S.SHORT_MERGED, workers=2):
    """2018-08 之前的檔案本身已經分開設施；之後的檔案把設施合併，所以留空。"""
    A = np.full((len(MARKS), 2, len(days), len(names)), np.nan, np.float32); d = [str(x) for x in days]; k = [j for j, x in enumerate(d) if S.SHORT_START <= x < until]; names = [str(n) for n in names]
    with ProcessPoolExecutor(workers) as pool:
        for j, r in zip(k, pool.map(split_day, [(f"{folder}/{d[j]}.txt.gz", d[j], names) for j in k], chunksize=50)):
            A[:, :, j] = r
    return A


def venue(p, A):
    """A：兩個設施的沽空量及總成交量。只看 2018-08 之前，先決定是否值得下載之後的檔案。"""
    q, n = (H.ratio(x.astype(float)) for x in A); ok = p.can & np.isfinite(q) & np.isfinite(n); X = {NASDAQ: q, NYSE: n, BOTH: (H.place(q, ok) + H.place(n, ok)) / 2}; part = {OLD: N.TWO[OLD]}
    r = {k: dict(fifth=W.fifth(W.group(p, 20, ok, v), part)) for k, v in ({NOW: p.short} | X).items()}; z = N.inside(p.b.days, part)[OLD]; v = A[:, 1].astype(float); best = max(VENUES, key=lambda k: r[k]["fifth"][OLD]["t"]); t, now = r[best]["fifth"][OLD]["t"], r[NOW]["fifth"][OLD]["t"]
    return r | dict(volume={k: float(np.nansum(x[z]) / np.nansum(v[:, z])) for k, x in zip((NASDAQ, NYSE), v)}, alike=F.alike(np.where(ok, q, np.nan), np.where(ok, n, np.nan), z & ok.any(1)), firms=float(ok[z].sum(1).mean() / p.can[z].sum(1).mean()), verdict=dict(chosen=best, go_on=bool(t > now), result="繼續下載之後的檔案" if t > now else "保留現有做法"))


# ---------------------------------------------------------------- 第九十四輪

def beta(b, n=250, need=200):
    """過去 250 日對標準普爾 500 指數的敏感度，與 win_data.py 的計法相同。"""
    m = b.R.iloc[:, b.spy]; roll = lambda x: x.rolling(n, min_periods=need).mean(); return (roll(b.R.mul(m, axis=0)) - roll(b.R).mul(m.rolling(n).mean(), axis=0)).div(m.rolling(n).var(), axis=0).to_numpy()


def leftover(y, X, can, kind=None):
    """每日在可以選的公司之中，把 y 的名次對 X 每欄的名次做直線回歸，傳回剩下的部分。kind：再減去同一行業的平均。"""
    a, P, r = H.place(y, can), [H.place(x, can) for x in X], np.full(y.shape, np.nan)
    for t in np.flatnonzero(can.sum(1) > NEED):
        i = np.flatnonzero(can[t]); M = np.column_stack([np.ones(len(i)), *(q[t, i] for q in P)]); e = a[t, i] - M @ np.linalg.lstsq(M, a[t, i], rcond=None)[0]
        if kind is not None:
            e -= (np.bincount(kind[i], e) / np.maximum(np.bincount(kind[i]), 1))[kind[i]]
        r[t, i] = e
    return r


def strip(p, kind):
    C = pd.DataFrame(p.b.AC.astype(float)); back = lambda a, b=0: (C.shift(b) / C.shift(a) - 1).to_numpy(); near = [back(5), back(20)]; far = [back(250, 20), p.vol, beta(p.b)]; ok = p.can & np.logical_and.reduce([np.isfinite(x) for x in near + far])
    r = compare(p, {LIGHT: leftover(p.short, near, ok), MORE: leftover(p.short, near + far, ok), TRADE: leftover(p.short, near + far, ok, kind)}, ok); return r | dict(verdict=judge(r, STRIPS))


# ---------------------------------------------------------------- 第九十五輪

def steady(S, can):
    """三種量度長期少人沽空的方法，全部愈低愈好。"""
    x = pd.DataFrame(F.daily(S)); w = x.rolling(60, min_periods=45); X = {n: H.ratio(S, n, int(np.ceil(.75 * n))) for n in (20, 60, 250)}; ok = can & np.logical_and.reduce([np.isfinite(v) for v in X.values()])
    return ok, {THREE: np.mean([H.place(v, ok) for v in X.values()], axis=0), MEDIAN: w.median().to_numpy(), SURE: (w.mean() + w.std() / np.sqrt(w.count())).to_numpy()}


def long(p):
    ok, X = steady(p.S, p.can); r = compare(p, X, ok); return r | dict(verdict=judge(r, LONGS))


# ---------------------------------------------------------------- 第九十七輪

def held(pn, t, names):
    """t 日開市買入，一直持有至最後一日收市，每間公司的回報。"""
    p = np.where(np.isnan(pn.AO[t, names]), pn.AC[t, names], pn.AO[t, names]); return pn.AC[-1, names] / p - 1


def arena(pn, s, can, draws=DRAWS, size=SIZE):
    """每個開始日各計一次。s、can：低沽空版的評分及可以選的公司。低沽空版分開買的一種，在開始日之前已經陸續買入，由最後一份買入之前的收市價起計。"""
    up = E.strength(pn.AC, pn.ok); start = [int(t) for t in np.flatnonzero((pn.days >= PAPER[0]) & (pn.days <= PAPER[1]))]; fall = lambda v: float((np.r_[1., v] / np.maximum.accumulate(np.r_[1., v]) - 1).min()); r = {n: [] for n in (RISE, ALL, APART, BASKET, B.MARKET)}; luck = []
    for j, t in enumerate(start):
        way = {RISE: E.rotate(pn, up, t, size), ALL: E.rotate(pn, up, t, None), APART: L.path(pn, s, can, t - 54, L.PAIR, dict(k=10, hold=60))[0], BASKET: L.path(pn, s, can, t, L.TEN, dict(goal=.03, k=10, hold=60))[0], B.MARKET: pn.AC[t - 1:, pn.spy] / pn.AC[t - 1, pn.spy]}
        for n, v in way.items():
            r[n].append((float(v[-1] - 1), fall(v)))
        i = np.flatnonzero(pn.ok[t - 1] & pn.trade[t]); i = i[i != pn.spy]; g = held(pn, t, i); rng = np.random.default_rng([97, j]); luck.append(np.array([g[rng.choice(len(i), size, replace=False)].mean() for _ in range(draws)]))
    g = np.concatenate(luck); out = {n: dict(gain=float(np.mean([x[0] for x in v])), low=float(min(x[0] for x in v)), high=float(max(x[0] for x in v)), drawdown=float(np.mean([x[1] for x in v])), win_claim=float(np.mean([x[0] >= CLAIM for x in v]))) for n, v in r.items()}
    return out | {RANDOM: {f"{a:g}": float(np.quantile(g, a / 100)) for a in (5, 50, 95)} | dict(best=float(g.max()), win_claim=float((g >= CLAIM).mean()), draws=len(g)), "開始日": [str(pn.days[t]) for t in start], "完結日": str(pn.days[-1]), "多人參賽時第一名的中位數": {str(k): float(np.quantile(g, .5 ** (1 / k))) for k in (8, 20, 100)}}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["venue", "strip", "long", "arena"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--filings"); a = ap.parse_args()
    if a.stage == "arena":
        r = arena(*B.prepare(a.data, a.out, UNTIL))
    else:
        p = N.Pool(a.data, a.out, holds=(20, 60), fix=B.whole); r = venue(p, split(p.b.days, p.b.names, f"{a.filings}/short")) if a.stage == "venue" else long(p) if a.stage == "long" else strip(p, T.industry(T.Panel(a.data, a.filings)))
    merge({a.stage: r}); print(json.dumps(r, ensure_ascii=False, indent=1))
