"""第一百四十輪（核對）：用較嚴格的隨機對照，重新核對現有的主力做法。規則在計算之前寫在 WIN_RATE.md。
以前的對照是每日或每個設定重新抽一套隨機評分；沽空比例卻會維持一段時間，令同一批公司不斷被買入。這裏把每間公司整段時間的沽空比例，在公司之間隨機對調，保留持續性，只破壞「是哪一間公司」。
用法：python win_swap.py signal  --data 資料夾 --out 資料夾                              沽空比例本身的 t 值
      python win_swap.py account --data 資料夾 --out 資料夾 --span old 或 new            三種玩法的戶口
      python win_swap.py judge
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_swap.json，只有統計數字。"""
import argparse, fcntl, json, multiprocessing, os, warnings
import numpy as np
import win_core as C, win_next as N, win_order as X, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); TIMES, WORKERS = 200, 4; WAYS = {"十隻分開買，賺 3% 就賣，第 60 日起不蝕就賣，最長 120 日": (X.PICK, 10), "十隻分開買，各持有 60 日": (X.BASE, 10), "兩隻，各持有 60 日": (X.BASE, 2)}
KEEP = ("yearly", "extra", "net_win", "drawdown"); SPANS = N.TWO | {"兩段合計": (min(a for a, _ in N.TWO.values()), max(b for _, b in N.TWO.values()))}


def merge(r):
    p = f"{HERE}/results/win_rate_swap.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def swap(s, seed, spy, tries=80):
    """同一個 seed 得出同一次對調，所以不同計算日數的沽空比例可以一齊對調。對調到的公司當日沒有數據，就再抽另一間；原本沒有數據的公司仍然沒有。"""
    rng, who, out, miss = np.random.default_rng(seed), np.delete(np.arange(s.shape[1]), spy), np.full(s.shape, np.nan), np.isfinite(s)
    for _ in range(tries):
        to = np.arange(s.shape[1]); to[who] = rng.permutation(who); x = s[:, to]; new = miss & np.isfinite(x); out[new] = x[new]; miss &= ~new
        if not miss.any():
            return out
    return np.where(miss, np.nanmedian(s, 1)[:, None], out)


def accounts(pn, can, scores, i0, m, ways=WAYS):
    """每種玩法 108 個設定的中位數。"""
    r = {}
    for n, (rule, k) in ways.items():
        x = []
        for h, s, ok, i in X.settings(scores, can, i0, None):
            g, d, c = X.days(rule, h); deals = X.plan(pn, s, ok, i, g, d, c, k=k); v = X.account(pn, deals, i, k=k)[d // k * (k - 1) - 1:]; w = m[-len(v):]; year = lambda y: (y[-1] / y[0]) ** (252 / len(y)) - 1; net = np.array([X.money(pn, e, j, gone, p) * (1 - X.SIDE) / X.W.price(pn, t, j) - 1 for t, e, _, j, gone, p in deals if e < pn.T]); x.append((year(v), year(v) - year(w), (net > 0).mean(), (v / np.maximum.accumulate(v) - 1).min()))
        r[n] = np.median(x, 0)
    return r


def one(x):
    pn, can, scores, i0, m = WORLD; seed = [140, x]; return accounts(pn, can, [(swap(s, seed, pn.spy), ok) for s, ok in scores], i0, m)


def spread(own, e):
    """own：真實成績；e：每套對調的成績。"""
    return dict(own=float(own), low=float(np.quantile(e, .05)), middle=float(np.median(e)), high=float(np.quantile(e, .95)), beats=float((own > e).mean()))


def test(data, out, span):
    global WORLD
    pn, can, i0, m, scores, _ = X.load(data, out, span, 0); WORLD = pn, can, scores, i0, m; own = accounts(pn, can, scores, i0, m)
    with multiprocessing.get_context("fork").Pool(WORKERS) as pool:
        e = pool.map(one, range(TIMES), chunksize=5)
    return {n: {k: spread(own[n][j], np.array([x[n][j] for x in e])) for j, k in enumerate(KEEP)} | {"all": [round(float(x[n][0]), 5) for x in e]} for n in WAYS}


def signal(data, out, hold=20):
    """較平穩的一半之中，沽空比例最低的五分之一，之後 20 日比整批平均多升多少。t 值用不重疊的時段。"""
    p = N.Pool(data, out, holds=(hold,), fix=C.B.whole); spy = p.b.spy; inside = N.inside(p.b.days, SPANS); t = lambda s: [H.apart(p.group(hold, p.can, s).gap()[k], hold) for k in inside.values()]; own = t(p.short); e = np.array([t(swap(p.short, [140, x], spy)) for x in range(TIMES)]); return {n: spread(own[j], e[:, j]) | dict(spread=float(e[:, j].std())) for j, n in enumerate(SPANS)}


def judge(r):
    """預先寫下的判斷：2018-08 至 2026 的每年回報，真實評分高過多少對調評分。另列兩段每年回報的平均。"""
    out = {}
    for n in WAYS:
        a, b = r["account_old"][n], r["account_new"][n]; k = b["yearly"]["beats"]; own = (a["yearly"]["own"] + b["yearly"]["own"]) / 2; e = (np.array(a["all"]) + np.array(b["all"])) / 2; out[n] = dict(beats=k, both=float((own > e).mean()), result="通過" if k >= .95 else "勉強" if k >= .9 else "未能排除運氣")
    return out


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["signal", "account", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_swap.json")))} if a.stage == "judge" else {"signal": signal(a.data, a.out)} if a.stage == "signal" else {f"account_{a.span}": test(a.data, a.out, a.span)}
    merge(r); print(json.dumps({k: {n: {y: z for y, z in x.items() if y != "all"} for n, x in v.items()} for k, v in r.items()}, ensure_ascii=False, indent=1))
