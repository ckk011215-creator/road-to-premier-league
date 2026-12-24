"""短線勝率研究，第八輪：核實「沽空比例低」是不是只靠幾間公司。規則及判斷標準見 WIN_RATE.md。

用法：python win_names.py --data win_data 的輸出 --out win_filings 的輸出
"""
import argparse, json, os, warnings
import numpy as np
import win_data as D, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); HOLD, YEAR = 60, 250
TWO = {"2009-09 至 2018-07": (H.FIRST, H.MIDDLE), "2018-08 至 2026": (H.MIDDLE, H.LAST)}; ALL = TWO | {"全期": (H.FIRST, H.LAST)}


def chosen(g, k=2, first=H.FIRST):
    """每日選中的公司。傳回（公司編號, 被選中日數, 對成績的貢獻：比同日平均多賺的總和），由最常被選中的開始。"""
    t, i = g.pick(g.short, g.can, k); full = np.bincount(t, minlength=len(g.days)) == k; ok = full[t] & (g.days[t] >= first); t, i = t[ok], i[ok]; n = g.can.sum(1); mean = np.where(g.can, g.y, 0).sum(1) / np.maximum(n, 1); size = g.can.shape[1]
    count, extra = np.bincount(i, minlength=size), np.bincount(i, g.y[t, i] - mean[t], size); order = np.argsort(-count, kind="stable"); order = order[count[order] > 0]; return order, count[order], extra[order]


def halves(g, first, last, times=500, seed=1):
    """把公司隨機分成兩半，每次只在其中一半之中選沽空比例最低的五分之一，與那一半的平均比較。傳回 times × 2 個每日平均分別。"""
    z = np.flatnonzero((g.days >= first) & (g.days < last)); can = g.can[z]; s = np.where(can, g.short[z], np.inf); o = np.argsort(s, axis=1, kind="stable"); most = int(can.sum(1).max()); o = o[:, :most]; on = np.take_along_axis(can, o, 1); y = np.where(on, np.take_along_axis(np.where(can, g.y[z], 0), o, 1), 0)
    def one(half):
        m = on & half[o]; n = m.sum(1, keepdims=True); low = m & (np.cumsum(m, 1) < .2 * n + 1 - 1e-9); c = low.sum(1); d = np.where((c > 4) & (n[:, 0] > 25), (y * low).sum(1) / np.maximum(c, 1) - (y * m).sum(1) / np.maximum(n[:, 0], 1), np.nan); return float(np.nanmean(d))
    rng = np.random.default_rng(seed); size = g.can.shape[1]; r = []
    for _ in range(times):
        half = np.zeros(size, bool); half[rng.permutation(size)[:size // 2]] = True; r.append((one(half), one(~half)))
    return np.array(r), one(np.ones(size, bool))


def study(data, out, times=500):
    b = D.load(data); S = np.load(f"{out}/short.npy").astype(float); s, moves, vol = H.ratio(S), H.moving(b.AC), D.roll(b.R, 60).std().to_numpy(); calm = H.place(vol, b.full) <= .5; far, near = D.forward(b, HOLD).astype(float), D.forward(b, H.HOLD).astype(float); cost = R.round_trip(2, *R.costs()["ibkr"])
    small = lambda keep: H.each_day(H.Group(b.days, b.full & calm & moves & keep, far, s, vol, moves, HOLD), 2, cost, ALL, HOLD); signal = lambda keep, v=s: H.Group(b.days, b.full & keep, near, v, vol, moves).spans(ALL); without = lambda i: ~np.isin(np.arange(len(b.names)), i)[None]
    i, n, x = chosen(H.Group(b.days, b.full & calm & moves, far, s, vol, moves, HOLD)); best = i[np.argsort(-x, kind="stable")]; total = n.sum(); r = dict(companies=len(i), top=[dict(name=str(b.names[j]), days=int(c), share=float(c / total), extra=float(e / total)) for j, c, e in list(zip(i, n, x))[:15]], best=[dict(name=str(b.names[j]), days=int(n[i == j][0]), extra=float(x[i == j][0] / total)) for j in best[:10]], total_extra=float(x.sum() / total), top10_share=float(n[:10].sum() / total), without={})
    for label, cut in (("全部公司", i[:0]), ("剔除最常被選中的 5 間", i[:5]), ("剔除最常被選中的 10 間", i[:10]), ("剔除最常被選中的 20 間", i[:20]), ("剔除貢獻最大的 5 間", best[:5]), ("剔除貢獻最大的 10 間", best[:10])):
        r["without"][label] = dict(small=small(without(cut)), signal=signal(without(cut)))
    level = H.ratio(S, YEAR, 200); r["parts"] = {"長期水平（過去 250 日平均）": signal(np.isfinite(level), level), "近期變化（最近 20 日減去長期水平）": signal(np.isfinite(level), s - level), "原本（最近 20 日），同一段日子": signal(np.isfinite(level))}
    h, whole = halves(H.Group(b.days, b.full, near, s, vol, moves), H.FIRST, H.LAST, times); r["halves"] = dict(whole=whole, above=float((h > 0).mean()), both=float((h > 0).all(1).mean()), low=float(np.quantile(h, .05)), middle=float(np.median(h)), high=float(np.quantile(h, .95)))
    z = r["without"]["剔除最常被選中的 10 間"]; c = {"全期 t 值高於 2": z["signal"]["全期"]["extra"] > 0 and z["signal"]["全期"]["t"] > 2} | {f"{k}：2 隻的勝率及每宗平均高於平均": z["small"][k]["net_win"] > z["small"][k]["pool_win"] and z["small"][k]["net"] > z["small"][k]["pool_net"] for k in TWO}; return r | dict(checks=c, result="不是只靠幾間公司" if all(c.values()) else "有集中風險")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); r = study(a.data, a.out); json.dump(r, open(f"{HERE}/results/win_rate_names.json", "w"), ensure_ascii=False, indent=1); q = lambda v: f"{100 * v:+.2f}%"
    print("不同公司", r["companies"], "最常見 10 間佔", f"{100 * r['top10_share']:.0f}%", [(x["name"], f"{100 * x['share']:.1f}%", q(x["extra"])) for x in r["top"]]); print("貢獻最大", [(x["name"], x["days"], q(x["extra"])) for x in r["best"]], "合計", q(r["total_extra"]))
    for n, x in r["without"].items():
        print(n, "；".join(f"{k} 勝率 {100 * v['net_win']:.1f}%（{100 * v['pool_win']:.1f}%） {q(v['net'])}（{q(v['pool_net'])}）" for k, v in x["small"].items()), "｜五分之一", "；".join(f"{k} {q(v['extra'])} t {v['t']:.2f}" for k, v in x["signal"].items()))
    for n, x in r["parts"].items():
        print(n, "；".join(f"{k} {q(v['extra'])} t {v['t']:.2f} 勝率 {100 * v['win']:+.1f}" for k, v in x.items()))
    print(r["halves"], r["checks"], r["result"])
