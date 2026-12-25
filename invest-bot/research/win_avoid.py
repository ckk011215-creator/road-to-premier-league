"""第一百一十九輪：避開名單。不論用甚麼方法揀股，先剔走某些公司，勝率會不會高一點。規則在計算之前寫在 WIN_RATE.md。
用法：python win_avoid.py --data 資料夾 --out 資料夾
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_avoid.json，只有統計數字。"""
import argparse, json, os, warnings
import numpy as np
import win_basket as B, win_data as D, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); HOLD, COST, K, LEAST, BIG = 60, .001, 10, 30, -.2; EARLY = "1996-07 至 2009-08"; SPANS = {EARLY: ("1996-07-01", H.FIRST)} | N.TWO
NONE = "沒有剔走"; LISTS = ("甲：沽空比例最高的 20%", "乙：波動最大的 20%", "丙：甲或乙", "丁：波動最大的 50%"); ANY = "隨便買"; WAYS = (ANY, "追升", "撈底", "熱門股")


def lists(can, short, vol):
    """每張名單：該日收市後，要剔走哪些公司。沒有沽空數據的公司，不會在甲名單之內。"""
    s, v = (H.place(x, can & np.isfinite(x)) for x in (short, vol)); return dict(zip(LISTS, (s > .8, v > .8, (s > .8) | (v > .8), v > .5)))


def scores(b):
    """三種揀股方法的分數，愈低愈先買。全部只用當日或之前的資料。"""
    return {k: v.to_numpy(float) for k, v in zip(WAYS[1:], (-(b.C.shift(21) / b.C.shift(252)), b.C / b.C.shift(20), -D.roll(D.DF(np.where(b.DV > 0, b.DV, np.nan)), 20).mean()))}


def pick(score, can, k=K):
    """每日分數最低的 k 隻；不足 k 隻的日子不計。傳回（公司, 該日計不計）。"""
    s = np.where(can & np.isfinite(score), score, np.inf); i = np.argpartition(s, k - 1, axis=1)[:, :k]; return i, np.isfinite(np.take_along_axis(s, i, 1)).all(1)


def daily(y, can, score=None, cost=COST):
    """每日買入的一批：（勝率, 扣費後平均, 蝕多過 20% 的比例）。score 是 None 代表買入全部可以選的公司，即隨便買的平均。"""
    parts = ((y > cost).astype(float), y - cost, (y - cost < BIG).astype(float))
    if score is None:
        n = can.sum(1); return [np.where(n > LEAST, np.where(can, x, 0).sum(1) / np.maximum(n, 1), np.nan) for x in parts]
    i, ok = pick(score, can); return [np.where(ok, np.take_along_axis(x, i, 1).mean(1), np.nan) for x in parts]


def listed(y, can, out, cost=COST):
    """名單上的公司，每日勝率減去全部公司的勝率。名單上最少要有 5 間。"""
    w, m = (y > cost).astype(float), can & out; n, c = can.sum(1), m.sum(1); return np.where((c > 4) & (n > LEAST), np.where(m, w, 0).sum(1) / np.maximum(c, 1) - np.where(can, w, 0).sum(1) / np.maximum(n, 1), np.nan)


def table(days, y, can, away, ways, spans=SPANS):
    """{時段: {揀股方法: {名單: 成績}}}。"""
    r = {s: {w: {} for w in WAYS} for s in spans}
    for name in (NONE, *LISTS):
        allowed = can if name == NONE else can & ~away[name]
        for w in WAYS:
            x = daily(y, allowed, ways.get(w))
            for s, (a, z) in spans.items():
                on = (days >= a) & (days < z) & np.isfinite(x[1]); r[s][w][name] = dict(zip(("win", "net", "big"), (float(v[on].mean()) for v in x))) | dict(days=int(on.sum())) if on.any() else None
    return r


def marks(days, y, can, away, first=H.FIRST, last=H.LAST):
    """每張名單本身：佔多少公司，勝率低多少，不重疊計算的 t 值。"""
    on = (days >= first) & (days < last); r = {}
    for n in LISTS:
        d = listed(y, can, away[n])[on]; r[n] = dict(share=float((can & away[n])[on].sum() / can[on].sum()), gap=float(np.nanmean(d)), t=H.apart(d, HOLD))
    return r


def decide(r, spans=tuple(N.TWO)):
    """登記的標準：三項都要符合。"""
    x = {}
    for n in LISTS:
        three = lambda good: all(sum(good(r["成績"][s][w][n], r["成績"][s][w][NONE]) for w in WAYS) >= 3 for s in spans); c = {"兩段時間，四種方法之中都有最少三種勝率提高": three(lambda a, b: a["win"] > b["win"]), "兩段時間，都有最少三種每宗平均不低多過 0.1 點": three(lambda a, b: a["net"] >= b["net"] - .001), "名單上的公司勝率較低，t 值是 −2.5 或更低": r["名單上的公司"][n]["t"] <= -2.5}; x[n] = dict(checks={k: bool(v) for k, v in c.items()}, result="合格" if all(c.values()) else "不合格")
    return x


def world(data, out):
    b = B.whole(D.load(data)); y = D.forward(b, HOLD).astype(float); vol = D.roll(b.R, 60).std().to_numpy(); can = b.full & H.moving(b.AC) & np.isfinite(y) & np.isfinite(vol); can[len(b.days) - HOLD - 2:] = False; return b, y, can, lists(can, H.ratio(np.load(f"{out}/short.npy").astype(float)), vol)


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); b, y, can, away = world(a.data, a.out)
    r = {"成績": table(b.days, y, can, away, scores(b)), "名單上的公司": marks(b.days, y, can, away)}; r["judged"] = decide(r); json.dump(r, open(f"{HERE}/results/win_rate_avoid.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
