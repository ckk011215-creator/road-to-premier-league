"""第六十八、六十九輪：跌了再加注（俗稱溝淡），以及甚麼時候應該停手、持有多久才容易賺錢。規則在計算之前寫在 WIN_RATE.md。
用法：python win_stop.py add   --data 資料夾 --out 資料夾 --span old 或 new      第六十八輪：揀選段及確認段
      python win_stop.py crash --data 資料夾 --out 資料夾 --span 2000 或 2008    第六十八輪：大跌市，用隨便買 10 隻估計
      python win_stop.py after --data 資料夾 --out 資料夾                      第六十九輪：只作描述
結果寫入 results/win_rate_stop.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import numpy as np
import win_basket as B, win_cost as C, win_goal as G, win_next as N, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, MARKET, KEEP = N.OLD, N.NEW, B.MARKET, "保留現有做法"; SIDE, GOAL, HOLD, TOP, SEEDS = .0005, .03, 60, 10, 24
ONCE, UP = "對照：一次過投入 75%", "升了再加注：先 50%，升 1.5% 再 50%"
DOWN = {"溝一：先 50%，跌 3% 再 50%": ((.5, .5), (-.03,)), "溝二：先 50%，跌 6% 再 50%": ((.5, .5), (-.06,)), "溝三：先 40%，跌 3% 及 6% 各再 30%": ((.4, .3, .3), (-.03, -.06))}
WAYS = {ONCE: ((.75,), ())} | DOWN | {UP: ((.5, .5), (.015,))}                                                                                                            # 第六十八輪
DAYS, MONTHS = (20, 60, 125, 250), {1: 21, 3: 63, 6: 126, 12: 252, 24: 504, 36: 756}; LUCK = "隨便買："                                                                      # 第六十九輪
LADDERS = {"2 隻，持有滿 60 日": dict(step=30, k=2, hold=60), "2 隻，每隻升 4% 就賣，最多 20 日": dict(step=10, k=2, hold=20, take=.04), "每 6 日買 1 隻，共 10 隻，持有 60 日": dict(step=6, k=10, hold=60), "每 6 日買 1 隻，共 10 隻，投入 75%": dict(step=6, k=10, hold=60, share=.75)}
BASKETS = {"10 隻一籃，升 3% 就賣，最多 60 日": dict(goal=.03, hold=60), "10 隻一籃，持有滿 20 日": dict(goal=9., hold=20)}


def merge(r):
    p = f"{HERE}/results/win_rate_stop.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 第六十八輪

def steps(pn, score, can, start, parts=(1.,), marks=(), goal=GOAL, k=TOP, hold=HOLD, side=SIDE):
    """每次買 score 最低的 k 隻，先投入總值的 parts[0]。收市時整籃由第一次買入價升跌到 marks[m]，下一個開市再投入 parts[m + 1]（按這籃開始時的總值計，十隻平均）。
    全部已投入的金額合計升 goal，或者由第一次買入起計滿 hold 日，下一個開市全部賣出，並在同一個開市買下一籃。傳回每日總值、每日股票佔總值的比例、紀錄（買入日, 賣出日, 對總值的扣費後回報, 最後投入的比例）。"""
    T = pn.T; V, used, log, w, t = np.ones(T - start), np.zeros(T - start), [], 1., start; price = lambda d, i: np.where(np.isnan(pn.AO[d, i]), pn.AC[d, i], pn.AO[d, i])
    while t < T:
        s = np.where(can[t - 1] & pn.trade[t], score[t - 1], np.inf); i = np.argpartition(s, k)[:k]
        if not np.isfinite(s[i]).all():
            V[t - start:] = w; t += 1; continue
        first = price(t, i); base = parts[0] * w * (1 - side); unit = base / k / first; cash, left, put, x = w * (1 - parts[0]), list(zip(marks, parts[1:])), parts[0], T
        for d in range(t, min(t + hold, T)):
            now = float((unit * pn.AC[d, i]).sum()); V[d - start], used[d - start] = cash + now, now / (cash + now)
            if d == t + hold - 1 or now / base - 1 >= goal:
                x = d + 1; break
            move = float((pn.AC[d, i] / first).mean()) - 1
            while left and d + 1 < T and (move <= left[0][0] if left[0][0] < 0 else move >= left[0][0]):
                more = left.pop(0)[1]; unit = unit + more * w * (1 - side) / k / price(d + 1, i); base += more * w * (1 - side); cash -= more * w; put += more
        if x >= T:
            break
        out = cash + float((unit * price(x, i)).sum()) * (1 - side); log.append((t, x, out / w - 1, put)); w, t = out, x; V[x - start:] = w
    return V, used, log


def tally(v, used, log):
    y = v[252:] / v[:-252] - 1; w = np.array([x[2] for x in log]); yearly, drawdown = v[-1] ** (252 / len(v)) - 1, (v / np.maximum.accumulate(v) - 1).min()
    return dict(net_win=(w > 0).mean(), net=w.mean(), trades=len(w), worst=w.min(), full=np.mean([x[3] > .99 for x in log]), used=used.mean(), yearly=yearly, drawdown=drawdown, good_year=(y > 0).mean(), bad_year=np.quantile(y, .1))


def add(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); i0 = int(np.searchsorted(pn.days, first)); global _go

    def _go(a):
        return tally(*steps(pn, s, can, i0 + a[1], *WAYS[a[0]]))
    jobs = [(n, j) for n in WAYS for j in range(Y.SHIFTS)]
    with ProcessPoolExecutor(4, mp_context=__import__("multiprocessing").get_context("fork")) as pool:
        x = dict(zip(jobs, pool.map(_go, jobs, chunksize=15)))
    r = {n: {m: float(np.mean([x[n, j][m] for j in range(Y.SHIFTS)])) for m in x[jobs[0]]} for n in WAYS}; return {n: v | dict(ratio=v["yearly"] / -v["drawdown"]) for n, v in r.items()} | {MARKET: Y.index(pn, first)}


def crash(data, out, span):
    """沽空數據由 2009 年才有，所以用同一範圍隨便買 10 隻估計，全部由第一日開始。"""
    first, until = S.CRASH[span]; pn = R.Panel(data, until); can = B.fair(data)(pn); i0 = int(np.searchsorted(pn.days, first)); global _run

    def _run(q):
        s = np.random.default_rng(q).random(can.shape); r = []
        for w in WAYS.values():
            v, _, log = steps(pn, s, can, i0, *w); r.append([(v / np.maximum.accumulate(v) - 1).min(), np.mean([x[2] > 0 for x in log]), min(x[2] for x in log), v[-1] - 1])
        return r
    with ProcessPoolExecutor(4, mp_context=__import__("multiprocessing").get_context("fork")) as pool:
        x = np.array(list(pool.map(_run, range(SEEDS)))).mean(0)
    return {n: dict(zip(("drawdown", "net_win", "worst", "total"), map(float, y))) for n, y in zip(WAYS, x)}


def cheaper(old, new, falls):
    """第六十八輪登記的標準。falls：兩次大跌市的結果。"""
    best = max(DOWN, key=lambda n: old[n]["ratio"]); a, b = new[best], new[ONCE]
    return N.decide(best, ONCE, {"勝率較高": a["net_win"] > b["net_win"], "每年回報除以平均最大跌幅較高": a["ratio"] > b["ratio"], "任何一年賺錢的機會沒有低超過 1 點": a["good_year"] >= b["good_year"] - .01, "兩次大跌市的跌幅都沒有深超過 1 點": all(x[best]["drawdown"] >= x[ONCE]["drawdown"] - .01 for x in falls)})


# ---------------------------------------------------------------- 第六十九輪

def lines(pn, score, can, first, way, shifts):
    """由 shifts 個相鄰的日子開始，每日總值；由買齊之後起計。傳回（第一日, 總值）。"""
    i0, r = int(np.searchsorted(pn.days, first)), []
    for j in range(shifts):
        if "goal" in way:
            r.append((i0 + j, G.crew(pn, score, can, i0 + j, goal=way["goal"], hold=way["hold"], side=SIDE)[0]))
        else:
            k, step = way["k"], way["step"]; ready = max(step * (k - 1) - 1, 0); v = Y.ladder(pn, score, can, None, i0 + j, step, False, k, way["hold"], fee=(SIDE, 0.), take=way.get("take", 0.), part=np.full(pn.T, way["share"]) if "share" in way else None)[0]; r.append((i0 + j + ready, v[ready:]))
    return r


def ahead(v, m, d):
    """由每一日起計，d 日之後的升跌、期間總值最低時比開始時少了多少、與大市相差多少。"""
    low = np.lib.stride_tricks.sliding_window_view(v, d + 1).min(1); a = v[d:] / v[:-d] - 1; return a, low / v[:-d] - 1, a - (m[d:] / m[:-d] - 1)


def after(data, out, shifts=Y.SHIFTS, seeds=SEEDS, few=6):
    pn, s, can = B.prepare(data, out); first = H.FIRST; m = pn.AC[:, pn.spy].astype(float); m = m / m[~np.isnan(m)][0]; ways = LADDERS | BASKETS; r = {"停手線": {}, "時間": {}}
    with ThreadPoolExecutor(4) as pool:
        own = dict(zip(ways, pool.map(lambda w: lines(pn, s, can, first, w, shifts), ways.values()))); jobs = [(n, q) for n in ways for q in range(seeds)]; x = list(pool.map(lambda a: (a[0], lines(pn, np.random.default_rng(a[1]).random(can.shape), can, first, ways[a[0]], few)), jobs))
    blind = {n: [y for k, z in x if k == n for y in z] for n in ways}
    for n in ways:
        r["停手線"][n] = {}
        for d in DAYS:
            f = lambda c: [np.concatenate(z) for z in zip(*(ahead(v, m[a:], d) for a, v in c))]; (a, low, gap), (ra, rlow, rgap) = f(own[n]), f(blind[n]); w = lambda z, y: dict(middle=float(np.median(z)), worst=float(np.quantile(z, .05)), blind=float((y <= np.quantile(z, .05)).mean())); r["停手線"][n][d] = dict(gain=w(a, ra), low=w(low, rlow), gap=w(gap, rgap))
        for name, c in ((n, own[n]), (LUCK + n, blind[n])):
            r["時間"][name] = {k: float(np.mean(np.concatenate([v[d:] / v[:-d] > 1 for _, v in c]))) for k, d in MONTHS.items()}
    for name, a in ((f"{MARKET}，2009-09 至 2026", first), (f"{MARKET}，1996 至 2026", "1996-01-01")):
        v = m[int(np.searchsorted(pn.days, a)):]; r["時間"][name] = {k: float((v[d:] / v[:-d] > 1).mean()) for k, d in MONTHS.items()}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["add", "crash", "after"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", default="old"); a = ap.parse_args(); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    x = after(a.data, a.out) if a.stage == "after" else dict(add=add, crash=crash)[a.stage](a.data, a.out, a.span); r = merge({a.stage + ("" if a.stage == "after" else f"_{a.span}"): x})
    if {"add_old", "add_new", "crash_2000", "crash_2008"} <= set(r) and a.stage != "after":
        v = cheaper(r["add_old"], r["add_new"], [r["crash_2000"], r["crash_2008"]]); merge({"add_verdict": v}); print(v)
    for n, y in x.items():
        print("==", n); [print("  ", k, q(z)) for k, z in y.items()]
