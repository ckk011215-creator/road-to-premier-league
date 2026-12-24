"""短線勝率研究，第二十六至二十九輪改進。規則見 WIN_RATE.md「第二十六至二十九輪改進」。

用法：python win_timing.py measure --data win_data 的輸出 --out win_filings 的輸出     第二十六輪：沽空比例的計法
      python win_timing.py when    …                                                第二十七輪：甚麼時候買
      python win_timing.py stretch …                                                第二十八輪：短炒的止賺位跟波動調整
      python win_timing.py account … --span old 或 new                              第二十九輪：戶口模擬，只作描述
結果寫入 results/win_rate_entry.json。
"""
import argparse, warnings
import numpy as np, pandas as pd
import win_entry as E, win_fresh as V, win_next as N, win_rate as R, win_short as H, win_steady as Y

OLD, NEW, NOW = N.OLD, N.NEW, N.NOW
MEASURES, TRAITS = ("每日相等", "每日中位數", "扣除公司特性"), ("vol60", "size", "mom20", "mom12_1")
WHEN = ("大市跌了 5%", "大市剛回落", "冬季")
FIXED, STRETCH = "固定升 4%", {"每日波幅的 2.5 倍": 2.5, "每日波幅的 3.5 倍": 3.5, "每日波幅的 4.5 倍": 4.5}; FREE = R.round_trip(2, *R.costs()["free"])
PARTS = {"投入 75%": .75, "投入 50%": .5}


# ---------------------------------------------------------------- 第二十六輪

def plain(v, traits, full, least=100):
    """每日用全部公司，找出 v 與各項名次的直線關係，傳回扣除之後餘下的部分。"""
    out = np.full(v.shape, np.nan); ok = full & np.isfinite(v) & np.logical_and.reduce([np.isfinite(x) for x in traits])
    for d in np.flatnonzero(ok.sum(1) > least):
        m = ok[d]; A = np.column_stack([np.ones(m.sum())] + [x[d, m] for x in traits]); out[d, m] = v[d, m] - A @ np.linalg.lstsq(A, v[d, m], rcond=None)[0]
    return out


def measures(S, short, traits, full, n=20, need=15):
    one = np.where(S[1] > 0, S[0] / np.where(S[1] > 0, S[1], 1), np.nan); r = pd.DataFrame(one).rolling(n, min_periods=need); return dict(zip(MEASURES, (r.mean().to_numpy(), r.median().to_numpy(), plain(short, traits, full))))


def measure(p, data):
    f = np.load(f"{data}/rows.npz"); t, i = f["t"], f["i"]
    def grid(n):
        a = np.full(p.b.full.shape, np.nan); a[t, i] = np.load(f"{data}/r_{n}.npy"); return a
    X = measures(p.S, p.short, [grid(n) for n in TRAITS], p.b.full); can = p.can & np.logical_and.reduce([np.isfinite(x) for x in X.values()]); r = E.table(p, can, {NOW: p.short} | X, N.TWO); return r | dict(verdict=sharper(r))


def sharper(r):
    """第二十六輪登記的規則。"""
    best = max(MEASURES, key=lambda n: r[n]["持有 20 日"]["fifth"][OLD]["t"]); a, b = ({h: r[n][f"持有 {h} 日"] for h in (20, 60)} for n in (best, NOW)); t, u = (x[20]["fifth"][NEW]["t"] for x in (a, b))
    return N.decide(best, NOW, {"t 值達到 2.5，而且高於現有": t >= 2.5 and t > u, "持有 60 日的勝率及每宗平均都高於現有": all(a[60]["two"][NEW][m] > b[60]["two"][NEW][m] for m in ("net_win", "net")), "持有 20 日的勝率不低於現有": a[20]["two"][NEW]["net_win"] >= b[20]["two"][NEW]["net_win"]})


# ---------------------------------------------------------------- 第二十七輪

def moments(days, close):
    """三個條件，全部在 t 日收市時已知，次日開市買入。傳回（條件, 是否有足夠歷史）。"""
    m = pd.Series(np.asarray(close, float)); top = m.rolling(250).max(); month = np.array([int(str(d)[5:7]) for d in days]); buy = np.append(month[1:], month[-1]); return dict(zip(WHEN, ((m <= top * .95).to_numpy(), (m < m.shift(5)).to_numpy(), np.isin(buy, (11, 12, 1))))), top.notna().to_numpy()


def when(p):
    r = V.gated(p, *moments(p.b.days, p.b.AC[:, p.b.spy])); return r | dict(verdict=V.scared(r, WHEN))


# ---------------------------------------------------------------- 第二十八輪

def stretch(p, hold=20):
    b, (two, crowd), r = p.b, E.picks(p, hold), {}
    for n, m in ({FIXED: None} | STRETCH).items():
        (x, held, take), (y, _, _) = ((*E.touch(b, t, i, goal, hold), goal) for t, i in (two, crowd) for goal in [np.full(len(t), .04) if m is None else m * p.vol[t, i]]); r[n] = E.tally(b.days, (two[0], x), (crowd[0], y), FREE, hold, N.TWO | E.LATE)
        for k, z in N.inside(b.days[two[0]], N.TWO | E.LATE).items():
            r[n][k] |= dict(held=float(held[z].mean()), worst=float(np.quantile(x[z] - FREE, .05)), take=float(np.median(take[z])))
    return r | dict(verdict=looser(r))


def looser(r):
    """第二十八輪登記的規則。"""
    a = r[FIXED]; ok = [n for n in STRETCH if r[n][OLD]["net"] >= a[OLD]["net"]]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: r[n][OLD]["net_win"]); x = r[best][NEW]; return N.decide(best, FIXED, {"勝率高於固定 4%": x["net_win"] > a[NEW]["net_win"], "每宗平均不低於固定 4%": x["net"] >= a[NEW]["net"]})


# ---------------------------------------------------------------- 第二十九輪

def account(data, out, span, qs=()):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); r = {NOW: Y.look(pn, s, can, None, first, Y.STEP, False, qs=qs)}
    r |= {n: Y.look(pn, s, can, None, first, Y.STEP, False, qs=qs, capital=R.CAPITAL * x, idle=R.CAPITAL * R.FX * (1 - x)) for n, x in PARTS.items()}
    return r | {f"短炒，免佣，{k} 隻": Y.look(pn, s, can, None, first, 20 // k, False, qs=qs, k=k, hold=20, fee="free", take=.04) for k in (2, 5, 10)} | {"標普 500 指數（比較）": Y.index(pn, first, qs)}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["measure", "when", "stretch", "account"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args()
    if a.stage == "account":
        x = account(a.data, a.out, a.span); E.merge({f"account_{a.span}": x})
        for n, u in x.items():
            print(n, {k: round(100 * z, 1) if k != "trades" else round(z, 1) for k, z in u.items()})
    else:
        p = N.Pool(a.data, a.out); x = dict(measure=lambda: measure(p, a.data), when=lambda: when(p), stretch=lambda: stretch(p))[a.stage](); E.merge({a.stage: x}); (V.show("fear", x) if a.stage == "when" else E.show(x))
