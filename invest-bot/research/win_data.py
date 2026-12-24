"""短線選股資料：由每日開高低收、成交量及成分股名單，計出每隻股票收市時的各項資料。規則見 WIN_RATE.md。

時間：全部資料只用 t 日收市或之前的數據；「之後的表現」由 t+1 日開市價計起。
每項資料都轉成當日全部成分股之中的名次（0 至 1，愈大代表數值愈高），所以不同年份可以比較。
用法：python stocks_data.py --raw 原始資料夾 --out 任意名稱.npz      先下載原始數據
      python win_data.py --raw 原始資料夾 --out 輸出資料夾 [--start 1995-06-01]
"""
import argparse, os, urllib.request
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace
import numpy as np, pandas as pd

VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/main/data/vix-daily.csv"
HOLDS = (5, 10, 15, 20)
GROUPS = {                                             # 每一類資料包括甚麼
    "趨勢": "mom20 mom60 mom126 mom12_1 high250 sma200 sma50 updays60 resmom126",
    "反轉": "ret1 ret5 ret10 rsi2 resrev5",
    "日內": "overnight20 intraday20 gap1 intra1 clv1 clv5",
    "波動": "vol20 vol60 volratio max5 beta ivol60 skew60",
    "波幅": "range10",
    "成交量": "volsurge1 volsurge5 size illiq60 signvol20",
    "業績": "ev_days ev_ret ev_vol ev_gap",
    "同業": "peer1 peer5 peer20 rel5 rel20",
    "季節": "season",
}
FEATURES = [f for g in GROUPS.values() for f in g.split()]
MARKET = ["m_sma200", "m_ret20", "m_ret5", "m_vol20", "m_breadth", "m_vix", "m_vixchg", "m_disp"]
DF = pd.DataFrame


def build(raw, start="1995-06-01"):
    """整理成「日 × 公司」矩陣。AO、AH、AL、AC 已調整股息及拆股；PX 是當日實際收市價；DV 是成交金額。"""
    t0 = pd.Timestamp(start); m = pd.read_parquet(f"{raw}/membership_intervals.parquet"); m = m[m.end.isna() | (m.end > t0)]; names = sorted(set(m.ticker)) + ["SPY"]
    d = pd.read_parquet(f"{raw}/prices.parquet", columns=["date", "ticker", "open", "high", "low", "close", "volume", "adj_close"], filters=[("date", ">=", t0), ("ticker", "in", names)])
    days = pd.DatetimeIndex(np.sort(d.loc[d.ticker == "SPY", "date"].unique())); have = set(d.ticker.unique()); names = [n for n in names if n in have]
    d = d[d.date.isin(days)]; t, i = days.get_indexer(d.date), pd.Index(names).get_indexer(d.ticker); shape = len(days), len(names)
    def grid(v):
        a = np.full(shape, np.nan, np.float32); a[t, i] = v; return a
    close, adj, vol = (d[k].to_numpy(float) for k in ("close", "adj_close", "volume")); price = lambda k: np.where(d[k].to_numpy(float) > 0, d[k].to_numpy(float), np.nan) * adj / close
    AO, AH, AL, AC, PX, DV = grid(price("open")), grid(price("high")), grid(price("low")), grid(adj), grid(close), grid(vol * close)
    trade = np.zeros(shape, bool); trade[t, i] = (adj > 0) & ~((vol >= 0) & (vol < 1000))                    # 成交少於一千股當作停牌
    nt = pd.read_csv(f"{raw}/no_trade_days.csv", parse_dates=["date"]); a, b = days.get_indexer(nt.date), pd.Index(names).get_indexer(nt.ticker); k = (a >= 0) & (b >= 0); trade[a[k], b[k]] = False
    member = np.zeros(shape, bool); pos = {n: k for k, n in enumerate(names)}
    for r in m.itertuples():
        if r.ticker in pos:
            member[days.searchsorted(r.start):(len(days) if pd.isna(r.end) else days.searchsorted(r.end)), pos[r.ticker]] = True
    seen = np.isfinite(AC); last = np.where(seen.any(0), shape[0] - 1 - seen[::-1].argmax(0), -1); AC, PX = (DF(x).ffill().to_numpy(np.float32) for x in (AC, PX))   # 停牌或除牌後沿用最後一個價
    return prepare(SimpleNamespace(AO=AO, AH=AH, AL=AL, AC=AC, PX=PX, DV=DV, trade=trade, member=member, last=last, days=days.strftime("%Y-%m-%d").to_numpy(str), names=np.array(names, str)))


def prepare(b):
    """ok：當日可以選的公司（成分股、有真實成交、最少一年歷史）。full：同時有齊開高低價及成交量。"""
    b.spy = len(b.names) - 1; b.member = b.member.copy(); b.member[:, b.spy] = False; b.C = DF(b.AC); b.R = b.C.pct_change(fill_method=None); b.mk = b.R.iloc[:, b.spy]
    b.old = np.isfinite(b.C.shift(251).to_numpy()); b.ok = b.member & b.trade & b.old; b.full = b.ok & np.isfinite(b.AO) & np.isfinite(b.AH) & (b.DV > 0); return b


def roll(x, n, need=None):
    return x.rolling(n, min_periods=need or int(n * .8))


def trend(b):
    C, R = b.C, b.R; up = (R > 0).astype(np.float32).where(R.notna()); f = {f"mom{n}": C / C.shift(n) - 1 for n in (20, 60, 126)}
    f.update(mom12_1=C.shift(20) / C.shift(250) - 1, high250=C / roll(C, 250).max(), sma200=C / roll(C, 200).mean() - 1, sma50=C / roll(C, 50).mean() - 1, updays60=roll(up, 60).mean(), ret1=R, ret5=C / C.shift(5) - 1, ret10=C / C.shift(10) - 1)
    d = C.diff(); u, v = (x.clip(lower=0).ewm(alpha=.5, adjust=False).mean() for x in (d, -d)); f["rsi2"] = 100 * u / (u + v); return f


def volatility(b):
    R, mk = b.R, b.mk; s20, s60 = roll(R, 20).std(), roll(R, 60).std(); x = R.to_numpy(); top = np.full(x.shape, np.nan, np.float32)
    for t in range(21, len(x)):                                                                              # 過去 21 日之中最大五日升幅的平均
        q = x[t - 20:t + 1]; top[t] = np.sort(np.where(np.isfinite(q), q, -9), axis=0)[-5:].mean(0)
    top[top < -1] = np.nan
    cov = R.mul(mk, axis=0).rolling(250, min_periods=200).mean() - R.rolling(250, min_periods=200).mean().mul(mk.rolling(250).mean(), axis=0); beta = cov.div(mk.rolling(250).var(), axis=0)
    e = R - beta.shift(1).mul(mk, axis=0); s = roll(e, 60).std()                                             # 扣除大市影響之後的回報
    return dict(vol20=s20, vol60=s60, volratio=s20 / s60, max5=top, beta=beta, ivol60=s, resmom126=roll(e, 126).sum() / roll(e, 126).std(), resrev5=roll(e, 5).sum() / s, skew60=R.rolling(60, min_periods=48).skew())


def intraday(b):
    C, R, (O, H, L, V) = b.C, b.R, (DF(x) for x in (b.AO, b.AH, b.AL, b.DV)); on, intr = O / C.shift(1) - 1, C / O - 1; clv = ((C - L) - (H - C)) / (H - L).replace(0, np.nan); a60 = roll(V.shift(1), 60).mean(); sg = np.sign(R) * V
    return dict(overnight20=roll(on, 20).sum(), intraday20=roll(intr, 20).sum(), gap1=on, intra1=intr, clv1=clv, clv5=roll(clv, 5).mean(), range10=roll((H - L) / C, 10).mean(), volsurge1=V / a60, volsurge5=roll(V, 5).mean() / a60.shift(4),
                size=roll(V, 60).mean(), illiq60=roll(R.abs() / V, 60).mean(), signvol20=roll(sg, 20).sum() / roll(V, 20).sum())


def peers(b):
    """同業：每月初用過去 250 日走勢，為每隻股票找出最相似的 15 隻。季節：過去五年同一個月的平均回報。"""
    C, x, T = b.C, b.R.to_numpy(np.float64), len(b.days); r = {1: x, 5: (C / C.shift(5) - 1).to_numpy(), 20: (C / C.shift(20) - 1).to_numpy()}; P = {n: np.full(x.shape, np.nan, np.float32) for n in r}; dt = pd.DatetimeIndex(b.days)
    first = [t for t in range(260, T) if dt[t].month != dt[t - 1].month]
    for k, t in enumerate(first):
        e = first[k + 1] if k + 1 < len(first) else T; m = np.flatnonzero(b.member[t - 1] & b.old[t - 1]); q = x[t - 250:t][:, m]; q = np.nan_to_num(q - np.nanmean(q, axis=1, keepdims=True)); q = (q - q.mean(0)) / (q.std(0) + 1e-9); c = q.T @ q / 250
        np.fill_diagonal(c, -9); near = np.argsort(-c, axis=1)[:, :15]
        for n in r:
            P[n][t:e, m] = np.nanmean(r[n][t:e][:, m][:, near], axis=2)
    mon = dt.year * 12 + dt.month - 1; u = np.unique(mon); at = np.searchsorted(u, mon); mr = np.log(C).groupby(mon).last().diff(); past = lambda lag: (sum(mr.shift(12 * k - lag) for k in range(1, 6)) / 5).to_numpy(np.float32)
    season = np.where((dt.day.to_numpy() > 15)[:, None], past(1)[at], past(0)[at])                           # 下半個月就看下一個月份
    return dict(peer1=P[1], peer5=P[5], peer20=P[20], rel5=r[5] - P[5], rel20=r[20] - P[20], season=season)


def events(b):
    """大事（多數是業績）：成交量及股價同日大幅異動。記錄之後過了幾日、當日相對大市的反應、成交量倍數及開市跳空。"""
    R, V, S = b.R, DF(b.DV), b.spy; T, N = b.AC.shape; vs = (V / roll(V.shift(1), 60).mean()).to_numpy(); s60 = roll(R, 60).std().shift(1).to_numpy(); ab = R.sub(b.mk, axis=0).to_numpy(); z = np.abs(ab) / s60; g = DF(b.AO) / b.C.shift(1) - 1; gap = g.sub(g.iloc[:, S], axis=0).to_numpy()
    with np.errstate(all="ignore"):
        sc = np.nan_to_num(np.where((vs >= 1.8) & (z >= 1.5), np.log(vs) * z, 0))
    da = np.full((T, N), np.nan, np.float32); er, ev, eg = (np.zeros((T, N), np.float32) for _ in range(3)); L = np.full(N, -999); Ls, Lr, Lv, Lg = (np.zeros(N) for _ in range(4))
    for t in range(T):
        hit = (sc[t] > 0) & ((t - L > 40) | (sc[t] > 1.5 * Ls)); L[hit] = t; Ls[hit] = sc[t][hit]; Lr[hit] = ab[t][hit]; Lv[hit] = vs[t][hit]; Lg[hit] = np.nan_to_num(gap[t][hit])
        a = t - L; f = a <= 63; da[t] = np.minimum(a, 130); er[t], ev[t], eg[t] = np.where(f, Lr, 0), np.where(f, Lv, 0), np.where(f, Lg, 0)
    return dict(ev_days=da, ev_ret=er, ev_vol=ev, ev_gap=eg)


PARTS = [trend, volatility, intraday, peers, events]


def market(b, vix):
    """大市環境，每日一個數：離 200 日線幾遠、近期升跌、波動、市寬、VIX、各股差異。vix 是按日期排的收市數字。"""
    s = b.C.iloc[:, b.spy]; wide = np.where(b.ok, b.AC > roll(b.C, 200).mean().to_numpy(), False).sum(1) / np.maximum(b.ok.sum(1), 1); vx = vix.reindex(pd.DatetimeIndex(b.days)).ffill().reset_index(drop=True); disp = pd.Series(np.nanstd(np.where(b.ok, b.R.to_numpy(), np.nan), axis=1))
    return DF(dict(m_sma200=s / s.rolling(200).mean() - 1, m_ret20=s / s.shift(20) - 1, m_ret5=s / s.shift(5) - 1, m_vol20=b.mk.rolling(20).std(), m_breadth=wide, m_vix=vx, m_vixchg=vx / vx.rolling(20).mean() - 1, m_disp=disp.rolling(20).mean()))[MARKET].set_index(pd.Index(b.days))


def read_vix(path):
    d = pd.read_csv(path); return pd.Series(d.CLOSE.to_numpy(float), pd.to_datetime(d.DATE))


def forward(b, h):
    """t 日收市後決定、t+1 日開市買入、持有 h 日後開市賣出的回報（未扣費用）。沒有開市價就用收市價。"""
    T = len(b.days); p = np.where(np.isfinite(b.AO), b.AO, b.AC); f = np.full(p.shape, np.nan, np.float32); f[:T - 1 - h] = p[1 + h:] / p[1:T - h] - 1; f[:-1][~b.trade[1:]] = np.nan; return f


def ranks(b, a):
    return DF(np.where(b.ok, a, np.nan)).rank(axis=1, pct=True).to_numpy(np.float32)


_b = None


def _part(a):
    k, out = a; t, i = np.nonzero(_b.ok); f = PARTS[k](_b)
    for n, x in f.items():
        np.save(f"{out}/r_{n}.npy", ranks(_b, np.asarray(x, np.float32))[t, i])
        if n == "vol60":
            np.save(f"{out}/vol60.npy", np.asarray(x, np.float32)[t, i])                                    # 未轉名次的波動，用來計「每單位風險」的回報
    return list(f)


def save(b, vix, out, workers=3):
    """只存「成分股 × 日」那些格：rows.npz 記錄第幾日、第幾隻；其他檔案次序相同。"""
    global _b; os.makedirs(out, exist_ok=True); _b = b; t, i = np.nonzero(b.ok); np.savez(f"{out}/rows.npz", t=t.astype(np.int32), i=i.astype(np.int32), full=b.full[t, i])
    np.savez(f"{out}/base.npz", **{k: getattr(b, k) for k in ("AO", "AH", "AL", "AC", "PX", "DV", "trade", "member", "last", "days", "names")}); market(b, vix).to_pickle(f"{out}/market.pkl")
    for h in HOLDS:
        np.save(f"{out}/y{h}.npy", forward(b, h)[t, i])
    with ProcessPoolExecutor(workers) as ex:
        done = [n for f in ex.map(_part, [(k, out) for k in range(len(PARTS))]) for n in f]
    assert sorted(done) == sorted(FEATURES); print("完成：", len(b.days), "日", len(t), "格", len(done), "項資料")


def load(path):
    z = np.load(f"{path}/base.npz"); return prepare(SimpleNamespace(**{k: z[k] for k in z.files}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--raw", required=True); ap.add_argument("--out", required=True); ap.add_argument("--start", default="1995-06-01"); a = ap.parse_args()
    if not os.path.exists(f"{a.raw}/vix.csv"):
        urllib.request.urlretrieve(VIX_URL, f"{a.raw}/vix.csv")
    save(build(a.raw, a.start), read_vix(f"{a.raw}/vix.csv"), a.out)
