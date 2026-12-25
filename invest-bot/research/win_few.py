"""第一百四十九輪（核對）：只買 3 隻或 5 隻，是否好過運氣；以及愈少人沽空的股票，之後是否升得愈多。規則在計算之前寫在 WIN_RATE.md。
用法：python win_few.py account --data 資料夾 --out 資料夾 --span old 或 new       3 隻及 5 隻的戶口，與 200 套對調評分比較（方法與第一百四十輪相同）
      python win_few.py rank    --data 資料夾 --out 資料夾                         按沽空比例的名次分組
      python win_few.py judge
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_few.json，只有統計數字。"""
import argparse, fcntl, json, multiprocessing, os, warnings
import numpy as np
import win_basket as B, win_next as N, win_order as X, win_short as H, win_swap as W

HERE = os.path.dirname(os.path.abspath(__file__)); TIMES, WORKERS, HOLD, LEAST = 200, 4, 60, 100; EDGES = (0, 2, 5, 10, 20, 40, 80, 10 ** 6); WAYS = {f"{a}隻，{b}": (rule, k) for k, a in ((3, "三"), (5, "五")) for b, rule in (("各持有 60 日", X.BASE), ("新賣法", X.PICK))}


def merge(r):
    p = f"{HERE}/results/win_rate_few.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def one(x):
    pn, can, scores, i0, m = WORLD; seed = [149, x]; return W.accounts(pn, can, [(W.swap(s, seed, pn.spy), ok) for s, ok in scores], i0, m, WAYS)


def account(data, out, span):
    global WORLD
    pn, can, i0, m, scores, _ = X.load(data, out, span, 0); WORLD = pn, can, scores, i0, m; own = W.accounts(pn, can, scores, i0, m, WAYS)
    with multiprocessing.get_context("fork").Pool(WORKERS) as pool:
        e = pool.map(one, range(TIMES), chunksize=5)
    return {n: {k: W.spread(own[n][j], np.array([x[n][j] for x in e])) for j, k in enumerate(W.KEEP)} | {"all": [round(float(x[n][0]), 5) for x in e]} for n in WAYS}


def steps(days, y, can, s, spans, cost=2 * X.SIDE, hold=HOLD, edges=EDGES, least=LEAST):
    """每個交易日收市後按沽空比例由低至高排名，下一個開市買入，持有 hold 日。每組與同一日全部可以選的公司的平均比較。y 是未扣費的回報。"""
    ok = can & np.isfinite(y) & np.isfinite(s); r = {k: [] for k in spans}
    for lo, hi in zip(edges, edges[1:]):
        gap, win = np.full(len(days), np.nan), np.full(len(days), np.nan)
        for t in np.flatnonzero(ok.sum(1) >= least):
            i = np.flatnonzero(ok[t]); i = i[np.argsort(s[t, i], kind="stable")][lo:hi]; gap[t] = y[t, i].mean() - y[t, ok[t]].mean(); win[t] = (y[t, i] > cost).mean() - (y[t, ok[t]] > cost).mean()
        for k, z in N.inside(days, spans).items():
            r[k].append(dict(ranks=f"第 {lo + 1} 至 {hi} 名" if hi < 10 ** 6 else f"第 {lo + 1} 名之後", gap=float(np.nanmean(gap[z])), t=float(H.apart(gap[z], hold)), win=float(np.nanmean(win[z]))))
    return r


def rank(data, out):
    p = N.Pool(data, out, holds=(HOLD,), fix=B.whole); return steps(p.b.days, p.y[HOLD], p.can, p.short, N.TWO)


def judge(r):
    """預先寫下的判斷：2018-08 至 2026 的每年回報，真實評分高過多少對調評分；以及兩段時間，頭三組（第 1 至 10 名）是否都高過平均。"""
    out = {n: (lambda k: dict(beats=k, result="通過" if k >= .95 else "勉強" if k >= .9 else "未能排除運氣"))(r["account_new"][n]["yearly"]["beats"]) for n in WAYS}
    return out | {"第 1 至 10 名每組都高過平均": bool(all(x["gap"] > 0 for v in r["rank"].values() for x in v[:3]))}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["account", "rank", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_few.json")))} if a.stage == "judge" else {"rank": rank(a.data, a.out)} if a.stage == "rank" else {f"account_{a.span}": account(a.data, a.out, a.span)}
    merge(r); print(json.dumps({k: {n: {y: z for y, z in x.items() if y != "all"} if isinstance(x, dict) else x for n, x in v.items()} for k, v in r.items()}, ensure_ascii=False, indent=1))
