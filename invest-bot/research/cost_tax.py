"""Rough effect of dividend withholding tax and minimum commissions on the frozen V0 model. Estimates, not tax advice.

Needs index_history.csv from fetch_data.py (raw folder) for dividend and bond yields.
Usage: python cost_tax.py --data DIR --raw DIR --out results/cost_tax.json
"""
import argparse, json
import pandas as pd
import engine as E

FULL = ("2006-01-03", "2026-12-17")
# share of income withheld: S&P 500 dividends, foreign stock dividends, Treasury interest, commodity fund income, T-bill income
CASES = {"US-listed ETFs, 30% on everything": (.30, .30, .30, .30, .30), "US-listed ETFs, 30% on stock dividends only": (.30, .30, 0, 0, 0), "Irish UCITS ETFs": (.15, .10, 0, 0, 0)}

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--raw", default="data/raw"); ap.add_argument("--out", default="results/cost_tax.json"); a = ap.parse_args()
    W, *_ = E.load(a.data); r = W["ETF"].run(E.V0, *FULL); h = r.weights
    i = pd.read_csv(f"{a.raw}/index_history.csv", parse_dates=["Date"], index_col="Date").reindex(r.ret.index).ffill()
    dy = (i["SP500TR"].pct_change(252) - i["SP500"].pct_change(252)).bfill(); bond, bill = i["TSY10Y"] / 100, i["TBILL3M"] / 100
    out = {"no tax": dict(cagr=r.stats()["cagr"])}
    for k, x in CASES.items():
        lost = h["SPY"] * dy * x[0] + h["EFA"] * .03 * x[1] + h["IEF"] * bond * x[2] + h["DBC"] * bill * x[3] + (1 - h.sum(axis=1)) * bill * x[4]  # EFA yield assumed 3%
        out[k] = dict(cagr=E.stats(r.ret - lost / 252, r.cash)["cagr"], drag_last_3y=float(lost.iloc[-756:].mean()), drag_average=float(lost.mean()))
    n = float((h.diff().abs() > .003).to_numpy().sum() / 21)
    out["orders"] = dict(risk_etf_orders_per_year=n, assumed_with_tbill_etf=140, cost_per_year={str(c): {str(m): 140 * m / c for m in (1.0, 0.35)} for c in (2000, 5000, 10000, 30000, 100000)})
    json.dump(out, open(a.out, "w"), indent=1); print(json.dumps(out, indent=1))
