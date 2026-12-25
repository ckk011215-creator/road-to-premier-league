"""第一百三十九輪：一部分資金買大公司組合，其餘做短線。只作描述，沒有合格標準。規則在計算之前寫在 WIN_RATE.md。
用法：python win_half.py --data 資料夾 --out 資料夾 --span old 或 new
大公司組合是第一百三十四輪合格的設定；短線是十隻分開買、賺 3% 就賣、第 60 日起不蝕就賣、最長 120 日。兩部分由同一日開始，之後各自運作，不互相搬錢。
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_half.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_basket as B, win_core as C, win_map as M, win_match as A, win_order as X, win_proof as P

HERE = os.path.dirname(os.path.abspath(__file__)); PARTS = {"全部做短線": 0., "四分一買大公司": .25, "一半買大公司": .5, "四分三買大公司": .75, "全部買大公司": 1.}


def merge(r):
    p = f"{HERE}/results/win_rate_half.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def month(v):
    return v[21::21] / v[:-21:21] - 1


def mix(v, w, m):
    """v：短線部分；w：大公司部分；同一段日子。傳回每種比例的成績。"""
    v, w, r = v / v[0], w / w[0], {}
    for n, part in PARTS.items():
        x = part * w + (1 - part) * v; r[n] = C.against(x, np.empty(0), m) | dict(worst_12=float((x[252:] / x[:-252]).min() - 1))
    return r, float(np.corrcoef(month(v), month(w))[0, 1]), float(np.corrcoef(month(v) - month(m[-len(v):]), month(w) - month(m[-len(v):]))[0, 1])


def every(pn, can, scores, core, i0, m):
    """短線的 108 個設定，各自配上同一日開始的大公司組合。"""
    out, near = {n: [] for n in PARTS}, []
    for h, s, ok, i in X.settings(scores, can, i0, None):
        g, d, c = X.days(X.PICK, h); v = X.account(pn, X.plan(pn, s, ok, i, g, d, c), i)[d // X.K * (X.K - 1) - 1:]; r, *q = mix(v, C.hold(pn, core, pn.T - len(v), P.RULE[2])[0], m); near.append(q); [out[n].append(x) for n, x in r.items()]
    return {n: A.total(x) for n, x in out.items()} | {"每月回報的相關": float(np.median([q[0] for q in near])), "每月超額回報的相關": float(np.median([q[1] for q in near]))}


def real(data, out, span):
    pn, i0, m, V, s, can = P.load(data, out, span); return every(pn, B.fair(data)(pn), M.scores(pn, out), C.biggest(V, can, s, *P.RULE[:2]), i0, m)


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", required=True, choices=["old", "new"]); a = ap.parse_args(); r = {a.span: real(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
