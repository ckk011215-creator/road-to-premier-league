"""第八十六至八十八輪：一籃之內怎樣分配金額、訊號最近有效時才買、分批買能否減少運氣。規則在計算之前寫在 WIN_RATE.md。
用法：python win_split.py share --data 資料夾 --out 資料夾                       第八十六輪
      python win_split.py lately --data 資料夾 --out 資料夾                      第八十七輪
      python win_split.py parts --data 資料夾 --out 資料夾 --span old 或 new      第八十八輪，只作描述
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_split.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_goal as G, win_luck as L, win_next as N, win_rate as R, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW, SIDE = N.OLD, N.NEW, N.NOW, .0005; K, HOLD, GOAL, STARTS = 10, 60, .03, L.STARTS
SAME = "每隻 10%（現有）"; CALM, CALMER, STRONG = SHARES = ("甲：金額與波動成反比", "乙：金額與波動的平方成反比", "丙：沽空比例愈低買愈多"); NEARBY = [dict(goal=g, hold=h) for g in (.025, .03, .035) for h in (55, 60, 65)]                                 # 第八十六輪
LENGTHS = {"甲：過去 60 日": 60, "乙：過去 120 日": 120, "丙：過去 250 日": 250}; FAR = 20                                                                                                     # 第八十七輪
BUYS = {"一籃 10 隻": dict(k=10), "兩籃各 5 隻，相隔 30 日": dict(k=5, n=2, gap=30), "三籃各 5 隻，相隔 20 日": dict(k=5, n=3, gap=20), "兩隻，相隔 30 日": (2, 30), "十隻分開買，每 6 日 1 隻": (10, 6)}; DAYS, BACK = (50, 55, 60, 65, 70), (15, 20, 25)         # 第八十八輪


def merge(r):
    p = f"{HERE}/results/win_rate_split.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 第八十六輪

def portion(kind, vol):
    """每隻佔多少，合計是 1。股票由沽空比例低至高排列；vol：過去 60 日每日回報的標準差。"""
    n = vol.shape[-1]; w = np.ones(vol.shape) if kind == SAME else 1 / vol if kind == CALM else 1 / vol ** 2 if kind == CALMER else np.broadcast_to(np.arange(n, 0, -1.), vol.shape); return w / w.sum(-1, keepdims=True)


def bumpy(pn):
    """過去 60 日每日回報的標準差，最少 48 日。"""
    return pd.DataFrame(pn.AC).pct_change(fill_method=None).rolling(60, min_periods=48).std().to_numpy()


def first(g, goal, hold):
    """g：整籃相對買入金額的升跌（第 1 日收市起）。傳回持有日數。"""
    k = np.flatnonzero(g[:hold - 1] >= goal); return int(k[0]) + 1 if len(k) else hold


def every(pn, s, can, begin, kinds, vol):
    """每個交易日都當作買入日：t 收市後決定，下一個開市買入。與 win_goal.every 的條件相同。傳回（訊號日, 日 × 分配 × (扣費後回報, 持有日數)）。"""
    O = np.where(np.isnan(pn.AO), pn.AC, pn.AO); ok = can[:-1] & pn.trade[1:]; ts = np.array([t for t in range(int(np.searchsorted(pn.days, begin)), pn.T - HOLD - 2) if ok[t].sum() > 30]); r = np.zeros((len(ts), len(kinds), 2))
    for a, t in enumerate(ts):
        c = np.flatnonzero(ok[t]); i = c[np.argsort(s[t, c], kind="stable")[:K]]; q = O[t + 1, i]; x = pn.AC[t + 1:t + HOLD][:, i] / q - 1
        for j, kind in enumerate(kinds):
            w = portion(kind, vol[t, i]); d = first(x @ w, GOAL, HOLD); r[a, j] = (1 - SIDE) ** 2 * float(O[t + 1 + d, i] / q @ w) - 1, d
    return ts, r


def crew(pn, s, can, start, kind, vol, goal=GOAL, hold=HOLD):
    """一籃滾存，與 win_goal.crew 一籃的做法相同，只是每隻的金額不同。傳回每日總值及每籃扣費後回報。"""
    T, cash, t, log = pn.T, 1., start, []; v = np.ones(T - start); price = lambda d, i: np.where(np.isnan(pn.AO[d, i]), pn.AC[d, i], pn.AO[d, i])
    while t < T:
        q = np.where(can[t - 1] & pn.trade[t], s[t - 1], np.inf); i = np.argsort(q, kind="stable")[:K]
        if not np.isfinite(q[i]).all():
            v[t - start:] = cash; t += 1; continue
        p = price(t, i); w = portion(kind, vol[t - 1, i]); g = (pn.AC[t:min(t + hold, T), i] / p) @ w; x = t + first(g - 1, goal, hold); put = cash * (1 - SIDE); v[t - start:min(x, T) - start] = put * g[:x - t]
        if x < T:
            out = float(price(x, i) / p @ w) * (1 - SIDE); cash = put * out; v[x - start:] = cash; log.append((1 - SIDE) * out - 1)
        t = x
    return v, np.array(log)


def result(v):
    return float(v[-1] ** (252 / len(v)) - 1), float((v / np.maximum.accumulate(v) - 1).min())


def around(pn, s, can, begin, kind, vol):
    """9 種鄰近設定，每種由 12 個開始日平均；傳回每年回報及平均最大跌幅的中位數。"""
    i0 = int(np.searchsorted(pn.days, begin)); x = [np.mean([result(crew(pn, s, can, i0 + j, kind, vol, **w)[0]) for j in STARTS], axis=0) for w in NEARBY]; return dict(zip(("yearly", "drawdown"), np.median(x, axis=0).tolist()))


def share(data, out):
    r = {}; kinds = (SAME,) + SHARES
    for name, span in ((OLD, "old"), (NEW, "new")):
        begin, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); vol = bumpy(pn); ts, x = every(pn, s, can, begin, kinds, vol); r[name] = {n: dict(net_win=float((x[:, j, 0] > 0).mean()), net=float(x[:, j, 0].mean()), held=float(x[:, j, 1].mean()), per_day=float(x[:, j, 0].mean() / x[:, j, 1].mean()), days=len(ts)) | around(pn, s, can, begin, n, vol) for j, n in enumerate(kinds)}
    return r | dict(verdict=fairer(r))


def fairer(r):
    """第八十六輪登記的標準。"""
    best = max(SHARES, key=lambda n: r[OLD][n]["per_day"]); a, b = r[NEW][best], r[NEW][SAME]
    return N.decide(best, SAME, {"每籃平均除以平均持有日數，高於現有": a["per_day"] > b["per_day"], "整籃勝率不低於現有": a["net_win"] >= b["net_win"], "鄰近設定的每年回報不低於現有，跌幅沒有較深": a["yearly"] >= b["yearly"] and a["drawdown"] >= b["drawdown"]})


# ---------------------------------------------------------------- 第八十七輪

def lately(d, n, hold=FAR):
    """過去 n 日額外回報的平均；第 t 日收市時，只知道第 t − 21 日或之前買入的結果。最少要有八成日子。"""
    return pd.Series(np.r_[np.full(hold + 1, np.nan), d[:-(hold + 1)]]).rolling(n, min_periods=int(.8 * n)).mean().to_numpy()


def split(d, on, ok, z):
    """「最近有效」的日子與其他日子的額外回報差距。"""
    k = z & ok & np.isfinite(d); p = on[k].mean(); x = np.where(k, d * np.where(on, 1 / p, -1 / (1 - p)), np.nan) if 0 < p < 1 else np.full(len(d), np.nan); return dict(gap=float(np.nanmean(x[z])), t=H.apart(x[z], FAR), share=float(p), good=float(d[k & on].mean()), other=float(d[k & ~on].mean())) if 0 < p < 1 else dict(gap=0., t=0., share=float(p), good=0., other=0.)


def recent(p):
    d = p.group(FAR).gap(); x = {n: lately(d, k) for n, k in LENGTHS.items()}; ok = np.logical_and.reduce([np.isfinite(v) for v in x.values()]); z = N.inside(p.b.days, N.TWO); r = {n: {k: split(d, v > 0, ok, q) for k, q in z.items()} for n, v in x.items()}; best = max(LENGTHS, key=lambda n: r[n][OLD]["t"]); on = ok & (x[best] > 0)
    buy = lambda g: {k: {m: v[m] for m in ("net_win", "net", "pool_win", "pool_net", "days")} for k, v in H.each_day(p.group(HOLD, p.can & g[:, None]), 2, 2 * SIDE, N.TWO, HOLD).items()}; r["每次 2 隻，持有 60 日"] = {"每日都買": buy(ok), "只在最近有效的日子買": buy(on), "其他日子": buy(ok & ~on)}; return r | dict(verdict=useful(best, r))


def useful(best, r):
    """第八十七輪登記的標準。"""
    a, b = (r["每次 2 隻，持有 60 日"][n][NEW] for n in ("只在最近有效的日子買", "每日都買")); v = r[best][NEW]
    return N.decide(best, "每日都買", {"差距的 t 值達到 2": v["t"] >= 2, "只在有效日子買，勝率及每宗平均都較高": a["net_win"] > b["net_win"] and a["net"] > b["net"], "有效的日子最少佔三成": v["share"] >= .3})


# ---------------------------------------------------------------- 第八十八輪

def one(pn, s, can, start, way, hold):
    """一個戶口的每日總值，由最後一批買入那日起計。"""
    if isinstance(way, dict):
        v, _ = G.crew(pn, s, can, start, goal=GOAL, hold=hold, side=SIDE, **way); a = way.get("gap", 0) * (way.get("n", 1) - 1)
    else:
        v, _ = Y.ladder(pn, s, can, None, start, way[1], k=way[0], hold=hold, fee=(SIDE, 0.)); a = way[1] * (way[0] - 1) - 1
    return v[a:] / v[a]


def parts(data, out, span):
    begin, until = H.SPLIT[span]; pn = R.Panel(data, until); S = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); fair = B.fair(data)(pn); i0 = int(np.searchsorted(pn.days, begin)); s = {n: H.ratio(S, n, int(np.ceil(.75 * n))) for n in BACK}
    return {name: wide([result(one(pn, s[n], fair & np.isfinite(s[n]), i0 + j, way, h)) for h, n, j in itertools.product(DAYS, BACK, STARTS)]) for name, way in BUYS.items()} | {B.MARKET: Y.index(pn, begin)}


def wide(x):
    """x：每個結果的（每年回報, 最大跌幅）。"""
    y, d = np.array(x).T; q = lambda v, a: float(np.quantile(v, a)); return dict(count=len(y), middle=q(y, .5), low=q(y, .1), high=q(y, .9), worst=float(y.min()), width=q(y, .9) - q(y, .1), drawdown=q(d, .5), deep=q(d, .1))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["share", "lately", "parts"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args()
    k = a.stage if a.stage != "parts" else f"parts_{a.span}"; r = share(a.data, a.out) if a.stage == "share" else recent(N.Pool(a.data, a.out, fix=B.whole)) if a.stage == "lately" else parts(a.data, a.out, a.span); merge({k: r}); print(json.dumps(r, ensure_ascii=False, indent=1))
