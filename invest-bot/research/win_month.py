"""補充測試：月底買入、月初賣出的規律。規則、判斷標準及預期見 WIN_RATE.md「補充測試」。

用法：python win_month.py --data win_data 的輸出 [--until 2020-12-31]      不寫 until 就用全部數據
"""
import argparse, json, os
import numpy as np, pandas as pd
import win_data as D, win_rate as R

HERE = os.path.dirname(os.path.abspath(__file__)); ENTER, HOLD = 4, 8                       # 每月倒數第 4 個交易日開市買入，持有 8 個交易日
SPANS = ((1996, 2002), (2003, 2007), (2008, 2012), (2013, 2016), (2017, 2020), (2021, 2026))


def countdown(days):
    """每一日是當月倒數第幾個交易日。最後一個月份未完結，所以不計（記為 99）。"""
    d = pd.DatetimeIndex(days); m = pd.Series(d.year * 12 + d.month); n = (m.groupby(m).transform("size") - m.groupby(m).cumcount()); return n.where(m != m.iloc[-1], 99).to_numpy()


def gap(b):
    """任何一日開市買入全部成分股、持有 HOLD 日的平均回報；月底那一次再減去前後十日的平均，就是月底的額外好處。"""
    P, T = np.where(np.isfinite(b.AO), b.AO, b.AC).astype(float), len(b.days); a, w = np.full(T, np.nan), np.full(T, np.nan)
    for t in range(300, T - HOLD):
        q = b.ok[t - 1] & b.trade[t]; v = P[t + HOLD, q] / P[t, q] - 1; v = v[np.isfinite(v)]; a[t], w[t] = v.mean(), (v > 0).mean()
    e = np.array([t for t in np.flatnonzero(countdown(b.days) == ENTER) if np.isfinite(a[t])]); extra = np.array([a[t] - np.nanmean(a[max(0, t - 10):t + 11]) for t in e]); year = np.array([int(x[:4]) for x in b.days]); f = lambda x: dict(extra=float(x.mean()), t=float(x.mean() / x.std() * np.sqrt(len(x)))); out = {"全部": dict(months=len(e), **f(extra))}
    for lo, hi in SPANS:
        k, g = (year[e] >= lo) & (year[e] <= hi), (year >= lo) & (year <= hi)
        if k.any():
            out[f"{lo} 至 {hi}"] = dict(months=int(k.sum()), month_end=float(a[e][k].mean()), month_end_win=float(w[e][k].mean()), anytime=float(np.nanmean(a[g])), anytime_win=float(np.nanmean(w[g])), **f(extra[k]))
    return out


def accounts(pn, path, first, times=200):
    """戶口模擬：月底版與「隨時買、持有 20 日」，都在較平穩的一半之中隨機抽。"""
    calm = pn.full & (pn.grid(np.load(f"{path}/r_vol60.npy").astype(float)) <= .5); eve = countdown(pn.days) == ENTER + 1; C = R.costs(); out = {}
    for k, home in ((2, "ibkr"), (5, "free")):
        for n, gate, hold in (("月底版", eve, HOLD), ("隨時買，持有 20 日", pn.always, 20)):
            x = R.chance(pn, R.Version(None, None, k, hold, gate), calm, first, C[home], times); out[f"{k} 注，{home}，{n}"] = {m: [float(q) for q in np.quantile(x[m], (.05, .5, .95))] for m in ("total", "yearly", "drawdown", "net_win", "net", "trades", "invested")}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--until"); a = ap.parse_args(); b = D.load(a.data)
    if a.until:
        T = int(np.searchsorted(b.days, a.until, side="right")); b = D.prepare(type(b)(**{k: (b.names if k == "names" else np.minimum(b.last, T - 1) if k == "last" else getattr(b, k)[:T]) for k in ("AO", "AH", "AL", "AC", "PX", "DV", "trade", "member", "last", "days", "names")}))
    g = gap(b); pn = R.Panel(a.data, a.until); r = dict(until=str(b.days[-1]), gap=g, accounts={y: accounts(pn, a.data, y) for y in (["2013-01-01"] if a.until else ["2021-01-01"])}); print("數據至", r["until"])
    for n, x in g.items():
        print(n, {k: round(100 * v, 2) if k not in ("t", "months") else round(v, 2) for k, v in x.items()})
    for y, x in r["accounts"].items():
        for n, v in x.items():
            print(y, n, "（5／50／95 百分位）", {k: [round(q * (1 if k == "trades" else 100), 2) for q in u] for k, u in v.items()})
    if not a.until:
        r["passed"] = {"2021 年之後的額外好處高於 0": g["2021 至 2026"]["extra"] > 0, "全部月份合計 t 值高於 3": g["全部"]["t"] > 3}; print(r["passed"]); json.dump(r, open(f"{HERE}/results/win_rate_month.json", "w"), ensure_ascii=False, indent=1)
