"""第八十三至八十五輪：把規則稍為改動，看每年回報有多少是運氣；「夜間升、日間跌」的次數；訊號要多準，才有七成勝率。規則在計算之前寫在 WIN_RATE.md。
用法：python win_luck.py near   --data 資料夾 --out 資料夾 --way 十隻一籃 --span old 或 new       第八十三輪，三種玩法分開執行
      python win_luck.py night  --data 資料夾 --out 資料夾                                  第八十四輪
      python win_luck.py need   --data 資料夾 --out 資料夾 --ai 資料夾                       第八十五輪；資料夾是第六十七輪的 AI 評分
      python win_luck.py place  --data 資料夾 --out 資料夾                                  第八十五輪的補充：沽空比例的真實成績
      python win_luck.py second --data 資料夾 --out 資料夾                                  第八十五輪：重新訓練第二層 AI，量度它的準確度
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_luck.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_data as D, win_flow as F, win_goal as G, win_next as N, win_rate as R, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW, SIDE = N.OLD, N.NEW, N.NOW, .0005
TEN, PAIR, QUICK = "十隻一籃", "兩隻持有約 60 日", "兩隻短炒"; SET = {TEN: dict(goal=.03, k=10, hold=60, back=20), PAIR: dict(hold=60, back=20, k=2), QUICK: dict(take=.04, hold=20, back=20)}                      # 第八十三輪：現有設定
SPREAD = {TEN: dict(goal=(.02, .025, .03, .035, .04), k=(8, 9, 10, 11, 12), hold=(50, 55, 60, 65, 70), back=(15, 20, 25)), PAIR: dict(hold=(50, 55, 60, 65, 70), back=(10, 15, 20, 25, 30), k=(2, 3)), QUICK: dict(take=(.03, .035, .04, .045, .05), hold=(15, 18, 20, 22, 25), back=(15, 20, 25))}; STARTS = range(0, 60, 5)
OFTEN, ODD, TUG = NIGHTS = ("甲：夜間升、日間跌的次數", "乙：次數減去平日", "丙：夜間回報減日間回報"); MIX = "與沽空比例的名次平均"                                                              # 第八十四輪
AIMS, MORE, HOLDS, SIZES, GOALS = (0., .02, .05, .1, .2, .3, .5), (.15, .25, .4, .6), (5, 20, 60), (2, 10), (.6, .7, .8); ALL = "2009-09 至 2026"                                                          # 第八十五輪；MORE：只用來令內插準確一點


def merge(r):
    p = f"{HERE}/results/win_rate_luck.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 第八十三輪

def mixes(way):
    """全部配搭。"""
    x = SPREAD[way]; return [dict(zip(x, v)) for v in itertools.product(*x.values())]


def path(pn, s, can, start, way, w):
    """一個戶口：每日總值（開始時是 1）及每籃（每宗）的扣費後回報。"""
    if way == TEN:
        v, log = G.crew(pn, s, can, start, goal=w["goal"], k=w["k"], hold=w["hold"], side=SIDE); return v, np.array([x[2] for x in log])
    k = w.get("k", 2); step = w["hold"] // k; v, log = Y.ladder(pn, s, can, None, start, step, k=k, hold=w["hold"], take=w.get("take", 0.), fee=(SIDE, 0.)); a = step * (k - 1) - 1; return v[a:] / v[a], np.array([x[4] for x in log])


def account(pn, s, can, first, way, w, starts=STARTS):
    i0, r = int(np.searchsorted(pn.days, first)), []
    for j in starts:
        v, net = path(pn, s, can, i0 + j, way, w); r.append((v[-1] ** (252 / len(v)) - 1, (v / np.maximum.accumulate(v) - 1).min(), (net > 0).mean()))
    return dict(zip(("yearly", "drawdown", "net_win"), np.mean(r, axis=0).tolist()))


def spread(x):
    """中位數，以及第 10、25、75、90 百分位。"""
    return {m: {f"{100 * q:g}": float(np.quantile([v[m] for v in x], q)) for q in (0, .1, .25, .5, .75, .9, 1)} for m in x[0]}


def tell(way, real, random):
    """real、random：每種配搭的成績，次序與 mixes(way) 相同。"""
    w = mixes(way); now = real[w.index(SET[way])]; y = np.array([v["yearly"] for v in real]); return dict(count=len(w), now=now, above=float((y < now["yearly"]).mean()), real=spread(real), random=spread(random), extra=float(np.median(y) - np.median([v["yearly"] for v in random])), by={k: {f"{a:g}": float(np.median(y[[q[k] == a for q in w]])) for a in v} for k, v in SPREAD[way].items()}, all=np.round(y, 4).tolist())


def near(data, out, way, span):
    first, until = H.SPLIT[span]; pn = R.Panel(data, until); S = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); fair = B.fair(data)(pn); s = {n: H.ratio(S, n, int(np.ceil(.75 * n))) for n in SPREAD[way]["back"]}; real, random = [], []
    for j, w in enumerate(mixes(way)):
        v = s[w["back"]]; can = fair & np.isfinite(v); real.append(account(pn, v, can, first, way, w)); random.append(account(pn, np.random.default_rng(j).random(can.shape), can, first, way, w))
    return tell(way, real, random) | {B.MARKET: Y.index(pn, first)}


# ---------------------------------------------------------------- 第八十四輪

def night(b):
    """三種計法，全部在當日收市後已知，愈高愈先買。夜間：前一日收市至今日開市；日間：今日開市至收市。"""
    C, O = b.AC.astype(float), b.AO.astype(float); on = np.full(C.shape, np.nan); on[1:] = O[1:] / C[:-1] - 1; day = C / O - 1; ok = b.trade & np.isfinite(on) & np.isfinite(day); keep = lambda v: pd.DataFrame(np.where(ok, v, np.nan)); both = keep((on > 0) & (day < 0)); few = both.rolling(20, min_periods=15).mean()
    return {OFTEN: few.to_numpy(), ODD: (few - both.rolling(250, min_periods=150).mean()).to_numpy(), TUG: (keep(on).rolling(20, min_periods=15).sum() - keep(day).rolling(20, min_periods=15).sum()).to_numpy()}


def nights(p):
    X = {n: -v for n, v in night(p.b).items()}; r = F.together(p, {NOW: p.short} | X, N.TWO); best = max(NIGHTS, key=lambda n: r[n]["持有 20 日"]["fifth"][OLD]["t"]); ok = p.can & np.isfinite(X[best]); half = (H.place(p.short, ok) + H.place(X[best], ok)) / 2
    both = F.together(p, {NOW: p.short, best: X[best], MIX: half}, N.TWO); only = lambda v: np.where(ok, v, np.nan); return r | {"合併": both, "與沽空比例的相關": {k: F.alike(only(p.short), only(X[best]), z & ok.any(1)) for k, z in N.inside(p.b.days, N.TWO).items()}, "verdict": useful(best, r, both)}


def useful(best, r, both):
    """第八十四輪登記的標準。"""
    a, b = (both[n]["持有 60 日"]["two"][NEW] for n in (MIX, NOW)); t = lambda n: both[n]["持有 20 日"]["fifth"][NEW]["t"]
    return N.decide(best, NOW, {"t 值達到 2.5": r[best]["持有 20 日"]["fifth"][NEW]["t"] >= 2.5, "平均之後，t 值高於只用沽空比例": t(MIX) > t(NOW), "平均之後，2 隻持有 60 日的勝率及每宗平均都高於現有": all(a[m] > b[m] for m in ("net_win", "net"))})


# ---------------------------------------------------------------- 第八十五輪

def normal(y, can):
    """當日回報的名次，轉為標準常態分數。"""
    from scipy.special import ndtri
    q = H.place(y, can); n = can.sum(1)[:, None]; return ndtri(np.where(can, q - .5 / np.maximum(n, 1), .5))


def fake(z, aim, rng):
    """假訊號：與真實回報的名次相關系數，平均等於 aim。偷看了未來，只用來了解關係。"""
    a = 2 * np.sin(np.pi / 6 * aim); return a * z + np.sqrt(1 - a * a) * rng.normal(size=z.shape)


def buy(score, y, can, k, side=SIDE):
    """每日買分數最高的 k 隻。勝率：2 隻是逐隻計，10 隻是整籃計。"""
    s = np.where(can, score, -np.inf); i = np.argpartition(-s, k, axis=1)[:, :k]; ok = can.sum(1) > 30; net = (1 - side) ** 2 * (1 + np.take_along_axis(y, i, 1)[ok]) - 1; net = net if k <= 2 else net.mean(1); return float((net > 0).mean()), float(net.mean())


def reach(aims, win, goal):
    """勝率達到 goal 需要的相關系數；用直線內插，達不到就傳回 None。"""
    k = np.flatnonzero(np.array(win) >= goal)
    if not len(k):
        return None
    j = k[0]; return float(aims[0]) if j == 0 else float(np.interp(goal, win[j - 1:j + 1], aims[j - 1:j + 1]))


def close(score, y, can, days, hold, spans):
    """評分（愈低愈好）與之後回報的每日名次相關系數。"""
    m = can & np.isfinite(score) & np.isfinite(y); a, b = (H.place(v, m) - .5 for v in (-score, y)); a, b = (np.where(m, v - np.nanmean(np.where(m.any(1)[:, None], v, 0), axis=1)[:, None], 0.) for v in (a, b)); n = m.sum(1); d = np.where(n > 30, (a * b).sum(1) / np.sqrt(np.maximum((a * a).sum(1) * (b * b).sum(1), 1e-12)), np.nan)
    return {k: dict(real=float(np.nanmean(d[z])), t=H.apart(d[z], hold)) for k, z in N.inside(days, spans).items() if np.isfinite(d[z]).any()}


def need(data, out, ai, seeds=(1, 2, 3)):
    p = N.Pool(data, out, holds=HOLDS, fix=B.whole); days = p.b.days; z = (days >= H.FIRST); r, aims = {}, sorted(AIMS + MORE)
    for hold in HOLDS:
        can = (p.can & np.isfinite(p.y[hold])); can[len(days) - hold - 2:] = False; can &= z[:, None]; k = np.flatnonzero(can.any(1)); can, y = can[k], np.nan_to_num(p.y[hold][k]); u = normal(y, can); x = {a: np.mean([[buy(f, y, can, n) for n in SIZES] for q in seeds for f in [fake(u, a, np.random.default_rng([q, int(a * 100), hold]))]], axis=0) for a in aims}
        r[f"持有 {hold} 日"] = {("每次 2 隻" if n == 2 else "10 隻一籃"): dict(win={f"{a:g}": float(x[a][j, 0]) for a in aims}, net={f"{a:g}": float(x[a][j, 1]) for a in aims}, needed={f"{g:.0%}": reach(aims, [x[a][j, 0] for a in aims], g) for g in GOALS}) for j, n in enumerate(SIZES)}
    spans = {ALL: (H.FIRST, H.LAST)} | N.TWO | F.LATER; rows = F.Rows(p.b, p.S, np.load(f"{out}/multiple.npy")); X = {"沽空比例": p.short} | {f"第六十七輪的 AI：{n}": v for n, v in F.scores(rows, ai).items()}
    return r | {"真實訊號": {n: {f"持有 {h} 日": close(v, p.y[h], p.can, days, h, spans) for h in HOLDS} for n, v in X.items()}}


def place(data, out):
    """補充（看過第八十五輪結果之後加入，只作描述）：沽空比例的真實成績，用相同的收費及計法，用來放在同一張圖上比較。"""
    p = N.Pool(data, out, holds=HOLDS, fix=B.whole); days, r = p.b.days, {}
    for hold in HOLDS:
        can = p.can & np.isfinite(p.y[hold]); can[len(days) - hold - 2:] = False; y = np.nan_to_num(p.y[hold]); z = N.inside(days, {ALL: (H.FIRST, H.LAST)} | N.TWO)
        r[f"持有 {hold} 日"] = {("每次 2 隻" if n == 2 else "10 隻一籃"): {k: dict(zip(("win", "net"), buy(-p.short[q], y[q], can[q], n))) for k, q in z.items()} for n in SIZES}
    return r


def second(data, out):
    """第七十二輪的第二層 AI：照原本的方法重新訓練，量度估計的勝算與之後回報的名次相關（只在它有估計的股票之中，即沽空比例最低的兩成）。"""
    import win_model as M, win_second as W
    p = N.Pool(data, out, holds=(20, 60), fix=B.whole); b = p.b; rows, tb, r = F.Rows(b, p.S, np.load(f"{out}/multiple.npy")), M.Table(data), {}; seen = np.zeros(b.full.shape, bool); seen[tb.t, tb.i] = True
    for name, hold in W.WAYS.items():
        can = p.group(hold, p.can & rows.base & seen).can; y = W.outcome(b, can, hold); low = can & (H.place(p.short, can) <= W.SHARE) | W.lowest(p.short, can, W.FIRST_LAYER); t, i = np.nonzero(low); X = W.facts(p, rows, tb, t, i); c = np.mean([W.learn(X, t, y[t, i], rows.year, hold, q, range(F.FIRST, F.LAST + 1), 2) for q in W.SEEDS], axis=0); v = np.full(can.shape, np.nan); v[t, i] = -c; r[name] = close(v, y, low, b.days, hold, F.LATER)
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["near", "night", "need", "place", "second"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--way", choices=list(SET), default=TEN); ap.add_argument("--span", choices=["old", "new"], default="old"); ap.add_argument("--ai"); a = ap.parse_args()
    k = f"near_{a.way}_{a.span}" if a.stage == "near" else a.stage; r = near(a.data, a.out, a.way, a.span) if a.stage == "near" else nights(N.Pool(a.data, a.out, fix=B.whole)) if a.stage == "night" else need(a.data, a.out, a.ai) if a.stage == "need" else place(a.data, a.out) if a.stage == "place" else second(a.data, a.out); merge({k: r}); print(json.dumps({q: v for q, v in r.items() if q != "all"}, ensure_ascii=False, indent=1))
