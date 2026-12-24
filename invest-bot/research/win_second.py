"""第七十二輪：第二層 AI（meta-labeling），由 AI 估計每宗交易的勝算，只做勝算高的。規則在計算之前寫在 WIN_RATE.md。
用法：python win_second.py --data 資料夾 --out 資料夾      結果寫入 results/win_rate_second.json，只有統計數字。"""
import argparse, json, os, warnings
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import win_basket as B, win_data as D, win_entry as E, win_flow as F, win_model as M, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); COST, TAKE, FIRST_LAYER, SHARE, LONG = .001, .04, 20, .2, 250; EARLY, NEW, LATER, SEEDS = F.EARLY, N.NEW, F.LATER, (1, 2, 3); NOW = "現有做法：每日沽空比例最低的 2 隻"
WAYS = {"甲：短炒，升 4% 就賣，最多 20 日": 20, "乙：較長，持有 60 日": 60}; USES = ("挑選", "過濾")


def lowest(score, can, k):
    """每日評分最低的 k 隻。不夠 k 隻的日子不選。"""
    s = np.where(can & np.isfinite(score), score, np.inf); r = np.zeros(s.shape, bool); i = np.argsort(s, 1, kind="stable")[:, :k]; np.put_along_axis(r, i, True, 1); return r & np.isfinite(s) & (np.isfinite(s).sum(1) >= k)[:, None]


def outcome(b, can, hold):
    """每格的扣費後回報：20 是升 4% 就賣、最多 20 日；60 是持有 60 日。"""
    t, i = np.nonzero(can); y = np.full(can.shape, np.nan); y[t, i] = (E.touch(b, t, i, TAKE, hold)[0] if hold == 20 else D.forward(b, hold).astype(float)[t, i]) - COST; return y


def facts(p, rows, tb, t, i):
    """第二層 AI 的資料：沽空 20 項、股價 43 項的名次，以及大市狀態。"""
    def of(x):
        k = np.full(p.b.full.shape, -1); k[x.t, x.i] = np.arange(len(x.t)); return k[t, i]
    a, c = of(rows), of(tb); assert (a >= 0).all() and (c >= 0).all(); return np.column_stack([rows.X[a], *[np.asarray(x[c]) for x in tb.X], tb.M[t]]).astype(np.float32)


def learn(X, t, y, year, hold, seed, years, threads=1):
    """每年年初重新訓練，只用之前最多 8 年，而且答案在該年第一日之前已經全部知道。y：扣費後回報。傳回勝算。"""
    import lightgbm as lgb
    from types import SimpleNamespace
    r = np.full(len(t), np.nan, np.float32); tb = SimpleNamespace(year=year)
    for q in years:
        k = np.flatnonzero(np.isin(t, M.training_days(tb, q, hold, seed)) & np.isfinite(y)); z = np.flatnonzero(year[t] == q)
        if len(k) and len(z):
            r[z] = lgb.train(dict(M.PARAMS, objective="binary", seed=seed, num_threads=threads), lgb.Dataset(X[k], (y[k] > 0).astype(np.float32)), M.ROUNDS).predict(X[z], num_threads=threads)
    return r


def bar(chance, two, n=LONG):
    """過濾的界線：過去 n 日（不包括當日）沽空比例最低的 2 隻，估計勝算的中位數。最少要有一半日子；未有界線的日子，全部做法都不計。"""
    v = np.where(two, chance, np.nan); r = np.full(len(v), np.nan)
    for d in range(n // 2, len(v)):
        x = v[max(d - n, 0):d]; x = x[np.isfinite(x)]; r[d] = np.median(x) if len(x) >= n else np.nan
    return r


def daily(y, pick):
    """每日先平均：勝率、每宗平均。沒有買賣的日子是空白。"""
    n = (pick & np.isfinite(y)).sum(1); f = lambda v: np.where(n > 0, np.where(pick & np.isfinite(y), v, 0).sum(1) / np.maximum(n, 1), np.nan); return f((y > 0).astype(float)), f(np.nan_to_num(y))


def tell(days, y, pick, hold, now=None):
    r = {}; w, a = daily(y, pick)
    for k, z in N.inside(days, LATER).items():
        g = z & np.isfinite(w); r[k] = dict(net_win=float(w[g].mean()), net=float(a[g].mean()), days=int(g.sum()), trades=int((pick & np.isfinite(y))[z].sum()))
        if now is not None:
            q = daily(y, now)[0]; both = g & np.isfinite(q); r[k]["better_t"] = H.apart(np.where(both, w - q, np.nan)[z], hold)
    return r


def split(days, y, chance, first, hold):
    """第一層的 20 隻之中，勝算較高一半與較低一半的實際勝率差距。"""
    ok = first & np.isfinite(chance); good = lowest(-chance, ok, FIRST_LAYER // 2); bad = lowest(chance, ok, FIRST_LAYER // 2); a, b = daily(y, good)[0], daily(y, bad)[0]; d = a - b; return {k: dict(high=float(np.nanmean(a[z])), low=float(np.nanmean(b[z])), gap=float(np.nanmean(d[z])), t=H.apart(d[z], hold)) for k, z in N.inside(days, LATER).items()}


def honest(days, y, chance, z, edges=(.45, .5, .55, .6, .65, .7)):
    """AI 估計的勝算與實際勝率。"""
    k = z[:, None] & np.isfinite(y) & np.isfinite(chance); c, w = chance[k], y[k] > 0; g = np.digitize(c, edges); names = [f"低於 {edges[0]:.0%}", *[f"{a:.0%} 至 {b:.0%}" for a, b in zip(edges, edges[1:])], f"{edges[-1]:.0%} 以上"]; return {n: dict(said=float(c[g == j].mean()), real=float(w[g == j].mean()), share=float((g == j).mean())) for j, n in enumerate(names) if (g == j).sum() >= 200}


def judge(r):
    """第七十二輪登記的標準。r[答案] = {現有, 用法: 結果, 差距}。"""
    every = [(w, u) for w in WAYS for u in USES]; best = max(every, key=lambda q: r[q[0]][q[1]][EARLY]["net_win"] - r[q[0]][NOW][EARLY]["net_win"]); w, u = best; a, b = r[w][u][NEW], r[w][NOW][NEW]
    return N.decide(f"{w}；{u}", NOW, {"勝率高於現有做法": a["net_win"] > b["net_win"], "每宗平均高於現有做法": a["net"] > b["net"], "勝算較高一半與較低一半的差距，t 值達到 2.5": r[w]["差距"][NEW]["t"] >= 2.5})


def run(data, out, years=range(F.FIRST, F.LAST + 1), workers=3):
    p = N.Pool(data, out, holds=(20, 60), fix=B.whole); b = p.b; rows, tb, r = F.Rows(b, p.S, np.load(f"{out}/multiple.npy")), M.Table(data), {}; year = rows.year; seen = np.zeros(b.full.shape, bool); seen[tb.t, tb.i] = True                 # 兩批資料都有的格
    for name, hold in WAYS.items():
        can = p.group(hold, p.can & rows.base & seen).can; y = outcome(b, can, hold); low = can & (H.place(p.short, can) <= SHARE); first, two = lowest(p.short, can, FIRST_LAYER), lowest(p.short, can, 2); t, i = np.nonzero(low | first); X, v = facts(p, rows, tb, t, i), y[t, i]; global _go

        def _go(seed):
            return learn(X, t, v, year, hold, seed, years)
        with ProcessPoolExecutor(workers, mp_context=__import__("multiprocessing").get_context("fork")) as pool:
            c = np.mean(list(pool.map(_go, SEEDS)), axis=0)
        chance = np.full(can.shape, np.nan); chance[t, i] = c; line = bar(chance, two); known = (np.isfinite(np.where(two, chance, np.nan)).sum(1) == 2) & np.isfinite(line); now = two & known[:, None]; pick = lowest(-chance, first & known[:, None], 2); keep = now & (chance >= line[:, None]); q = lambda x: tell(b.days, y, x, hold, now)
        r[name] = {NOW: tell(b.days, y, now, hold), "挑選": q(pick), "過濾": q(keep), "差距": split(b.days, y, chance, first, hold), "範圍內隨便買": tell(b.days, y, can & known[:, None], hold), "勝算準不準（2018-08 至 2026）": honest(b.days, y, chance, N.inside(b.days, LATER)[NEW])}; print(name, "完成", flush=True)
    r["verdict"] = judge(r); return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); r = run(a.data, a.out); json.dump(r, open(f"{HERE}/results/win_rate_second.json", "w"), ensure_ascii=False, indent=1); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    for n, x in r.items():
        print("==", n); [print("  ", k, q(v)) for k, v in x.items()]
