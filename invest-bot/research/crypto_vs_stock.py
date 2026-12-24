"""Crypto against stocks on the same dates, and what a Bitcoin sleeve does to the frozen V0 model.

Usage: python crypto_vs_stock.py --data DIR --out results/crypto_vs_stock.json
"""
import argparse, json
import numpy as np, pandas as pd
import engine as E

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--out", default="results/crypto_vs_stock.json"); a = ap.parse_args()
    W, etf, us, cr = E.load(a.data); out = {"buy_and_hold": {}, "holding_period_loss": {}, "btc_rule": {}, "sleeve": {}}
    px = etf[E.CORE].copy(); px[["BTC", "ETH"]] = cr[["BTC", "ETH"]].reindex(px.index); end = px.index[-1]
    for lab, s in {"2015-2026": "2015-01-02", "2018-2026": "2018-01-02", "2021-2026": "2021-01-04"}.items():
        out["buy_and_hold"][lab] = {t: E.stats(px[t].loc[s:].pct_change().dropna(), etf["CASH"]) for t in ("SPY", "BTC", "ETH", "GLD", "IEF")}
        r = px[["SPY", "BTC"]].loc[s:].pct_change().dropna(); out["buy_and_hold"][lab]["corr_SPY_BTC"] = float(r.corr().iloc[0, 1])
    d = pd.concat([cr[["BTC", "ETH"]], etf["SPY"]], axis=1, sort=True).loc["2015-01-01":]; d = d.ffill().dropna()
    for n, k in ((365, "1y"), (1095, "3y"), (1826, "5y")):
        f = d.shift(-n) / d - 1; f = f.dropna(how="all")
        out["holding_period_loss"][k] = {t: dict(p_loss=float((f[t].dropna() < 0).mean()), worst=float(f[t].min()), p_lose_half=float((f[t].dropna() < -.5).mean())) for t in ("SPY", "BTC", "ETH")}
    # every peak-to-trough fall larger than 50% in BTC
    b = cr["BTC"].loc["2011-01-01":].dropna(); pk = b.cummax(); dd = b / pk - 1; ep = []
    for p, g in dd.groupby(pk):
        if g.min() < -.5: ep.append(dict(peak=str(g.index[0].date()), peak_price=float(p), trough=str(g.idxmin().date()), fall=float(g.min()), recovered=str(g.index[-1].date()) if g.index[-1] != b.index[-1] else None))
    out["btc_crashes"] = ep
    wb = E.World(px[["BTC"]], etf["CASH"], [E.BTC_COST]); w = E.World(px[E.CORE + ["BTC"]], etf["CASH"], [E.ETF_COST] * 8 + [E.BTC_COST]); b0 = np.array(E.V0["b"])
    for lab, (s, e) in {"2011-2015": ("2011-08-01", "2015-12-31"), "2016-2020": ("2016-01-04", "2020-12-31"), "2021-2026": ("2021-01-04", str(end.date()))}.items():
        out["btc_rule"][lab] = {"hold": wb.run(dict(E.STATIC, b=[1]), s, e).stats(), "trend rule": wb.run(dict(E.V0_RULES, b=[1]), s, e).stats()}; out["sleeve"][lab] = {}
        for c in (0, .025, .05, .10):
            r = w.run(dict(E.V0, b=[*(b0 * (1 - c)), c]), s, e); pc = (r.weights.shift(1) * pd.DataFrame(w.R, w.index, w.assets).loc[r.weights.index]).fillna(0)
            out["sleeve"][lab][f"{c:.1%}"] = dict(r.stats(), btc_share_of_risk=float(pc["BTC"].cov(pc.sum(axis=1)) / pc.sum(axis=1).var()))
    json.dump(out, open(a.out, "w"), indent=1, default=float)
    P = lambda s: f"CAGR {s['cagr']*100:6.1f}% vol {s['vol']*100:5.1f}% Sharpe {s['sharpe']:5.2f} MaxDD {s['maxdd']*100:6.1f}% worst12m {s['worst12m']*100:6.1f}%"
    for lab, x in out["buy_and_hold"].items():
        for t, s in x.items(): print(lab, t, P(s) if isinstance(s, dict) else round(s, 2))
    for k, x in out["holding_period_loss"].items(): print("hold", k, {t: {q: round(v, 2) for q, v in s.items()} for t, s in x.items()})
    for x in ep: print("BTC crash", x)
    for lab in out["sleeve"]:
        for k, s in out["btc_rule"][lab].items(): print(lab, "BTC", k, P(s))
        for k, s in out["sleeve"][lab].items(): print(lab, "V0 + BTC", k, P(s), "risk share %.0f%%" % (s["btc_share_of_risk"] * 100))
