"""Build the clean research datasets from public sources.

Sources
  * US-listed ETF adjusted closes and index history: github.com/imran-gh/etf-analysis (Yahoo Finance data)
  * BTC/ETH daily bars: Binance public archive (S3) from 2017-08-17, Coin Metrics community data before that
  * S&P 500 dividends (Shiller): github.com/datasets/s-and-p-500

Raw files are downloaded into data/raw and are not committed. Usage: python fetch_data.py [--raw DIR] [--out DIR] [--etf-only]
Files already in the raw folder are not downloaded again, so give a new folder to get fresh prices.
"""
import argparse, csv, io, os, re, subprocess, sys, zipfile, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import urllib.request
import numpy as np, pandas as pd

GH = "https://raw.githubusercontent.com/"
S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
FILES = {
    "index_history.csv": GH + "imran-gh/etf-analysis/main/data/index_history.csv",
    "world_indexes.csv": GH + "imran-gh/etf-analysis/main/data/world_indexes.csv",
    "prices.parquet": "https://github.com/imran-gh/etf-analysis/releases/download/data-latest/prices.parquet",
    "shiller.csv": GH + "datasets/s-and-p-500/main/data/data.csv",
    "cm_btc.csv": GH + "coinmetrics/data/master/csv/btc.csv",
    "cm_eth.csv": GH + "coinmetrics/data/master/csv/eth.csv",
}
ETFS = ["SPY", "EFA", "EEM", "IEF", "TLT", "SHY", "TIP", "LQD", "GLD", "DBC", "VNQ", "BIL", "VT", "AOR"]


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                return r.read()
        except Exception:
            if i == tries - 1:
                raise


def download(raw, names=FILES):
    os.makedirs(raw, exist_ok=True)
    todo = [(n, FILES[n]) for n in names if not os.path.exists(f"{raw}/{n}")]
    def one(nu):
        data = get(nu[1])
        with open(f"{raw}/{nu[0]}", "wb") as f:
            f.write(data)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, todo))


def binance(symbol, raw):
    """All daily bars for a symbol: monthly archives plus daily files for the current month."""
    cache = f"{raw}/binance"; os.makedirs(cache, exist_ok=True)
    keys = []
    for kind in ("monthly", "daily"):
        marker, prefix = "", f"data/spot/{kind}/klines/{symbol}/1d/"
        if kind == "daily":  # only days after the last monthly file
            last = max(re.search(r"(\d{4}-\d{2})\.zip", k).group(1) for k in keys)
            marker = f"&marker={prefix}{symbol}-1d-{last}-31.zip.CHECKSUM"
        xml = get(f"{S3}?delimiter=/&prefix={prefix}{marker}").decode()
        keys += re.findall(r"<Key>([^<]+\.zip)</Key>", xml)
    def one(k):
        p = f"{cache}/{os.path.basename(k)}"
        if not os.path.exists(p):
            data = get(f"{S3}/{k}")
            with open(p, "wb") as f:
                f.write(data)
        return p
    with ThreadPoolExecutor(12) as ex:
        paths = list(ex.map(one, keys))
    rows = {}
    for p in paths:
        z = zipfile.ZipFile(p)
        for n in z.namelist():
            for r in csv.reader(io.TextIOWrapper(z.open(n))):
                if r and r[0].isdigit():
                    t = int(r[0]); t = t / 1e6 if t > 1e14 else t / 1e3  # microseconds since 2025
                    rows[pd.Timestamp(dt.datetime.fromtimestamp(t, dt.timezone.utc).date())] = float(r[4])
    return pd.Series(rows).sort_index()


def bond_tr(y):
    """Daily total return of a constant-maturity 10-year par bond from its yield (percent)."""
    y = y.dropna() / 100
    y0, y1 = y.shift(1), y
    n = 20  # semi-annual periods
    price = (y0 / 2) * (1 - (1 + y1 / 2) ** -n) / (y1 / 2) + (1 + y1 / 2) ** -n
    days = y.index.to_series().diff().dt.days
    return (price - 1 + y0 * days / 365.25).rename("UST10")


def build(raw, out, etf_only=False):
    os.makedirs(out, exist_ok=True)
    idx = pd.read_csv(f"{raw}/index_history.csv", parse_dates=["Date"], index_col="Date")
    px = pd.read_parquet(f"{raw}/prices.parquet")
    days = px["SPY"].dropna().index
    # cash: 3-month bill yield, accrued by calendar day, less a 0.10% fund fee
    tb = idx["TBILL3M"].ffill()
    def cash(index):
        d = index.to_series().diff().dt.days.fillna(1)
        return ((tb.reindex(index, method="ffill").shift(1).bfill() / 100 - 0.001).clip(lower=0) * d / 365.25).rename("CASH")
    etf = px.loc[days, ETFS].astype(float)
    pd.concat([etf, cash(days)], axis=1).to_csv(f"{out}/etf.csv", index_label="date", float_format="%.8g")
    if etf_only:
        return print("built etf.csv up to", days[-1].date())
    # long US history: S&P 500 total return (Shiller dividends before 1988) and a synthetic 10-year Treasury
    sh = pd.read_csv(f"{raw}/shiller.csv", parse_dates=["Date"], index_col="Date")
    dy = (sh["Dividend"].astype(float) / sh["SP500"].astype(float)).dropna()
    p = idx["SP500"].dropna(); r = p.pct_change()
    gap = p.index.to_series().diff().dt.days
    r_tr = r + dy.reindex(p.index, method="ffill") * gap / 365.25
    tr = idx["SP500TR"].dropna().pct_change().dropna()
    r_tr.loc[tr.index.intersection(r_tr.index)] = tr
    b = bond_tr(idx["TSY10Y"])
    # approximate 3-month bill averages before the 1960 start of the daily series (NBER/FRED annual means)
    early = {1927: 3.2, 1928: 4.0, 1929: 4.4, 1930: 2.2, 1931: 1.4, 1932: 0.9, 1933: 0.5, 1934: 0.3, 1935: 0.2, 1936: 0.2, 1937: 0.4,
             1938: 0.1, 1939: 0.0, 1940: 0.0, 1941: 0.1, 1942: 0.3, 1943: 0.4, 1944: 0.4, 1945: 0.4, 1946: 0.4, 1947: 0.6, 1948: 1.0,
             1949: 1.1, 1950: 1.2, 1951: 1.6, 1952: 1.8, 1953: 1.9, 1954: 1.0, 1955: 1.8, 1956: 2.7, 1957: 3.3, 1958: 1.8, 1959: 3.4}
    c = (tb.reindex(p.index, method="ffill").shift(1)); c = c.where(c.notna(), pd.Series(p.index.year, p.index).map(early))
    c = ((c / 100 - 0.001).clip(lower=0) * gap / 365.25).rename("CASH")
    pd.concat([r_tr.rename("SP500"), b.reindex(p.index), c], axis=1, sort=False).iloc[1:].to_csv(f"{out}/us_long_returns.csv", index_label="date", float_format="%.8g")
    # other markets, price only, each on its own calendar
    w = pd.read_csv(f"{raw}/world_indexes.csv", parse_dates=["Date"], index_col="Date")
    w[["NASDAQ", "NIKKEI", "FTSE100", "DAX", "HANGSENG"]].to_csv(f"{out}/world.csv", index_label="date", float_format="%.8g")
    # crypto
    res = {}
    for s, f in (("BTC", "cm_btc.csv"), ("ETH", "cm_eth.csv")):
        cm = pd.read_csv(f"{raw}/{f}", parse_dates=["time"], index_col="time")["PriceUSD"].dropna()
        bn = binance(s + "USDT", raw)
        res[s] = pd.concat([cm[cm.index < bn.index[0]], bn])
    pd.DataFrame(res).to_csv(f"{out}/crypto.csv", index_label="date", float_format="%.8g")
    print("built", {f: sum(1 for _ in open(f"{out}/{f}")) - 1 for f in sorted(os.listdir(out)) if f.endswith(".csv")})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--raw", default="data/raw"); ap.add_argument("--out", default="data")
    ap.add_argument("--etf-only", action="store_true", help="only etf.csv, which is all the forward test needs")
    a = ap.parse_args()
    download(a.raw, ["index_history.csv", "prices.parquet"] if a.etf_only else FILES); build(a.raw, a.out, a.etf_only)
