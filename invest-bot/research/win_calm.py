"""第六十二至六十五輪：短炒持有多久、波動最細的十隻、公司事件、最穩守的組合。規則在計算之前寫在 WIN_RATE.md。
用法：python win_calm.py length --data 資料夾 --out 資料夾 --span old 或 new      第六十二輪
      python win_calm.py team   --data 資料夾 --out 資料夾 --span old 或 new      第六十三輪
      python win_calm.py event  --data 資料夾 --out 資料夾                        第六十四輪
      python win_calm.py steady --data 資料夾 --out 資料夾 --span old 或 new      第六十五輪
      python win_calm.py crash  --data 資料夾 --out 資料夾                        第六十五輪的大跌市，只作描述
資料夾由 win_data.py、win_short.py 及 win_rawprice.py 產生。結果寫入 results/win_rate_calm.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
import win_basket as B, win_cost as C, win_data as D, win_fresh as V, win_goal as G, win_next as N, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, MARKET, KEEP = N.OLD, N.NEW, B.MARKET, "保留現有做法"; SIDE, TOP, HOLD, GOAL = .0005, 10, 60, .03
DAYS, QUICK = (5, 10, 20, 30, 40, 60), (5, 10, 20)                                                                    # 第六十二輪
NOW, LISTS, BACK, SHRINK = "沽空比例最低的 10 隻（現有）", {f"最低 {n} 隻之中，波動最細的 10 隻": n for n in (20, 30, 50)}, 250, .3              # 第六十三輪
SPLIT, BIG, UP, DOWN, JOIN = "拆股", "大額分派", "加股息", "減股息", "剛加入指數"; RATIO, WINDOW, LATE = (1.5, 2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 50), 60, 15   # 第六十四輪
APART, WHOLE = "甲：分開買 10 隻，投入 75%", "乙：一籃 10 隻，升 3% 就賣，投入 75%"; PARTS = {WHOLE: .75, "一籃 10 隻，升 3% 就賣，投入 100%": 1., "一籃 10 隻，升 3% 就賣，投入 50%": .5}     # 第六十五輪


def merge(r):
    p = f"{HERE}/results/win_rate_calm.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def shot(pn, ts, x, name, first, hold):
    """每個交易日都當作買入日的勝率及每籃平均。luck 是隨便買。"""
    return G.tell(pn, ts, x, ["a"], {name: (first, "2100-01-01")}, hold)["a"][name]


# ---------------------------------------------------------------- 第六十二輪

def length(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); name = OLD if span == "old" else NEW; r = {}
    for side in (C.EXCHANGE, C.DOLLAR):
        x = C.SIDES[side]; r[side] = {f"{h} 日": dict(account=G.account(pn, s, can, first, goal=9., hold=h, side=x), daily=shot(pn, *G.every(pn, can, {"a": (9., None)}, first, s, hold=h, side=x), name, first, h)) for h in DAYS}
    return r | {MARKET: Y.index(pn, first)}


def short_enough(old, new):
    """第六十二輪登記的標準。"""
    best = max((f"{h} 日" for h in QUICK), key=lambda n: old[C.DOLLAR][n]["account"]["yearly"]); a, d, m = new[C.DOLLAR][best]["account"], new[C.DOLLAR][best]["daily"], new[MARKET]
    return N.decide(best, None, {"每年回報高過標普 500": a["yearly"] > m["yearly"], "任何一年賺錢的機會不低過標普 500": a["good_year"] >= m["good_year"], "勝率及每宗平均都高過隨便買": d["net_win"] > d["luck_win"] and d["net"] > d["luck"]})


# ---------------------------------------------------------------- 第六十三輪

def closest(x, k=TOP, shrink=SHRINK):
    """x：過去若干日 × 候選公司的每日回報。先取波動最細的一隻，再逐隻加入令平均投入的整籃波動最細的一隻。公司之間的關係向「互不相關」收縮。傳回第幾個候選公司。"""
    v = np.cov(x.T); d = np.diag(v).copy(); v = v * (1 - shrink); np.fill_diagonal(v, d); pick = [int(np.argmin(d))]; cross = v[pick[0]].copy()
    while len(pick) < k:
        grow = 2 * cross + d; grow[pick] = np.inf; j = int(np.argmin(grow)); pick.append(j); cross += v[j]
    return np.array(pick)


def moves(pn):
    r = np.zeros(pn.AC.shape); a = pn.AC.astype(float); r[1:] = np.nan_to_num(a[1:] / a[:-1] - 1); return r


def quiet(pn, back, score, can, size, start):
    """每日收市：由 score 最低的 size 隻之中揀 10 隻。傳回新的評分：揀中的是 0 至 9，其餘照原本次序排在後面，有公司次日停牌時補上。"""
    r = np.full(can.shape, np.inf)
    for t in range(start, pn.T):
        c = np.flatnonzero(can[t])
        if len(c) >= max(size, 30):
            c = c[np.argsort(score[t, c], kind="stable")]; r[t, c] = np.arange(len(c)) + 100.; r[t, c[:size][closest(back[t - BACK + 1:t + 1][:, c[:size]])]] = np.arange(TOP)
    return r


def wave(pn, back, score, can, ts):
    """買入之後 60 日，十隻平均投入的每日波動（換算成每年），逐日平均。"""
    r = []
    for t in ts:
        c = np.flatnonzero(can[t] & pn.trade[t + 1]); i = c[np.argsort(score[t, c], kind="stable")[:TOP]]; r.append(back[t + 2:t + HOLD + 2][:, i].mean(1).std())
    return float(np.mean(r) * np.sqrt(252))


def team(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); name = OLD if span == "old" else NEW; back = moves(pn); r = {}; i0 = int(np.searchsorted(pn.days, first))
    for n, size in ({NOW: None} | LISTS).items():
        q = s if size is None else quiet(pn, back, s, can, size, i0 - 1)

        def choose(t, c, rng, size=size):
            i = rng.choice(c, size, replace=False); return i[closest(back[t - BACK + 1:t + 1][:, i])]
        ts, x = G.every(pn, can, {"a": (GOAL, None)}, first, q, hold=HOLD, side=SIDE, choose=None if size is None else choose); r[n] = dict(account=G.account(pn, q, can, first, goal=GOAL, hold=HOLD, side=SIDE), daily=shot(pn, ts, x, name, first, HOLD), wave=wave(pn, back, q, can, ts))
    return r


def calmest(old, new):
    """第六十三輪登記的標準。"""
    f = lambda r, n: (r[n]["account"], r[NOW]["account"]); ok = [n for n in LISTS if f(old, n)[0]["yearly"] >= f(old, n)[1]["yearly"] - .01]
    if not ok:
        return dict(chosen=None, checks={}, result=KEEP)
    best = max(ok, key=lambda n: old[n]["account"]["drawdown"]); a, b = f(new, best); d = new[best]["daily"]
    return N.decide(best, NOW, {"平均最大跌幅細至少 2 點": a["drawdown"] >= b["drawdown"] + .02, "每年回報沒有低超過 1 點": a["yearly"] >= b["yearly"] - .01, "任何一年賺錢的機會沒有低超過 1 點": a["good_year"] >= b["good_year"] - .01, "勝率高過同一揀法的隨便買": d["net_win"] > d["luck_win"]})


# ---------------------------------------------------------------- 第六十四輪

def happened(b, record):
    """每類事件在哪一日的收市已經知道。record：win_rawprice 反推的 {公司: [[日期, 倍數], …]}。派息由調整股息前後的升跌推算，每股股息已按之後的拆股調整，所以前後可以比較。"""
    a, p = b.AC.astype(float), b.PX.astype(float); T, n = a.shape; g = np.ones((T, n)); g[1:] = (a[1:] / a[:-1]) / (p[1:] / p[:-1]); g = np.where(np.isfinite(g), g, 1.); r = {k: np.zeros((T, n), bool) for k in (SPLIT, BIG, UP, DOWN, JOIN)}; each = np.zeros((T, n)); each[1:] = (1 - 1 / g[1:]) * np.nan_to_num(p[:-1])
    for j in range(n):
        ex = np.flatnonzero((g[:, j] > 1.0005) & (g[:, j] < 1.05))
        for x, y in zip(ex[:-1], ex[1:]):
            if 40 <= y - x <= 80:
                c = each[y, j] / each[x, j] - 1; r[UP][y, j], r[DOWN][y, j] = c >= .05, c <= -.05
    r[BIG] |= g >= 1.05; r[JOIN][1:] = b.member[1:] & ~b.member[:-1]; at = {str(x): j for j, x in enumerate(b.names)}
    for name, x in record.items():
        for day, m in x if name in at else ():
            t = int(np.searchsorted(b.days, day)) + LATE
            if m and day[:1] == "2" and t < T and m >= 1.02:
                r[SPLIT if any(abs(m / q - 1) <= .005 for q in RATIO) else BIG][t, at[name]] = True
    return r


def event(data, out):
    b = B.whole(D.load(data)); y = D.forward(b, 20).astype(float); r = {}; every = happened(b, json.load(open(f"{out}/events.json")))
    for n, x in every.items():
        near = pd.DataFrame(x.astype(np.float32)).rolling(WINDOW, min_periods=1).max().to_numpy() > 0; d, w = V.versus(y, near & b.full, b.full, b.days, 20, few=1); spans = ({} if n in (SPLIT, BIG) else V.BEFORE) | {OLD: (H.FIRST, H.MIDDLE), NEW: (H.MIDDLE, H.LAST), V.WHOLE: (H.FIRST, H.LAST)}
        r[n] = {k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], 20), win=float(np.nanmean(w[z])), events=int((x & b.full)[z].sum()), companies=float((near & b.full)[z].sum(1).mean())) for k, z in N.inside(b.days, spans).items()}
    return r | dict(verdict=useful(r))


def useful(r):
    """第六十四輪登記的規則（包括計算之前的修訂）。"""
    chosen, passed = [], []
    for n, x in r.items():
        first, later = (OLD, [NEW]) if n in (SPLIT, BIG) else (V.FIRST, [OLD, NEW]); last = NEW if n in (SPLIT, BIG) else V.WHOLE
        if abs(x[first]["t"]) >= 2.5:
            chosen.append(n); passed += [n] if all(x[k]["extra"] * x[first]["extra"] > 0 for k in later) and abs(x[last]["t"]) >= 2 else []
    return dict(chosen=chosen, passed=passed, result="有改善，值得用新數據驗證" if passed else "沒有一類合格")


# ---------------------------------------------------------------- 第六十五輪

def part(v, log, start, share):
    """整籃買賣，但每次換籃只投入總值的 share，其餘是現金，不計利息。v、log 是 win_goal.crew 全部投入的結果。"""
    w, base, r = 1., 1., np.empty(len(v)); ends = [x[1] - start for x in log] + [len(v)]; a = 0
    for k, z in enumerate(ends):
        r[a:z] = w * (share * v[a:z] / base + 1 - share); a = z
        if k < len(log):
            w *= share * (1 + log[k][2]) + 1 - share; base *= 1 + log[k][2]
    return r


def tally(v, log):
    y = v[252:] / v[:-252] - 1; w = np.array([x[2] for x in log]); return dict(net_win=(w > 0).mean(), trades=len(w), yearly=v[-1] ** (252 / len(v)) - 1, drawdown=(v / np.maximum.accumulate(v) - 1).min(), good_year=(y > 0).mean(), bad_year=np.quantile(y, .1))


def pooled(pn, score, can, first, share, shifts=Y.SHIFTS):
    i0, r = int(np.searchsorted(pn.days, first)), []
    for j in range(shifts):
        v, log = G.crew(pn, score, can, i0 + j, goal=GOAL, hold=HOLD, side=SIDE); r.append(tally(part(v, log, i0 + j, share), log))
    return {m: float(np.mean([x[m] for x in r])) for m in r[0]}


def steady(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); return {APART: Y.look(pn, s, can, None, first, 6, False, k=TOP, hold=HOLD, fee=(SIDE, 0.), part=np.full(pn.T, .75))} | {n: pooled(pn, s, can, first, x) for n, x in PARTS.items()} | {MARKET: Y.index(pn, first)}


def steadiest(old, new):
    """第六十五輪登記的標準：兩段都要符合。"""
    both = lambda f: all(f(x[WHOLE], x[APART]) for x in (old, new)); ok = {"平均最大跌幅沒有深超過 1 點": both(lambda a, b: a["drawdown"] >= b["drawdown"] - .01), "每年回報高至少 0.5 點": both(lambda a, b: a["yearly"] >= b["yearly"] + .005), "任何一年賺錢的機會沒有較低": both(lambda a, b: a["good_year"] >= b["good_year"])}; return dict(checks=ok, result="以乙取代甲" if all(ok.values()) else "保留甲")


def crash(data, seeds=24):
    """沽空數據由 2009 年才有，所以大跌市用同一範圍隨便買 10 隻來估計，全部由第一日開始。"""
    r = {}
    for w in ("2000", "2008"):
        first, until = S.CRASH[w]; pn = R.Panel(data, until); can = B.fair(data)(pn); i0 = int(np.searchsorted(pn.days, first))

        def one(q):
            s = np.random.default_rng(q).random(can.shape); v, log = G.crew(pn, s, can, i0, goal=GOAL, hold=HOLD, side=SIDE); x = Y.ladder(pn, s, can, None, i0, 6, False, TOP, HOLD, fee=(SIDE, 0.), part=np.full(pn.T, .75))[0][53:]; low = lambda u: float((u / np.maximum.accumulate(u) - 1).min()); return [low(x)] + [low(part(v, log, i0, y)) for y in PARTS.values()]
        with ThreadPoolExecutor(4) as pool:
            x = np.array(list(pool.map(one, range(seeds))))
        m = pn.AC[i0:, pn.spy]; r[w] = dict(zip([APART, *PARTS], x.mean(0).tolist())) | {MARKET: float((m / np.maximum.accumulate(m) - 1).min())}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["length", "team", "event", "steady", "crash"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args(); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    two = dict(length=(length, short_enough), team=(team, calmest), steady=(steady, steadiest)).get(a.stage); x = two[0](a.data, a.out, a.span) if two else event(a.data, a.out) if a.stage == "event" else crash(a.data); r = merge({a.stage + (f"_{a.span}" if two else ""): x})
    if two and {f"{a.stage}_old", f"{a.stage}_new"} <= set(r):
        v = two[1](r[f"{a.stage}_old"], r[f"{a.stage}_new"]); merge({f"{a.stage}_verdict": v}); print(v)
    for n, y in x.items():
        print("==", n, "" if isinstance(y, dict) else q(y)); [print("  ", m, q(z)) for m, z in (y.items() if isinstance(y, dict) else ())]
