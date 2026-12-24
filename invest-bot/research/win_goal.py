"""第五十四至五十七輪：整籃止賺在大跌市的表現、短炒版、分幾籃、整籃止蝕。規則在計算之前寫在 WIN_RATE.md。
做法：一籃股票金額相同；收市時整籃的升跌達到條件，下一個開市全部賣出，並在同一個開市買下一籃。
用法：python win_goal.py pick  --data 資料夾 --out 資料夾                         揀選：1996-06 至 2009-08 的隨機籃子
      python win_goal.py years --data 資料夾 --out 資料夾                         第五十四輪：逐年，以及兩次大跌市
      python win_goal.py check --data 資料夾 --out 資料夾 --span old 或 new        確認：沽空比例最低的籃子
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_goal.json，只有統計數字。"""
import argparse, fcntl, heapq, json, os, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import win_basket as B, win_next as N, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, SIDE, MARKET, KEEP = N.OLD, N.NEW, B.FREE / 2, B.MARKET, S.KEEP
EARLY, SEEDS, SHIFTS, DRAWS = ("1996-06-03", "2009-08-31"), 24, 6, 20
NONE, SHORT, GOALS = "沒有目標，持有滿 20 日", 20, {"升 1% 就賣": .01, "升 1.5% 就賣": .015, "升 2% 就賣": .02, "升 3% 就賣": .03}; SIZES = (10, 20)                     # 第五十五輪
QUICK = "現有短炒參考版本：2 隻，每隻升 4% 就賣，最多 20 日"
FADE = np.repeat([.03, .02, .01], 20); ONE = "1 籃 10 隻（現有）"                                                                                                       # 第五十六輪
TEAMS = {ONE: {}, "2 籃，每籃 5 隻，相隔 30 日": dict(n=2, k=5, gap=30), "2 籃，每籃 10 隻，相隔 30 日": dict(n=2, k=10, gap=30), "3 籃，每籃 5 隻，相隔 20 日": dict(n=3, k=5, gap=20), "1 籃 10 隻，目標隨時間降低": dict(goal=FADE)}
FREE_FALL = "沒有止蝕（現有）"; STOPS = {FREE_FALL: {}, "整籃跌 5% 就賣": dict(stop=-.05), "整籃跌 8% 就賣": dict(stop=-.08), "整籃跌 12% 就賣": dict(stop=-.12)}                    # 第五十七輪


# ---------------------------------------------------------------- 共用

def crew(pn, score, can, start, goal=.03, k=10, hold=60, stop=None, n=1, gap=0, side=SIDE):
    """n 籃各自滾存，第 m 籃在 start + m × gap 那日開市買入 score 最低的 k 隻（不買其他籃子正在持有的），用前一日收市的資料。goal：升幅目標，一個數字，或者按已持有日數各一個；stop：跌幅界線。傳回每日總值（由 start 起，開始時是 1）及紀錄（買入日, 賣出日, 扣費後回報）。"""
    T = pn.T; V, cash, have, log, todo = np.full((n, T - start), 1 / n), [1 / n] * n, {}, [], [(start + m * gap, m) for m in range(n)]; price = lambda d, i: np.where(np.isnan(pn.AO[d, i]), pn.AC[d, i], pn.AO[d, i]); up = np.broadcast_to(goal, hold)
    while todo:
        t, m = heapq.heappop(todo)
        if t >= T:
            continue
        s = np.where(can[t - 1] & pn.trade[t], score[t - 1], np.inf)
        for other, (i, e) in have.items():
            if other != m and e > t:
                s[i] = np.inf
        i = np.argpartition(s, k)[:k]
        if not np.isfinite(s[i]).all():
            V[m, t - start:] = cash[m]; heapq.heappush(todo, (t + 1, m)); continue
        p = price(t, i); g = (pn.AC[t:min(t + hold, T), i] / p).mean(1); d = g[:hold - 1] - 1; hit = np.flatnonzero((d >= up[:len(d)]) | (d <= (-9. if stop is None else stop))); x = t + (int(hit[0]) + 1 if len(hit) else hold); put = cash[m] * (1 - side); V[m, t - start:min(x, T) - start] = put * g[:x - t]; have[m] = (i, x)
        if x < T:
            out = float((price(x, i) / p).mean()) * (1 - side); cash[m] = put * out; V[m, x - start:] = cash[m]; log.append((t, x, (1 - side) * out - 1)); heapq.heappush(todo, (x, m))
    return V.sum(0), log


def account(pn, score, can, first, shifts=Y.SHIFTS, **way):
    """由 shifts 個相鄰的日子分別開始，由最後一籃買入那日起計。"""
    i0, ready, r = int(np.searchsorted(pn.days, first)), way.get("gap", 0) * (way.get("n", 1) - 1), []
    for j in range(shifts):
        v, log = crew(pn, score, can, i0 + j, **way); v = v[ready:] / v[ready] if ready else v; w = np.array([x[2] for x in log]); year = v[252:] / v[:-252] - 1; r.append(dict(net_win=(w > 0).mean(), net=w.mean(), trades=len(w), held=np.mean([x[1] - x[0] for x in log]), yearly=v[-1] ** (252 / len(v)) - 1, drawdown=(v / np.maximum.accumulate(v) - 1).min(), lowest=v.min() - 1, end=v[-1] - 1, good_year=(year > 0).mean(), bad_year=np.quantile(year, .1)))
    return {m: float(np.mean([x[m] for x in r])) for m in r[0]}


def luck(pn, can, first, seeds=SEEDS, shifts=SHIFTS, **way):
    """隨便買：seeds 個隨機組合的平均。"""
    with ThreadPoolExecutor(4) as pool:
        x = list(pool.map(lambda q: account(pn, np.random.default_rng(q).random(can.shape), can, first, shifts, **way), range(seeds)))
    return {m: float(np.mean([v[m] for v in x])) for m in x[0]}


def every(pn, can, ways, first, score=None, k=10, hold=60, draws=DRAWS, side=SIDE, choose=None):
    """每一個交易日都當作買入日：t 收市後決定，下一個開市買入。各種做法用同一批籃子。有 score 的話，第一籃是 score 最低的 k 隻，其餘是隨機籃子。choose(日, 可以買的公司, 亂數)：隨機籃子的另一種揀法（第六十三輪用）。只計之後有足夠日數的。傳回（訊號日, 日 × 做法 × (扣費後回報, 持有日數) × 籃）。"""
    O = np.where(np.isnan(pn.AO), pn.AC, pn.AO); ok = can[:-1] & pn.trade[1:]; ts = np.array([t for t in range(int(np.searchsorted(pn.days, first)), pn.T - hold - 2) if ok[t].sum() > max(30, k)])

    def one(t):
        c = np.flatnonzero(ok[t]); rng = np.random.default_rng(t); i = np.array(([] if score is None else [c[np.argsort(score[t, c], kind="stable")[:k]]]) + [rng.choice(c, k, replace=False) if choose is None else choose(t, c, rng) for _ in range(draws)]); q = O[t + 1][i]; g = (pn.AC[t + 1:t + hold][:, i] / q).mean(2) - 1; r = []
        for goal, stop in ways.values():
            hit = (g >= np.broadcast_to(goal, hold)[:hold - 1, None]) | (g <= (-9. if stop is None else stop)); d = np.where(hit.any(0), hit.argmax(0) + 1, hold); r.append(((1 - side) ** 2 * (O[t + 1 + d][np.arange(len(d))[:, None], i] / q).mean(1) - 1, d))
        return r
    with ThreadPoolExecutor(4) as pool:
        return ts, np.array(list(pool.map(one, ts)), float)


def tell(pn, ts, x, ways, spans, hold, own=True):
    """每種做法在每段時間的勝率及每籃平均。own：第一籃是自己揀的，其餘是對照。"""
    r = {}
    for j, n in enumerate(ways):
        r[n] = {}
        for span, (a, b) in spans.items():
            z = (pn.days[ts] >= a) & (pn.days[ts] < b)
            if not z.any():
                continue
            v, held = x[z, j, 0], x[z, j, 1]; o = v[:, 1:] if own else v; y = dict(luck=float(o.mean()), luck_win=float((o > 0).mean()), days=int(z.sum()))
            if own:
                m = v[:, 0]; full = lambda d: (lambda f: (f.__setitem__(ts[z], d), f[(pn.days >= a) & (pn.days < b)])[1])(np.full(pn.T, np.nan)); y |= dict(net_win=float((m > 0).mean()), net=float(m.mean()), held=float(held[:, 0].mean()), gain=float(m[m > 0].mean()), loss=float(m[m <= 0].mean()), win_t=H.apart(full((m > 0) - (o > 0).mean(1)), hold), net_t=H.apart(full(m - o.mean(1)), hold))
            else:
                y |= dict(net_win=y["luck_win"], net=y["luck"], held=float(held.mean()), gain=float(o[o > 0].mean()), loss=float(o[o <= 0].mean()))
            r[n][span] = y
    return r


def merge(r):
    p = f"{HERE}/results/win_rate_goal.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 揀選（隨機籃子，1996-06 至 2009-08）

QUICKS = {NONE: (9., None)} | {n: (g, None) for n, g in GOALS.items()}; name = lambda k, n: f"{k} 隻，{n}"


def pick(data):
    pn = R.Panel(data, EARLY[1]); can = B.fair(data)(pn); r = {"quick": {}}; span = {"1996-06 至 2009-08": (EARLY[0], "2100-01-01")}
    for k in SIZES:
        ts, x = every(pn, can, QUICKS, EARLY[0], k=k, hold=SHORT); r["quick"] |= {name(k, n): v["1996-06 至 2009-08"] for n, v in tell(pn, ts, x, QUICKS, span, SHORT, own=False).items()}
    r["teams"] = {n: luck(pn, can, EARLY[0], **w) for n, w in TEAMS.items()}; r["stops"] = {n: r["teams"][ONE] if n == FREE_FALL else luck(pn, can, EARLY[0], **w) for n, w in STOPS.items()}; return r | {"chosen": dict(quick=pick_quick(r["quick"]), teams=pick_team(r["teams"]), stops=pick_stop(r["stops"]))}


def pick_quick(r, need=.70):
    """第五十五輪：勝率至少七成之中，每籃平均最高；沒有就選勝率最高。"""
    c = {n: v for n, v in r.items() if not n.endswith(NONE)}; ok = {n: v for n, v in c.items() if v["net_win"] >= need}; return max(ok, key=lambda n: ok[n]["net"]) if ok else max(c, key=lambda n: c[n]["net_win"])


def pick_team(r):
    """第五十六輪：每年回報除以平均最大跌幅最高。"""
    return max(r, key=lambda n: S.worth(r[n]))


def pick_stop(r):
    """第五十七輪：每年回報沒有低超過 1 點之中，平均最大跌幅最小。"""
    ok = [n for n in r if n != FREE_FALL and r[n]["yearly"] >= r[FREE_FALL]["yearly"] - .01]; return max(ok, key=lambda n: r[n]["drawdown"]) if ok else FREE_FALL


# ---------------------------------------------------------------- 第五十四輪

def years(data, out):
    pn = R.Panel(data); can = B.fair(data)(pn); way = {"整籃升 3% 就賣": (.03, None)}; r = {"luck": {}, "own": {}, "crash": {}}; ts, x = every(pn, can, way, EARLY[0]); v = x[:, 0, 0]; year = np.array([d[:4] for d in pn.days[ts + 1].astype(str)])
    for y in np.unique(year):
        z = v[year == y].ravel(); r["luck"][str(y)] = dict(net_win=float((z > 0).mean()), net=float(z.mean()), worst=float(np.quantile(z, .05)), days=int((year == y).sum()))
    z = v.ravel(); r["luck"]["全部"] = dict(net_win=float((z > 0).mean()), net=float(z.mean()), worst=float(np.quantile(z, .05)), days=len(ts)); s = H.ratio(np.load(f"{out}/short.npy")[:, :pn.T].astype(float)); ts, x = every(pn, can & np.isfinite(s), way, H.FIRST, s); v = x[:, 0, 0]; year = np.array([d[:4] for d in pn.days[ts + 1].astype(str)])
    for y in np.unique(year):
        m, o = v[year == y, 0], v[year == y, 1:]; r["own"][str(y)] = dict(net_win=float((m > 0).mean()), net=float(m.mean()), worst=float(m.min()), luck_win=float((o > 0).mean()), luck=float(o.mean()), days=len(m))
    for w in ("2000", "2008"):
        first, until = S.CRASH[w]; pc = R.Panel(data, until); c = B.fair(data)(pc); r["crash"][w] = {n: luck(pc, c, first, goal=g) for n, g in (("整籃升 3% 就賣", .03), ("持有滿 60 日", 9.))}
    return r


# ---------------------------------------------------------------- 確認（沽空比例最低的籃子）

def check(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); zone = {OLD if span == "old" else NEW: (first, "2100-01-01")}; r = {"quick": {}, "quick_account": {}}; lone = next(iter(zone))
    for k in SIZES:
        ts, x = every(pn, can, QUICKS, first, s, k, SHORT); r["quick"] |= {name(k, n): v[lone] for n, v in tell(pn, ts, x, QUICKS, zone, SHORT).items()}; r["quick_account"] |= {name(k, n): account(pn, s, can, first, goal=g, k=k, hold=SHORT) for n, (g, _) in QUICKS.items()}
    r["quick_account"][QUICK] = Y.look(pn, s, can, None, first, SHORT // 2, False, hold=SHORT, take=.04, fee="free"); r["quick_account"][MARKET] = Y.index(pn, first)
    r["teams"] = {n: account(pn, s, can, first, **w) | {"隨便買": luck(pn, can, first, **w)} for n, w in TEAMS.items()}; r["stops"] = {n: r["teams"][ONE] if n == FREE_FALL else account(pn, s, can, first, **w) | {"隨便買": luck(pn, can, first, **w)} for n, w in STOPS.items()}; return r


def judge(best, old, new):
    """登記的確認標準：兩段都要符合。"""
    q, t, p = best["quick"], best["teams"], best["stops"]; both = lambda f: all(f(x) for x in (old, new)); a = lambda x, n: x["quick_account"][n]
    return dict(quick=N.decide(q, "", {"每日計勝率至少七成": both(lambda x: x["quick"][q]["net_win"] >= .70), "每籃平均高於 0，亦高於隨機籃子": both(lambda x: x["quick"][q]["net"] > max(0, x["quick"][q]["luck"])), "每年回報除以跌幅不低於現有短炒版本": both(lambda x: S.worth(a(x, q)) >= S.worth(a(x, QUICK))), "任何一年賺錢的機會不低於現有短炒版本": both(lambda x: a(x, q)["good_year"] >= a(x, QUICK)["good_year"])}),
                teams=N.decide(t, ONE, {"任何一年賺錢的機會不低於現有做法": both(lambda x: x["teams"][t]["good_year"] >= x["teams"][ONE]["good_year"]), "平均最大跌幅沒有較深": both(lambda x: x["teams"][t]["drawdown"] >= x["teams"][ONE]["drawdown"]), "整籃勝率沒有低超過 1 點": both(lambda x: x["teams"][t]["net_win"] >= x["teams"][ONE]["net_win"] - .01)}),
                stops=N.decide(p, FREE_FALL, {"平均最大跌幅細至少 2 點": both(lambda x: x["stops"][p]["drawdown"] >= x["stops"][FREE_FALL]["drawdown"] + .02), "每年回報沒有低超過 1 點": both(lambda x: x["stops"][p]["yearly"] >= x["stops"][FREE_FALL]["yearly"] - .01), "整籃勝率至少 75%": both(lambda x: x["stops"][p]["net_win"] >= .75)}))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["pick", "years", "check"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args(); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    x = pick(a.data) if a.stage == "pick" else years(a.data, a.out) if a.stage == "years" else check(a.data, a.out, a.span); r = merge({a.stage + (f"_{a.span}" if a.stage == "check" else ""): x})
    if a.stage == "check" and {"pick", "check_old", "check_new"} <= set(r):
        v = judge(r["pick"]["chosen"], r["check_old"], r["check_new"]); merge({"verdict": v}); [print(n, y) for n, y in v.items()]
    for n, y in x.items():
        print("==", n); [print("  ", m, q(z)) for m, z in y.items()]
