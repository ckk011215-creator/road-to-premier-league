"""第二批選股資料：公開研究發表之後仍然有效、而且只用股價及成交量就計得到的。規則見 WIN_RATE.md「補充測試二」。

用法：python win_more.py --data win_data 的輸出 [--until 2020]      不寫 until 就用全部數據，並寫入結果檔
"""
import argparse, json, os, warnings
import numpy as np, pandas as pd
from win_news import newey

HERE = os.path.dirname(os.path.abspath(__file__)); SPANS = {"2003 至 2012": (2003, 2012), "2013 至 2020": (2013, 2020), "2021 至 2026": (2021, 2026)}


def dividends(AC, PX):
    """除淨日：調整後股價與原價的比例會跳高，跳幅就是派息佔股價的比例。超過 4% 的當作特別派息，不計。"""
    g = np.zeros_like(AC); g[1:] = (AC[1:] / PX[1:]) / (AC[:-1] / PX[:-1]) - 1; return np.where((g > .0008) & (g < .04), g, 0)


def expected(div, days, a, b):
    """由一年前的除淨日推算，買入之後第 a 至 b 個交易日之內預計派多少（佔股價的比例）。"""
    T, d = len(days), pd.DatetimeIndex(days).to_numpy().astype("datetime64[D]"); e = np.zeros((T + 400, div.shape[1]))
    for t, i in zip(*np.nonzero(div)):
        k = int(np.searchsorted(d, d[t] + np.timedelta64(364, "D"))); k = t + 252 if k >= T else k; e[min(k, T + 399), i] = div[t, i]
    c = np.vstack([np.zeros((1, div.shape[1])), e.cumsum(0)]); return c[np.minimum(np.arange(T) + b + 1, T + 400)] - c[np.arange(T) + a]


def monthly(days, AC, DV):
    """每月最後收市價、每月回報、每月平均成交股數，以及每一日屬於第幾個月。"""
    d = pd.DatetimeIndex(days); m = np.unique(d.year * 12 + d.month, return_inverse=True)[1]; last = np.flatnonzero(np.r_[m[1:] != m[:-1], True]); P = AC[last]; R = np.full_like(P, np.nan); R[1:] = P[1:] / P[:-1] - 1
    v = np.where(AC > 0, DV / AC, np.nan); return P, R, np.stack([np.nanmean(v[m == q], 0) for q in range(m[-1] + 1)]), m


def season(R, a, b, same):
    """下一個月（q+1）對應的 a 至 b 年前：同一個月份（same）或其他月份的平均每月回報。"""
    out = np.full_like(R, np.nan)
    for q in range(12 * b, len(R)):
        k = np.array([q + 1 - 12 * y for y in range(a, b + 1)]) if same else np.array([x for x in range(q + 1 - 12 * b, q + 1 - 12 * (a - 1)) if (q + 1 - x) % 12 and x < q + (a > 1)]); n = np.isfinite(R[k]).sum(0); out[q] = np.where(n >= (.8 if same else .75) * len(k), np.nanmean(R[k], 0), np.nan)
    return out


def trend(V, n=60):
    """過去五年每月成交股數的斜率，除以平均成交股數。"""
    out, x = np.full_like(V, np.nan), (np.arange(n) - (n - 1) / 2)[:, None]
    for q in range(n - 1, len(V)):
        a = V[q - n + 1:q + 1]; ok = np.isfinite(a); m = np.nanmean(a, 0); out[q] = np.where(ok.sum(0) >= n / 2, np.nansum((a - m) * x, 0) / np.where(ok, x ** 2, 0).sum(0) / m, np.nan)
    return out


def features(b):
    AC, PX, DV, days = b["AC"].astype(float), b["PX"].astype(float), b["DV"].astype(float), b["days"]; P, R, V, m = monthly(days, AC, DV); div = dividends(AC, PX); back = lambda i, j: np.vstack([np.full((j, P.shape[1]), np.nan), P[j - i:len(P) - i] / P[:-j] - 1]); prev = lambda x: np.where((m > 0)[:, None], x[np.maximum(m - 1, 0)], np.nan)      # 月度資料只用到上個月底
    F = {f"預計 {a} 至 {c} 日後除淨": expected(div, days, a, c) for a, c in ((2, 20), (7, 20), (21, 42))} | {"五年成交量趨勢": prev(trend(V)), "三年前至一年前升跌": prev(back(12, 36)), "一年半前至一年前升跌": prev(back(12, 18))}
    return F | {f"{a} 至 {c} 年前{'同一個月份' if s else '其他月份'}回報": prev(season(R, a, c, s)) for a, c in ((1, 1), (2, 5), (6, 10), (11, 15), (16, 20)) for s in (True, False)}


def test(x, r, y, days, until, h, high):
    """每日買入最高（high）或最低的五分之一，與當日有這項資料的全部成分股比較。"""
    t, i, T = r["t"], r["i"], len(days); year = np.array([int(d[:4]) for d in days]); end = int(np.searchsorted(year, until, side="right")); v = x[t, i]; ok = r["full"] & np.isfinite(v) & np.isfinite(y) & (t < end - h - 1); t, v, y = t[ok], v[ok], y[ok]; q = pd.Series(v).groupby(t).rank(pct=True).to_numpy(); p = (q > .8) if high else (q <= .2)
    f = lambda z, k: np.bincount(t[k], z[k], T); n, c, every = np.bincount(t, minlength=T), np.bincount(t[p], minlength=T), np.ones(len(t), bool); g = lambda z: np.where((c > 4) & (n > 50), f(z, p) / np.maximum(c, 1) - f(z, every) / np.maximum(n, 1), np.nan); d, w = g(y), g((y > 0).astype(float)); out = {}
    for name, (a, e) in SPANS.items():
        k = (year >= a) & (year <= e)
        if a <= until and np.isfinite(d[k]).sum() > 250:
            m, tv = newey(d[k], h); out[name] = dict(extra=float(m), t=float(tv), win=float(np.nanmean(w[k])))
    k = (year >= 2003) & (year <= 2020); return dict(spans=out, t_2020=float(newey(d[k], h)[1]), t_all=float(newey(d[year >= 2003], h)[1]))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--until", type=int, default=2026); a = ap.parse_args()
    b, r = np.load(f"{a.data}/base.npz"), dict(np.load(f"{a.data}/rows.npz")); days = b["days"]; Y = {h: np.load(f"{a.data}/y{h}.npy").astype(float) for h in (10, 20)}
    out = [dict(name=n, hold=h, side="高" if s else "低", **test(x, r, Y[h], days, a.until, h, s)) for n, x in features(b).items() for h in Y for s in (True, False)]; out = [x for x in out if x["spans"]]                 # 沒有派息的公司超過五分之一，所以「最低」一組不存在
    for x in sorted(out, key=lambda x: -x["t_2020"]):
        print(f"{x['name']:20s} {x['side']} {x['hold']} 日", " | ".join(f"{n} {100 * u['extra']:+.2f}% (t {u['t']:.1f}) 勝率 {100 * u['win']:+.1f}" for n, u in x["spans"].items()), f"| 至 2020 年 t {x['t_2020']:.2f}", "" if a.until < 2021 else f"全部 t {x['t_all']:.2f}")
    if a.until >= 2026:
        json.dump(out, open(f"{HERE}/results/win_rate_more.json", "w"), ensure_ascii=False, indent=1)
