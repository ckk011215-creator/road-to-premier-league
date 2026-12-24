"""短線正股策略：回測引擎及挑選程序。規則見 SHORT_TERM.md。

時間：t 日收市計訊號，t+1 日開市成交（沒有開市價就用當日收市價）。最多持有 K 隻，每隻佔 1/K，中途不再平衡。
用法：python stock_swing.py select --data stocks.npz      只用 2020 年或之前的數據，選出最終版本
      python stock_swing.py final --data stocks.npz       最終版本凍結之後才執行一次：鎖定期
      python stock_swing.py small --data stocks.npz --capital 英鎊金額    鎖定期打開之後：小額戶口收費、過去所有 7 日時段
"""
import argparse, itertools, json, os
import numpy as np, pandas as pd
from numba import njit

HERE = os.path.dirname(os.path.abspath(__file__))
DEV, VAL, HOLD = ("2002-01-01", "2012-12-31"), ("2013-01-01", "2020-12-31"), ("2021-01-01", None)
COST, K = 0.0010, 5
GRID = {
    "D": dict(level=(5, 10), exit=(5, 10)),
    "Q": dict(level=(5, 10), exit=(5, 10)),
    "R": dict(n=(5, 10), trend=(0, 1)),
    "M": dict(n=(20, 60, 126), every=(5, 10)),
    "B": dict(n=(50, 250), hold=(5, 10, 15)),
    "G": dict(rise=(5, 8), hold=(5, 10, 15)),
}


class Panel:
    def __init__(self, path, until=None):
        z = np.load(path); self.days = z["days"]; T = len(self.days) if until is None else int(np.searchsorted(self.days, until, side="right"))
        self.days, self.names = self.days[:T], z["names"]; self.AC, self.AO, self.PX = (z[k][:T].astype(np.float64) for k in ("AC", "AO", "PX"))
        self.trade, self.member = z["trade"][:T], z["member"][:T].copy(); self.last = np.minimum(z["last"], T - 1); self.spy = list(self.names).index("SPY"); self.member[:, self.spy] = False
        c = pd.DataFrame(self.AC); r = c.pct_change(fill_method=None); self.ret1 = r.to_numpy()
        self.sma = {n: c.rolling(n).mean().to_numpy() for n in (5, 10, 200)}
        self.chg = {n: (c / c.shift(n) - 1).to_numpy() for n in (5, 10, 20, 60, 126)}
        self.new_high = {n: (c >= c.rolling(n).max()).to_numpy() for n in (50, 250)}
        up, dn = r.clip(lower=0) * 0 + c.diff().clip(lower=0), (-c.diff()).clip(lower=0)
        a, b = up.ewm(alpha=.5, adjust=False).mean(), dn.ewm(alpha=.5, adjust=False).mean(); self.rsi = (100 * a / (a + b)).fillna(50).to_numpy()
        vol = r.rolling(60).std().to_numpy(); old = np.isfinite(c.shift(251).to_numpy())
        self.ok = self.member & self.trade & old                                   # 當日可以選的公司：成分股、有真實成交、最少一年歷史
        self.calm = vol <= np.nanmedian(np.where(self.ok, vol, np.nan), axis=1, keepdims=True) if T else vol
        self.bull = self.AC[:, self.spy] > self.sma[200][:, self.spy]

    def span(self, window):
        return int(np.searchsorted(self.days, window[0])), len(self.days) if window[1] is None else int(np.searchsorted(self.days, window[1], side="right"))

    def signal(self, fam, p):
        """傳回 (可買, 排名分數（愈細愈先）, 賣出訊號, 最長持有日數, 每隔幾日換一次；0 代表不定期)。"""
        above = self.AC > self.sma[200]; never = np.zeros(self.AC.shape, bool)
        if fam in "DQ":
            can = self.ok & above & (self.rsi < p["level"]); can = can & self.calm if fam == "Q" else can
            return can, self.rsi, self.AC > self.sma[p["exit"]], 10, 0
        if fam == "R":
            return self.ok & (above if p["trend"] else True), self.chg[p["n"]], never, 10 ** 6, 5
        if fam == "M":
            return self.ok & (self.chg[p["n"]] > 0), -self.chg[p["n"]], never, 10 ** 6, p["every"]
        if fam == "B":
            return self.ok & self.new_high[p["n"]] & (self.ret1 > 0), -self.ret1, never, p["hold"], 0
        return self.ok & above & (self.ret1 >= p["rise"] / 100), -self.ret1, never, p["hold"], 0

    def run(self, fam, p, window, cost=COST, k=K, capital=0.0):
        i0, i1 = self.span(window); out = simulate(self.AC, self.AO, self.PX, self.trade, self.last, self.bull, *self.signal(fam, p), k, cost, capital, i0, i1)
        return Run(self, i0, i1, *out)


@njit(cache=True)
def commission(value, shares, pct, capital):
    """capital 為 0：按百分比。否則按 IBKR 美股階梯式收費（每股 0.0035 美元，最低 0.35 美元，上限 1%），另加 pct 作滑價。"""
    if capital <= 0:
        return value * pct
    return min(max(0.35, 0.0035 * shares), 0.01 * value) + value * pct


@njit(cache=True)
def simulate(AC, AO, PX, trade, last, bull, can, score, leave, maxhold, every, k, cost, capital, i0, i1):
    N = AC.shape[1]; n = i1 - i0; ret = np.zeros(n); expo = np.zeros(n); paid = 0.0; exitcost = 0.0; log = []
    cash = capital if capital > 0 else 1.0; prev = cash; sh = np.zeros(N); since = np.zeros(N, np.int64); px0 = np.zeros(N); sell = np.zeros(N, np.bool_); buy = np.full(k, -1)
    for t in range(i0 - 1, i1):
        if t >= i0:
            for i in range(N):                                   # 開市：先賣
                if sh[i] > 0 and (sell[i] or t > last[i]):
                    gone = t > last[i]
                    if not (gone or trade[t, i]):
                        continue                                 # 停牌：等下一個真實成交價
                    p = AC[t, i] if gone or np.isnan(AO[t, i]) else AO[t, i]; v = sh[i] * p
                    c = 0.0 if gone else commission(v, v / PX[t, i], cost, capital)
                    cash += v - c; paid += c / prev; log.append((since[i], t, i, p / px0[i] - 1)); sh[i] = 0; sell[i] = False
            eq = cash
            for i in range(N):
                if sh[i] > 0:
                    eq += sh[i] * (AO[t, i] if not np.isnan(AO[t, i]) else AC[t - 1, i])
            for j in range(k):                                   # 再買
                i = buy[j]
                if i >= 0 and sh[i] == 0 and trade[t, i]:
                    p = AC[t, i] if np.isnan(AO[t, i]) else AO[t, i]; v = min(eq / k, cash)
                    c = commission(v, v / PX[t, i], cost, capital); v = min(v, cash - c)
                    if v > 1e-9 * eq:
                        sh[i] = v / p; cash -= v + c; paid += c / prev; since[i] = t; px0[i] = p
            eq = cash; inv = 0.0
            for i in range(N):
                if sh[i] > 0:
                    inv += sh[i] * AC[t, i]
            eq += inv; ret[t - i0] = eq / prev - 1; expo[t - i0] = inv / eq; prev = eq
        buy[:] = -1; rotate = every > 0 and (t - i0 + 1) % every == 0  # 收市：決定明日買賣
        if every > 0 and not rotate:
            continue
        held = 0
        for i in range(N):
            if sh[i] > 0:
                if every == 0 and (leave[t, i] or t - since[i] + 1 >= maxhold):
                    sell[i] = True
                held += not sell[i]
        room = k if every > 0 else k - held; got = 0
        if bull[t]:
            taken = np.zeros(N, np.bool_)
            while got < room:
                b = -1
                for i in range(N):
                    if can[t, i] and not taken[i] and (every > 0 or sh[i] == 0) and not np.isnan(score[t, i]) and (b < 0 or score[t, i] < score[t, b]):
                        b = i
                if b < 0:
                    break
                taken[b] = True; buy[got] = b; got += 1
        if every > 0:
            for i in range(N):
                if sh[i] > 0:
                    sell[i] = True
            for j in range(got):
                if sh[buy[j]] > 0:
                    sell[buy[j]] = False; buy[j] = -1
    for i in range(N):
        if sh[i] > 0:
            log.append((since[i], -1, i, AC[i1 - 1, i] / px0[i] - 1))   # -1：完結時仍然持有
            v = sh[i] * AC[i1 - 1, i]; exitcost += commission(v, v / PX[i1 - 1, i], cost, capital)
    return ret, expo, paid, log, exitcost / prev


class Run:
    def __init__(self, pn, i0, i1, ret, expo, paid, log, exitcost):
        self.ret, self.expo, self.paid = pd.Series(ret, pd.DatetimeIndex(pn.days[i0:i1])), expo, paid; self.pn, self.i0, self.i1, self.exitcost = pn, i0, i1, exitcost   # exitcost：最後一日全部賣出要付的收費（佔資產比例）
        self.log, self.held = [x for x in log if x[1] >= 0], [x for x in log if x[1] < 0]

    def stats(self):
        g = np.array([x[3] for x in self.log]); d = np.array([x[1] - x[0] for x in self.log]); y = len(self.ret) / 252
        return dict(stats(self.ret), exposure=float(self.expo.mean()), cost_yr=self.paid / y, trades_yr=len(g) / y, hold=float(d.mean()) if len(d) else np.nan,
                    win=float((g > 0).mean()) if len(g) else np.nan, avg_trade=float(g.mean()) if len(g) else np.nan)


def stats(ret):
    nav = (1 + ret).cumprod(); y = len(ret) / 252; dd = nav / np.maximum(nav.cummax(), 1) - 1
    return dict(cagr=float(nav.iloc[-1] ** (1 / y) - 1), vol=float(ret.std() * 252 ** .5), sharpe=float(ret.mean() / ret.std() * 252 ** .5) if ret.std() > 0 else 0.0, maxdd=float(dd.min()), growth=float(nav.iloc[-1]))


def versions(fam):
    g = GRID[fam]; return [dict(zip(g, v)) for v in itertools.product(*g.values())]


def neighbours(fam, p):
    out = [p]
    for key, vals in GRID[fam].items():
        i = vals.index(p[key]); out += [dict(p, **{key: vals[j]}) for j in (i - 1, i + 1) if 0 <= j < len(vals)]
    return out


def name(fam, p):
    return fam + "(" + ",".join(f"{k}={v}" for k, v in p.items()) + ")"


def half(a, b):
    nav = ((1 + a).cumprod() + (1 + b).cumprod()) / 2; r = nav.pct_change(); r.iloc[0] = nav.iloc[0] - 1; return r


def basket(pn, trades, i0, i1, cost=COST, k=K):
    """由買賣清單直接砌出每日回報（每隻固定 1/k）。真實選股及隨機選股用同一條算式，才可以公平比較。"""
    e, x, j = (np.array([t[c] for t in trades], np.int64) for c in range(3)); return pd.Series(_basket(pn.AC, pn.AO, e, x, j, i0, i1, cost, k), pd.DatetimeIndex(pn.days[i0:i1]))


@njit(cache=True)
def _basket(AC, AO, e, x, j, i0, i1, cost, k):
    r = np.zeros(i1 - i0)
    for n in range(len(e)):
        a, b, i = e[n], x[n], j[n]; p = AC[a, i] if np.isnan(AO[a, i]) else AO[a, i]; r[a - i0] += AC[a, i] / p - 1 - cost
        for t in range(a + 1, (b if b >= 0 else i1)):
            r[t - i0] += AC[t, i] / AC[t - 1, i] - 1
        if b >= 0:
            q = AC[b, i] if np.isnan(AO[b, i]) else AO[b, i]; r[b - i0] += q / AC[b - 1, i] - 1 - cost
    return r / k


def random_picks(pn, run, times=1000, seed=7):
    """同一日、同樣數目、同樣持有日數，但改為在當日成分股之中隨機抽。"""
    rng = np.random.default_rng(seed); tr = run.log + run.held; pool = {e: np.flatnonzero(pn.ok[e - 1] & pn.trade[e]) for e in {t[0] for t in tr}}; out = []
    for _ in range(times):
        r = basket(pn, [(e, x, rng.choice(pool[e])) for e, x, _, _ in tr], run.i0, run.i1); out.append((r.mean() / r.std() * 252 ** .5, (1 + r).prod() ** (252 / len(r)) - 1))
    return np.array(out)


def seven_days(pn, fam, p, start, capital, cost, n=7):
    """由每一個可能的日子開始，用現金起步行 n 個交易日，傳回最後一日全部賣出後的回報。"""
    i0 = int(np.searchsorted(pn.days, start)); sig = pn.signal(fam, p); a = np.zeros(len(pn.days) - i0 - n + 1); traded = np.zeros(len(a))
    for s in range(len(a)):
        ret, expo, paid, log, out = simulate(pn.AC, pn.AO, pn.PX, pn.trade, pn.last, pn.bull, *sig, K, cost, capital, i0 + s, i0 + s + n); a[s] = np.prod(1 + ret) * (1 - out) - 1; traded[s] = len(log)
    return a, traded


def select(path):
    pn = Panel(path, until=VAL[1]); table, champs = [], {}
    for fam in GRID:
        st = {name(fam, p): pn.run(fam, p, DEV).stats() for p in versions(fam)}; best = None
        for p in versions(fam):
            s = st[name(fam, p)]; score = float(np.mean([st[name(fam, q)]["sharpe"] for q in neighbours(fam, p)])); ok = s["hold"] <= 15 and s["trades_yr"] >= 6 and s["maxdd"] >= -.30
            table.append(dict(fam=fam, params=p, score=score, eligible=bool(ok), **s))
            if ok and (best is None or score > best[0]):
                best = (score, p)
        if best:
            champs[fam] = best
    order = sorted(champs, key=lambda f: -champs[f][0]); res = {}; runs = {f: (pn.run(f, champs[f][1], DEV), pn.run(f, champs[f][1], VAL)) for f in champs}
    for f in order:
        res[f] = dict(params=champs[f][1], dev=runs[f][0].stats(), val=runs[f][1].stats())
    if len(order) > 1:
        a, b = order[:2]; res["C"] = dict(params=[a, b], dev=stats(half(runs[a][0].ret, runs[b][0].ret)), val=stats(half(runs[a][1].ret, runs[b][1].ret)))
    spy = pd.Series(pn.ret1[:, pn.spy], pd.DatetimeIndex(pn.days)); bench = dict(dev=stats(spy.loc[DEV[0]:DEV[1]]), val=stats(spy.loc[VAL[0]:VAL[1]]))
    return dict(data_until=str(pn.days[-1]), tried=len(table), table=table, order=order, champions=res, index=bench, winner=max(res, key=lambda f: res[f]["val"]["sharpe"]) if res else None)


def final(path, window=HOLD, fx=1.2737):
    """fx：1 英鎊兌美元（2026-12-23），只影響最低收費佔成交額的比例。"""
    fam, p = json.load(open(f"{HERE}/results/stock_swing_select.json"))["winner"], None; p = json.load(open(f"{HERE}/results/stock_swing_select.json"))["champions"][fam]["params"]
    pn = Panel(path); run = pn.run(fam, p, window); spy = pd.Series(pn.ret1[:, pn.spy], pd.DatetimeIndex(pn.days)); mkt = spy.loc[run.ret.index[0]:run.ret.index[-1]]
    rnd = random_picks(pn, run); same = basket(pn, run.log + run.held, run.i0, run.i1); own = same.mean() / same.std() * 252 ** .5; flat = mkt * run.expo.mean()
    res = dict(version=[fam, p], days=[str(pn.days[run.i0]), str(pn.days[run.i1 - 1])], model=run.stats(), index=stats(mkt), same_exposure_index=stats(flat),
               random=dict(times=len(rnd), beat=float((own > rnd[:, 0]).mean()), sharpe=[float(x) for x in np.percentile(rnd[:, 0], [5, 50, 95])], cagr=[float(x) for x in np.percentile(rnd[:, 1], [5, 50, 95])], own_sharpe=float(own)),
               by_year={str(y): [float((1 + g).prod() - 1), float((1 + mkt[mkt.index.year == y]).prod() - 1)] for y, g in run.ret.groupby(run.ret.index.year)})
    b = res["model"]["sharpe"]; res["passed"] = dict(positive=b > 0, beats_random=res["random"]["beat"] >= .9, beats_same_exposure=b > res["same_exposure_index"]["sharpe"]); res["useful"] = all(res["passed"].values())
    return pn, fam, p, res


def small(path, capital, fx=1.2737, sizes=(50, 100, 160, 250, 500, 1000, 2500, 5000, 10000)):
    """資金多少對結果的影響，以及由任何一日開始行 7 個交易日的結果分佈。美元計，不計匯率升跌。"""
    sel = json.load(open(f"{HERE}/results/stock_swing_select.json")); fam = sel["winner"]; p = sel["champions"][fam]["params"]; pn = Panel(path); keep = ("cagr", "maxdd", "cost_yr", "growth")
    both = lambda **k: {w: {q: x[q] for q in keep} for w, x in (("all", pn.run(fam, p, (DEV[0], None), **k).stats()), ("since2021", pn.run(fam, p, HOLD, **k).stats()))}
    fees = {str(g): both(cost=.0005, capital=g * fx) for g in sizes}; fees["free"], fees["zero"] = both(cost=.0020), both(cost=0.0)
    every = {name(f, q): pn.run(f, q, HOLD, cost=.0005, capital=capital * fx).stats()["cagr"] for f in GRID for q in versions(f)}      # 只作描述，不用來揀版本
    week, year = {}, str(pn.days[-1])[:4]
    for key, cap, cost in (("ibkr", capital * fx, .0008), ("free", 0.0, .0020)):                      # 0.05% 滑價，加 0.03%／0.15% 兌換費
        r, _ = seven_days(pn, fam, p, DEV[0], cap, cost); h, edge = np.histogram(np.clip(r, -.15, .15), np.arange(-.155, .156, .01)); flat = np.abs(r) < 1e-9
        week[key] = dict(windows=len(r), pct={str(q): float(np.percentile(r, q)) for q in (5, 25, 50, 75, 95)}, mean=float(r.mean()), worst=float(r.min()), best=float(r.max()), loss=float((r[~flat] < 0).sum() / len(r)), gain=float((r[~flat] > 0).sum() / len(r)), flat=float(flat.mean()), hist=[[round(float(e) + .005, 3), int(c)] for e, c in zip(edge, h)])
        i0 = int(np.searchsorted(pn.days, DEV[0])); ends = range(len(pn.days) - 1, i0 + 6, -7); week[key]["latest"] = [[str(pn.days[e - 6]), str(pn.days[e]), float(r[e - 6 - i0]), float(pn.AC[e, pn.spy] / pn.AO[e - 6, pn.spy] - 1)] for e in ends if str(pn.days[e - 6])[:4] == year][::-1]
    return dict(version=[fam, p], capital=capital, fx=fx, data_until=str(pn.days[-1]), fees=fees, profitable=dict(tried=len(every), positive=sum(v > 0 for v in every.values()), best=max(every, key=every.get), best_cagr=max(every.values()), all=every), week=week)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["select", "final", "small"]); ap.add_argument("--data", required=True); ap.add_argument("--dry", action="store_true", help="用 VAL 試行最後考驗的程式，不碰鎖定期"); ap.add_argument("--capital", type=float, help="只供 small 使用（英鎊）"); a = ap.parse_args()
    keys = ("cagr", "sharpe", "maxdd", "exposure", "trades_yr", "hold", "win", "avg_trade", "cost_yr"); f = lambda s: " ".join(f"{k}={s[k]:.4f}" if k == "avg_trade" else f"{k}={s[k]:.3f}" for k in keys if k in s)
    if a.stage == "select":
        r = select(a.data); json.dump(r, open(f"{HERE}/results/stock_swing_select.json", "w"), ensure_ascii=False, indent=1)
        print("數據只讀到", r["data_until"], "；版本", r["tried"], "合資格", sum(x["eligible"] for x in r["table"]))
        for x in r["table"]:
            print(f"{name(x['fam'], x['params']):26s} 分數 {x['score']:.2f} {'✓' if x['eligible'] else '✗'} {f(x)}")
        for k, v in r["champions"].items():
            print(f"\n{k} {v['params']}\n  DEV {f(v['dev'])}\n  VAL {f(v['val'])}")
        print("\n大市 DEV", f(r["index"]["dev"]), "\n大市 VAL", f(r["index"]["val"]), "\n最終版本：", r["winner"])
    elif a.stage == "small":
        r = small(a.data, a.capital); json.dump(r, open(f"{HERE}/results/stock_swing_small.json", "w"), ensure_ascii=False, indent=1)
        for k, v in r["fees"].items():
            print(k, {w: {q: round(x, 3) for q, x in y.items()} for w, y in v.items()})
        print("2021 年起扣除收費後賺錢的版本", r["profitable"]["positive"], "/", r["profitable"]["tried"], "最好", r["profitable"]["best"], round(r["profitable"]["best_cagr"], 3))
        for k, v in r["week"].items():
            print(k, v["windows"], "個時段", {q: round(a.capital * (1 + x), 2) for q, x in v["pct"].items()}, "平均", round(a.capital * (1 + v["mean"]), 2), "蝕", round(v["loss"], 3), "賺", round(v["gain"], 3), "無交易", round(v["flat"], 3), "最差／最好", round(a.capital * (1 + v["worst"]), 2), round(a.capital * (1 + v["best"]), 2)); print("  今年", [(x[0], round(100 * x[2], 1), round(100 * x[3], 1)) for x in v["latest"]])
    else:
        pn, fam, p, r = final(a.data, VAL if a.dry else HOLD); print("段", r["days"], name(fam, p)); print("模型    ", f(r["model"])); print("大市    ", f(r["index"])); print("同等持倉大市", f(r["same_exposure_index"]))
        print("隨機選股 1000 次：", r["random"]); print("逐年 [模型, 大市]：", {k: [round(x, 3) for x in v] for k, v in r["by_year"].items()}); print("條件", r["passed"], "→ 有用" if r["useful"] else "→ 未證明有用")
        if not a.dry:
            json.dump(r, open(f"{HERE}/results/stock_swing_holdout.json", "w"), ensure_ascii=False, indent=1)
