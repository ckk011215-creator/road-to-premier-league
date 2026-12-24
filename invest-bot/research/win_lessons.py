"""短線勝率研究的描述部分：逐項資料有沒有用、持有多久、止賺止蝕、每一步改動、資金大小，以及「見過答案」怎樣影響勝率。規則見 WIN_RATE.md。

2021 年之後的數字是最後考試之後才計算，只作解釋，不可以當作新的證據。
用法：python win_lessons.py --data win_data 的輸出 --preds win_model walk 的輸出（2003 至 2026 年）
"""
import argparse, json
from concurrent.futures import ProcessPoolExecutor
from statistics import NormalDist
import numpy as np, pandas as pd
from numba import njit
import forward_win as F, win_data as D, win_exam as X, win_rate as R
from win_news import newey

SPANS = {"2003 至 2012": (2003, 2012), "2013 至 2020": (2013, 2020), "2021 至 2026": (2021, 2026)}
COST = {f"ibkr{k}": R.round_trip(k, *R.costs()["ibkr"]) for k in (1, 2, 3, 5)} | {"free": 2 * R.FREE}; KIND = {f: g for g, x in D.GROUPS.items() for f in x.split()}
avg = lambda x: {p: {m: float(np.mean([q[p][m] for q in x])) for m in x[0][p]} for p in x[0]}


def edge(days, year):
    return int(np.searchsorted(days, f"{year}-01-01"))


def compare(p, y, t, days, h, pick):
    """每日買入 pick 選出的一批，與當日全部成分股比較。傳回每段 [平均回報差, t 值, 勝率差] 及全部日子合計的 t 值。"""
    T = len(days); g = np.isfinite(p) & np.isfinite(y); t, y, s = t[g], y[g], pick(p[g]); w = (y > 0).astype(float); n = np.bincount(t, minlength=T); c = np.bincount(t[s], minlength=T); f = lambda v: np.where((n > 50) & (c > 0), np.bincount(t[s], v[s], T) / np.maximum(c, 1) - np.bincount(t, v, T) / np.maximum(n, 1), np.nan); d, e = f(y), f(w); out = {}
    for name, (a, b) in SPANS.items():
        i, j = edge(days, a), edge(days, b + 1); m, tv = newey(d[i:j], h); out[name] = [m, tv, float(np.nanmean(e[i:j]))]
    return dict(spans=out, t=newey(d[edge(days, SPANS["2003 至 2012"][0]):], h)[1])


def single(a):
    """單項資料：買入排名最高（side 1）或最低（side -1）的五分之一。"""
    path, name = a; t, days = np.load(f"{path}/rows.npz")["t"], np.load(f"{path}/base.npz")["days"]; q = np.load(f"{path}/r_{name}.npy"); return [dict(name=name, kind=KIND[name], hold=h, side=s, **compare(q, np.load(f"{path}/y{h}.npy"), t, days, h, (lambda v: v > .8) if s > 0 else (lambda v: v <= .2))) for h in D.HOLDS for s in (1, -1)]


def link(d, p, h):
    """AI 評分與之後 h 日回報的名次相關（每日計一次，再平均）。0 代表沒有預測能力。"""
    y = np.asarray(d.tb.y[h]); g = np.isfinite(p) & np.isfinite(y) & d.tb.full; f = pd.DataFrame(dict(t=d.tb.t[g], a=p[g], b=y[g])); r = f.groupby("t").rank(); r -= r.groupby(f.t).transform("mean"); s = lambda v: v.groupby(f.t).sum(); c = s(r.a * r.b) / np.sqrt(s(r.a ** 2) * s(r.b ** 2)); x = np.full(len(d.tb.days), np.nan); x[c.index] = c; out = {}
    for n, (a, b) in SPANS.items():
        v = x[edge(d.tb.days, a):edge(d.tb.days, b + 1)]; m, t = newey(v, h); out[n] = dict(mean=m, t=t, daily=float(np.nanstd(v)))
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


def exits(path, n=400_000):
    """每段隨機買入 n 宗，比較不同的止賺及止蝕。"""
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); days, P, out = z["days"], [z[x].astype(np.float64) for x in ("AO", "AH", "AL", "AC")], {}
    for name, (a, b) in SPANS.items():
        k = np.flatnonzero((r["t"] >= edge(days, a)) & (r["t"] < edge(days, b + 1) - 23) & r["full"]); k = np.sort(np.random.default_rng(5).choice(k, min(n, len(k)), replace=False)); out[name] = []
        for tp, sl in ((0, 0), (.02, 0), (.03, 0), (.05, 0), (.10, 0), (0, .03), (0, .05), (0, .10), (.03, .10), (.03, .03), (.05, .05), (.10, .05), (.15, .05)):
            x, d = leave(r["t"][k], r["i"][k], *P, z["trade"], 20, float(tp), float(sl)); g = np.isfinite(x); x = x[g]; c = COST["ibkr2"]; out[name].append(dict(take=tp, stop=sl, trades=len(x), days=float(d[g].mean()), win=float((x > 0).mean()), gross=float(x.mean()), gain=float(x[x > 0].mean()), loss=float(x[x <= 0].mean()), net_win=float((x > c).mean()), net=float(x.mean() - c)))
    return out


def bait(path, n=300_000):
    """隨便抽股票，都可以做到九成幾勝率：賺少少就走，蝕了就一直持有。"""
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); days, P, out = z["days"], [z[x].astype(np.float64) for x in ("AO", "AH", "AL", "AC")], {}
    for name, (a, b) in {"2013 至 2020": (2013, 2020), "2021 至 2025": (2021, 2025)}.items():
        k = np.flatnonzero((r["t"] >= edge(days, a)) & (r["t"] < min(edge(days, b + 1), len(days) - 253)) & r["full"]); k = np.sort(np.random.default_rng(5).choice(k, n, replace=False)); out[name] = []
        for tp in (0, .01, .02, .05):
            for hold in (20, 60, 250):
                x, d = leave(r["t"][k], r["i"][k], *P, z["trade"], hold, float(tp), 0.); g = np.isfinite(x); x = x[g]; c = COST["ibkr2"]; out[name].append(dict(take=tp, longest=hold, days=float(d[g].mean()), win=float((x > 0).mean()), gross=float(x.mean()), loss=float(x[x <= 0].mean()), net_win=float((x > c).mean()), net=float(x.mean() - c)))
    return out


def needed(true, per_year=25):
    """要多少宗交易，才有八成機會分辨到勝率 true 與 50%（單邊檢定，5% 誤判）。"""
    z = NormalDist().inv_cdf; n = ((z(.95) * .5 + z(.8) * (true * (1 - true)) ** .5) / (true - .5)) ** 2; return dict(win=true, trades=round(n), years=n / per_year)


def holding(path):
    """隨便買一隻成分股，持有不同日數的勝率。包括之後消失的公司，所以全部用收市價。"""
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); C = z["AC"].astype(float); days, out = z["days"], {}
    for name, (a, b) in SPANS.items():
        i, j, out[name] = edge(days, a), edge(days, b + 1), []
        for h in (1, 5, 10, 20, 60, 120, 250):
            m = (r["t"] >= i) & (r["t"] + h < j); v = C[r["t"][m] + h, r["i"][m]] / C[r["t"][m], r["i"][m]] - 1; v = v[np.isfinite(v)]; s = C[i + h:j, -1] / C[i:j - h, -1] - 1; out[name].append(dict(days=h, mean=float(v.mean()), win=float((v > 0).mean()), index_win=float((s > 0).mean()), net_win={k: float((v > c).mean()) for k, c in COST.items()}))
    return out


def steps(d, v, p):
    """由現有模型開始，每次只改一樣，直到主版本。隨機揀的一步取 20 次平均。"""
    new, calm = np.where(d.high & (d.rise > 0), d.rise, np.nan), d.calm <= X.POOLS[v["pool"]]
    return {"現有模型：買創新高的 5 隻，持有 15 日": d.current(), "不理大市升跌，隨時可以買": d.test(new, k=5, hold=15), "由 5 隻減到 2 隻，慳手續費": d.test(new, k=2, hold=15), "持有 20 日": d.test(new), "改為在較平穩的一半之中隨機揀": avg([d.test(np.where(calm, np.random.default_rng(s).random(len(calm)), np.nan)) for s in range(20)]), "由 AI 揀": d.test(p), "對照：全部成分股隨機揀 2 隻，持有 20 日": d.chance()}


def money(d, p):
    """主版本在不同本金、注數及收費之下的成績。本金 0 代表免佣券商。"""
    return [dict(capital=c, k=k, **d.test(p, k=k, pct=R.SLIP + R.FX_FEE, capital=c * R.FX)) for c in (160, 500, 1000, 5000) for k in (1, 2, 3, 5)] + [dict(capital=0, k=k, **d.test(p, k=k, pct=R.FREE, capital=0.0)) for k in (1, 2, 3, 5)]


def peeked(path, preds, v):
    """同一段時間、同一套規則、同一種收費，只差模型訓練時有沒有見過答案。已凍結的模型用 2019 年之後的數據訓練，所以等於見過答案。"""
    tb = X.M.Table(path); k = tb.rows(np.flatnonzero(tb.year >= 2021)); seen = np.full(len(tb.t), np.nan); seen[k] = F.predict(tb, k); pn = R.Panel(path); can = pn.full & (pn.grid(np.load(f"{path}/r_vol60.npy").astype(float)) <= X.POOLS[v["pool"]]); unseen = X.M.vote(tb, [np.load(f"{preds}/{m}.npy") for m in X.SETS[v["members"]]])
    return {n: R.play(pn, R.Version(pn.grid(-p), can, v["k"], v["hold"], pn.always), X.EXAM, R.costs()["ibkr"]) for n, p in (("沒有見過答案", unseen), ("見過答案", seen))}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--preds", required=True); a = ap.parse_args(); final = json.load(open(f"{X.HERE}/results/win_rate_final.json")); v = final["versions"][final["main"]]
    with ProcessPoolExecutor(3) as ex:
        s = [x for y in ex.map(single, [(a.data, f) for f in D.FEATURES]) for x in y]
    d = X.Desk(a.data, a.preds, 2026, SPANS); score = d.vote(X.SETS[v["members"]]); p = np.where(d.calm <= X.POOLS[v["pool"]], score, np.nan)
    r = dict(cost=COST, single=s, link={h: link(d, score, h) for h in (5, 10, 20)}, exits=exits(a.data), bait=bait(a.data), needed=[needed(x) for x in (.52, .55, .6)], holding=holding(a.data), steps=steps(d, v, p), money=money(d, p), peeked=peeked(a.data, a.preds, v)); json.dump(r, open(f"{X.HERE}/results/win_rate_lessons.json", "w"), ensure_ascii=False, indent=1)
    n = list(SPANS); q = pd.DataFrame([dict(name=x["name"], kind=x["kind"], side=x["side"], **{k: 100 * u[0] for k, u in x["spans"].items()}, **{f"勝率{k[:4]}": 100 * u[2] for k, u in x["spans"].items()}, t=x["t"]) for x in s if x["hold"] == 20]); q = q.loc[q.groupby("name")[n[0]].idxmax()].sort_values("t", ascending=False); print(q.round(2).to_string(index=False))
    print(pd.DataFrame({h: {k: f"{u['mean']:+.4f} (t {u['t']:.1f})" for k, u in x.items()} for h, x in r["link"].items()}).T.to_string())
    for k in n:
        print(k); print(pd.DataFrame(r["exits"][k]).round(4).to_string(index=False)); print(pd.DataFrame(r["holding"][k]).drop(columns="net_win").round(3).to_string(index=False))
    for k, x in r["bait"].items():
        print(k); print(pd.DataFrame(x).round(4).to_string(index=False))
    print(r["needed"]); show = lambda t, x: print(f"{t:28s}", " | ".join(f"毛勝 {100 * x[k]['gross_win']:.1f} 淨勝 {100 * x[k]['net_win']:.1f} 淨 {100 * x[k]['net']:+.2f}%" for k in n))
    [show(t, x) for t, x in r["steps"].items()]; [show(f"£{x['capital']} {x['k']} 注" if x["capital"] else f"免佣 {x['k']} 注", x) for x in r["money"]]
    for t, x in r["peeked"].items():
        print(t, {k: round(100 * x[k], 1) for k in ("total", "yearly", "drawdown", "gross_win", "net_win", "net")}, round(x["trades"]))
