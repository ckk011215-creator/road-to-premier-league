"""第一百四十四輪（核對）：一半資金買大公司、一半做短線，與對調評分比較。規則在計算之前寫在 WIN_RATE.md。
兩部分用同一批沽空數據，所以每次對調都同時影響兩部分。大公司組合是第一百三十四輪的設定，短線是十隻分開買；兩部分同一日開始，之後互不搬錢。
用法：python win_both.py test  --data 資料夾 --out 資料夾 --span old 或 new
      python win_both.py judge
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_both.json，只有統計數字。"""
import argparse, fcntl, json, multiprocessing, os, warnings
import numpy as np
import win_basket as B, win_core as C, win_map as M, win_order as X, win_proof as P, win_swap as W

HERE = os.path.dirname(os.path.abspath(__file__)); TIMES, WORKERS = 200, 4; RULES = {"新賣法": X.PICK, "各持有 60 日": X.BASE}; BIG = "全部買大公司"; KEEP = ("yearly", "extra", "drawdown", "beat_12")
NAMES = [f"{a}{n}" for n in RULES for a in ("全部做短線，", "一半買大公司，一半做短線，")] + [BIG]; MAIN = "一半買大公司，一半做短線，新賣法"


def merge(r):
    p = f"{HERE}/results/win_rate_both.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def tell(v, m):
    """與 win_core.against 的定義相同，只計 KEEP 四項。"""
    w = m[-len(v):]; year = lambda x: (x[-1] / x[0]) ** (252 / len(x)) - 1; return year(v), year(v) - year(w), (v / np.maximum.accumulate(v) - 1).min(), (v[252:] / v[:-252] > w[252:] / w[:-252]).mean()


def accounts(pn, can, scores, big, V, s, i0, m):
    """逐個設定：短線戶口、同一日開始的大公司戶口、兩者各佔一半。傳回 108 個設定的中位數，次序與 NAMES 相同。"""
    f, r, kept = C.biggest(V, big, s, *P.RULE[:2]), {n: [] for n in NAMES}, {}
    for h, x, ok, i in X.settings(scores, can, i0, None):
        for n, rule in RULES.items():
            g, d, c = X.days(rule, h); v = X.account(pn, X.plan(pn, x, ok, i, g, d, c), i)[d // X.K * (X.K - 1) - 1:]; a = pn.T - len(v)
            if a not in kept:
                kept[a] = C.hold(pn, f, a, P.RULE[2])[0]
            w = kept[a]; r[f"全部做短線，{n}"].append(tell(v, m)); r[f"一半買大公司，一半做短線，{n}"].append(tell(.5 * v / v[0] + .5 * w / w[0], m))
            if n == "新賣法":
                r[BIG].append(tell(w, m))
    return np.array([np.median(r[n], 0) for n in NAMES])


def one(k):
    pn, can, scores, big, V, s, i0, m = WORLD; seed = [144, k]; return accounts(pn, can, [(W.swap(x, seed, pn.spy), ok) for x, ok in scores], big, V, W.swap(s, seed, pn.spy), i0, m)


def test(data, out, span):
    global WORLD
    pn, i0, m, V, s, big = P.load(data, out, span); WORLD = pn, B.fair(data)(pn), M.scores(pn, out), big, V, s, i0, m; own = accounts(*WORLD)
    with multiprocessing.get_context("fork").Pool(WORKERS) as pool:
        e = np.array(pool.map(one, range(TIMES), chunksize=5))
    return {n: {k: W.spread(own[i, j], e[:, i, j]) for j, k in enumerate(KEEP)} | {"all": [round(float(x), 5) for x in e[:, i, 0]]} for i, n in enumerate(NAMES)}


def judge(r):
    """預先寫下的判斷只看 MAIN 在 2018-08 至 2026 的每年回報；其餘只作描述。"""
    out = {}
    for n in NAMES:
        a, b = r["old"][n], r["new"][n]; k = b["yearly"]["beats"]; own = (a["yearly"]["own"] + b["yearly"]["own"]) / 2; e = (np.array(a["all"]) + np.array(b["all"])) / 2; out[n] = dict(beats=k, both=float((own > e).mean()), extra=[a["extra"]["own"], b["extra"]["own"]], result="通過" if k >= .95 else "勉強" if k >= .9 else "未能排除運氣")
    return out


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["test", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_both.json")))} if a.stage == "judge" else {a.span: test(a.data, a.out, a.span)}
    merge(r); print(json.dumps({k: {n: {y: z for y, z in x.items() if y != "all"} for n, x in v.items()} for k, v in r.items()}, ensure_ascii=False, indent=1))
