"""第八十二輪：現成的表格 AI（TabPFN 第二版，Hollmann 等，2025 年，《自然》期刊）。規則在計算之前寫在 WIN_RATE.md。
用法：python win_table.py pack  --data 資料夾 --out 資料夾 --keep 資料夾             整理資料，只需要一次
      python win_table.py score --keep 資料夾 --model 權重檔 --seed 1               給 AI 看例子，再評分；要用裝了 tabpfn 的環境
      python win_table.py judge --data 資料夾 --out 資料夾 --keep 資料夾             比較
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_table.json，只有統計數字。
TabPFN 第二版的權重由 Prior Labs 提供（Prior Labs License，要註明出處），不包括在這個倉庫。"""
import argparse, json, os, time, warnings
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); HOLD, STEP, SHOW, YEARS, SEEDS, FOUND = 20, 5, 3000, 5, (1, 2, 3), "表格 AI（TabPFN 第二版）"


def pack(data, out, keep):
    """逐格資料：22 項名次減 0.5（沒有資料當作中間）；y 是之後 20 日回報在當日的名次減 0.5。"""
    import pandas as pd, win_evolve as W, win_short as H
    os.makedirs(keep, exist_ok=True); p, can, x = W.world(data, out); t, i = np.nonzero(can); X = np.column_stack([np.nan_to_num(pd.DataFrame(np.where(can, v, np.nan)).rank(axis=1, pct=True).to_numpy()[t, i] - .5) for v in x.values()]).astype(np.float32); f = p.y[HOLD]; y = (H.place(f, can & np.isfinite(f)) - .5)[t, i].astype(np.float32)
    np.savez(f"{keep}/table.npz", t=t, i=i, X=X, y=y, days=p.b.days, shape=np.array(can.shape), names=np.array(list(x)))


def halves(days, first=2013):
    """每半年一段：（開始日, 結束日）的位置，結束日不包括在內。"""
    k = np.array([2 * int(str(d)[:4]) + (str(d)[5:7] > "06") for d in days]); return [(int(np.searchsorted(k, h)), int(np.searchsorted(k, h, side="right"))) for h in range(2 * first, k[-1] + 1)]


def examples(t, y, start, seed, show=SHOW, back=YEARS * 252, hold=HOLD):
    """由開始日之前 5 年抽例子，而且之後 20 日的回報在開始日之前已經完結。"""
    k = np.flatnonzero((t >= start - back) & (t + hold + 1 < start) & np.isfinite(y)); return np.random.default_rng([seed, start]).choice(k, min(show, len(k)), replace=False)


def marks(days, begin, step=STEP):
    """評分的日子：由第一段開始，每 5 個交易日一次。"""
    return np.arange(begin, len(days), step)


def score(z, make, seed, tell=None, keep=None):
    """傳回逐格評分，只有評分日有數字。make()：傳回一個有 fit 及 predict 的模型。keep：每半年的評分存放在這裏，中途停了可以接着做。"""
    t, y, X, r, h = z["t"], z["y"], z["X"], np.full(len(z["t"]), np.nan, np.float32), halves(z["days"]); on = np.isin(t, marks(z["days"], h[0][0]))
    for a, b in h:
        k, q, p = examples(t, y, a, seed), np.flatnonzero(on & (t >= a) & (t < b)), f"{keep}/part_{seed}_{a}.npy"; t0 = time.time()
        if keep and os.path.exists(p):
            r[q] = np.load(p); continue
        if len(q):
            m = make(); m.fit(X[k], y[k]); r[q] = m.predict(X[q])
        if keep:
            np.save(f"{p}.tmp.npy", r[q]); os.replace(f"{p}.tmp.npy", p)
        if tell:
            tell(a, len(k), len(q), time.time() - t0)
    return r


def carry(grid, days, on):
    """評分日之間沿用最近一次的評分；第一次評分之前是空白。"""
    r = np.full(grid.shape, np.nan)
    for k, d in enumerate(on):
        r[d:on[k + 1] if k + 1 < len(on) else len(days)] = grid[d]
    return r


def judge(data, out, keep):
    import win_entry as E, win_evolve as W, win_flow as F, win_next as N, win_short as H
    p, can, _ = W.world(data, out); z = np.load(f"{keep}/table.npz"); on, g = marks(z["days"], halves(z["days"])[0][0]), []
    for s in SEEDS:
        v = np.full(can.shape, np.nan); v[z["t"], z["i"]] = np.load(f"{keep}/score_{s}.npy"); g.append(H.place(v, can & np.isfinite(v)))
    v = carry(-np.mean(g, axis=0), p.b.days, on); m = can & np.isfinite(v); r = {}
    for n, s in ((N.NOW, p.short), (FOUND, v)):
        d = p.group(HOLD, m, s).gap(); r[n] = {k: H.apart(d[on[(p.b.days[on] >= a) & (p.b.days[on] < b)]], HOLD // STEP) for k, (a, b) in F.LATER.items()}
    r = {"每 5 日一次的 t 值": r, "成績": E.table(p, m, {N.NOW: p.short, FOUND: v}, F.LATER), "與現有評分的相關": {k: F.alike(np.where(m, v, np.nan), np.where(m, p.short, np.nan), (p.b.days >= a) & (p.b.days < b) & m.any(1)) for k, (a, b) in F.LATER.items()}}
    return r | dict(verdict=decide(r, *F.LATER))


def decide(r, old, new):
    """登記的標準：兩段的 t 值都要高於 2，另加第八十一輪的三項。"""
    import win_next as N
    t, u = (r["每 5 日一次的 t 值"][n] for n in (FOUND, N.NOW)); x, y = ({h: r["成績"][n][f"持有 {h} 日"]["two"][new] for h in (20, 60)} for n in (FOUND, N.NOW))
    return N.decide(FOUND, N.NOW, {"兩段的 t 值都高於 2": t[old] > 2 and t[new] > 2, "t 值達到 2.5，而且高於現有": t[new] >= 2.5 and t[new] > u[new], "持有 60 日的勝率及每宗平均都高於現有": all(x[60][m] > y[60][m] for m in ("net_win", "net")), "持有 20 日的勝率不低於現有": x[20]["net_win"] >= y[20]["net_win"]})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["pack", "score", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--keep", required=True); ap.add_argument("--model"); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--threads", type=int, default=1); a = ap.parse_args()
    if a.stage == "pack":
        pack(a.data, a.out, a.keep)
    elif a.stage == "score":
        import torch
        from tabpfn import TabPFNRegressor
        torch.set_num_threads(a.threads); make = lambda: TabPFNRegressor(model_path=a.model, n_estimators=1, device="cpu", ignore_pretraining_limits=True, random_state=a.seed)
        np.save(f"{a.keep}/score_{a.seed}.npy", score(np.load(f"{a.keep}/table.npz"), make, a.seed, lambda d, k, q, s: print(a.seed, d, k, q, round(s), "秒", flush=True), a.keep))
    else:
        r = judge(a.data, a.out, a.keep); json.dump(r, open(f"{HERE}/results/win_rate_table.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
