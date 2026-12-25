"""第一百三十六至一百三十八輪：大公司組合的三種改動。規則在計算之前寫在 WIN_RATE.md。
第一百三十六輪：換其他評分（一年升勢、波動較小、合併）。第一百三十七輪：不剔除公司，只按沽空比例加減比重。第一百三十八輪：同一名單，只買最大的 10 至 30 間（小額戶口可行的版本）。
用法：python win_tilt.py real  --data 資料夾 --out 資料夾 --span old 或 new [--rate 利率檔案]
      python win_tilt.py luck  --data 資料夾 --out 資料夾 --span new --round 137 或 138            揀中的設定，與 200 套「在公司之間對調」的評分比較
      python win_tilt.py judge
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_tilt.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_core as C, win_proof as P, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); N, PART, STEP = P.RULE; SHORT, YEAR, CALM = "少人沽空", "一年升勢強", "波動小"; NOW = f"{SHORT}（現有）"
SCORES = {NOW: (SHORT,), YEAR: (YEAR,), CALM: (CALM,), f"{SHORT}＋{YEAR}": (SHORT, YEAR), f"{SHORT}＋{CALM}": (SHORT, CALM), f"{SHORT}＋{YEAR}＋{CALM}": (SHORT, YEAR, CALM)}
TILTS = {f"市值最大 {n} 間，{'輕微' if p == 1 else '較重'}加減比重，每 {h} 日換一次": (n, p, h) for n in (100, 200) for p in (1, 2) for h in (20, 60)}; FEW = {f"只買名單之中最大的 {k} 間": k for k in (10, 15, 20, 30)}


def merge(r):
    p = f"{HERE}/results/win_rate_tilt.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def ranks(pn, data, s, can):
    """三項資料在可以買的公司之中的名次，0 最好。一年升勢：之前第 252 至 21 日。波動：過去 60 日。"""
    A = pd.DataFrame(pn.AC); return {SHORT: H.place(s, can), YEAR: H.place(-(A.shift(21) / A.shift(252) - 1).to_numpy(), can), CALM: H.place(pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)), can)}


def tilt(V, can, score, n, power, top=C.LIMIT):
    """市值最大的 n 間全部買，比重乘以 (1 − 沽空名次) 的 power 次方：愈少人沽空，買得愈多。"""
    whole = C.biggest(V, can, score, n, top=1.)
    def f(t):
        i, w = whole(t); r = (np.argsort(np.argsort(score[t, i], kind="stable")) + .5) / max(len(i), 1); return i, C.limit(w * (1 - r) ** power, top) if len(i) else w
    return f


def few(V, can, score, k):
    """第一百三十四輪的名單，只買市值最大的 k 間，按市值分配。"""
    whole = C.biggest(V, can, score, N, PART)
    def f(t):
        i, _ = whole(t); i = i[np.argsort(-V[t, i], kind="stable")[:k]]; return i, C.limit(V[t, i]) if len(i) else V[t, i]
    return f


def look(pn, f, i0, step, m, free=None):
    x = [C.against(*C.hold(pn, f, i0 + j, step), m, free) for j in C.begin(step)]; w = [f(t - 1)[1] for t in range(i0, pn.T, step)]; return C.middle(x) | dict(ahead=int(sum(v["extra"] > 0 for v in x)), names=float(np.mean([len(y) for y in w])), smallest=float(np.mean([y.min() for y in w])))


def real(data, out, span, rate=None):
    pn, i0, m, V, s, can = P.load(data, out, span); free, q = C.interest(rate, pn), ranks(pn, data, s, can); same = can & np.logical_and.reduce([np.isfinite(x) for x in q.values()])
    return {f"scores_{span}": {n: look(pn, C.biggest(V, same, sum(q[x] for x in k), N, PART), i0, STEP, m, free) for n, k in SCORES.items()}, f"tilt_{span}": {n: look(pn, tilt(V, can, s, *x[:2]), i0, x[2], m, free) for n, x in TILTS.items()}, f"few_{span}": {n: look(pn, few(V, can, s, k), i0, STEP, m, free) for n, k in FEW.items()}}


def best(r, kind):
    """只看 2010-10 至 2018-07，揀每年超額回報與波動的比例最高的一種。"""
    return max((n for n in r[f"{kind}_old"] if n != NOW), key=lambda n: r[f"{kind}_old"][n]["ratio"])


def luck(data, out, span, kind, n):
    pn, i0, m, V, s, can = P.load(data, out, span); step = TILTS[n][2] if kind == "tilt" else STEP; make = (lambda x: tilt(V, can, x, *TILTS[n][:2])) if kind == "tilt" else (lambda x: few(V, can, x, FEW[n])); go = lambda x: float(np.median([C.against(C.hold(pn, make(x), i0 + j, step)[0], np.empty(0), m)["extra"] for j in C.begin(step)]))
    s = s.copy(); s[:, pn.spy] = np.nan; rows = np.unique([t - 1 for j in C.begin(step) for t in range(i0 + j, pn.T, step)]); own, score, e = go(s), np.full(s.shape, np.nan), []
    for x in range(P.TIMES):
        score[rows] = P.swap(s[rows], np.random.default_rng([137 if kind == "tilt" else 138, x])); e.append(go(score))
    e = np.array(e); return dict(name=n, own=own, low=float(np.quantile(e, .05)), middle=float(np.median(e)), high=float(np.quantile(e, .95)), beats=float((own > e).mean()))


def judge(r):
    a, b, c = (best(r, k) for k in ("scores", "tilt", "few")); x, y, z = r["scores_new"][a], r["tilt_new"][b], r["few_new"][c]; base = lambda v: {"每年回報高過標普 500 指數最少 1 點": v["extra"] >= .01, "最大跌幅不深過標普 500 指數多過 2 點": v["drawdown"] >= v["market_low"] - .02}
    done = {"第一百三十六輪": (a, base(x) | {"每年回報高過現有評分": x["yearly"] > r["scores_new"][NOW]["yearly"], "12 個開始日之中最少 9 個高過指數": x["ahead"] >= 9}), "第一百三十七輪": (b, base(y) | {"高過 95% 的對調評分": r["luck_tilt_new"]["beats"] >= .95, "8 種設定之中最少 6 種高過指數": sum(v["extra"] > 0 for v in r["tilt_new"].values()) >= 6}), "第一百三十八輪": (c, base(z) | {"高過 95% 的對調評分": r["luck_few_new"]["beats"] >= .95})}
    return {n: dict(name=k, checks={i: bool(j) for i, j in v.items()}, result="合格" if all(v.values()) else "不合格") for n, (k, v) in done.items()}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "luck", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"]); ap.add_argument("--round", choices=["137", "138"]); ap.add_argument("--rate"); a = ap.parse_args(); old = json.load(open(f"{HERE}/results/win_rate_tilt.json")) if a.stage != "real" else {}; kind = "tilt" if a.round == "137" else "few"
    r = {"judged": judge(old)} if a.stage == "judge" else {f"luck_{kind}_{a.span}": luck(a.data, a.out, a.span, kind, best(old, kind))} if a.stage == "luck" else real(a.data, a.out, a.span, a.rate)
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
