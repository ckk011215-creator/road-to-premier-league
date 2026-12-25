"""第一百四十六輪：用 AI 評分去揀大公司。規則在計算之前寫在 WIN_RATE.md。
AI 評分是「AI 穩守版」九個模型的平均（win_model.py 逐年重新訓練，只用之前 8 年的數據）。組合與第一百三十四輪相同，只換評分。
用法：python win_bigai.py real --data 資料夾 --out 資料夾 --vote 九個模型的平均評分.npy --span old 或 new [--rate 利率檔案]
      python win_bigai.py luck --data 資料夾 --out 資料夾 --vote 同上
      python win_bigai.py judge
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_bigai.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_core as C, win_proof as P, win_short as H, win_tilt as T

HERE = os.path.dirname(os.path.abspath(__file__)); NOW, AI, BOTH = "少人沽空（現有）", "AI 評分高", "少人沽空＋AI 評分高"


def merge(r):
    p = f"{HERE}/results/win_rate_bigai.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def scores(data, vote, pn, s, can):
    """三種評分，全部轉為名次，愈低愈好；只比較兩種資料都齊備的公司。"""
    z, g = np.load(f"{data}/rows.npz"), np.full((len(np.load(f"{data}/base.npz")["days"]), len(pn.names)), np.nan); g[z["t"], z["i"]] = np.load(vote); g = g[:pn.T]; same = can & np.isfinite(g); a, b = H.place(s, same), H.place(-g, same); return same, {NOW: a, AI: b, BOTH: (a + b) / 2}


def load(data, out, vote, span):
    pn, i0, m, V, s, can = P.load(data, out, span); same, q = scores(data, vote, pn, s, can); return pn, i0, m, V, same, q


def real(data, out, vote, span, rate=None):
    pn, i0, m, V, same, q = load(data, out, vote, span); free = C.interest(rate, pn); return {n: T.look(pn, C.biggest(V, same, x, T.N, T.PART), i0, T.STEP, m, free) for n, x in q.items()}


def best(r):
    """只看 2010-10 至 2018-07，揀每年超額回報與波動的比例較高的一種。"""
    return max((AI, BOTH), key=lambda n: r["old"][n]["ratio"])


def luck(data, out, vote, n):
    """2018-08 至 2026：把揀中的評分在公司之間對調，保留每間公司的持續性。"""
    pn, i0, m, V, same, q = load(data, out, vote, "new"); go = lambda x: float(np.median([C.against(C.hold(pn, C.biggest(V, same, x, T.N, T.PART), i0 + j, T.STEP)[0], np.empty(0), m)["extra"] for j in C.begin(T.STEP)])); x = q[n].copy(); x[:, pn.spy] = np.nan; rows = np.unique([t - 1 for j in C.begin(T.STEP) for t in range(i0 + j, pn.T, T.STEP)]); own, score, e = go(x), np.full(x.shape, np.nan), []
    for k in range(P.TIMES):
        score[rows] = P.swap(x[rows], np.random.default_rng([146, k])); e.append(go(score))
    e = np.array(e); return dict(name=n, own=own, low=float(np.quantile(e, .05)), middle=float(np.median(e)), high=float(np.quantile(e, .95)), beats=float((own > e).mean()))


def judge(r):
    n = best(r); x, now = r["new"][n], r["new"][NOW]; checks = {"每年回報高過標普 500 指數最少 1 點": x["extra"] >= .01, "每年回報高過現有評分": x["yearly"] > now["yearly"], "最大跌幅不深過標普 500 指數多過 2 點": x["drawdown"] >= x["market_low"] - .02, "12 個開始日之中最少 9 個高過指數": x["ahead"] >= 9, "高過 95% 的對調評分": r["luck"]["beats"] >= .95}; return dict(name=n, checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "luck", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--vote"); ap.add_argument("--span", choices=["old", "new"]); ap.add_argument("--rate"); a = ap.parse_args(); old = json.load(open(f"{HERE}/results/win_rate_bigai.json")) if a.stage != "real" else {}
    r = {"judged": judge(old)} if a.stage == "judge" else {"luck": luck(a.data, a.out, a.vote, best(old))} if a.stage == "luck" else {a.span: real(a.data, a.out, a.vote, a.span, a.rate)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
