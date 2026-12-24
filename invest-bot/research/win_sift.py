"""第八十九至九十一輪：業績前後的沽空訊號、統計套利、哪類公司的沽空比例較準。規則在計算之前寫在 WIN_RATE.md。
用法：python win_sift.py near  --data 資料夾 --out 資料夾      第八十九輪
      python win_sift.py apart --data 資料夾 --out 資料夾      第九十輪；先計算 s 分數，約需數分鐘
      python win_sift.py half  --data 資料夾 --out 資料夾      第九十一輪
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_sift.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_data as D, win_next as N, win_quick as Q, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW, SIDE = N.OLD, N.NEW, N.NOW, .0005; NEED = 25          # 每日最少要多過 25 間公司，與 H.Group.gap 相同
SOON, SOONER, DONE = NEAR = ("甲：10 日之內公布業績", "乙：20 日之內公布業績", "丙：過去 10 日之內已經公布業績")                  # 第八十九輪
FACTORS, WIDE, SHORT, SLOW = 15, 252, 60, 30; HOLDS = {"甲：持有 5 日": 5, "乙：持有 10 日": 10, "丙：持有 20 日": 20}; FIRST = {"1996-06 至 2009-08": ("1996-06-03", H.FIRST)}; MIX = "與沽空比例的名次平均"      # 第九十輪，數字全部來自論文
SMALL, LARGE, UP, DOWN = HALVES = ("甲：成交額較小的一半", "乙：成交額較大的一半", "丙：過去一年升得較多的一半", "丁：過去一年升得較少的一半"); OTHER = {SMALL: LARGE, LARGE: SMALL, UP: DOWN, DOWN: UP}                          # 第九十一輪


def merge(r):
    p = f"{HERE}/results/win_rate_sift.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def fifth(g, spans=None):
    """評分最低五分之一的額外回報，與同一批公司的平均比較。"""
    d = g.gap(); return {k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], g.hold), days=int(np.isfinite(d[z]).sum())) for k, z in N.inside(g.days, N.TWO if spans is None else spans).items()}


def group(p, hold, can, score=None):
    g = p.group(hold, can, score); g.hold = hold; return g


def two(g):
    """每個交易日都買評分最低的 2 隻。"""
    return H.each_day(g, 2, 2 * SIDE, N.TWO, g.hold, need=NEED)


# ---------------------------------------------------------------- 第八十九輪

def classes(plan, real):
    """三類公司，全部在當日收市後已知。plan：預計公布日是第幾個交易日；real：真正公布之後第一個收市日。"""
    away = plan - np.arange(len(plan))[:, None]; return {SOON: away <= 10, SOONER: away <= 20, DONE: pd.DataFrame(real.astype(float)).rolling(10, min_periods=1).sum().to_numpy() > 0}


def near(p, out):
    plan, real, _ = Q.calendar(p.b.days, p.b.names, out); r = {NOW: dict(fifth=fifth(group(p, 20, p.can)))}
    for n, x in classes(plan, real).items():
        g = group(p, 20, p.can & x); day = g.can.sum(1) > NEED; r[n] = dict(fifth=fifth(g), rest=fifth(group(p, 20, p.can & ~x)), two=two(g), same_days=two(group(p, 20, p.can & day[:, None])), companies={k: float(g.can[z].sum(1).mean()) for k, z in N.inside(p.b.days, N.TWO).items()})
    return r | dict(verdict=sooner(r))


def sooner(r):
    """第八十九輪登記的標準。"""
    best = max(NEAR, key=lambda n: r[n]["fifth"][OLD]["t"]); x = r[best]; a, b = x["two"][NEW], x["same_days"][NEW]
    return N.decide(best, NOW, {"t 值達到 2.5": x["fifth"][NEW]["t"] >= 2.5, "額外回報高於其餘公司": x["fifth"][NEW]["extra"] > x["rest"][NEW]["extra"], "2 隻的勝率及每宗平均都高於同一批日子的現有做法": a["net_win"] > b["net_win"] and a["net"] > b["net"]})


# ---------------------------------------------------------------- 第九十輪

def residual(x):
    """x：過去 252 日全部公司的每日回報。傳回每間公司的 s 分數；回復得太慢或者沒有回復傾向的是 nan。Avellaneda 及 Lee（2010）的做法。"""
    sd = x.std(0, ddof=1); y = (x - x.mean(0)) / sd; w, u = np.linalg.eigh(y @ y.T); u, w = u[:, -FACTORS:], w[-FACTORS:]; v = y.T @ u / np.sqrt(w)                                   # 主成分在每間公司的比重
    z = x[-SHORT:]; f = z @ (v / sd[:, None]); A = np.c_[np.ones(SHORT), f]; e = z - A @ np.linalg.lstsq(A, z, rcond=None)[0]; X = np.cumsum(e, 0)                                       # 自己的部分，累積起來
    a, c = X[:-1], X[1:]; da, dc = a - a.mean(0), c - c.mean(0); b = (da * dc).sum(0) / (da ** 2).sum(0); k = c.mean(0) - b * a.mean(0); left = c - k - b * a; ok = (b > 0) & (b < np.exp(-1 / SLOW)); m = np.where(ok, k / np.where(ok, 1 - b, 1), np.nan)
    size = np.sqrt(left.var(0, ddof=2) / np.where(ok, 1 - b ** 2, 1)); return np.where(ok, -(m - np.nanmean(m)) / size, np.nan)


def scores(b, first, every=1):
    """每日收市後的 s 分數，由 first 開始。只用當日或之前的回報。"""
    x = b.R.to_numpy(float); out = np.full(x.shape, np.nan)
    for t in range(max(int(np.searchsorted(b.days, first)), WIDE), len(x), every):
        w = x[t - WIDE + 1:t + 1]; i = np.flatnonzero(b.ok[t] & np.isfinite(w).all(0)); i = i[w[:, i].std(0) > 0]
        if len(i) > 100:
            out[t, i] = residual(w[:, i])
    return out


def reverse(p, s):
    """s：s 分數，愈低代表跌得愈過分。"""
    b = p.b; base = b.full & (H.place(p.vol, b.full) <= .5) & p.moves & np.isfinite(s); ok = base & np.isfinite(p.short); half = (H.place(p.short, ok) + H.place(s, ok)) / 2; r = {}
    for n, h in HOLDS.items():
        g = group(p, h, ok, s); r[n] = dict(fifth=fifth(g) | fifth(group(p, h, base, s), FIRST), two=two(g), short=fifth(group(p, h, ok)), both=fifth(group(p, h, ok, half)))
    return r | dict(verdict=fades(r))


def fades(r):
    """第九十輪登記的標準。"""
    best = max(HOLDS, key=lambda n: r[n]["fifth"][OLD]["t"]); x = r[best]; a = x["two"][NEW]
    return N.decide(best, NOW, {"t 值達到 2.5": x["fifth"][NEW]["t"] >= 2.5, "2 隻的勝率及每宗平均都高於隨便買": a["net_win"] > a["pool_win"] and a["net"] > a["pool_net"], "與沽空比例平均之後，t 值高於只用沽空比例": x["both"][NEW]["t"] > x["short"][NEW]["t"]})


# ---------------------------------------------------------------- 第九十一輪

def halves(p):
    """每日按成交額及過去一年升跌，把可以選的公司分為兩半。只用有成交額的公司。"""
    b = p.b; C = pd.DataFrame(b.AC.astype(float)); V = pd.DataFrame(b.DV.astype(float)); size, back = D.roll(V, 60).mean().to_numpy(), (C.shift(20) / C.shift(250) - 1).to_numpy(); ok = p.can & (np.nan_to_num(b.DV) > 0) & np.isfinite(size) & np.isfinite(back)
    a, c = H.place(size, ok) <= .5, H.place(back, ok) > .5; return ok, {SMALL: ok & a, LARGE: ok & ~a, UP: ok & c, DOWN: ok & ~c}


def half(p):
    ok, X = halves(p); r = {NOW: dict(fifth=fifth(group(p, 20, ok)), two=two(group(p, 60, ok)))} | {n: dict(fifth=fifth(group(p, 20, x)), two=two(group(p, 60, x))) for n, x in X.items()}; return r | dict(verdict=sharper(r))


def sharper(r):
    """第九十一輪登記的標準。"""
    best = max(HALVES, key=lambda n: r[n]["fifth"][OLD]["t"]); a, b, x = r[best]["two"][NEW], r[NOW]["two"][NEW], r[best]["fifth"][NEW]
    return N.decide(best, NOW, {"t 值達到 2.5": x["t"] >= 2.5, "額外回報高於另一半": x["extra"] > r[OTHER[best]]["fifth"][NEW]["extra"], "2 隻、60 日的勝率及每宗平均都高於現有": a["net_win"] > b["net_win"] and a["net"] > b["net"]})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["near", "apart", "half"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    if a.stage == "near":
        r = near(N.Pool(a.data, a.out, holds=(20,), fix=B.whole), a.out)
    elif a.stage == "apart":
        p = N.Pool(a.data, a.out, holds=tuple(HOLDS.values()), fix=B.whole); r = reverse(p, scores(p.b, "1996-06-03"))
    else:
        r = half(N.Pool(a.data, a.out, holds=(20, 60), fix=B.whole))
    merge({a.stage: r}); print(json.dumps(r, ensure_ascii=False, indent=1))
