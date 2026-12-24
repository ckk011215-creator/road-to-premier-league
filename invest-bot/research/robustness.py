"""Stress tests of the frozen V0 model. Nothing here is used to change it.

Usage: python robustness.py --data DIR --out results/robustness.json
"""
import argparse, json
from multiprocessing import Pool
import numpy as np, pandas as pd
import engine as E

FULL = ("2006-01-03", "2026-12-17"); PERIODS = {"2006-2015": ("2006-01-03", "2015-12-31"), "2016-2020": ("2016-01-04", "2020-12-31"), "2021-2026": ("2021-01-04", "2026-12-17")}
A5 = ["SPY", "EFA", "IEF", "GLD", "DBC"]; B5 = np.array([.35, .15, .30, .15, .05])


def sensitivity(w):
    rng = np.random.default_rng(3); base = np.array(E.V0["b"]); out = {}
    grid = {"base": {}, "trade 2 days late": dict(lag=2), "trade 5 days late": dict(lag=5), "costs x2": dict(costx=2), "costs x3": dict(costx=3), "costs x5": dict(costx=5),
            **{f"check day offset {i}": dict(offset=i) for i in range(1, 5)}, "check daily": dict(freq=1), "check monthly": dict(freq=21),
            "momentum votes": dict(alpha=0.0), "half/half votes": dict(alpha=0.5), "band 1%": dict(band=.01), "band 4%": dict(band=.04),
            **{f"only {L}-day": dict(lw=[float(L == x) for x in E.LOOKBACKS]) for L in (63, 126, 189, 252)}}
    for i, t in enumerate(E.CORE):
        if base[i] > 0:
            b = base.copy(); b[i] = 0; grid[f"without {t}"] = dict(b=b / b.sum())
    for k, d in grid.items():
        s = w.run(dict(E.V0, **d), *FULL).stats(); out[k] = {x: s[x] for x in ("cagr", "sharpe", "maxdd", "turnover")}
    rnd = []
    for _ in range(400):  # random budgets around V0 together with random lookback weights
        b = np.where(base > 0, base * rng.uniform(.5, 1.5, 8), 0); lw = np.where(np.array(E.V0["lw"]) > 0, rng.uniform(.2, 1, 6), 0)
        s = w.run(dict(E.V0, b=b / b.sum(), lw=lw), *FULL).stats(); rnd.append((s["cagr"], s["sharpe"], s["maxdd"]))
    q = np.percentile(np.array(rnd), [5, 50, 95], axis=0); out["400 random variations (5/50/95 pct)"] = dict(cagr=q[:, 0].tolist(), sharpe=q[:, 1].tolist(), maxdd=q[:, 2].tolist())
    return out


def _path(a):
    """One simulated future: 63-day-block stationary bootstrap of 2006-2026 joint returns, model run on the new prices."""
    X, cash, keep, seed, yrs, vol_mult = a; rng = np.random.default_rng(seed); T = 253 + int(252 * yrs); n = len(X)
    idx = np.empty(T, int); i = rng.integers(n)
    for t in range(T):
        i = rng.integers(n) if rng.random() < 1 / 63 else (i + 1) % n; idx[t] = i
    mu = X.mean(0); ex = (X[idx] - mu) * vol_mult + mu * keep; days = pd.bdate_range("2026-01-01", periods=T)
    px = pd.DataFrame(np.cumprod(1 + ex + cash, axis=0), days, A5); w = E.World(px, pd.Series(cash, days), [E.ETF_COST] * 5)
    out = []
    for p in (dict(E.V0, b=B5), dict(E.STATIC, b=B5), dict(E.STATIC, b=[1, 0, 0, 0, 0])):
        r = w.run(p, days[253]).ret; nav = (1 + r).cumprod().to_numpy(); pk = np.maximum(np.maximum.accumulate(nav), 1)
        out.append([nav[251] - 1, nav[min(755, len(nav) - 1)] - 1, nav[-1] ** (1 / yrs) - 1, (nav[:252] / pk[:252] - 1).min(), (nav / pk - 1).min()])
    return out


def futures(etf, keep, n=1500, yrs=5, vol_mult=1.0):
    r = etf[A5].pct_change().loc[FULL[0]:FULL[1]]; X = (r.sub(etf["CASH"].loc[r.index], axis=0)).fillna(0).to_numpy(); cash = (0.0433 - .001) / 252
    with Pool(4) as pool:
        Z = np.array(pool.map(_path, [(X, cash, keep, s, yrs, vol_mult) for s in range(n)], chunksize=25))
    names = ("V0", "same budgets, never timed", "100% SPY"); res = {}
    for j, k in enumerate(names):
        z = Z[:, j]; q = lambda c: np.percentile(z[:, c], [5, 25, 50, 75, 95]).round(4).tolist()
        res[k] = dict(ret_1y=q(0), cagr_5y=q(2), p_loss_1y=float((z[:, 0] < 0).mean()), p_loss_3y=float((z[:, 1] < 0).mean()), p_loss_5y=float((z[:, 2] < 0).mean()),
                      maxdd_5y=q(4), **{f"p_dd_over_{d}": float((z[:, 4] < -d / 100).mean()) for d in (10, 12, 15, 20, 30)})
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--out", default="results/robustness.json"); a = ap.parse_args()
    W, etf, us, cr = E.load(a.data); w = W["ETF"]; out = {}
    r = w.run(E.V0, *FULL); spy = w.run(dict(E.STATIC, b=[1] + [0] * 7), *FULL); b6 = w.run(dict(E.STATIC, b=[.6, 0, 0, .4, 0, 0, 0, 0]), *FULL); stt = w.run(dict(E.STATIC, b=E.V0["b"]), *FULL)
    y = lambda s: ((1 + s).groupby(s.index.year).prod() - 1)
    out["full"] = {k: x.stats() for k, x in {"V0": r, "SPY": spy, "60/40": b6, "never timed": stt}.items()}; out["full"]["CASH"] = E.stats(r.cash)
    out["periods"] = {p: {k: w.run(q, *d).stats() for k, q in {"V0": E.V0, "SPY": dict(E.STATIC, b=[1] + [0] * 7), "60/40": dict(E.STATIC, b=[.6, 0, 0, .4, 0, 0, 0, 0]), "never timed": dict(E.STATIC, b=E.V0["b"])}.items()} for p, d in PERIODS.items()}
    out["years"] = {k: y(x).round(4).to_dict() for k, x in {"V0": r.ret, "SPY": spy.ret, "60/40": b6.ret, "CASH": r.cash}.items()}
    h = r.weights; tr = (h.diff().abs() > .003); out["trades_per_year"] = float(tr.to_numpy().sum() / 21); out["avg_weights"] = h.mean().round(3).to_dict(); out["last_weights"] = h.iloc[-1].round(3).to_dict()
    crises = {"2008 金融海嘯": ("2007-10-09", "2009-03-09"), "2011 歐債": ("2011-07-22", "2011-10-03"), "2018 第四季": ("2018-09-20", "2018-12-24"), "2020 疫情": ("2020-02-19", "2020-03-23"), "2022 股債雙殺": ("2022-01-03", "2022-10-12"), "2025 關稅": ("2025-02-19", "2025-04-08")}
    f = lambda s, d: float((1 + s.loc[d[0]:d[1]].iloc[1:]).prod() - 1); out["crises"] = {k: {n: f(x, d) for n, x in {"V0": r.ret, "SPY": spy.ret, "60/40": b6.ret}.items()} for k, d in crises.items()}
    out["sensitivity"] = sensitivity(w)
    out["future_as_history"] = futures(etf, 1.0); out["future_half_edge"] = futures(etf, 0.5); out["future_no_edge"] = futures(etf, 0.0, n=800)
    json.dump(out, open(a.out, "w"), indent=1, default=float, ensure_ascii=False)
    pd.DataFrame({"V0": r.ret, "SPY": spy.ret, "60/40": b6.ret, "never timed": stt.ret, "CASH": r.cash}).to_csv(a.out.replace(".json", "_returns.csv"), float_format="%.7f")
    P = lambda s: f"CAGR {s['cagr']*100:5.1f}% vol {s['vol']*100:4.1f}% Sharpe {s['sharpe']:4.2f} MaxDD {s['maxdd']*100:6.1f}% worst12m {s['worst12m']*100:6.1f}% underwater {s['longest_underwater_yrs']:.1f}y"
    for k, s in out["full"].items(): print(f"2006-2026 {k:12s}", P(s))
    print("trades/yr %.0f" % out["trades_per_year"], "avg", out["avg_weights"], "\nnow", out["last_weights"])
    print("years V0 ", {k: round(v * 100, 1) for k, v in out["years"]["V0"].items()}); print("years SPY", {k: round(v * 100, 1) for k, v in out["years"]["SPY"].items()})
    for k, v in out["crises"].items(): print(k, {n: f"{x*100:.1f}%" for n, x in v.items()})
    for k, s in out["sensitivity"].items(): print(f"{k:38s}", {x: (np.round(v, 3).tolist() if isinstance(v, list) else round(v, 3)) for x, v in s.items()})
    for m in ("future_as_history", "future_half_edge", "future_no_edge"):
        for k, s in out[m].items(): print(m, k, {x: (np.round(v, 3).tolist() if isinstance(v, list) else round(v, 3)) for x, v in s.items()})
