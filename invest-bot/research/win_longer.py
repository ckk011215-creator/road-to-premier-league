"""第一百五十三輪：沽空比例低的好處可以維持多久？小額資金要付較高收費時，應該買多少隻、持有多久？做法、判斷及預期在計算之前寫在 WIN_RATE.md。
用法：python win_longer.py fade --data 資料夾 --out 資料夾                       買入之後每一段日子，比同日全部可以買的公司多升多少
      python win_longer.py real --data 資料夾 --out 資料夾 --span old 或 new     九種做法的戶口
      python win_longer.py luck --data 資料夾 --out 資料夾                       揀中的一種，與 200 套對調評分比較（2018-08 至 2026）
      python win_longer.py judge
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_longer.json，只有統計數字。"""
import argparse, fcntl, json, multiprocessing, os, warnings
import numpy as np
import win_basket as B, win_core as C, win_five as G, win_match as A, win_next as N, win_order as X, win_short as H, win_swap as W

HERE = os.path.dirname(os.path.abspath(__file__)); TIMES, WORKERS, LEAST = 200, 4, 100; HOLDS = {60: (55, 60, 65), 120: (110, 120, 130), 250: (235, 250, 265)}; SIZES = (3, 5, 10)
WAYS = {f"{k} 隻，各持有 {d} 日": (k, d) for k in SIZES for d in HOLDS}; FEES = (G.MAIN, G.SMALL, G.PIECE); PARTS = ((0, 20), (20, 60), (60, 120), (120, 250)); GROUPS = {"最低五分之一": .2, "最低 5 隻": 5}; BOTH = "兩段合計"


def merge(r):
    p = f"{HERE}/results/win_rate_longer.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def part(price, trade, a, b):
    """t 日收市後決定、t+1 日開市買入；買入之後第 a 個交易日的開市，至第 b 個交易日的開市，股價升跌多少。買入當日沒有成交就不計。"""
    T = len(price); f = np.full(price.shape, np.nan); f[:T - 1 - b] = price[1 + b:] / price[1 + a:T - b + a] - 1; f[:-1][~trade[1:]] = np.nan; return f


def chosen(s, can, size):
    """每日沽空比例最低的一批。size 小過 1 是比例，否則是隻數。"""
    out = np.zeros(can.shape, bool)
    for t in np.flatnonzero(can.sum(1) >= LEAST):
        i = np.flatnonzero(can[t]); out[t, i[np.argsort(s[t, i], kind="stable")][:int(np.ceil(size * len(i))) if size < 1 else size]] = True
    return out


def fade(days, price, trade, can, s, spans, parts=PARTS):
    """每一段日子，揀中的一批平均比同日全部可以買的公司多升多少；t 值只用不重疊的時段。"""
    r = {}
    for g, size in GROUPS.items():
        pick = chosen(s, can, size); r[g] = {}
        for a, b in parts:
            y = part(price, trade, a, b); gap = np.nanmean(np.where(pick, y, np.nan), 1) - np.nanmean(np.where(can, y, np.nan), 1); r[g][f"第 {a + 1} 至 {b} 日"] = {n: dict(gap=float(np.nanmean(gap[z])), t=float(H.apart(gap[z], b - a)), per_60=float(np.nanmean(gap[z]) * 60 / (b - a))) for n, z in N.inside(days, spans).items()}
    return r


def one_way(pn, can, scores, i0, m, k, hold, side):
    """108 個設定。每個設定傳回與指數的比較。"""
    x = []
    for h, s, ok, i in X.settings(scores, can, i0, None):
        d = HOLDS[hold][h]; deals = X.plan(pn, s, ok, i, None, d, d, k=k, side=side); x.append(C.against(X.account(pn, deals, i, 1., k, side)[d // k * (k - 1) - 1:], G.wins(pn, deals, side), m))
    return A.total(x)


def real(data, out, span):
    pn, can, i0, m, scores, _ = X.load(data, out, span, 39); return {n: {f: one_way(pn, can, scores, i0, m, k, d, G.side(f, k)) for f in FEES} for n, (k, d) in WAYS.items()}


def pick(r, fee=G.PIECE):
    """預先寫下的揀法：2009-09 至 2018-07，碎股收費，每年回報最高的一種。"""
    return max(WAYS, key=lambda n: r["old"][n][fee]["yearly"])


def one(x):
    pn, can, scores, i0, m, k, d = WORLD; v = one_way(pn, can, [(W.swap(s, [153, x], pn.spy), ok) for s, ok in scores], i0, m, k, d, G.side(G.PIECE, k)); return [v[j] for j in W.KEEP]


def luck(data, out, r):
    global WORLD
    n = pick(r); k, d = WAYS[n]; pn, can, i0, m, scores, _ = X.load(data, out, "new", 39); WORLD = pn, can, scores, i0, m, k, d; own = one_way(pn, can, scores, i0, m, k, d, G.side(G.PIECE, k))
    with multiprocessing.get_context("fork").Pool(WORKERS) as pool:
        e = np.array(pool.map(one, range(TIMES), chunksize=5))
    return dict(way=n) | {j: W.spread(own[j], e[:, i]) for i, j in enumerate(W.KEEP)}


def judge(r):
    """預先寫下的判斷。"""
    n = pick(r); k, d = WAYS[n]; x, base = (r["new"][w][G.PIECE] for w in (n, f"{k} 隻，各持有 60 日")); c = {"每年回報高過同一隻數、各持有 60 日": bool(d != 60 and x["yearly"] > base["yearly"]), "高過 95% 的對調評分": bool(r["luck"]["yearly"]["beats"] >= .95), "每年回報高過標準普爾 500 指數": bool(x["extra"] > 0)}; ok = list(c.values())
    f = r["fade"]["最低五分之一"]; late = {p: bool(all(f[p][s]["gap"] > 0 for s in N.TWO) and f[p][BOTH]["t"] >= 2) for p in list(f)[2:]}
    return dict(way=n, checks=c, result="合格" if all(ok) else "較適合小額資金，但未能高過指數" if all(ok[:2]) else "不合格", late=late)


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["fade", "real", "luck", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new"]); a = ap.parse_args(); saved = lambda: json.load(open(f"{HERE}/results/win_rate_longer.json"))
    if a.stage == "fade":
        p = N.Pool(a.data, a.out, holds=(), fix=B.whole); r = {"fade": fade(p.b.days, np.where(np.isfinite(p.b.AO), p.b.AO, p.b.AC).astype(float), p.b.trade, p.can, p.short, W.SPANS)}
    else:
        r = {a.span: real(a.data, a.out, a.span)} if a.stage == "real" else {"luck": luck(a.data, a.out, saved())} if a.stage == "luck" else {"judged": judge(saved())}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
