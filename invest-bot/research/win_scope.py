"""第一百三十三輪：換一個公司範圍，能否追回標準普爾 500 指數。規則在計算之前寫在 WIN_RATE.md。
用法：python win_scope.py real  --data 資料夾 --out 資料夾 --span old 或 new --scope 0 至 5     一個範圍：沽空比例最低，以及隨便買
      python win_scope.py fresh --data 資料夾                                             1996-07 至 2009-08，隨便買；只有不需要市值的兩個範圍
      python win_scope.py judge
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_scope.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_core as C, win_filings_test as T, win_map as M, win_match as A, win_order as X, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); OWN, LUCK = "沽空比例最低", "隨便買"
NOW, ALL, BIG, CALM, WIDE, INSIDE = SCOPES = ("現有：成分股之中較平穩的一半", "甲：全部成分股", "乙：市值最大 100 間", "丙：市值最大 100 間之中較平穩的一半", "丁：市值最大 200 間之中較平穩的一半", "戊：每個行業之內較平穩的一半")


def merge(r):
    p = f"{HERE}/results/win_rate_scope.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; [old.setdefault(k, {}).update(v) for k, v in r.items()]; json.dump(old, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old


def top(V, ok, n):
    """每日市值最大的 n 間可以買的公司。"""
    return (pd.DataFrame(np.where(ok, V, np.nan)).rank(axis=1, ascending=False, method="first") <= n).to_numpy()


def calmer(vol, ok, kind=None):
    """在 ok 之中，過去 60 日波動較小的一半；有 kind 時，每個行業各自比較。"""
    if kind is None:
        return ok & (H.place(vol, ok) <= .5)
    return np.logical_or.reduce([calmer(vol, ok & (kind == k)) for k in np.unique(kind)])


def scope(q, data, out, pn):
    """第 q 個範圍每日可以買的公司。"""
    now = B.fair(data)(pn)
    if q == 0:
        return now
    ok, vol = pn.full & H.moving(pn.AC), pn.grid(np.load(f"{data}/r_vol60.npy").astype(float))
    if q == 1:
        return ok
    if q == 5:
        return calmer(vol, ok, T.industry(T.Panel(data, out)))
    V = C.value(data, out, pn); big = top(V, ok, 200 if q == 4 else 100); return big if q == 2 else calmer(vol, big)


def play(pn, can, scores, i0, m, random):
    """兩種賣法，每種 108 個設定，傳回中位數。"""
    r = {M.name(rule): [] for rule in (X.PICK, X.BASE)}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for rule in (X.PICK, X.BASE):
            g, d, c = X.days(rule, h); deals = X.plan(pn, s, ok, i, g, d, c); v = X.account(pn, deals, i)[d // X.K * (X.K - 1) - 1:]; r[M.name(rule)].append(C.against(v, np.array([X.money(pn, e, j, gone, p) * (1 - X.SIDE) / X.W.price(pn, t, j) - 1 for t, e, _, j, gone, p in deals if e < pn.T]), m))
    return {n: A.total(v) for n, v in r.items()}


def real(data, out, span, q):
    first, until = C.SPANS[span]; pn = R.Panel(data, until); can = scope(q, data, out, pn); i0, m, scores = int(np.searchsorted(pn.days, first)), pn.AC[:, pn.spy].astype(float), M.scores(pn, out); same = np.logical_and.reduce([ok for _, ok in scores])
    return {f"{SCOPES[q]}｜{span}": {OWN: play(pn, can, scores, i0, m, None), LUCK: play(pn, can, [(None, same)] * len(scores), i0, m, M.random(pn, 26 + q)), "平均有多少間": float((can & same)[i0:].sum(1).mean())}}


def fresh(data):
    first, until = M.FRESH; pn = R.Panel(data, until); now = B.fair(data)(pn); i0, m = int(np.searchsorted(pn.days, first)), pn.AC[:, pn.spy].astype(float)
    return {f"{SCOPES[q]}｜fresh": {LUCK: play(pn, can, [(None, True)] * 3, i0, m, M.random(pn, 32 + q)), "平均有多少間": float(can[i0:].sum(1).mean())} for q, can in ((0, now), (1, pn.full & H.moving(pn.AC)))}


def judge(r):
    """只看 2010-10 至 2018-07 的新賣法，揀每年回報最高的一個新範圍，再用 2018-08 至 2026 確認。"""
    n = M.name(X.PICK); at = lambda s, span, kind=OWN: r["real"][f"{s}｜{span}"][kind][n]; best = max(SCOPES[1:], key=lambda s: at(s, "old")["yearly"]); a, b = at(best, "new"), at(NOW, "new")
    checks = {"每年回報高過現有最少 1 點": a["yearly"] >= b["yearly"] + .01, "最大跌幅不深過現有多過 2 點": a["drawdown"] >= b["drawdown"] - .02, "勝率不低過現有多過 1 點": a["net_win"] >= b["net_win"] - .01, "高過同一範圍隨便買": a["yearly"] > at(best, "new", LUCK)["yearly"]}; return dict(name=best, checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "fresh", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"]); ap.add_argument("--scope", type=int, choices=range(len(SCOPES))); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_scope.json")))} if a.stage == "judge" else {"real": real(a.data, a.out, a.span, a.scope)} if a.stage == "real" else {"fresh": fresh(a.data)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
