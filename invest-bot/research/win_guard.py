"""短線勝率研究，第四十至四十三輪改進：賣出方法及真實情況。規則見 WIN_RATE.md「第四十至四十三輪改進」。

用法：python win_guard.py guard --data win_data 的輸出 --out win_filings 的輸出      第四十輪：升過之後保本
      python win_guard.py account … --span old 或 new                               第四十一輪：保本方法的戶口，要先完成第四十輪
      python win_guard.py late …                                                    第四十二輪：遲些才落單，只作描述
      python win_guard.py pounds … --rates 歐洲央行匯率檔案                         第四十三輪：用英鎊計算，只作描述
結果寫入 results/win_rate_entry.json。
"""
import argparse, functools, warnings
import numpy as np, pandas as pd
import win_entry as E, win_fresh as V, win_next as N, win_quick as Q, win_rate as R, win_short as H, win_steady as Y

OLD, NEW, NOW, FULL, HOLD = N.OLD, N.NEW, N.NOW, "持有滿 60 日", 60; TWICE = 2 * .35 / (R.CAPITAL * R.FX)                                          # 分兩次賣出，多一次最低收費
GUARDS = {"升過 3%，跌返至升 1% 賣出": dict(arm=.03, floor=.01), "升過 5%，跌返至升 1% 賣出": dict(arm=.05, floor=.01), "升過 7.5%，跌返至升 1% 賣出": dict(arm=.075, floor=.01), "升過 10%，跌返至升 5% 賣出": dict(arm=.1, floor=.05), "升過 5%，由最高價回落 4% 賣出": dict(arm=.05, floor=.01, trail=.04),
          "一半升 5% 就賣，另一半持有滿 60 日": dict(arm=.05, half=True), "一半升 5% 就賣，另一半跌返至升 1% 賣出": dict(arm=.05, floor=.01, half=True)}
WHEN = {"次日開市（現有）": (0, False), "次日收市": (0, True)} | {f"遲 {n} 個交易日": (n, False) for n in (1, 2, 5, 10)}; TAX = .15                  # 第四十二、四十三輪
DOLLARS, TAXED, POUNDS = "美元（現有計法）", "美元，扣除股息稅", "英鎊，扣除股息稅"


# ---------------------------------------------------------------- 第四十輪

def leave(b, t, i, hold, arm, floor=None, trail=0., half=False):
    """t 日收市決定，次日開市買入。arm：最高價升過多少就啟動；floor：啟動之後的下一個交易日起，跌到買入價加這個百分比就賣出；trail：賣出位跟住啟動以來的最高價上移，相差這個百分比；
    half：啟動時先賣一半。一直沒有賣出的部分，持有滿 hold 日後在開市賣出。傳回（未扣費回報, 持有日數；分兩次賣出就按份額平均）。"""
    d = t + 1; p = E.price(b, d, i); goal = p * (1 + arm); sold, got, held, top, on = (np.zeros(len(t)) for _ in range(5)); on = on > 0
    for x in range(hold):
        go, h, l, o = b.trade[d + x, i], b.AH[d + x, i], b.AL[d + x, i], b.AO[d + x, i]
        if floor is not None:
            stop = np.maximum(p * (1 + floor), top * (1 - trail)) if trail else p * (1 + floor); out = on & (sold < 1) & go & (l <= stop); w = np.where(out, 1 - sold, 0); got += w * np.where(np.isfinite(o), np.minimum(o, stop), stop); held += w * (x + 1); sold += w
        new = ~on & go & (h >= goal)
        if half:
            w = np.where(new, .5, 0); got += w * np.maximum(np.where(np.isfinite(o) & (x > 0), o, p), goal); held += w * (x + 1); sold += w
        on |= new; top = np.where(on & go & np.isfinite(h), np.maximum(top, h), top)
    return (got + (1 - sold) * E.price(b, d + hold, i)) / p - 1, held + (1 - sold) * hold


def sales(pn, t, e, i, p, arm, floor=None, trail=0., half=False):
    """戶口模擬用的同一規則：t 日開市以 p 買入，e 日開市之前的盤中賣出 [(日子, 成交價, 份額)]。"""
    A, L, O, go = (x[t:e, i] for x in (pn.AH, pn.AL, pn.AO, pn.trade)); up = go & (A >= p * (1 + arm)); r = []
    if not up.any():
        return r
    a = int(np.argmax(up))
    if half:
        r.append((t + a, float(max(O[a] if a and np.isfinite(O[a]) else p, p * (1 + arm))), .5))
    if floor is not None and a + 1 < e - t:
        top = np.maximum.accumulate(np.where(go & np.isfinite(A), A, 0)[a:-1]); stop = np.maximum(p * (1 + floor), top * (1 - trail) if trail else 0 * top); hit = go[a + 1:] & (L[a + 1:] <= stop)
        if hit.any():
            x = int(np.argmax(hit)); o = O[a + 1 + x]; r.append((t + a + 1 + x, float(min(o, stop[x]) if np.isfinite(o) else stop[x]), .5 if half else 1.))
    return r


def between(curve, win, w="net_win", n="net"):
    """固定止賺的曲線：同一勝率之下的每宗平均，以直線插值。"""
    return float(np.interp(win, *zip(*sorted((v[w], v[n]) for v in curve))))


def guard(p):
    b, (two, crowd) = p.b, E.picks(p, HOLD); line = {n: Q.deal(p, two, crowd, None, HOLD, take, N.COST) for n, take in Q.STEPS.items()}; r = {FULL: line["不設止賺"]}
    for n, way in GUARDS.items():
        (x, held), (y, _) = (leave(b, t, i, HOLD, **way) for t, i in (two, crowd)); r[n] = Q.measure(b.days, two[0], crowd[0], x, y, held, N.COST + TWICE * way.get("half", False), HOLD)
        for k, v in r[n].items():
            c = [x[k] for x in line.values()]; v |= dict(better=v["net"] - between(c, v["net_win"]), pool_better=v["pool_net"] - between(c, v["pool_win"], "pool_win", "pool_net"))
    return r | dict(verdict=beats(r))


def beats(r):
    """第四十輪登記的規則。"""
    ok = [n for n in GUARDS if r[n][OLD]["net_win"] >= r[FULL][OLD]["net_win"] + .05]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: r[n][OLD]["better"]); a, c = r[best][NEW], r[FULL][NEW]; return N.decide(best, FULL, {"勝率高至少 5 點": a["net_win"] >= c["net_win"] + .05, "每宗平均比曲線好至少 0.2 點": a["better"] >= .002, "每宗平均高過隨便買用同一賣出方法": a["net"] > a["pool_net"], "隨便買亦比自己的曲線好": a["pool_better"] > 0})


# ---------------------------------------------------------------- 第四十一輪

def account(data, out, span, name):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); go = lambda **k: Y.look(pn, s, can, None, first, Y.STEP, False, **k); return {NOW: go(), name: go(ways=functools.partial(sales, **GUARDS[name])), Q.MARKET: Y.index(pn, first)}


def calm(old, new, name):
    """第四十一輪登記的規則。"""
    ok = lambda r: (r[name]["drawdown"] >= r[NOW]["drawdown"] + .02, r[name]["yearly"] >= .8 * r[NOW]["yearly"], r[name]["good_year"] >= r[NOW]["good_year"])
    return N.decide(name, NOW, {f"{n}，{k}": v for k, r in ((OLD, old), (NEW, new)) for n, v in zip(("平均最大跌幅小至少 2 點", "每年回報至少有現有的八成", "任何一年賺錢的機會不低於現有"), ok(r))})


# ---------------------------------------------------------------- 第四十二輪

def late(p):
    """同一批股票，只改變買入時間；全部版本用同一批日子。"""
    r = {}
    for way in (Q.FULL, Q.QUICK):
        hold, take, cost = Q.WAYS[way]; two, crowd = ((t[z], i[z]) for t, i in E.picks(p, hold) for z in [t + 10 + hold + 1 < len(p.b.days)]); r[way] = {}
        for n, (wait, close) in WHEN.items():
            (x, held), (y, _) = (E.touch(p.b, t + wait, i, take, hold, close=close) for t, i in (two, crowd)); r[way][n] = Q.measure(p.b.days, two[0], crowd[0], x, y, held, cost, hold)
    return r


# ---------------------------------------------------------------- 第四十三輪

def rate(days, path):
    """每個交易日 1 英鎊兌多少美元：歐洲央行當日參考匯率，當日沒有就用之前最近的一日；檔案最後一日之後沒有。"""
    f = pd.read_csv(path, usecols=["Date", "USD", "GBP"], index_col="Date", parse_dates=True).sort_index(); s = (pd.to_numeric(f.USD, errors="coerce") / pd.to_numeric(f.GBP, errors="coerce")).dropna(); d = pd.DatetimeIndex(days); return s.reindex(d, method="ffill").where(d <= s.index[-1]).to_numpy()


def dividends(b):
    """到每日為止的累積股息率。"""
    a, p = b.AC.astype(float), b.PX.astype(float); g = np.zeros(a.shape); g[1:] = (a[1:] / a[:-1]) / (p[1:] / p[:-1]) - 1; return np.where(V.paid(b), g, 0).cumsum(0)


def pounds(p, path):
    b = p.b; g, D = rate(b.days, path), dividends(b); r = {}
    for way in (Q.FULL, Q.QUICK):
        hold, take, cost = Q.WAYS[way]; got = []
        for t, i in E.picks(p, hold):
            x, held = E.touch(b, t, i, take, hold); d = t + 1; e = d + held - (x >= take - 1e-6); z = np.isfinite(g[np.minimum(e, len(g) - 1)]) & (e < len(g)); t, i, x, held, d, e = (v[z] for v in (t, i, x, held, d, e)); tax = TAX * (D[e, i] - D[d, i])          # 買入當日除息的，收不到股息
            got.append((t, held, {DOLLARS: x - cost, TAXED: x - cost - tax, POUNDS: (1 + x - cost - tax) * g[d] / g[e] - 1}))
        (t, held, x), (u, _, y) = got; r[way] = {n: Q.measure(b.days, t, u, x[n], y[n], held, 0., hold) for n in x}
    return r


def purse(data, out, path):
    """主版本戶口及標普 500，用美元及英鎊計算（未扣股息稅）。最後一個有匯率的日子之後，沿用最後的匯率。"""
    r = {}
    for span, k in (("old", OLD), ("new", NEW)):
        first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); g = pd.Series(rate(pn.days, path)).ffill().to_numpy(); r[k] = {n: {NOW: Y.look(pn, s, can, None, first, Y.STEP, False, rate=x), Q.MARKET: Y.index(pn, first, rate=x)} for n, x in (("美元", None), ("英鎊", g))}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["guard", "account", "late", "pounds"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); ap.add_argument("--rates"); a = ap.parse_args()
    line = lambda v: {k: round(100 * z, 1) if k != "trades" else round(z, 1) for k, z in v.items()}
    if a.stage == "account":
        name = E.merge({})["guard"]["verdict"]["chosen"]; x = account(a.data, a.out, a.span, name); r = E.merge({f"guard_{a.span}": x})
        for n, v in x.items():
            print(n, line(v))
        if {"guard_old", "guard_new"} <= set(r):
            v = calm(r["guard_old"], r["guard_new"], name); E.merge({"guard_verdict": v}); print(v)
    else:
        p = N.Pool(a.data, a.out); x = dict(guard=lambda: guard(p), late=lambda: late(p), pounds=lambda: pounds(p, a.rates))[a.stage](); E.merge({a.stage: x}); Q.show(x)
        if a.stage == "guard":
            for n, v in x.items():
                if n not in (FULL, "verdict"):
                    print(n, {k: f"比曲線 {100 * z['better']:+.2f}（隨便買 {100 * z['pool_better']:+.2f}） 賺超過 1% {100 * z['good']:.1f}%" for k, z in v.items()})
        if a.stage == "pounds":
            y = purse(a.data, a.out, a.rates); E.merge({"purse": y}); [print(k, m, n, line(v)) for k, s in y.items() for m, q in s.items() for n, v in q.items()]
