"""下載 S&P 500 正股歷史數據，整理成回測用的矩陣。原始數據不入庫。

來源：github.com/Johnbrick123/sp500-data（每晚更新；包括已被剔除、被收購及倒閉的公司，以及每日成分股名單）
用法：python stocks_data.py --raw DIR --out stocks.npz [--start 2000-06-01]
"""
import argparse, os, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd

URL = "https://github.com/Johnbrick123/sp500-data/releases/download/data/"
FILES = ["prices.parquet", "membership_intervals.parquet", "no_trade_days.csv", "exit_gaps.csv"]


def download(raw):
    os.makedirs(raw, exist_ok=True)
    def one(f):
        if not os.path.exists(f"{raw}/{f}"):
            urllib.request.urlretrieve(URL + f, f"{raw}/{f}.part"); os.replace(f"{raw}/{f}.part", f"{raw}/{f}")
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, FILES))


def build(raw, out, start="2000-06-01"):
    t0 = pd.Timestamp(start); m = pd.read_parquet(f"{raw}/membership_intervals.parquet"); m = m[m.end.isna() | (m.end > t0)]
    names = sorted(set(m.ticker)) + ["SPY"]
    d = pd.read_parquet(f"{raw}/prices.parquet", columns=["date", "ticker", "open", "close", "volume", "adj_close"], filters=[("date", ">=", t0), ("ticker", "in", names)])
    days = pd.DatetimeIndex(np.sort(d.loc[d.ticker == "SPY", "date"].unique())); names = [n for n in names if n in set(d.ticker.unique())]
    d = d[d.date.isin(days)]; t, i = days.get_indexer(d.date), pd.Index(names).get_indexer(d.ticker); shape = len(days), len(names)
    def grid(v):
        a = np.full(shape, np.nan, np.float32); a[t, i] = v; return a
    adj, close, vol = d.adj_close.to_numpy(float), d.close.to_numpy(float), d.volume.to_numpy(float)
    op = d.open.to_numpy(float); op = np.where(op > 0, op, np.nan)
    AC, AO, PX = grid(adj), grid(op * adj / close), grid(close)
    trade = np.zeros(shape, bool); trade[t, i] = (adj > 0) & ~((vol >= 0) & (vol < 1000))   # 成交少於一千股當作停牌；沒有成交量紀錄的不受影響
    nt = pd.read_csv(f"{raw}/no_trade_days.csv", parse_dates=["date"]); a, b = days.get_indexer(nt.date), pd.Index(names).get_indexer(nt.ticker); ok = (a >= 0) & (b >= 0); trade[a[ok], b[ok]] = False
    member = np.zeros(shape, bool); pos = {n: k for k, n in enumerate(names)}
    for r in m.itertuples():
        if r.ticker in pos:
            member[days.searchsorted(r.start):(len(days) if pd.isna(r.end) else days.searchsorted(r.end)), pos[r.ticker]] = True
    last = np.where(np.isfinite(AC).any(0), shape[0] - 1 - np.isfinite(AC)[::-1].argmax(0), -1)
    AC, PX = pd.DataFrame(AC).ffill().to_numpy(np.float32), pd.DataFrame(PX).ffill().to_numpy(np.float32)   # 停牌或除牌後沿用最後一個價
    np.savez(out, AC=AC, AO=AO, PX=PX, trade=trade, member=member, last=last, days=days.strftime("%Y-%m-%d").to_numpy(str), names=np.array(names, str))
    print("已整理", shape, days[0].date(), "至", days[-1].date(), "每日成分股", member.sum(1).min(), "至", member.sum(1).max())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--raw", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", default="2000-06-01"); a = ap.parse_args()
    download(a.raw); build(a.raw, a.out, a.start)
