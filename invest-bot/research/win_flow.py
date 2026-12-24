"""第六十六、六十七、七十輪：更準確量度沽空、只學沽空數據的 AI、訊號來自行業還是個別公司。規則在計算之前寫在 WIN_RATE.md。
用法：python win_flow.py sides --data 資料夾 --out 資料夾                          第六十六輪：升日及跌日分開計算
      python win_flow.py train --data 資料夾 --out 資料夾 --ai 資料夾 --seed 1      第六十七輪的訓練，種子 1、2、3 各執行一次；直線模型與種子 1 一起計算
      python win_flow.py learn --data 資料夾 --out 資料夾 --ai 資料夾               第六十七輪的比較
      python win_flow.py trade --data 資料夾 --out 資料夾                          第七十輪：行業還是個別公司
資料夾由 win_data.py 及 win_filings.py 產生。結果寫入 results/win_rate_flow.json，只有統計數字。"""
import argparse, fcntl, json, os, time, warnings
from types import SimpleNamespace
import numpy as np, pandas as pd
import win_basket as B, win_data as D, win_entry as E, win_filings_test as T, win_fresh as V, win_goal as G, win_model as M, win_next as N, win_short as H, win_timing as W

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW = N.OLD, N.NEW, N.NOW
LOSE, WIN, REST = SIDES = ("甲：只計跌日", "乙：只計升日", "丙：扣除當日升跌")                                                                                       # 第六十六輪
WINDOWS, BACK, FIRST, LAST, SEEDS, FAR = (1, 5, 10, 20, 60), (1, 5, 20, 250), 2013, 2026, (1, 2, 3), (20, 60); EARLY = "2013-01 至 2018-07"; LATER = {EARLY: ("2013-01-01", H.MIDDLE), NEW: N.TWO[NEW]}
MODELS = {f"{n}，學之後 {h} 日": (k, h) for n, k in (("決策樹", "tree"), ("直線模型", "line")) for h in FAR}; SIDE, GOAL, HOLD = .0005, .03, 60                              # 第六十七輪
INSIDE, TRADE = ("甲：行業之內", "乙：行業平均"); KINDS = ("其他", "銀行及保險", "地產及投資", "水電煤", "化工及藥廠", "科技", "石油及天然氣", "零售及批發", "食品及消費品")          # 第七十輪


def merge(r):
    p = f"{HERE}/results/win_rate_flow.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def sharper(r, names, spans=(OLD, NEW)):
    """第二十六、六十六、七十輪共用的揀選及確認規則。"""
    a, b = spans; best = max(names, key=lambda n: r[n]["持有 20 日"]["fifth"][a]["t"]); x, y = ({h: r[n][f"持有 {h} 日"] for h in (20, 60)} for n in (best, NOW)); t, u = (v[20]["fifth"][b]["t"] for v in (x, y))
    return N.decide(best, NOW, {"t 值達到 2.5，而且高於現有": t >= 2.5 and t > u, "持有 60 日的勝率及每宗平均都高於現有": all(x[60]["two"][b][m] > y[60]["two"][b][m] for m in ("net_win", "net")), "持有 20 日的勝率不低於現有": x[20]["two"][b]["net_win"] >= y[20]["two"][b]["net_win"]})


def together(p, X, spans=N.TWO):
    """全部計法用同一批公司及日子比較。"""
    return E.table(p, p.can & np.logical_and.reduce([np.isfinite(v) for v in X.values()]), X, spans)


# ---------------------------------------------------------------- 第六十六輪

def daily(S):
    """每日的沽空比例。S：沽空量及總成交量。"""
    return np.where(S[1] > 0, S[0] / np.where(S[1] > 0, S[1], 1), np.nan)


def relative(R, full):
    """每隻股票的當日回報，減去當日全部成分股的平均。"""
    m = np.where(full & np.isfinite(R), R, np.nan); return R - np.nanmean(np.where(np.isfinite(m).any(1)[:, None], m, 0), axis=1)[:, None]


def sides(S, rel, n=20, need=15, few=5):
    """過去 n 日之中，只計跑輸平均的日子，以及只計跑贏平均的日子。最少 need 日有數據，每一邊最少 few 日。"""
    has = np.isfinite(daily(S)) & np.isfinite(rel); enough = H.total(has.astype(float), n) >= need; r = {}
    for name, m in ((LOSE, rel < 0), (WIN, rel > 0)):
        z = has & m; a, c = (H.total(np.where(z, np.nan_to_num(x), 0.), n) for x in S); r[name] = np.where(enough & (H.total(z.astype(float), n) >= few) & (c > 0), a / np.where(c > 0, c, 1), np.nan)
    return r


def rest(S, R, full, n=20, need=15):
    """每日扣除「當日升跌名次」可以解釋的部分，再取 n 日平均。"""
    one = daily(S); ok = full & np.isfinite(one) & np.isfinite(R); return pd.DataFrame(W.plain(H.place(one, ok), [H.place(R, ok)], ok)).rolling(n, min_periods=need).mean().to_numpy()


def compare_sides(p):
    R = p.b.R.to_numpy(float); r = together(p, {NOW: p.short} | sides(p.S, relative(R, p.b.full)) | {REST: rest(p.S, R, p.b.full)}); return r | dict(verdict=sharper(r, SIDES))


# ---------------------------------------------------------------- 第六十七輪

def items(b, S, short, times):
    """登記的 20 項資料，全部在當日收市後已知。"""
    one, R = daily(S), b.R.to_numpy(float); rel = relative(R, b.full); s = {n: H.ratio(S, n, int(np.ceil(.75 * n))) for n in WINDOWS}; q = sides(S, rel); o, v = pd.DataFrame(one), pd.DataFrame(np.where(np.isfinite(one), rel, np.nan))
    x = {f"沽空比例 {n} 日": s[n] for n in WINDOWS} | {"5 日減 20 日": s[5] - s[20], "20 日減 60 日": s[20] - s[60], "20 日減之前 250 日": E.own(S, short)[0], "每日沽空比例的波動": o.rolling(20, min_periods=15).std().to_numpy(), "跌日沽空比例": q[LOSE], "升日沽空比例": q[WIN], "跌日減升日": q[LOSE] - q[WIN], "沽空比例與當日升跌的相關": o.rolling(20, min_periods=15).corr(v).to_numpy(), "場外成交佔比": V.outside_share(b, S, times)[V.ITEMS[0]]}
    return x | {"60 日波動": D.roll(b.R, 60).std().to_numpy(), "20 日平均成交額": D.roll(pd.DataFrame(b.DV.astype(float)), 20).mean().to_numpy()} | {f"過去 {n} 日回報": (b.C / b.C.shift(n) - 1).to_numpy() for n in BACK}


class Rows:
    """逐格資料：第 n 列是第 t[n] 日、第 i[n] 間公司。只有成分股、有沽空數據及成交額的格：沒有成交額的，全部是之後除牌的公司，如果留下來，AI 就可以憑「缺少資料」認出它們，等於偷看未來。"""
    def __init__(self, b, S, times):
        short = H.ratio(S); self.base = b.full & np.isfinite(short) & (b.DV > 0); self.t, self.i = np.nonzero(self.base); x = items(b, S, short, times); self.names, self.shape = list(x), short.shape; self.year = np.array([int(str(d)[:4]) for d in b.days]); self.start = np.searchsorted(self.t, np.arange(len(b.days) + 1))
        self.X = np.column_stack([H.place(np.where(np.isfinite(v), v, np.nan), self.base)[self.t, self.i].astype(np.float32) for v in x.values()]); self.y = {h: (H.place(f, self.base & np.isfinite(f)) - .5)[self.t, self.i].astype(np.float32) for h in FAR for f in [D.forward(b, h).astype(float)]}

    rows = M.Table.rows

    def grid(self, v):
        """逐格分數轉為每日名次，再放回「日 × 公司」；愈低愈好。"""
        g = np.full(self.shape, np.nan); g[self.t, self.i] = v; return 1 - H.place(g, self.base & np.isfinite(g))


def line(X, y, share=.01):
    """嶺回歸。X 是名次（0 至 1），缺少的當作中間。"""
    A = np.nan_to_num(X.astype(float) - .5); return np.linalg.solve(A.T @ A + share * len(A) * np.eye(A.shape[1]), A.T @ y.astype(float))


def train(rows, ai, seed, years=range(FIRST, LAST + 1), threads=1):
    """每年年初重新訓練，只用之前最多 8 年，而且答案在該年第一日之前已經全部知道。"""
    import lightgbm as lgb
    os.makedirs(ai, exist_ok=True); weight = {}
    for h in FAR:
        t0, tree, flat = time.time(), np.full(len(rows.t), np.nan, np.float32), np.full(len(rows.t), np.nan, np.float32)
        for year in years:
            k = rows.rows(M.training_days(rows, year, h, seed)); k = k[np.isfinite(rows.y[h][k])]; z = rows.rows(np.flatnonzero(rows.year == year))
            if not len(k) or not len(z):
                continue
            m = lgb.train(dict(M.PARAMS, seed=seed, num_threads=threads), lgb.Dataset(rows.X[k], rows.y[h][k], free_raw_data=True), M.ROUNDS); tree[z] = m.predict(rows.X[z], num_threads=threads); weight[f"{h}_{year}"] = dict(zip(rows.names, (m.feature_importance("gain") / m.feature_importance("gain").sum()).round(4).tolist()))
            if seed == 1:
                flat[z] = np.nan_to_num(rows.X[z] - .5) @ line(rows.X[k], rows.y[h][k])
        np.save(f"{ai}/tree_{h}_{seed}.npy", tree); print("決策樹", h, seed, round(time.time() - t0), "秒", flush=True)
        if seed == 1:
            np.save(f"{ai}/line_{h}_1.npy", flat)
    json.dump(weight, open(f"{ai}/weight_{seed}.json", "w"), ensure_ascii=False)


def scores(rows, ai):
    """每個版本的評分，愈低愈好；決策樹是三個種子的名次平均。"""
    return {n: np.mean([rows.grid(np.load(f"{ai}/{k}_{h}_{s}.npy")) for s in (SEEDS if k == "tree" else (1,))], axis=0) for n, (k, h) in MODELS.items()}


def alike(a, b, z):
    """兩種評分每日的名次相關系數，取平均。"""
    return float(np.nanmean([pd.Series(a[d]).corr(pd.Series(b[d]), method="spearman") for d in np.flatnonzero(z)[::20]]))


def learn(data, out, ai):
    p = N.Pool(data, out, fix=B.whole); rows = Rows(p.b, p.S, np.load(f"{out}/multiple.npy")); X = scores(rows, ai); r = together(p, {NOW: p.short} | X, LATER); a = EARLY; best = max(MODELS, key=lambda n: r[n]["持有 20 日"]["fifth"][a]["t"]); can = p.can & np.isfinite(X[best])
    pn, s, can2 = B.prepare(data, out); can2 = can2 & can; r["一籃"] = {n: G.tell(pn, *G.every(pn, can2, {"a": (GOAL, None)}, LATER[a][0], q, hold=HOLD, side=SIDE), ["a"], LATER, HOLD)["a"] for n, q in ((NOW, s), (best, X[best]))}
    z = p.can.any(1) & (p.b.days >= LATER[a][0]); r["與現有評分的相關"] = {n: alike(np.where(can, v, np.nan), np.where(can, p.short, np.nan), z) for n, v in X.items()}
    w = [json.load(open(f"{ai}/weight_{q}.json")) for q in SEEDS]; h = MODELS[best][1]; r["最重視的資料"] = {n: float(np.mean([v[k][n] for v in w for k in v if k.startswith(f"{h}_")])) for n in rows.names}
    return r | dict(verdict=smarter(r, best))


def smarter(r, best):
    """第六十七輪登記的標準。"""
    x, y = ({h: r[n][f"持有 {h} 日"] for h in (20, 60)} for n in (best, NOW)); t, u = (v[20]["fifth"][NEW]["t"] for v in (x, y)); a, b = (r["一籃"][n][NEW] for n in (best, NOW))
    return N.decide(best, NOW, {"t 值達到 2.5，而且高於現有": t >= 2.5 and t > u, "2 隻持有 60 日，勝率及每宗平均都高於現有": all(x[60]["two"][NEW][m] > y[60]["two"][NEW][m] for m in ("net_win", "net")), "10 隻一籃升 3% 就賣，勝率及每籃平均都高於現有": a["net_win"] > b["net_win"] and a["net"] > b["net"]})


# ---------------------------------------------------------------- 第七十輪

def others(short, can, kind, few=5):
    """同一行業其他公司的平均沽空比例。當日同一行業最少要有 few 間可以選的公司。"""
    r = np.full(short.shape, np.nan)
    for k in np.unique(kind):
        m = can & (kind == k) & np.isfinite(short); c = m.sum(1)[:, None]; s = np.where(m, short, 0).sum(1)[:, None]; r = np.where(m & (c >= few), (s - np.nan_to_num(short)) / np.maximum(c - 1, 1), r)
    return r


def trades(p, kind):
    o = others(p.short, p.can, kind); X = {NOW: p.short, INSIDE: p.short - o, TRADE: o}; r = together(p, X); can = p.can & np.isfinite(o); low = H.place(-p.short, can) > .8
    r["行業"] = {k: {n: dict(short=float(np.nanmean(np.where(can & (kind == j), p.short, np.nan)[z])) if (can & (kind == j))[z].any() else None, share=float((can & (kind == j))[z].sum() / can[z].sum()), low=float((low & (kind == j))[z].sum() / low[z].sum())) for j, n in enumerate(KINDS)} for k, z in N.inside(p.b.days, N.TWO).items()}
    return r | dict(verdict=sharper(r, (INSIDE, TRADE)))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["sides", "train", "learn", "trade"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--ai"); ap.add_argument("--seed", type=int, default=1); a = ap.parse_args(); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    if a.stage == "train":
        b = B.whole(D.load(a.data)); train(Rows(b, np.load(f"{a.out}/short.npy").astype(float), np.load(f"{a.out}/multiple.npy")), a.ai, a.seed)
    else:
        r = learn(a.data, a.out, a.ai) if a.stage == "learn" else (lambda p: compare_sides(p) if a.stage == "sides" else trades(p, T.industry(T.Panel(a.data, a.out))))(N.Pool(a.data, a.out, fix=B.whole)); merge({a.stage: r})
        for n, y in r.items():
            print("==", n, "" if isinstance(y, dict) else q(y)); [print("  ", m, q(z)) for m, z in (y.items() if isinstance(y, dict) else ())]
