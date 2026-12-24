"""短線勝率研究的描述部分：逐項資料有沒有用、持有多久、止賺止蝕、每一步改動及資金大小怎樣影響勝率。規則見 WIN_RATE.md。

用法：python win_lessons.py --data win_data 的輸出 [--preds win_model walk 的輸出] [--first 2003 --split 2013 --last 2020] --out 檔案.json
"""
import argparse, json
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
from numba import njit
import win_data as D, win_exam as X, win_rate as R
from win_news import newey

COST = {f"ibkr{k}": R.round_trip(k, *R.costs()["ibkr"]) for k in (1, 2, 3, 5)} | {"free": 2 * R.FREE}


def single(a):
    """每日買入該項資料排名最高（side 1）或最低（side -1）的五分之一，與當日有這項資料的全部成分股比較。"""
    path, name, first, split, last = a; z = np.load(f"{path}/rows.npz"); t, days = z["t"], np.load(f"{path}/base.npz")["days"]; T = len(days); q = np.load(f"{path}/r_{name}.npy"); at = lambda y: int(np.searchsorted(days, f"{y}-01-01")); lo, mid, hi = at(first), at(split), at(last + 1); out = []
    for h in D.HOLDS:
        y = np.load(f"{path}/y{h}.npy"); g = np.isfinite(q) & np.isfinite(y) & (t >= lo) & (t <= hi - 2 - h); tg, qg, yg = t[g], q[g], y[g]; w = (yg > 0).astype(float); n = np.maximum(np.bincount(tg, minlength=T), 1); av, aw = np.bincount(tg, yg, T) / n, np.bincount(tg, w, T) / n; enough = n > 50
        for side, s in ((1, qg > .8), (-1, qg <= .2)):
            c = np.maximum(np.bincount(tg[s], minlength=T), 1); d = np.where(enough, np.bincount(tg[s], yg[s], T) / c - av, np.nan); e = np.where(enough, np.bincount(tg[s], w[s], T) / c - aw, np.nan); m, tv = newey(d[lo:hi], h)
            out.append(dict(name=name, hold=h, side=side, dev=float(np.nanmean(d[lo:mid])), val=float(np.nanmean(d[mid:hi])), t=tv, dev_win=float(np.nanmean(e[lo:mid])), val_win=float(np.nanmean(e[mid:hi]))))
    return out


@njit(cache=True)
def leave(t, i, AO, AH, AL, AC, trade, hold, tp, sl):
    """同一批買入，只改變出場方法。t+1 日開市買入，最長持有 hold 日；日內碰到止賺或止蝕價就賣出（同日兩邊都到，當作先止蝕）。"""
    out = np.full(len(t), np.nan); length = np.zeros(len(t))
    for n in range(len(t)):
        a, j = t[n] + 1, i[n]
        if a + hold >= AC.shape[0] or not trade[a, j]:
            continue
        p = AO[a, j] if not np.isnan(AO[a, j]) else AC[a, j]; x = np.nan; close = AC[a, j]; length[n] = hold
        for d in range(a, a + hold):
            if not trade[d, j]:
                x = close / p - 1; length[n] = d - a; break
            o = p if d == a or np.isnan(AO[d, j]) else AO[d, j]; close = AC[d, j]
            if sl > 0 and AL[d, j] <= p * (1 - sl):
                x = min(o, p * (1 - sl)) / p - 1
            elif tp > 0 and AH[d, j] >= p * (1 + tp):
                x = max(o, p * (1 + tp)) / p - 1
            if not np.isnan(x):
                length[n] = d - a + 1; break
        e = a + hold; out[n] = x if not np.isnan(x) else (AO[e, j] if trade[e, j] and not np.isnan(AO[e, j]) else close) / p - 1
    return out, length


def exits(path, first, last, n=400_000):
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); days = z["days"]; a, b = np.searchsorted(days, f"{first}-01-01"), np.searchsorted(days, f"{last + 1}-01-01") - 23; k = np.flatnonzero((r["t"] >= a) & (r["t"] < b) & r["full"]); k = np.sort(np.random.default_rng(5).choice(k, min(n, len(k)), replace=False)); P = [z[x].astype(np.float64) for x in ("AO", "AH", "AL", "AC")]; res = []
    for tp, sl in ((0, 0), (.02, 0), (.03, 0), (.05, 0), (.10, 0), (0, .03), (0, .05), (0, .10), (.03, .10), (.03, .03), (.05, .05), (.10, .05), (.15, .05)):
        x, d = leave(r["t"][k], r["i"][k], *P, z["trade"], 20, float(tp), float(sl)); g = np.isfinite(x); x = x[g]
        res.append(dict(take=tp, stop=sl, win=float((x > 0).mean()), mean=float(x.mean()), gain=float(x[x > 0].mean()), loss=float(x[x <= 0].mean()), days=float(d[g].mean()), net_win=float((x > COST["ibkr2"]).mean()), net=float(x.mean() - COST["ibkr2"])))
    return dict(trades=int(g.sum()), rows=res)


def holding(path, first, last):
    """隨便買一隻成分股，持有不同日數的勝率。包括之後消失的公司，所以全部用收市價。"""
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); C = z["AC"].astype(float); days = z["days"]; a, b = np.searchsorted(days, f"{first}-01-01"), np.searchsorted(days, f"{last + 1}-01-01"); out = []
    for h in (1, 5, 10, 20, 60, 120, 250):
        m = (r["t"] >= a) & (r["t"] + h < b); v = C[r["t"][m] + h, r["i"][m]] / C[r["t"][m], r["i"][m]] - 1; v = v[np.isfinite(v)]; s = C[a + h:b, -1] / C[a:b - h, -1] - 1; out.append(dict(days=h, mean=float(v.mean()), win=float((v > 0).mean()), index_win=float((s > 0).mean()), net_win={k: float((v > c).mean()) for k, c in COST.items()}))
    return out


def steps(d, final):
    """由現有模型開始，每次只改一樣，直到主版本。隨機揀的一步取 20 次平均。"""
    v = final["versions"][final["main"]]; new = np.where(d.high & (d.rise > 0), d.rise, np.nan); calm = d.calm <= X.POOLS[v["pool"]]; avg = lambda x: {p: {m: float(np.mean([q[p][m] for q in x])) for m in x[0][p]} for p in x[0]}
    return {"現有模型：買創新高的 5 隻，持有 15 日": d.current(), "不理大市升跌，隨時可以買": d.test(new, k=5, hold=15), "由 5 隻減到 2 隻，慳手續費": d.test(new, k=2, hold=15), "持有 20 日": d.test(new), "改為在較平穩的一半之中隨機揀": avg([d.test(np.where(calm, np.random.default_rng(s).random(len(calm)), np.nan)) for s in range(20)]), "由 AI 揀": d.test(np.where(calm, d.vote(X.SETS[v["members"]]), np.nan))}


def money(d, final):
    """主版本在不同本金、注數及收費之下的成績。"""
    v = final["versions"][final["main"]]; p = np.where(d.calm <= X.POOLS[v["pool"]], d.vote(X.SETS[v["members"]]), np.nan); return [dict(capital=c, k=k, **d.test(p, k=k, pct=R.SLIP + R.FX_FEE, capital=c * R.FX)) for c in (160, 500, 1000, 5000) for k in (1, 2, 3, 5)] + [dict(capital=0, k=k, **d.test(p, k=k, pct=R.FREE, capital=0.0)) for k in (1, 2, 3, 5)]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--preds"); ap.add_argument("--first", type=int, default=2003); ap.add_argument("--split", type=int, default=2013); ap.add_argument("--last", type=int, default=2020); ap.add_argument("--out", required=True); a = ap.parse_args()
    with ProcessPoolExecutor(3) as ex:
        s = [x for y in ex.map(single, [(a.data, f, a.first, a.split, a.last) for f in D.FEATURES]) for x in y]
    r = dict(span=[a.first, a.split, a.last], cost=COST, single=s, exits=exits(a.data, a.split, a.last), holding=holding(a.data, a.first, a.last))
    if a.preds:
        final = json.load(open(f"{X.HERE}/results/win_rate_final.json")); d = X.Desk(a.data, a.preds, a.last, dict(dev=(a.first, a.split - 1), val=(a.split, a.last))); r["steps"], r["money"] = steps(d, final), money(d, final)
        for n, x in r["steps"].items():
            X.show(n, x)
        for x in r["money"]:
            X.show(f"£{x['capital']} {x['k']} 注" if x["capital"] else f"免佣 {x['k']} 注", x)
    json.dump(r, open(a.out, "w"), ensure_ascii=False, indent=1)
    p = pd.DataFrame(s); p = p[p.hold == 20]; p = p.loc[p.groupby("name").dev.idxmax()].sort_values("t", ascending=False); print((p.set_index("name")[["side", "dev", "val", "t", "dev_win", "val_win"]] * [1, 100, 100, 1, 100, 100]).round(2).to_string())
    print(pd.DataFrame(r["exits"]["rows"]).round(4).to_string(index=False)); print(pd.DataFrame(r["holding"]).drop(columns="net_win").round(3).to_string(index=False))
