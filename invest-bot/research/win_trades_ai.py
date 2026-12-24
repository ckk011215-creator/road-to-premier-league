"""第一百輪：用逐宗沽空成交訓練的 AI。規則在計算之前寫在 WIN_RATE.md。
用法：python win_trades_ai.py train --data 資料夾 --out 資料夾 --keep 資料夾 --ai 資料夾 --seed 1 --first 2013 --last 2018
      python win_trades_ai.py early --data 資料夾 --out 資料夾 --keep 資料夾 --ai 資料夾 --flow 資料夾       2013-01 至 2018-07：決定是否繼續
      python win_trades_ai.py later …                                                                2018-08 至 2026：確認
--keep 是 win_trades.py 的資料夾；--flow 是第六十七輪的 AI（只用 20 項沽空及股價資料）。結果寫入 results/win_rate_trades.json，只有統計數字。"""
import argparse, json, os, time, warnings
import numpy as np
import win_basket as B, win_flow as F, win_model as M, win_next as N, win_short as H, win_trades as T

HOLD, SEEDS, EARLY, NEW, NOW = 20, (1, 2, 3), F.EARLY, N.NEW, N.NOW; PLAIN, RICH = "只用 20 項沽空及股價資料的 AI（第六十七輪）", "再加逐宗沽空成交的 AI"; SPANS = {EARLY: F.LATER[EARLY], NEW: F.LATER[NEW]}
PRICE, MONEY, HOUR = ("整數美仙", "0 至 0.4 美仙", "0.4 至 0.6 美仙", "0.6 至 1 美仙"), ("不足 2,000 美元", "2,000 至 20,000 美元", "20,000 至 200,000 美元", "200,000 美元或以上"), ("開市首半小時", "10:00 至 15:30", "收市前半小時", "正常時間以外")
NAMES = [f"{x}，佔{y}" for y in ("股數", "宗數") for z in (PRICE, MONEY, HOUR) for x in z] + [f"{a}，{b}，佔股數" for a in PRICE for b in MONEY]


def mix(X):
    """每月每間公司，各組佔沽空股數及宗數的比例，共 40 項。X：月 × 公司 × 格。"""
    r, cross = [], None
    for x in (X[..., :T.CELLS], X[..., T.CELLS:2 * T.CELLS]):
        v = x.astype(float).reshape(*X.shape[:2], 4, 4, 4); all_ = v.sum((2, 3, 4)); v = v / np.where(all_ > 0, all_, np.nan)[..., None, None, None]; r += [v.sum((3, 4)), v.sum((2, 4)), v.sum((2, 3))]; cross = v.sum(4).reshape(*X.shape[:2], 16) if cross is None else cross
    return np.concatenate([*r, cross], -1).astype(np.float32)


class Rows(F.Rows):
    """第六十七輪的 20 項，再加最近已公布的一個月的 40 項，全部是當日在成分股之中的名次。"""
    def __init__(self, b, S, times, ms, X):
        super().__init__(b, S, times); at = T.latest(b.days, ms); m = mix(X); full = [self.X]
        for k in range(m.shape[-1]):
            g = np.where((at >= 0)[:, None], m[np.maximum(at, 0), :, k], np.nan); full.append(H.place(g, self.base)[self.t, self.i].astype(np.float32)[:, None])
        self.X = np.concatenate(full, 1); self.names = self.names + NAMES


def load(data, out, keep):
    f = np.load(f"{keep}/trades.npz"); p = N.Pool(data, out, holds=(20, 60), fix=B.whole); return p, Rows(p.b, p.S, np.load(f"{out}/multiple.npy"), [str(m) for m in f["months"]], f["x"])


def train(rows, ai, seed, years, threads=2):
    """參數、訓練年數及取樣與第六十七輪相同。每年一個檔案，中途停了可以接着做。"""
    import lightgbm as lgb
    os.makedirs(ai, exist_ok=True)
    for year in years:
        p, t0 = f"{ai}/rich_{year}_{seed}.npz", time.time()
        if os.path.exists(p):
            continue
        k = rows.rows(M.training_days(rows, year, HOLD, seed)); k = k[np.isfinite(rows.y[HOLD][k])]; z = rows.rows(np.flatnonzero(rows.year == year)); m = lgb.train(dict(M.PARAMS, seed=seed, num_threads=threads), lgb.Dataset(rows.X[k], rows.y[HOLD][k], free_raw_data=True), M.ROUNDS); gain = m.feature_importance("gain")
        np.savez(p, rows=z, score=m.predict(rows.X[z], num_threads=threads).astype(np.float32), weight=(gain / gain.sum()).astype(np.float32)); print(year, seed, len(k), "格", round(time.time() - t0), "秒", flush=True)


def scores(rows, ai, flow, years):
    """兩個 AI 的評分，愈低愈好；各自是三個種子的名次平均。"""
    r = []
    for s in SEEDS:
        v = np.full(len(rows.t), np.nan, np.float32)
        for y in years:
            f = np.load(f"{ai}/rich_{y}_{s}.npz"); v[f["rows"]] = f["score"]
        r.append(rows.grid(v))
    return {PLAIN: np.mean([rows.grid(np.load(f"{flow}/tree_{HOLD}_{s}.npy")) for s in SEEDS], axis=0), RICH: np.mean(r, axis=0)}


def compare(p, rows, ai, flow, span):
    years = [int(y) for y in sorted({y for y in rows.year if SPANS[span][0] <= f"{y}-12-31" and f"{y}-01-01" < SPANS[span][1]})]; X = scores(rows, ai, flow, years); a = {span: SPANS[span]}; can = p.can & np.logical_and.reduce([np.isfinite(v) for v in X.values()]); r = T.compare(p, X, can, a)
    w = np.mean([np.load(f"{ai}/rich_{y}_{s}.npz")["weight"] for y in years for s in SEEDS], axis=0); return r | {"資料的比重": dict(sorted(zip(rows.names, w.round(4).tolist()), key=lambda x: -x[1])[:12]), "逐宗成交資料合共的比重": float(w[-len(NAMES):].sum())}


def go(r, span):
    """登記的揀選條件：t 值要高過兩者最少 0.3。"""
    t = {n: r[n]["fifth"][span]["t"] for n in (NOW, PLAIN, RICH)}; return dict(t=t, go_on=bool(t[RICH] >= max(t[NOW], t[PLAIN]) + T.BETTER))


def confirm(r, span):
    x = T.confirm(r, RICH, span); x["checks"]["t 值高於只用 20 項資料的 AI"] = bool(r[RICH]["fifth"][span]["t"] > r[PLAIN]["fifth"][span]["t"]); return N.decide(RICH, NOW, x["checks"])


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["train", "early", "later"]); [ap.add_argument(f"--{k}", required=True) for k in ("data", "out", "keep", "ai")]; ap.add_argument("--flow"); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--first", type=int, default=2013); ap.add_argument("--last", type=int, default=2018); a = ap.parse_args(); p, rows = load(a.data, a.out, a.keep)
    if a.stage == "train":
        train(rows, a.ai, a.seed, range(a.first, a.last + 1))
    else:
        span = EARLY if a.stage == "early" else NEW; r = compare(p, rows, a.ai, a.flow, span); r = {f"ai_{a.stage}": r | dict(verdict=go(r, span) if a.stage == "early" else confirm(r, span))}; T.merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
