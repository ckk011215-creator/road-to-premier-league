"""用真實股價測試兩個網上公開的 AI 選股方法。規則見 WIN_RATE.md「公開 AI 測試」。

一、Qlib（微軟開源，2020 年）：照抄官方的 Alpha158 資料（沒有成交均價，所以是 157 項）及 LightGBM 設定，每年重新訓練。
二、Chronos-2（亞馬遜開源，2025 年 10 月）：直接使用，不再訓練；用過去一年的收市價，預測之後 20 日。
用法：python win_public_ai.py qlib --data win_data 的輸出 --out 預測.npy
      python win_public_ai.py chronos --data 同上 --out 預測.npy --model 模型資料夾 --first 日期 --last 日期 --step 每隔多少日      要另外安裝 chronos-forecasting
      python win_public_ai.py score --data 同上 --qlib 預測.npy --chronos 預測.npy ...
"""
import argparse, json, os, time
import numpy as np
try:
    from numba import njit
except ImportError:                                                                             # Chronos-2 用另一個環境，不需要 numba
    njit = lambda **k: lambda f: f

HERE = os.path.dirname(os.path.abspath(__file__)); WINDOWS = np.array([5, 10, 20, 30, 60]); FIRST, LAST, TRAIN, CHECK = 2013, 2026, 7, 2          # 官方範例：訓練 7 年，再用 2 年決定何時停止訓練
PARAMS = dict(objective="mse", colsample_bytree=.8879, learning_rate=.2, subsample=.8789, lambda_l1=205.6999, lambda_l2=580.9768, max_depth=8, num_leaves=210, verbose=-1)
SPANS = {"2013 至 2020": (2013, 2020), "2021 至 2026": (2021, 2026)}


@njit(cache=True)
def corr(a, b):
    x, y = a - a.mean(), b - b.mean(); d = np.sqrt((x * x).sum() * (y * y).sum()); return (x * y).sum() / d if d > 1e-12 else np.nan


@njit(cache=True)
def alpha158(t, i, O, H, L, C, V):
    """每一格（第 t 日、第 i 隻股票）的 157 項資料，次序與 Qlib 相同。"""
    out = np.full((len(t), 157), np.nan, np.float32); e = 1e-12
    for n in range(len(t)):
        d, j = t[n], i[n]; o, h, l, c, v = O[d, j], H[d, j], L[d, j], C[d, j], V[d, j]; r = h - l + e; top, low = max(o, c), min(o, c)
        x = [(c - o) / o, (h - l) / o, (c - o) / r, (h - top) / o, (h - top) / r, (low - l) / o, (low - l) / r, (2 * c - h - l) / o, (2 * c - h - l) / r, o / c, h / c, l / c]
        for q in range(12):
            out[n, q] = x[q]
        for w in range(5):
            k = WINDOWS[w]; s = d - k + 1
            if s < 1:
                continue
            cc, hh, ll, vv, c1, v1 = C[s:d + 1, j].copy(), H[s:d + 1, j].copy(), L[s:d + 1, j].copy(), V[s:d + 1, j].copy(), C[s - 1:d, j].copy(), V[s - 1:d, j].copy()
            if np.isnan(cc.sum() + hh.sum() + ll.sum() + vv.sum() + c1[0] + v1[0]):
                continue
            m = cc.mean(); z = np.arange(k) - (k - 1) / 2; sz = (z * z).sum(); beta = (z * (cc - m)).sum() / sz; tot = ((cc - m) ** 2).sum(); std = np.sqrt(tot / (k - 1)); srt = np.sort(cc); u = lambda p: srt[int(p * (k - 1))] + (p * (k - 1) - int(p * (k - 1))) * (srt[min(int(p * (k - 1)) + 1, k - 1)] - srt[int(p * (k - 1))])
            mh, ml = hh.max(), ll.min(); a, b = (hh.argmax() + 1) / k, (ll.argmin() + 1) / k; dc, dv = cc - c1, vv - v1; ac, av = np.abs(dc).sum() + e, np.abs(dv).sum() + e; up, dn = np.maximum(dc, 0).sum(), np.maximum(-dc, 0).sum(); vu, vd = np.maximum(dv, 0).sum(), np.maximum(-dv, 0).sum(); pv = np.abs(cc / c1 - 1) * vv; mv = vv.mean()
            y = [C[d - k, j] / c, m / c, std / c, beta / c, beta * beta * sz / tot if tot > e else np.nan, (c - m - beta * z[-1]) / c, mh / c, ml / c, u(.8) / c, u(.2) / c, ((cc < c).sum() + ((cc == c).sum() + 1) / 2) / k, (c - ml) / (mh - ml + e), a, b, a - b,
                 corr(cc, np.log(vv + 1)), corr(cc / c1, np.log(vv / v1 + 1)), (dc > 0).mean(), (dc < 0).mean(), (dc > 0).mean() - (dc < 0).mean(), up / ac, dn / ac, (up - dn) / ac, mv / (v + e), np.sqrt(((vv - mv) ** 2).sum() / (k - 1)) / (v + e), np.sqrt(((pv - pv.mean()) ** 2).sum() / (k - 1)) / (pv.mean() + e), vu / av, vd / av, (vu - vd) / av]
            for q in range(29):
                out[n, 12 + q * 5 + w] = y[q]
    return out


def load(path):
    z, r = np.load(f"{path}/base.npz"), np.load(f"{path}/rows.npz"); return z, r["t"], r["i"], r["full"], np.array([int(d[:4]) for d in z["days"]])


def qlib(path, out, threads):
    """目標與官方相同：明日收市買入、後日收市賣出的回報，再以當日平均及標準差標準化。"""
    import lightgbm as lgb, pandas as pd
    z, t, i, full, year = load(path); C = z["AC"].astype(np.float64); V = np.where(C > 0, z["DV"].astype(np.float64) / C, np.nan); k = np.flatnonzero(full & (year[t] >= FIRST - TRAIN - CHECK)); T = len(year); t0 = time.time()
    X = np.concatenate([alpha158(t[q], i[q], *[z[x].astype(np.float64) for x in ("AO", "AH", "AL")], C, V) for q in np.array_split(k, 8)]); print("資料", X.shape, round(time.time() - t0), "秒", flush=True)
    y = np.full(len(k), np.nan); s = t[k] + 2 < T; y[s] = C[t[k][s] + 2, i[k][s]] / C[t[k][s] + 1, i[k][s]] - 1; g = pd.Series(y).groupby(t[k]); y = ((y - g.transform("mean")) / g.transform("std")).to_numpy(); Y, day, ok, p = year[t[k]], t[k], np.isfinite(y), np.full(len(t), np.nan, np.float32)
    for a in range(FIRST, LAST + 1):
        first = int(np.searchsorted(year, a)); tr, va, te = ok & (Y >= a - TRAIN - CHECK) & (Y < a - CHECK), ok & (Y >= a - CHECK) & (day < first - 2), Y == a; D = lgb.Dataset(X[tr], y[tr]); m = lgb.train(dict(PARAMS, num_threads=threads), D, 1000, valid_sets=[lgb.Dataset(X[va], y[va], reference=D)], callbacks=[lgb.early_stopping(50, verbose=False)]); p[k[te]] = m.predict(X[te], num_iteration=m.best_iteration, num_threads=threads); print(a, "樹", m.best_iteration, round(time.time() - t0), "秒", flush=True)
    np.save(out, p)


def chronos(path, out, model, first, last, step, threads):
    """每隔若干日，用過去 256 日收市價（取對數）預測之後 20 日。輸出：[逐格編號, 10 日中位數, 20 日中位數, 20 日平均]。"""
    import torch
    from chronos import Chronos2Pipeline
    torch.set_num_threads(threads); f = Chronos2Pipeline.from_pretrained(model, device_map="cpu", dtype=torch.float32); z, t, i, _, _ = load(path); days = z["days"]; P = np.log(z["AC"].astype(np.float64)); start = np.searchsorted(t, np.arange(len(days) + 1)); rows = []
    for d in range(int(np.searchsorted(days, first)), int(np.searchsorted(days, last, side="right")), step):
        k = np.arange(start[d], start[d + 1]); x = P[d - 255:d + 1][:, i[k]].T; q, m = f.predict_quantiles([torch.tensor(v, dtype=torch.float32) for v in x], prediction_length=20, quantile_levels=[.5], batch_size=256); q, m = np.stack([np.asarray(v).reshape(20, 1) for v in q]), np.stack([np.asarray(v).reshape(20) for v in m]); rows.append(np.column_stack([k, q[:, 9, 0] - x[:, -1], q[:, 19, 0] - x[:, -1], m[:, 19] - x[:, -1]])); np.save(out, np.concatenate(rows)); print(days[d], flush=True)      # 逐日儲存，中途停止也不會白做


def dropout(S, C, first, last, cost, top=50, drop=5):
    """Qlib 官方的 TopkDropout 策略：持有 50 隻，每日最多換 5 隻，第二日收市成交。傳回每日回報及平均每日換手。"""
    cash, hold, out, turn = 1.0, {}, [], []
    for d in range(first, last):                                                                # 用 d-1 日的評分，在 d 日收市成交，賺取 d 至 d+1 日的升跌
        s = S[d - 1]; score = lambda j: s[j] if np.isfinite(s[j]) else -np.inf; own = sorted(hold, key=score, reverse=True); new = [j for j in np.argsort(-np.where(np.isfinite(s), s, -np.inf)) if np.isfinite(s[j]) and j not in hold and np.isfinite(C[d, j])][:drop + top - len(own)]; both = sorted(own + new, key=score, reverse=True)[-drop:]; sell = [j for j in own if j in both]; value = cash + sum(hold.values()); moved = 0.0
        for j in sell:
            v = hold.pop(j); cash += v * (1 - cost); moved += v
        buy = new[:len(sell) + top - len(own)]; each = cash / len(buy) if buy else 0
        for j in buy:
            hold[int(j)] = each * (1 - cost); cash -= each; moved += each
        for j in hold:
            hold[j] *= C[d + 1, j] / C[d, j] if np.isfinite(C[d + 1, j]) and np.isfinite(C[d, j]) else 1
        now = cash + sum(hold.values()); out.append(now / value - 1); turn.append(moved / value / 2)
    return np.array(out), float(np.mean(turn[5:]))


def score(path, q, c):
    import win_exam as X, win_lessons as W, win_rate as R
    from win_news import newey
    z, t, i, full, year = load(path); T = len(year); C = z["AC"].astype(np.float64); days = z["days"]; d = X.Desk(path, None, LAST, SPANS); r = {}
    def link(p, y, h, spans):                                                                   # 每日評分與之後回報的名次相關
        import pandas as pd
        g = np.isfinite(p) & np.isfinite(y) & full; f = pd.DataFrame(dict(t=t[g], a=p[g], b=y[g])); u = f.groupby("t").rank(); u -= u.groupby(f.t).transform("mean"); s = lambda v: v.groupby(f.t).sum(); w = s(u.a * u.b) / np.sqrt(s(u.a ** 2) * s(u.b ** 2)); x = np.full(T, np.nan); x[w.index] = w; out = {}
        for n, (a, b) in spans.items():
            v = x[(days >= a) & (days < b)]; v = v[np.isfinite(v)]; m, tv = newey(v, h); out[n] = dict(mean=float(m), t=float(tv), days=len(v))
        return out
    def matched(p, y, spans, gap, k=2):                                                         # 評分最高的兩隻，與同一日波幅相近的股票比較（看過結果後才加上，只作解釋）
        ok = np.isfinite(p) & np.isfinite(y) & full; vol = d.item("vol60"); at = np.flatnonzero(ok); s = np.searchsorted(t[at], np.arange(T + 1)); own, near = np.full(T, np.nan), np.full(T, np.nan); out = {}
        for x in np.unique(t[at]):
            m = at[s[x]:s[x + 1]]; b = m[np.argsort(-p[m], kind="stable")[:k]]; own[x] = y[b].mean(); near[x] = np.mean([y[m[(np.abs(vol[m] - vol[j]) < .03) & (m != j)]].mean() for j in b])
        for n, (a, b) in spans.items():
            v = np.isfinite(own) & np.isfinite(near) & (days >= a) & (days < b)
            if v.sum() > 20:
                out[n] = dict(days=int(v.sum()), own=float(own[v].mean()), near=float(near[v].mean()), t=float(newey(own[v] - near[v], gap)[1]))
        return out
    full_spans = {n: (f"{a}-01-01", f"{b + 1}-01-01") for n, (a, b) in SPANS.items()}
    if q:
        p = np.load(q); nxt = np.full(len(t), np.nan); s = t + 2 < T; nxt[s] = C[t[s] + 2, i[s]] / C[t[s] + 1, i[s]] - 1; G = np.full((T, C.shape[1]), np.nan); G[t, i] = np.where(full, p, np.nan); r["qlib"] = dict(link={"明日": link(p, nxt, 1, full_spans)} | {f"{h} 日": link(p, np.load(f"{path}/y{h}.npy").astype(float), h, full_spans) for h in (5, 20)}, top2=d.test(p), matched=matched(p, np.load(f"{path}/y20.npy").astype(float), full_spans, 20), portfolio={})
        for n, (a, b) in SPANS.items():
            first, last = max(int(np.searchsorted(year, a)), int(t[np.isfinite(p)].min()) + 1), min(int(np.searchsorted(year, b + 1)), T - 1); even = np.array([np.nanmean(np.where(np.isfinite(G[x - 1]), C[x + 1] / C[x] - 1, np.nan)) for x in range(first, last)]); yearly = lambda v: float(np.prod(1 + v) ** (252 / len(v)) - 1); u = {}
            for name, cost in (("不計收費", 0.), ("每邊 0.05%", .0005), ("每邊 0.10%", .001)):
                v, turn = dropout(G, C, first, last, cost); u[name] = yearly(v)
            r["qlib"]["portfolio"][n] = u | dict(turnover=turn, equal=yearly(even), index=yearly(C[first + 1:last + 1, -1] / C[first:last, -1] - 1))
    if c:                                                                                       # 分三段：推出之後才是乾淨的證據
        w = np.concatenate([np.load(f) for f in c]); k = w[:, 0].astype(int); p = np.full(len(t), np.nan); p[k] = w[:, 3]; y = np.load(f"{path}/y20.npy").astype(float); when = {"2013 至 2020": ("2013-01-01", "2021-01-01"), "2021-01 至 2025-10": ("2021-01-01", "2025-11-01"), "推出之後（2025-11 起）": ("2025-11-01", "2027-01-01")}
        wide = X.Desk(path, None, LAST, {"": (2013, LAST)}); u = r["chronos"] = dict(link={"20 日": link(p, y, 5, when)}, matched=matched(p, y, when, 5), top2={}, chance={}, direction={})
        for n, (a, b) in when.items():
            g = np.isfinite(p) & full & (days[t] >= a) & (days[t] < b); u["top2"][n] = wide.test(np.where(g, p, np.nan))[""]; x = [wide.test(np.where(g, np.random.default_rng(s).random(len(t)), np.nan))[""] for s in range(20)]; u["chance"][n] = {m: float(np.mean([q[m] for q in x])) for m in x[0]}
            g &= np.isfinite(y); u["direction"][n] = dict(cases=int(g.sum()), right=float(((p[g] > 0) == (y[g] > 0)).mean()), says_up=float((p[g] > 0).mean()), up=float((y[g] > 0).mean()))
    return r


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["qlib", "chronos", "score"]); ap.add_argument("--data", required=True); ap.add_argument("--out"); ap.add_argument("--model"); ap.add_argument("--first"); ap.add_argument("--last"); ap.add_argument("--step", type=int, default=5); ap.add_argument("--threads", type=int, default=2); ap.add_argument("--qlib"); ap.add_argument("--chronos", nargs="*"); a = ap.parse_args()
    if a.stage == "qlib":
        qlib(a.data, a.out, a.threads)
    elif a.stage == "chronos":
        chronos(a.data, a.out, a.model, a.first, a.last, a.step, a.threads)
    else:
        r = score(a.data, a.qlib, a.chronos); json.dump(r, open(f"{HERE}/results/win_rate_public_ai.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
