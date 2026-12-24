"""第七十三輪：把沽空比例、沽空 AI（第六十七輪）、看圖 AI（第六十一輪）及「AI 穩守版」的評分合併。規則在計算之前寫在 WIN_RATE.md。
用法：python win_merge.py --data 資料夾 --out 資料夾 --flow 第六十七輪的評分 --chart 第六十一輪的評分 --vote 九個模型的平均評分.npy
結果寫入 results/win_rate_merge.json，只有統計數字。"""
import argparse, json, os, warnings
import numpy as np
import win_basket as B, win_data as D, win_flow as F, win_goal as G, win_model as M, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); NOW, NEW, EARLY, LATER = F.NOW, N.NEW, F.EARLY, F.LATER
MIXES = {"一：沽空比例＋沽空 AI": ("沽空比例", "沽空 AI"), "二：沽空比例＋看圖 AI": ("沽空比例", "看圖 AI"), "三：四種評分全部合併": ("沽空比例", "沽空 AI", "看圖 AI", "AI 穩守版")}


def blend(parts, can):
    """parts：每種評分都是愈低愈好。只計全部評分都有的格。傳回（可以比較的格, 每種組合的平均名次）。"""
    ok = can & np.logical_and.reduce([np.isfinite(v) for v in parts.values()]); r = {n: H.place(v, ok) for n, v in parts.items()}; return ok, {n: np.mean([r[k] for k in v], axis=0) for n, v in MIXES.items()}


def gather(p, data, out, flow, chart, vote):
    """四種評分，全部轉為愈低愈好。看圖 AI 用它訓練時的範圍。"""
    import win_chart as W
    chosen = lambda f, *k: __import__("functools").reduce(lambda x, y: x[y], k, json.load(open(f"{HERE}/results/{f}.json")))["chosen"]; rows = F.Rows(p.b, p.S, np.load(f"{out}/multiple.npy")); kind, far = chosen("win_rate_chart", "verdict").split("，"); b = D.load(data); tb = M.Table(data); g = np.full(p.b.full.shape, np.nan); g[tb.t, tb.i] = np.load(vote)
    return {"沽空比例": p.short, "沽空 AI": F.scores(rows, flow)[chosen("win_rate_flow", "learn", "verdict")], "看圖 AI": -W.scores(b, W.Charts(b).can, chart, kind)[int(far.split()[0])], "AI 穩守版": -g}


def run(data, out, flow, chart, vote):
    p = N.Pool(data, out, fix=B.whole); parts = gather(p, data, out, flow, chart, vote); ok, X = blend(parts, p.can); r = F.together(p, {NOW: np.where(ok, p.short, np.nan)} | X, LATER); best = max(MIXES, key=lambda n: r[n]["持有 20 日"]["fifth"][EARLY]["t"])
    pn, s, can = B.prepare(data, out); can = can & ok; r["一籃"] = {n: G.tell(pn, *G.every(pn, can, {"a": (F.GOAL, None)}, LATER[EARLY][0], q, hold=F.HOLD, side=F.SIDE), ["a"], LATER, F.HOLD)["a"] for n, q in ((NOW, s), (best, X[best]))}
    z = ok.any(1) & (p.b.days >= LATER[EARLY][0]); names = list(parts); r["評分之間的相關"] = {f"{a}與{b}": F.alike(np.where(ok, parts[a], np.nan), np.where(ok, parts[b], np.nan), z) for k, a in enumerate(names) for b in names[k + 1:]}
    return r | dict(verdict=F.smarter(r, best))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); [ap.add_argument(f"--{n}", required=True) for n in ("data", "out", "flow", "chart", "vote")]; a = ap.parse_args(); r = run(a.data, a.out, a.flow, a.chart, a.vote); json.dump(r, open(f"{HERE}/results/win_rate_merge.json", "w"), ensure_ascii=False, indent=1); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    for n, x in r.items():
        print("==", n); [print("  ", k, q(v)) for k, v in x.items()]
