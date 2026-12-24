"""第七十八至八十輪：整籃升夠之後等回落才賣、定期檢查有賺就賣、目標跟隨波動。規則在計算之前寫在 WIN_RATE.md。
做法：一籃 10 隻，金額相同；每日收市後由規則決定賣不賣，要賣就在下一個開市全部賣出，並在同一個開市買下一籃；最多持有 60 日。
用法：python win_leave.py pick  --data 資料夾 --out 資料夾                       揀選：1996-06 至 2009-08 的隨機籃子
      python win_leave.py check --data 資料夾 --out 資料夾 --span old 或 new      確認：沽空比例最低的籃子
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_leave.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import win_basket as B, win_goal as G, win_next as N, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, EARLY, MARKET = N.OLD, N.NEW, G.EARLY, B.MARKET; HOLD, SIDE, K, GOAL, TINY = 60, .0005, 10, .03, 1e-12
NOW, LOW, HIGH, BACK, MONTH = "升 3% 就賣（現有）", .015, .06, 60, 20 ** .5; OWN, INDEX = "甲：跟隨該籃自己的波動", "乙：跟隨標普 500 的波動"; ROUNDS = {"第七十八輪": "trail", "第七十九輪": "visit", "第八十輪": "swing"}


# ---------------------------------------------------------------- 賣出規則

def first(hit, hold):
    """hit：日 × 籃，第 1 至 hold − 1 日收市後要不要賣。傳回持有日數：第一個要賣的日子的下一個開市；沒有就是 hold。"""
    return np.where(hit.any(0), hit.argmax(0) + 1, hold) if len(hit) else np.full(hit.shape[1], hold)


def fixed(goal):
    return lambda d, t, i: d >= goal - TINY


def trail(start, back):
    """升夠 start 之後，由之後的最高收市位回落 back（以買入金額計）或以上。"""
    def rule(d, t, i):
        on = np.maximum.accumulate(d >= start - TINY, axis=0); top = np.maximum.accumulate(np.where(on, d, -np.inf), axis=0); return on & (d <= top - back + TINY)
    return rule


def dip(start):
    """升夠 start 之後，第一次收市低過前一日。"""
    def rule(d, t, i):
        on = np.maximum.accumulate(d >= start - TINY, axis=0); r = np.zeros(d.shape, bool); r[1:] = on[:-1] & (d[1:] < d[:-1] - TINY); return r
    return rule


def visit(step, goal=None, side=SIDE):
    """每 step 日收市後檢查一次。goal 是 None：扣除兩邊收費之後有賺就賣。"""
    need = 1 / (1 - side) ** 2 - 1 + TINY if goal is None else goal - TINY; return lambda d, t, i: ((np.arange(1, len(d) + 1) % step == 0)[:, None]) & (d >= need)


def bumps(pn, t, i):
    """在第 t 日開市買入：籃子（i：籃 × 隻）過去 60 日每日回報的標準差 × √20，只用第 t − 1 日收市或之前的資料。"""
    if t - BACK - 1 < 0:
        return np.full(len(i), np.nan)
    w = pn.AC[t - BACK - 1:t][:, i]; return np.nanmean(w[1:] / w[:-1] - 1, axis=2).std(0) * MONTH


def swing(pn, times, own):
    """目標 = times × 波動，限制在 1.5% 至 6%。沒有 60 日資料就用 3%。"""
    def rule(d, t, i):
        v = bumps(pn, t, i if own else np.full((1, 1), pn.spy)); goal = np.clip(times * v, LOW, HIGH); return d >= np.where(np.isfinite(goal), goal, GOAL) - TINY
    return rule


def rules(pn, times):
    """每一輪的做法。times：第八十輪兩種做法的倍數，只由揀選段決定。"""
    return {"trail": {"甲：升夠 3% 之後，回落 1 點就賣": trail(.03, .01), "乙：升夠 3% 之後，回落 2 點就賣": trail(.03, .02), "丙：升夠 3% 之後，第一次下跌就賣": dip(.03), "丁：升夠 4% 之後，回落 1 點就賣": trail(.04, .01)},
            "visit": {"甲：每 10 日檢查，有賺就賣": visit(10), "乙：每 20 日檢查，有賺就賣": visit(20), "丙：每 10 日檢查，升 2% 就賣": visit(10, .02), "丁：每 20 日檢查，升 2% 就賣": visit(20, .02)},
            "swing": {OWN: swing(pn, times[OWN], True), INDEX: swing(pn, times[INDEX], False)}}


# ---------------------------------------------------------------- 戶口，以及每個交易日都當作買入日

def crew(pn, score, can, start, rule, k=K, hold=HOLD, side=SIDE):
    """一籃滾存。與 win_goal.crew 一籃的做法相同，只是賣出的日子由 rule 決定。傳回每日總值及紀錄（買入日, 賣出日, 扣費後回報）。"""
    T, cash, t, log = pn.T, 1., start, []; v = np.ones(T - start); price = lambda d, i: np.where(np.isnan(pn.AO[d, i]), pn.AC[d, i], pn.AO[d, i])
    while t < T:
        s = np.where(can[t - 1] & pn.trade[t], score[t - 1], np.inf); i = np.argpartition(s, k)[:k]
        if not np.isfinite(s[i]).all():
            v[t - start:] = cash; t += 1; continue
        p = price(t, i); g = (pn.AC[t:min(t + hold, T), i] / p).mean(1); x = t + int(first(rule((g[:hold - 1] - 1)[:, None], t, i[None]), hold)[0]); put = cash * (1 - side); v[t - start:min(x, T) - start] = put * g[:x - t]
        if x < T:
            out = float((price(x, i) / p).mean()) * (1 - side); cash = put * out; v[x - start:] = cash; log.append((t, x, (1 - side) * out - 1))
        t = x
    return v, log


def account(pn, score, can, begin, rule, shifts=Y.SHIFTS, **way):
    i0, r = int(np.searchsorted(pn.days, begin)), []
    for j in range(shifts):
        v, log = crew(pn, score, can, i0 + j, rule, **way); w = np.array([x[2] for x in log]); year = v[252:] / v[:-252] - 1; r.append(dict(net_win=(w > 0).mean(), net=w.mean(), trades=len(w), held=np.mean([x[1] - x[0] for x in log]), yearly=v[-1] ** (252 / len(v)) - 1, drawdown=(v / np.maximum.accumulate(v) - 1).min(), good_year=(year > 0).mean(), bad_year=np.quantile(year, .1)))
    return {m: float(np.mean([x[m] for x in r])) for m in r[0]}


def luck(pn, can, begin, rule, seeds=G.SEEDS, shifts=G.SHIFTS, **way):
    x = [account(pn, np.random.default_rng(q).random(can.shape), can, begin, rule, shifts, **way) for q in range(seeds)]; return {m: float(np.mean([v[m] for v in x])) for m in x[0]}


def every(pn, can, ways, begin, score=None, k=K, hold=HOLD, draws=G.DRAWS, side=SIDE):
    """每個交易日都當作買入日，與 win_goal.every 相同（連隨機籃子都相同），只是賣出的日子由規則決定。另外傳回每一籃買入時的波動。"""
    O = np.where(np.isnan(pn.AO), pn.AC, pn.AO); ok = can[:-1] & pn.trade[1:]; ts = np.array([t for t in range(int(np.searchsorted(pn.days, begin)), pn.T - hold - 2) if ok[t].sum() > max(30, k)])

    def one(t):
        c = np.flatnonzero(ok[t]); rng = np.random.default_rng(t); i = np.array(([] if score is None else [c[np.argsort(score[t, c], kind="stable")[:k]]]) + [rng.choice(c, k, replace=False) for _ in range(draws)]); q = O[t + 1][i]; d = (pn.AC[t + 1:t + hold][:, i] / q).mean(2) - 1; r = []
        for rule in ways.values():
            x = first(rule(d, t + 1, i), hold); r.append(((1 - side) ** 2 * (O[t + 1 + x][np.arange(len(x))[:, None], i] / q).mean(1) - 1, x))
        return r, bumps(pn, t + 1, i), bumps(pn, t + 1, np.full((1, 1), pn.spy))[0]
    with ThreadPoolExecutor(3) as pool:
        x = list(pool.map(one, ts))
    return ts, np.array([y[0] for y in x], float), np.array([y[1] for y in x]), np.array([y[2] for y in x])


# ---------------------------------------------------------------- 揀選、確認、判斷

def choose(r):
    """整籃勝率沒有比現有低超過 3 點的做法之中，每年回報除以平均最大跌幅最高的一種；現有最高就保留現有。"""
    ok = {n: v for n, v in r.items() if v["net_win"] >= r[NOW]["net_win"] - .03}; best = max(ok, key=lambda n: S.worth(ok[n])); return best if S.worth(r[best]) > S.worth(r[NOW]) else NOW


def pick(data):
    pn = R.Panel(data, EARLY[1]); can = B.fair(data)(pn); ts, _, own, index = every(pn, can, {NOW: fixed(GOAL)}, EARLY[0]); times = {OWN: GOAL / float(np.nanmedian(own)), INDEX: GOAL / float(np.nanmedian(index))}; ways = rules(pn, times)
    with ThreadPoolExecutor(3) as pool:
        x = {(a, n): pool.submit(luck, pn, can, EARLY[0], f) for a, w in ({"now": {NOW: fixed(GOAL)}} | ways).items() for n, f in w.items()}; now = x["now", NOW].result(); r = {a: {NOW: now} | {n: x[a, n].result() for n in w} for a, w in ways.items()}
    return r | dict(times=times, chosen={a: choose(v) for a, v in r.items()})


def check(data, out, span, times):
    begin, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); ways = rules(pn, times); flat = {NOW: fixed(GOAL)} | {f"{a}｜{n}": f for a, w in ways.items() for n, f in w.items()}; zone = OLD if span == "old" else NEW
    ts, x, _, _ = every(pn, can, flat, begin, s); d = G.tell(pn, ts, x, flat, {zone: (begin, "2100-01-01")}, HOLD)
    with ThreadPoolExecutor(3) as pool:
        a = {n: pool.submit(account, pn, s, can, begin, f) for n, f in flat.items()}; a = {n: f.result() for n, f in a.items()}
    cell = lambda n: dict(daily=d[n][zone] | dict(per_day=d[n][zone]["net"] / d[n][zone]["held"]), account=a[n]); return {w: {NOW: cell(NOW)} | {n: cell(f"{w}｜{n}") for n in v} for w, v in ways.items()} | {MARKET: Y.index(pn, begin)}


def judge(chosen, old, new):
    """登記的確認標準：兩段都要符合。"""
    r = {}
    for w, n in chosen.items():
        a, b = [(x[w][n], x[w][NOW]) for x in (old, new)]; both = lambda f: f(*a) and f(*b)
        r[w] = N.decide(n, NOW, {"每籃平均除以平均持有日數，高於現有做法": both(lambda m, q: m["daily"]["per_day"] > q["daily"]["per_day"]), "戶口每年回報不低於現有，跌幅沒有深超過 1 點": both(lambda m, q: m["account"]["yearly"] >= q["account"]["yearly"] and m["account"]["drawdown"] >= q["account"]["drawdown"] - .01), "整籃勝率沒有低超過 3 點": both(lambda m, q: m["daily"]["net_win"] >= q["daily"]["net_win"] - .03)})
    return r


def merge(r):
    p = f"{HERE}/results/win_rate_leave.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["pick", "check"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args()
    r = merge({"pick": pick(a.data)} if a.stage == "pick" else {f"check_{a.span}": check(a.data, a.out, a.span, json.load(open(f"{HERE}/results/win_rate_leave.json"))["pick"]["times"])})
    if {"pick", "check_old", "check_new"} <= set(r):
        r = merge({"verdict": judge(r["pick"]["chosen"], r["check_old"], r["check_new"])}); print(json.dumps(r["verdict"], ensure_ascii=False, indent=1))
    print(json.dumps(r[a.stage if a.stage == "pick" else f"check_{a.span}"], ensure_ascii=False, indent=1))
