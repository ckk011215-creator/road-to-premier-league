"""第一百二十七輪：六項之前未逐項測試過的學術資料，全部只用股價及派息計算。規則在計算之前寫在 WIN_RATE.md。
用法：python win_extra.py --data 資料夾 --out 資料夾
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_extra.json，只有統計數字。"""
import argparse, json, os, warnings
import numpy as np
import win_basket as B, win_data as D, win_more as L, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); YEAR, SKIP, GAP, MATES = 252, 21, 21, 20; EARLY = "1996-07 至 2009-08"; SPANS = {EARLY: ("1996-07-01", H.FIRST)} | N.TWO; NOW = "現有：沽空比例最低"
NAMES = ("股息率較高", "扣除大市影響後的一年升勢較強", "一年之內升的日子較多", "大市敏感度較低", "過去一個月最大單日升幅較小", "走勢最相似的 20 間公司近一個月升得較多")


def fit(r, m, n, skip=0):
    """過去 n 日（不計最近 skip 日）每間公司對大市的敏感度，以及扣除大市影響後每日回報的平均及標準差。"""
    r = D.DF(r); q = r.notna().astype(float); m = D.DF(np.repeat(m[:, None], r.shape[1], 1)) * q.where(q > 0); roll = lambda x: x.rolling(n, min_periods=int(.8 * n)).sum().shift(skip); k, a, b, rr, mm, rm = (roll(x) for x in (q.where(q > 0), r, m, r * r, m * m, r * m))
    beta = (rm - a * b / k) / (mm - b * b / k); left = ((rr - a * a / k) - beta ** 2 * (mm - b * b / k)).clip(lower=0) / (k - 2); return beta.to_numpy(), ((a - beta * b) / k).to_numpy(), np.sqrt(left).to_numpy()


def mates(R, m, full, back=250, gap=GAP, k=MATES):
    """每 gap 日用過去 back 日扣除大市影響後的走勢，為每間成分股找出最相似的 k 間。傳回 [(由第幾日起使用, 公司, 相似的公司)]。"""
    r = []
    for t in range(back, len(R), gap):
        x = R[t - back + 1:t + 1]; i = np.flatnonzero(full[t] & np.isfinite(x).all(0))
        if len(i) <= k:
            continue
        x, g = x[:, i], m[t - back + 1:t + 1]; g = g - g.mean(); x = x - x.mean(0); x = x - np.outer(g, g @ x / (g @ g)); z = np.sqrt((x ** 2).sum(0)); x = x / np.where(z > 0, z, np.inf); c = x.T @ x; np.fill_diagonal(c, -np.inf); r.append((t, i, i[np.argpartition(-c, k - 1, axis=1)[:, :k]]))
    return r


def friends(move, found, gap=GAP):
    """相似公司的近月升幅平均。"""
    out = np.full(move.shape, np.nan)
    for t, i, j in found:
        z = slice(t, min(t + gap, len(move))); out[z][:, i] = np.nanmean(move[z][:, j], axis=2)
    return out


def scores(b):
    """六項資料，愈低愈先買。全部只用當日或之前的資料。"""
    C = D.DF(b.AC.astype(float)); r = C.pct_change(fill_method=None).to_numpy(); m = r[:, -1]; beta, _, _ = fit(r, m, YEAR); _, mean, sd = fit(r, m, YEAR - SKIP, SKIP); sign = D.DF(np.sign(r)); div = D.DF(L.dividends(b.AC.astype(float), b.PX.astype(float))); full = b.full.copy(); full[:, -1] = False
    move = (C / C.shift(20) - 1).to_numpy(); high = [div.rolling(250, min_periods=200).sum().to_numpy(), np.where(sd > 0, mean / np.where(sd > 0, sd, 1), np.nan), sign.rolling(YEAR - SKIP, min_periods=int(.8 * (YEAR - SKIP))).mean().shift(SKIP).to_numpy(), -beta, -D.DF(r).rolling(21, min_periods=17).max().to_numpy(), friends(move, mates(r, m, full))]; return dict(zip(NAMES, (-x for x in high)))


def world(data, out):
    """可以選的公司與現有做法相同；1996-07 至 2009-08 沒有沽空數據，所以不要求有沽空數據。"""
    p = N.Pool(data, out, holds=(20, 60), fix=B.whole); return p, p.b.full & (H.place(p.vol, p.b.full) <= .5) & p.moves, scores(p.b)


def measure(p, can, score, spans, early=None):
    """評分最好五分之一的額外回報（持有 20 日），以及每次買 2 隻。early：較早年代可以選的公司。"""
    d = p.group(20, can, score).gap(); r = {s: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], 20)) for s, z in N.inside(p.b.days, {k: v for k, v in spans.items() if k != EARLY}).items()}
    if early is not None and EARLY in spans:
        d = p.group(20, early, score).gap()[N.inside(p.b.days, spans)[EARLY]]; r[EARLY] = dict(extra=float(np.nanmean(d)), t=H.apart(d, 20))
    return dict(fifth=r, two={f"持有 {h} 日": H.each_day(p.group(h, can, score), 2, N.COST, {k: v for k, v in spans.items() if k != EARLY}, h) for h in (60, 20)})


def both(p, can, score):
    """與沽空比例的名次平均，各佔一半。愈低愈先買。"""
    return H.place(score, can) + H.place(p.short, can)


def compare(p, early, x, spans=SPANS):
    can = p.can & np.logical_and.reduce([np.isfinite(v) for v in x.values()]); early = early & np.logical_and.reduce([np.isfinite(v) for v in x.values()]); r = {NOW: measure(p, can, p.short, spans)} | {n: measure(p, can, v, spans, early) for n, v in x.items()}
    return r, {n: measure(p, can, both(p, can, v), spans) for n, v in x.items()}


def decide(r, spans=tuple(N.TWO)):
    """只看 2009-09 至 2018-07 揀 t 值最高的一項，再用 2018-08 至 2026 判斷。"""
    old, new = spans; best = max(NAMES, key=lambda n: r[n]["fifth"][old]["t"]); a, b = r[best], r[NOW]; x, y = (v["two"]["持有 60 日"][new] for v in (a, b)); return N.decide(best, NOW, {k: bool(v) for k, v in {"t 值達到 2.5": a["fifth"][new]["t"] >= 2.5, "t 值高過現有的沽空比例": a["fifth"][new]["t"] > b["fifth"][new]["t"], "每次買 2 隻、持有 60 日，勝率及每宗平均都高過現有": x["net_win"] > y["net_win"] and x["net"] > y["net"]}.items()})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); alone, mixed = compare(*world(a.data, a.out)); r = {"單獨使用": alone, "與沽空比例各佔一半": mixed, "judged": decide(alone)}
    json.dump(r, open(f"{HERE}/results/win_rate_extra.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
