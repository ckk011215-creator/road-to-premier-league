"""更正（2026-12-25）：與標準普爾 500 指數比較時，指數要由戶口開始計算的同一日起計。原因及做法寫在 WIN_RATE.md。只作更正，沒有合格標準。
用法：python win_match.py --data 資料夾 --out 資料夾 --span old、new、2000、2008 或 long
資料夾由 win_data.py 及 win_short.py 產生。old、new 用沽空比例，並列出隨便買；其餘時段只有隨機評分。結果寫入 results/win_rate_match.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_map as M, win_order as X, win_ruler as U, win_safe as S

HERE = os.path.dirname(os.path.abspath(__file__)); NEW, QUICK = "新賣法：賺 3% 就賣，第 60 日起不蝕就賣，最長 120 日", "短炒賣法：賺 3% 就賣，最長 60 日"; SAFEST = "最穩守的組合：新賣法，投入 50%，標普 500 低於 200 日線就停止買入"


def merge(r):
    p = f"{HERE}/results/win_rate_match.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def against(v, net, m):
    """一個戶口與同一段日子的指數。v：戶口每日總值；m：指數，最後一日與 v 相同。"""
    w = m[-len(v):]; year = lambda x: float((x[-1] / x[0]) ** (252 / len(x)) - 1); low = lambda x: float((x / np.maximum.accumulate(x) - 1).min()); return dict(yearly=year(v), market=year(w), extra=year(v) - year(w), drawdown=low(v), market_low=low(w), net_win=float((net > 0).mean()))


def total(x):
    """全部設定的中位數；相差另列第 10 至 90 百分位，以及有多少設定高過指數。"""
    e = np.array([v["extra"] for v in x]); return {k: float(np.median([v[k] for v in x])) for k in x[0]} | dict(count=len(x), extra_low=float(np.quantile(e, .1)), extra_high=float(np.quantile(e, .9)), ahead=float((e > 0).mean()))


def rules(pn, scores, can, i0, m, random):
    """新賣法的幾個版本。設定與第一百零九輪之後各輪相同。"""
    high, r = ~S.under(pn), {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for name, q, gate, part in ((NEW, X.PICK, None, 1.), (f"{NEW}；投入 75%", X.PICK, None, .75), (f"{NEW}；投入 50%", X.PICK, None, .5), (SAFEST, X.PICK, high, .5), (QUICK, X.FAST, None, 1.)):
            g, d, c = X.days(q, h); deals = X.plan(pn, s, ok, i, g, d, c, gate=gate); a = d // X.K * (X.K - 1) - 1; v = X.account(pn, deals, i, part, pooled=part < 1)[a:]; r.setdefault(name, []).append(against(v / v[0], np.array([X.money(pn, e, j, gone, p) * (1 - X.SIDE) / X.W.price(pn, t, j) - 1 for t, e, _, j, gone, p in deals if e < pn.T]), m))
    return r


def compare(data, out, span):
    first, _ = M.SPANS[span]; pn, can, i0, m, scores, random = X.load(data, out, span, 17); own, r = random is None, {}
    same = np.logical_and.reduce([ok for _, ok in scores]) if own else True; luck = [(None, same)] * len(scores)
    for kind, x, fresh in ([("沽空比例最低", scores, None)] if own else []) + [("隨便買", luck, random or M.random(pn, 18))]:
        r[kind] = {n: total(v) for n, v in rules(pn, x, can, i0, m, fresh).items()}
        for q, way in enumerate(U.WAYS):
            r[kind] |= {n: total(v) for n, v in U.every(pn, x, can, first, way, None if fresh is None else (lambda k, q=q: np.random.default_rng([126, q, k]).random((pn.T, len(pn.names)))), m, against).items()}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", required=True, choices=list(M.SPANS)); a = ap.parse_args()
    r = {a.span: compare(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
