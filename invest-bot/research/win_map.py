"""第一百零五、一百零六及一百零八輪：把賣出方法全部組合一次，看勝率、每年回報及跌幅之間的取捨；再配合只投入一部分資金。規則在計算之前寫在 WIN_RATE.md。
用法：python win_map.py real   --data 資料夾 --out 資料夾 --span old 或 new      沽空比例最低的股票，全部賣法
      python win_map.py luck   --data 資料夾 --out 資料夾 --span old 或 new      隨便買，全部賣法
      python win_map.py choose                                               只看 2009-09 至 2018-07，揀出賣法
      python win_map.py crash  --data 資料夾 --span 2000、2008 或 long          隨機評分，只計揀中的賣法及現有做法
      python win_map.py judge                                                第一百零五輪的判斷
      python win_map.py safe   --data 資料夾 --out 資料夾 --span old、new、all、2000、2008 或 long    第一百零六輪
      python win_map.py verdict                                              第一百零六輪的判斷
      python win_map.py middle --data 資料夾 --span fresh、2000、2008 或 long    第一百零八輪：隨機評分，fresh 是 1996-07 至 2009-08
      python win_map.py settle                                               第一百零八輪的判斷
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_map.json，只有統計數字。"""
import argparse, fcntl, heapq, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_rate as R, win_ruler as U, win_share as P, win_short as H, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, SPANS = 10, W.SIDE, W.SPANS; GOALS = (None, .03, .05, .10, .20); HOLDS = {60: (55, 60, 65), 20: (18, 20, 22)}; CAPS = {60: (60, 120, 250), 20: (20, 60, 120, 250)}
RULES = [(g, h, c) for h in HOLDS for c in CAPS[h] for g in GOALS]; LONG, SHORT = (None, 60, 60), (None, 20, 20); FEW = 25                                                     # LONG、SHORT：現有做法；FEW：短炒的平均持有日數上限
PARTS = (.5, .75, 1.); FRESH = ("1996-07-01", "2009-08-31"); MIDDLE = {"甲": (.03, 60, 120), "乙": (.03, 60, 60)}


def name(rule):
    g, h, c = rule; a = "" if g is None else f"賺 {g:.0%} 就賣；"; return a + (f"最長持有 {h} 日" if c == h else f"第 {h} 日起，不蝕就賣，最長 {c} 日")


def merge(r):
    p = f"{HERE}/results/win_rate_map.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def leave(pn, t, i, goal, hold, cap, side=SIDE, gap=1):
    """在 t 開市買入的股票，應該在哪一日開市賣出（未計停牌及除牌）。每日收市後看一次：扣除兩邊收費後賺夠 goal，或者已到第 hold 日而且不蝕，就在下一日開市賣出；最遲在 t + cap 賣出。goal 是 None 時與 win_wait.leave 相同。gap 大過 1 時（第一百零九輪），只有每隔 gap 日的收市後才看一次，全部股票同一日看；到了最長日數，就在之後第一次看的時候決定賣出。"""
    if gap > 1:
        d = np.arange(t, min(t + cap + gap - 1, pn.T, int(pn.last[i]) + 1)); net = pn.AC[d, i] * (1 - side) ** 2 / W.price(pn, t, i) - 1; day = d - t + 1; hit = (d % gap == 0) & ((day >= cap) | ((day >= hold) & (net >= 0)) | (False if goal is None else net >= goal)); return int(d[hit.argmax()]) + 1 if hit.any() else t + cap + gap - 1
    z = min(t + cap - 1, pn.T - 1, int(pn.last[i])); net = pn.AC[t:z + 1, i] * (1 - side) ** 2 / W.price(pn, t, i) - 1; hit = net >= 0; hit[:hold - 1] = False
    if goal is not None:
        hit |= net >= goal
    return t + int(hit.argmax()) + 1 if hit.any() else t + cap


def plan(pn, score, can, start, goal, hold, cap, k=K, side=SIDE, gap=1):
    """與 win_wait.plan 相同，只是每份資金何時賣出由 leave 決定。"""
    todo, until, r = [(start + n * (hold // k), n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e = leave(pn, t, i, goal, hold, cap, side, gap)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone)); heapq.heappush(todo, (e + gone, n))
    return r


def tell(pn, deals, start, hold, cap, index, part=1., pooled=False, k=K, side=SIDE):
    """一個戶口的統計數字。由最後一份買入那日起計。勝率另外列出「把完結時已經過了期滿日而仍未賣出的，全部當作輸」。"""
    a = hold // k * (k - 1) - 1; v = P.account(pn, deals, start, part, k, side, pooled=pooled)[a:]; done = [x for x in deals if x[1] < pn.T]; stuck = sum(pn.T - t > hold for t, e, *_ in deals if e >= pn.T)
    net = np.array([(1 - side) * (pn.AC[e, i] if gone else (1 - side) * W.price(pn, e, i)) / W.price(pn, t, i) - 1 for t, e, _, i, gone in done]); days = np.array([e - t for t, e, *_ in done])
    return U.later(v / v[0], net, index) | dict(net=float(net.mean()), strict=float((net > 0).sum() / (len(net) + stuck)), held=float(days.mean()), late=float((days > hold + 5).mean()), full=float((days >= cap).mean()), lose=float(net[net <= 0].mean()) if (net <= 0).any() else 0., gain=float(net[net > 0].mean()) if (net > 0).any() else 0., monthly=float(len(net) / (len(v) / 21)))


def every(pn, scores, can, first, index, rules, fresh=None):
    """傳回 {賣法: 中位數}。同一個設定的各種賣法用同一套評分。"""
    i0 = int(np.searchsorted(pn.days, first)); x = {r: [] for r in rules}
    for m, (h, (s, ok), j) in enumerate(itertools.product(range(3), scores, U.STARTS)):
        s = s if fresh is None else fresh(m)
        for g, hold, cap in rules:
            d = HOLDS[hold][h]; c = d if cap == hold else cap; x[g, hold, cap].append(tell(pn, plan(pn, s, can & ok, i0 + j, g, d, c), i0 + j, d, c, index))
    return {name(r): U.middle(v) for r, v in x.items()}


def scores(pn, out):
    X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); return [(x, np.isfinite(x)) for x in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in U.BACK)]


def random(pn, q):
    return lambda m: np.random.default_rng([105, q, m]).random((pn.T, len(pn.names)))


def real(data, out, span):
    first, pn, can, m = W.load(data, span); return every(pn, scores(pn, out), can, first, m, RULES)


def luck(data, out, span):
    first, pn, can, m = W.load(data, span); ok = np.logical_and.reduce([x[1] for x in scores(pn, out)]); return every(pn, [(None, ok)] * 3, can, first, m, RULES, random(pn, 0))


def allowed(v, base):
    return v["yearly"] >= base["yearly"] - .01 and v["drawdown"] >= base["drawdown"] - .02


def choose(r):
    """只看 2009-09 至 2018-07。在每年回報不低多過 1 點、最大跌幅不深多過 2 點的賣法之中，揀勝率最高的一種；短炒一組另外要求平均持有不多於 25 日。"""
    x, by = r["real_old"], {name(q): q for q in RULES}; pick = lambda base, few: max((n for n, v in x.items() if allowed(v, x[name(base)]) and (not few or v["held"] <= FEW)), key=lambda n: x[n]["net_win"]); a, b = pick(LONG, False), pick(SHORT, True); return {"不限日數": dict(rule=list(by[a]), name=a, base=name(LONG)), "短炒": dict(rule=list(by[b]), name=b, base=name(SHORT))}


def crash(data, span, chosen):
    first, pn, can, m = W.load(data, span); return every(pn, [(None, True)] * 3, can, first, m, list(dict.fromkeys([LONG, SHORT] + [tuple(v["rule"]) for v in chosen.values()])), random(pn, 1))


def judge(r):
    """第一百零五輪的標準：四項都要符合。"""
    x = {}
    for k, c in r["chosen"].items():
        a, b = r["real_new"][c["name"]], r["real_new"][c["base"]]; checks = {"勝率高最少 3 點": a["net_win"] >= b["net_win"] + .03, "每年回報不低多過 1 點": a["yearly"] >= b["yearly"] - .01, "最大跌幅不深多過 2 點": a["drawdown"] >= b["drawdown"] - .02, "兩次大跌市的最大跌幅都不深多過 3 點": all(r[f"crash_{s}"][c["name"]]["drawdown"] >= r[f"crash_{s}"][c["base"]]["drawdown"] - .03 for s in ("2000", "2008"))}; x[k] = dict(name=c["name"], base=c["base"], checks={n: bool(v) for n, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")
    return x


# ---------------------------------------------------------------- 第一百零六輪

def safe(data, out, span, rules):
    """只投入 50%、75% 或 100%，每次買入按戶口總值計算金額（第九十八輪的做法），配合各種賣法。沒有沽空數據的年代用隨機評分。"""
    first, pn, can, m = W.load(data, span); own = span in ("old", "new", "all"); s = scores(pn, out) if own else [(None, True)] * 3; i0, fresh, r = int(np.searchsorted(pn.days, first)), random(pn, 2), {}
    for rule in rules:
        g, hold, cap = rule; x = {w: [] for w in PARTS}
        for k, (h, (q, ok), j) in enumerate(itertools.product(range(3), s, U.STARTS)):
            d = HOLDS[hold][h]; c = d if cap == hold else cap; deals = plan(pn, q if own else fresh(k), can & ok, i0 + j, g, d, c); [x[w].append(tell(pn, deals, i0 + j, d, c, m, w, True)) for w in PARTS]
        r[name(rule)] = {f"投入 {w:.0%}": U.middle(v) for w, v in x.items()}
    return r


def verdict(r):
    """第一百零六輪的標準：與第九十八輪同一投入比例、期滿就賣比較；兩段時間三項都要符合。"""
    x, base = {}, name(LONG)
    for n in r["safe_all"]:
        for w in ("投入 50%", "投入 75%"):
            if n != base:
                p = [(r[f"safe_{s}"][n][w], r[f"safe_{s}"][base][w]) for s in ("all", "new")]; checks = {"勝率高最少 3 點": all(a["net_win"] >= b["net_win"] + .03 for a, b in p), "每年回報不低多過 0.5 點": all(a["yearly"] >= b["yearly"] - .005 for a, b in p), "最大跌幅不深多過 1.5 點": all(a["drawdown"] >= b["drawdown"] - .015 for a, b in p)}; x[f"{n}；{w}"] = dict(checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")
    return x


# ---------------------------------------------------------------- 第一百零八輪

def middle(data, span):
    """隨機評分，只計甲、乙及第 60 日賣。fresh：1996-07 至 2009-08，之前未用來揀這兩種賣法。"""
    first, until = FRESH if span == "fresh" else SPANS[span]; pn = R.Panel(data, until); return every(pn, [(None, True)] * 3, B.fair(data)(pn), first, pn.AC[:, pn.spy].astype(float), [LONG, *MIDDLE.values()], random(pn, 3))


def settle(r):
    x, base = {}, name(LONG)
    for k, rule in MIDDLE.items():
        n = name(rule); a, b = r["middle_fresh"][n], r["middle_fresh"][base]; checks = {"勝率高最少 3 點": a["net_win"] >= b["net_win"] + .03, "每年回報不低多過 1 點": a["yearly"] >= b["yearly"] - .01, "最大跌幅不深多過 2 點": a["drawdown"] >= b["drawdown"] - .02, "兩次大跌市的最大跌幅都不深多過 3 點": all(r[f"middle_{s}"][n]["drawdown"] >= r[f"middle_{s}"][base]["drawdown"] - .03 for s in ("2000", "2008"))}; x[k] = dict(name=n, base=base, checks={c: bool(v) for c, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")
    return x


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "luck", "choose", "crash", "judge", "safe", "verdict", "middle", "settle"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["fresh", *SPANS]); a = ap.parse_args(); old = json.load(open(f"{HERE}/results/win_rate_map.json")) if a.stage in ("choose", "crash", "judge", "safe", "verdict", "settle") else {}
    if a.stage in ("choose", "judge", "verdict", "settle"):
        r = {dict(choose="chosen", judge="judged", verdict="verdict", settle="settled")[a.stage]: dict(choose=choose, judge=judge, verdict=verdict, settle=settle)[a.stage](old)}
    elif a.stage == "middle":
        r = {f"middle_{a.span}": middle(a.data, a.span)}
    elif a.stage == "safe":
        r = {f"safe_{a.span}": safe(a.data, a.out, a.span, list(dict.fromkeys([LONG, (None, 60, 120)] + [tuple(old["chosen"]["不限日數"]["rule"])])))}
    else:
        r = {f"{a.stage}_{a.span}": crash(a.data, a.span, old["chosen"]) if a.stage == "crash" else dict(real=real, luck=luck)[a.stage](a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
