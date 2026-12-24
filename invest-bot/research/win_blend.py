"""短線勝率研究，第二輪改進：把有證據的資料合成一個評分。規則見 WIN_RATE.md「第二輪改進」。

先執行 win_data.py 及 win_filings.py（全部步驟），再執行：
  python win_blend.py train --data win_data 的輸出 --out win_filings 的輸出 --ai 資料夾 [--part 0/2]      AI 加沽空量，每年重新訓練
  python win_blend.py test  --data … --out … --ai …                                                   五個版本比較，寫入結果檔
"""
import argparse, json, os, time, warnings
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import numpy as np
import win_data as D, win_exam as X, win_filings as S, win_filings_test as T, win_lessons as L, win_model as M, win_more as W, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); FIRST, LAST, NEED = 2013, 2026, 2.5       # 由哪一年開始預測；採用一項資料所需的 t 值（不重疊）
SPANS = {"2013 至 2020": ("2013-01-01", "2021-01-01"), "2021 至 2026": ("2021-01-01", "2027-01-01")}
A, B, C, AC, BC = "甲：沽空比例低", "乙：每年揀選再平均", "丙：AI 加沽空量", "甲＋丙", "乙＋丙"
MORE = {"派息": ("預計",), "成交量": ("五年成交量",), "長期反轉": ("三年前", "一年半前"), "季節": ("年前",)}


def short_items(p):
    return T.shorting(p, "2009-08-03", "2027-01-01")


def candidates(p):
    """76 項資料：{名稱: 組別}，以及第二批 16 項的「日 × 公司」數值（要一次過計算）。"""
    more = {n: x[p.t, p.i].astype(np.float32) for n, x in W.features(np.load(f"{p.data}/base.npz")).items()}
    return {n: L.KIND[n] for n in D.FEATURES} | {n: next(g for g, k in MORE.items() if any(n.startswith(q) or (g == "季節" and q in n) for q in k)) for n in more} | {n: S.FEATURES[n][0] for n in S.NAMES} | {n: "沽空" for n in short_items(p)}, more


def both(p, q):
    """由名次 q 計出每日買最高五分之一、最低五分之一的額外回報（與當日有這項資料的全部成分股比較）。"""
    y = p.y[H.HOLD]; ok = np.isfinite(q) & np.isfinite(y) & (p.t < p.T - H.HOLD - 2); t, y, q = p.t[ok], y[ok], q[ok]; f = lambda k: (np.bincount(t[k], y[k], p.T), np.bincount(t[k], minlength=p.T)); every, n = f(slice(None)); return [np.where((c > 4) & (n > 50), s / np.maximum(c, 1) - every / np.maximum(n, 1), np.nan) for s, c in (f(q > .8), f(q <= .2))]


def _item(n):
    p, more = _shared; v = p.item(n) if n in D.FEATURES else more[n] if n in more else p.flat(np.load(f"{p.out}/filings.npy", mmap_mode="r")[S.NAMES.index(n)]) if n in S.FEATURES else short_items(p)[n]; q = p.rank(v).astype(np.float32); return n, q, both(p, q)


def choose(gaps, days, year):
    """每年年初：只用已經知道結果的日子，選出不重疊 t 值達標的（資料, 方向）。gaps：{(資料, 方向): 每日額外回報}。"""
    end = int(np.searchsorted(days, f"{year}-01-01")) - H.HOLD - 2; first = int(np.searchsorted(days, "2003-01-01")); r = {}
    for k, d in gaps.items():
        x = d[first:end]
        if np.isfinite(x).sum() >= 500:                                                              # 最少約兩年數據
            t = H.apart(x)
            if t >= NEED:
                r[k] = float(t)
    return r


def average(ranks, group, chosen):
    """同組先平均名次，再把各組平均；最少要有一半組別有資料。ranks：{資料: 名次}。"""
    g = {}
    for n, side in chosen:
        g.setdefault(group[n], []).append(ranks[n] if side > 0 else 1 - ranks[n])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore"); v = np.stack([np.nanmean(np.stack(x), 0) for x in g.values()]); return np.where(np.isfinite(v).sum(0) >= len(v) / 2, np.nanmean(v, 0), np.nan)


def yearly(p, workers=4):
    """乙：每年揀選再平均。沒有一項達標的年份就用甲。"""
    global _shared
    group, more = candidates(p); _shared = p, more; gaps, ranks = {}, {}
    with ProcessPoolExecutor(workers, mp_context=get_context("fork")) as pool:
        for n, q, (high, low) in pool.map(_item, group):
            ranks[n], gaps[n, 1], gaps[n, -1] = q, high, low
    out, used = np.full(len(p.t), np.nan), {}
    for y in range(FIRST, LAST + 1):
        c = choose(gaps, p.days, y); k = p.year[p.t] == y; used[y] = c; out[k] = average({n: ranks[n][k] for n, _ in c}, group, c) if c else ranks["沽空比例（20 日）"][k]
    return out, used


def train(p, out, part):
    """與「AI 穩守版」相同的 9 個模型及設定，只多兩項沽空資料。"""
    tb = M.Table(p.data); tb.X += [p.rank(v).astype(np.float32) for v in short_items(p).values()]; os.makedirs(out, exist_ok=True); a, b = map(int, part.split("/"))
    for n in X.SETS["名次目標（9 個模型）"][a::b]:
        t0 = time.time(); np.save(f"{out}/{n}.npy", M.walk(tb, n, FIRST, LAST)); print(n, round(time.time() - t0), "秒", flush=True)


def versions(p, ai):
    """五個版本的逐格分數，愈高愈好。"""
    low = short_items(p)["沽空比例（20 日）"]; many, used = yearly(p); tree = M.vote(M.Table(p.data), [np.load(f"{ai}/{n}.npy") for n in X.SETS["名次目標（9 個模型）"]]); r = {n: p.rank(v) for n, v in ((A, low), (B, many), (C, tree))}; return r | {AC: (r[A] + r[C]) / 2, BC: (r[B] + r[C]) / 2}, used


def spread(b, p, v, good):
    """由逐格資料變回「日 × 公司」矩陣，只填 good 的格。"""
    s = np.full(b.full.shape, np.nan); s[p.t[good], p.i[good]] = v[good]; return s


def compare(p, V):
    """全部版本用同一批公司，以及同一批隨便抽的對照。"""
    b = D.load(p.data); good = np.all([np.isfinite(v) for v in V.values()], 0) & p.full & (p.year[p.t] >= FIRST); can = spread(b, p, np.ones(len(good)), good) == 1; y, vol, moves, r = D.forward(b, H.HOLD).astype(float), D.roll(b.R, 60).std().to_numpy(), H.moving(b.AC), {}
    for n, v in V.items():
        g = H.Group(b.days, can, y, -spread(b, p, v, good), vol, moves); small = g.small(SPANS, name="評分最高", draws=0 if r else 20); r[n] = dict(top=g.spans(SPANS), small=small)
        for w, x in small.items():
            x["隨便抽"] = r[A]["small"][w]["隨便抽"]
    return r


def verdict(r):
    """登記的揀選及確認規則。"""
    old, new = SPANS; best = max(r, key=lambda n: r[n]["top"][old]["t"]); way = "較平穩的一半，2 隻，IBKR 收費"; x, a = r[best], r[A]; q, base, luck = x["small"][way]["評分最高"][new], a["small"][way]["評分最高"][new], x["small"][way]["隨便抽"][new]
    c = {"額外回報高於 0，而且高於版本甲": x["top"][new]["extra"] > max(0, a["top"][new]["extra"]), "2 隻的勝率及每宗平均都高於隨便抽": all(q[m] > luck[m] for m in ("net_win", "net")), "2 隻的勝率及每宗平均都不低於版本甲": all(q[m] >= base[m] for m in ("net_win", "net"))}
    return dict(chosen=best, checks=c, result="保留版本甲" if best == A or not all(c.values()) else "有改善，值得用新數據驗證")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["train", "test"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--ai", required=True); ap.add_argument("--part", default="0/1"); a = ap.parse_args(); p = T.Panel(a.data, a.out)
    if a.stage == "train":
        train(p, a.ai, a.part)
    else:
        V, used = versions(p, a.ai); r = compare(p, V); v = verdict(r)
        for n, x in r.items():
            print(n, "｜最高五分之一：", "；".join(f"{k} {100 * u['extra']:+.2f}% t {u['t']:.2f} 勝率 {100 * u['win']:+.1f}" for k, u in x["top"].items())); [print(f"    {w}：" + "；".join(f"{k} {100 * u['net_win']:.1f}% {100 * u['net']:+.2f}%（隨便抽 {100 * z['net_win']:.1f}% {100 * z['net']:+.2f}%）" for (k, u), z in zip(q["評分最高"].items(), q["隨便抽"].values()))) for w, q in x["small"].items()]
        [print(y, "、".join(f"{n}{'高' if s > 0 else '低'} {t:.1f}" for (n, s), t in c.items())) for y, c in used.items()]; print(v); json.dump(dict(versions=r, verdict=v, chosen_items={str(y): [[n, s, round(t, 2)] for (n, s), t in c.items()] for y, c in used.items()}), open(f"{HERE}/results/win_rate_blend.json", "w"), ensure_ascii=False, indent=1)
