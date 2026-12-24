"""Does trading Bitcoin around the clock pay? Hourly Binance data, long or flat, same rule at different speeds.

Usage: python trade_frequency.py --cache DIR --out results/trade_frequency.json
"""
import argparse, csv, datetime as dt, io, json, os, re, zipfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
from fetch_data import get, S3


def hourly(cache):
    os.makedirs(cache, exist_ok=True); p = "data/spot/monthly/klines/BTCUSDT/1h/"
    keys = re.findall(r"<Key>([^<]+\.zip)</Key>", get(f"{S3}?delimiter=/&prefix={p}").decode()); rows = {}
    def one(k):
        f = f"{cache}/{os.path.basename(k)}"
        if not os.path.exists(f): open(f, "wb").write(get(f"{S3}/{k}"))
        return f
    with ThreadPoolExecutor(12) as ex:
        for f in ex.map(one, keys):
            z = zipfile.ZipFile(f)
            for r in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]))):
                if r and r[0].isdigit():
                    t = int(r[0]); rows[t / 1e6 if t > 1e14 else t / 1e3] = float(r[4])
    s = pd.Series(rows).sort_index(); s.index = pd.to_datetime(s.index, unit="s"); return s


def run(px, look_h, every_h, cost):
    votes = np.mean([(px > px.rolling(L).mean()).to_numpy() for L in look_h], axis=0); r = px.pct_change().fillna(0).to_numpy()
    n = len(px); tgt = np.where(np.arange(n) % every_h == 0, votes, np.nan); w = pd.Series(tgt).ffill().fillna(0).to_numpy()
    held = np.concatenate([[0, 0], w[:-2]])  # decide on this hour's close, hold from the end of the next hour
    turn = np.abs(np.diff(held, prepend=0)); s = pd.Series(held * r - turn * cost, px.index).loc["2018-05-01":]
    nav = (1 + s).cumprod(); y = (s.index[-1] - s.index[0]).days / 365.25; d = s.groupby(s.index.date).sum()
    return dict(cagr=nav.iloc[-1] ** (1 / y) - 1, maxdd=float((nav / nav.cummax() - 1).min()), sharpe=float(d.mean() / d.std() * 365 ** .5), trades_per_year=float((turn[px.index >= "2018-05-01"] > 0).sum() / y), fees_per_year=float(turn[px.index >= "2018-05-01"].sum() * cost / y))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--cache", default="data/raw/binance_1h"); ap.add_argument("--out", default="results/trade_frequency.json"); a = ap.parse_args()
    px = hourly(a.cache); D = 24; slow = [63 * D, 126 * D, 189 * D]; out = {}  # 252-day average dropped so the test can start in 2018
    grid = {"每小時炒｜睇 1 日走勢": ([24], 1), "每小時炒｜睇 3 日走勢": ([72], 1), "每小時炒｜睇 1 星期走勢": ([168], 1), "每小時檢查｜長線趨勢": (slow, 1), "每日檢查｜長線趨勢": (slow, 24), "每星期檢查｜長線趨勢": (slow, 168)}
    for k, (L, e) in grid.items():
        out[k] = {f"cost {c:.2%}": run(px, L, e, c) for c in (0.0, 0.001, 0.0025, 0.005)}
        print(f"{k:16s}", " | ".join(f"{c}: CAGR {v['cagr']*100:6.1f}% DD {v['maxdd']*100:6.1f}% SR {v['sharpe']:5.2f}" for c, v in out[k].items()), "| trades/yr %.0f" % out[k]["cost 0.10%"]["trades_per_year"])
    h = px.loc["2018-05-01":]; y = (h.index[-1] - h.index[0]).days / 365.25; out["買入持有"] = dict(cagr=(h.iloc[-1] / h.iloc[0]) ** (1 / y) - 1, maxdd=float((h / h.cummax() - 1).min())); print("hold", out["買入持有"], px.index[0], px.index[-1], len(px))
    json.dump(out, open(a.out, "w"), indent=1, ensure_ascii=False, default=float)
