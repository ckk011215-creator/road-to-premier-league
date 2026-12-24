"""Backtest engine shared by every research script.

Timing: a target weight computed from closes up to day t is traded at the close of day t+1.
Uninvested money earns the T-bill rate. Long only, no leverage: weights are clipped to sum to at most 1.
"""
import numpy as np, pandas as pd
from numba import njit

LOOKBACKS = (21, 42, 63, 126, 189, 252)
HYST = (0.0, 0.01, 0.02, 0.03)
ANN = 252


@njit(cache=True)
def _hysteresis(px, sma, h):
    out = np.zeros(len(px)); on = 0.0
    for t in range(len(px)):
        if np.isnan(sma[t]) or np.isnan(px[t]):
            on = 0.0
        elif px[t] > sma[t] * (1 + h):
            on = 1.0
        elif px[t] < sma[t] * (1 - h):
            on = 0.0
        out[t] = on
    return out


class World:
    """Price panel turned into everything the simulator needs. px: index levels (NaN before listing)."""

    def __init__(self, px, cash, cost, name=""):
        px = px.astype(float)
        self.name, self.index, self.assets = name, px.index, list(px.columns)
        r = px.pct_change(fill_method=None)
        self.R = r.fillna(0).to_numpy()
        self.C = np.asarray(cash.reindex(px.index).fillna(0), float)
        self.cost = np.asarray(cost, float)
        T, N = self.R.shape
        cum_cash = np.cumprod(1 + self.C)
        self.MA = np.zeros((len(HYST), T, N, len(LOOKBACKS))); self.MOM = np.zeros((T, N, len(LOOKBACKS)))
        for j, L in enumerate(LOOKBACKS):
            sma = px.rolling(L).mean().to_numpy(); past = px.shift(L).to_numpy()
            cg = np.full(T, np.nan); cg[L:] = cum_cash[L:] / cum_cash[:-L]
            for i in range(N):
                for k, h in enumerate(HYST):
                    self.MA[k, :, i, j] = _hysteresis(px.iloc[:, i].to_numpy(), sma[:, i], h)
                with np.errstate(invalid="ignore"):
                    self.MOM[:, i, j] = np.nan_to_num((px.iloc[:, i].to_numpy() / past[:, i]) > cg)
        self.VOL = np.stack([(r.ewm(halflife=hl, min_periods=40).std() * np.sqrt(ANN)).to_numpy() for hl in (15, 45)])
        self.MED = r.ewm(halflife=45, min_periods=40).std().mul(np.sqrt(ANN)).expanding(60).median().to_numpy()
        self.LISTED = px.notna().to_numpy().astype(float)

    def window(self, start, end):
        i0 = 0 if start is None else self.index.searchsorted(pd.Timestamp(start))
        i1 = len(self.index) if end is None else self.index.searchsorted(pd.Timestamp(end), side="right")
        return i0, i1

    def sim(self, p, i0, i1):
        lw = np.asarray(p["lw"], float)
        return simulate(self.R, self.C, self.MA[p["hyst"]], self.MOM, lw / lw.sum(), p["alpha"], p.get("timing", True), self.LISTED,
                        self.VOL[p["volhl"]], self.MED, np.asarray(p["b"], float), p["vmult"], p["floor"], p["pvol"], p["band"], p["freq"],
                        p.get("offset", 0), self.cost * p.get("costx", 1.0), p["dd0"], p["ddk"], i0, i1, p.get("lag", 1))

    def run(self, p, start=None, end=None):
        """Simulate parameter dict p and return a Result for [start, end]. The simulation always starts cold at `start`."""
        i0, i1 = self.window(start, end)
        rets, turn, W = self.sim(p, i0, i1)
        return Result(pd.Series(rets, self.index[i0:i1]), pd.Series(self.C[i0:i1], self.index[i0:i1]), turn, pd.DataFrame(W, self.index[i0:i1], self.assets))


@njit(cache=True)
def simulate(R, C, MA, MOM, lw, alpha, timing, listed, vol, med, b, vmult, floor, pvol, band, freq, offset, cost, dd0, ddk, i0, i1, lag):
    N = R.shape[1]; n = i1 - i0
    out = np.zeros(n); W = np.zeros((n, N)); L = len(lw)
    h = np.zeros(N); queue = np.zeros((lag + 1, N)); cov = np.zeros((N, N)); lam = 0.5 ** (1 / 45.0)
    nav = 1.0; peak = 1.0; turn = 0.0; w = np.zeros(N); use_cov = pvol < 5
    for t in range(max(0, i0 - 250) if use_cov else i0, i0):  # covariance warm-up
        for i in range(N):
            for j in range(N):
                cov[i, j] = lam * cov[i, j] + (1 - lam) * R[t, i] * R[t, j]
    for k in range(n + 1):
        t = i0 + k - 1  # decide at close t, trade at close t+lag
        if t >= 0:
            s = 0.0
            for i in range(N):
                w[i] = 0.0
                if b[i] == 0 or listed[t, i] == 0:
                    continue
                g = 1.0
                if timing:
                    g = 0.0
                    for j in range(L):
                        g += lw[j] * (alpha * MA[t, i, j] + (1 - alpha) * MOM[t, i, j])
                x = b[i] * (floor + (1 - floor) * g)
                if vmult < 50 and vol[t, i] > 0 and med[t, i] > 0:
                    x *= min(1.0, vmult * med[t, i] / vol[t, i])
                w[i] = x if x > 1e-9 else 0.0; s += w[i]
            if use_cov:
                v = 0.0
                for i in range(N):
                    for j in range(N):
                        v += w[i] * w[j] * cov[i, j]
                v = np.sqrt(max(v, 0.0) * ANN)
                if v > pvol:
                    for i in range(N):
                        w[i] *= pvol / v
            dd = 1 - nav / peak
            if ddk > 0 and dd > dd0:
                x = max(0.0, 1 - ddk * (dd - dd0) / 0.05)
                for i in range(N):
                    w[i] *= x
            s = 0.0
            for i in range(N):
                s += w[i]
            for i in range(N):
                queue[k % (lag + 1), i] = w[i] / s if s > 1 else w[i]
        if k == n:
            break
        t = i0 + k
        pr = C[t]
        for i in range(N):
            pr += h[i] * (R[t, i] - C[t])
        for i in range(N):
            h[i] = h[i] * (1 + R[t, i]) / (1 + pr)
        c = 0.0
        if k >= lag - 1 and (k + offset) % freq == 0:
            q = (k - lag + 1) % (lag + 1); s = 0.0
            for i in range(N):
                d = abs(h[i] - queue[q, i])
                if d > band or (queue[q, i] == 0 and h[i] > 0):
                    c += d * cost[i]; turn += d; h[i] = queue[q, i]
                s += h[i]
            if s > 1:
                for i in range(N):
                    h[i] /= s
        ret = (1 + pr) * (1 - c) - 1
        nav *= 1 + ret; peak = max(peak, nav)
        out[k] = ret
        for i in range(N):
            W[k, i] = h[i]
            for j in range(N if use_cov else 0):
                cov[i, j] = lam * cov[i, j] + (1 - lam) * R[t, i] * R[t, j]
    return out, turn / (n / ANN), W


class Result:
    def __init__(self, ret, cash, turnover, weights=None):
        self.ret, self.cash, self.turnover, self.weights = ret, cash, turnover, weights

    def stats(self):
        return stats(self.ret, self.cash, self.turnover)


def stats(ret, cash=None, turnover=np.nan):
    ret = ret.dropna(); nav = (1 + ret).cumprod(); yrs = (ret.index[-1] - ret.index[0]).days / 365.25
    per = len(ret) / yrs; dd = nav / np.maximum(nav.cummax(), 1) - 1
    cash = ret * 0 if cash is None else cash.reindex(ret.index).fillna(0)
    ex = ret - cash; under = (dd < 0).astype(int); run = under.groupby((under == 0).cumsum()).cumsum()
    y12 = nav.pct_change(int(per)).dropna()
    return dict(cagr=nav.iloc[-1] ** (1 / yrs) - 1, vol=ret.std() * per ** .5, sharpe=ex.mean() / ex.std() * per ** .5 if ex.std() > 1e-9 else 0.0,
                maxdd=dd.min(), ulcer=(dd ** 2).mean() ** .5, worst12m=y12.min() if len(y12) else np.nan,
                longest_underwater_yrs=run.max() / per, turnover=turnover, growth=nav.iloc[-1])


STATIC = dict(timing=False, lw=[1] * 6, alpha=1.0, hyst=0, volhl=1, vmult=99, floor=1.0, pvol=9, dd0=1.0, ddk=0.0, freq=21, band=0.0)
V0_RULES = dict(lw=[0, 0, 1, 1, 1, 1], alpha=1.0, hyst=0, volhl=1, vmult=99, floor=0.0, pvol=9, dd0=1.0, ddk=0.0, freq=5, band=0.02)
CORE = ["SPY", "EFA", "EEM", "IEF", "TLT", "GLD", "DBC", "VNQ"]
V0 = dict(V0_RULES, b=[.35, .15, 0, .30, 0, .15, .05, 0])
ETF_COST, BTC_COST = 0.0010, 0.0050


def load(data):
    rd = lambda f: pd.read_csv(f"{data}/{f}", parse_dates=["date"], index_col="date")
    etf, us, wd, cr = rd("etf.csv"), rd("us_long_returns.csv"), rd("world.csv"), rd("crypto.csv")
    worlds = {"ETF": World(etf[CORE], etf["CASH"], [ETF_COST] * 8, "ETF")}
    lv = (1 + us[["SP500", "UST10"]]).cumprod().where(us[["SP500", "UST10"]].notna())
    worlds["US"] = World(lv, us["CASH"], [ETF_COST] * 2, "US")
    daily_cash = us["CASH"]
    for m in wd.columns:
        s = wd[m].dropna(); s = s[s > 0]
        yearly = (daily_cash.rolling(252).sum() / 252).reindex(s.index, method="ffill").fillna(0)
        worlds[m] = World(s.to_frame(), yearly, [ETF_COST], m)
    return worlds, etf, us, cr
