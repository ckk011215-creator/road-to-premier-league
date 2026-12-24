"""第一百一十六至一百一十八輪：讓沽空數據決定幾時賣出，以及揀更平穩的股票。規則在計算之前寫在 WIN_RATE.md。
用法：python win_stay.py run  --data 資料夾 --out 資料夾 --span old 或 new                          第一百一十六輪：賺夠 3% 但仍然少人沽空，就繼續持有
      python win_stay.py wait --data 資料夾 --out 資料夾 --span old 或 new                          第一百一十七輪：第 60 日仍然蝕，而且仍然少人沽空，才繼續等
      python win_stay.py calm --data 資料夾 --out 資料夾 --span old、new、fresh、2000 或 2008       第一百一十八輪：只買更平穩的股票
      python win_stay.py judge                                                                   三輪的判斷
資料夾由 win_data.py 及 win_short.py 產生。old、new 用沽空比例；其餘時段用隨機評分。結果寫入 results/win_rate_stay.json，只有統計數字。"""
import argparse, fcntl, heapq, json, os, warnings
import numpy as np
import win_basket as B, win_map as M, win_order as X, win_ruler as U, win_short as H, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, PICK = M.K, M.SIDE, X.PICK; NOW, FAKE = "現有的新賣法", "；隨機決定"
RUNS, WAITS, CALMS, HALF, WIDE = (.05, .10, .20), (.2, .4, .6), (.2, .3, .4), .5, (.7, 1.)                                            # RUNS、WAITS：沽空比例最低的百分之幾；CALMS：波動名次的上限
run_name, wait_name, calm_name = (lambda n: f"賺夠 3% 而仍屬沽空比例最低 {n:.0%}，就繼續持有"), (lambda n: f"第 60 日仍然蝕，仍屬沽空比例最低 {n:.0%} 才繼續等"), (lambda c: f"最平穩的 {c:.0%}")


def merge(r):
    p = f"{HERE}/results/win_rate_stay.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def rank(score, can):
    """每日在可以買的公司之中，評分由低至高的位置（0 至 1，最低是 0）。當日不可以買的公司是 inf，即不屬於任何一批。"""
    r = np.full(score.shape, np.inf)
    for t in range(len(score)):
        x = np.flatnonzero(can[t] & np.isfinite(score[t])); r[t, x[np.argsort(score[t, x], kind="stable")]] = np.arange(len(x)) / max(len(x), 1)
    return r


def leave(pn, t, i, goal, hold, cap, stay=None, wait=None, later=0, limit=np.inf, side=SIDE):
    """在 t 開市買入的股票，每日收市後看一次，下一日開市賣出。沒有任何選擇時，與 win_map.leave 相同。
    stay[d, i]：第 hold 日之前賺夠 goal，但這一格是真，就不賣。wait[d, i]：由第 hold 日起仍然蝕，而這一格不是真，就不再等。
    later、limit：隨機對照。首次賺夠 goal 之後，最少過 later 日才可以因為賺夠而賣；由第 hold 日起，最多再等 limit 日。
    傳回（賣出日, 首次賺夠之後再過多少日，stay 才首次不是真；第 hold 日仍然蝕的話，再過多少日，wait 才首次不是真）。沒有發生過的是 None；一直是真的，前者是餘下的日數，後者是 inf。"""
    d = np.arange(t, min(t + cap - 1, pn.T - 1, int(pn.last[i])) + 1); net = pn.AC[d, i] * (1 - side) ** 2 / W.price(pn, t, i) - 1; day = d - t + 1; early = day < hold; rich = (net >= goal) & early; first = int(rich.argmax()) if rich.any() else len(d)
    over = np.ones(len(d), bool) if stay is None else ~stay[d, i]; tired = np.zeros(len(d), bool) if wait is None else ~wait[d, i]; sell = rich & over & (np.arange(len(d)) >= first + later); hit = sell | ~early & ((net >= 0) | tired | (day >= hold + limit)); j = int(hit.argmax()) if hit.any() else len(d)
    a = None if first == len(d) else int(over[first:].argmax()) if over[first:].any() else len(d) - first; sunk = len(d) >= hold and j >= hold - 1 and net[hold - 1] < 0; b = None if not sunk else int(tired[hold - 1:].argmax()) if tired[hold - 1:].any() else np.inf
    return t + j + 1 if j < len(d) else t + cap, a, b


def plan(pn, score, can, start, hold, out, k=K):
    """與 win_order.plan 相同，只是何時賣出由 out(t, i) 決定。傳回 (買賣, out 記下的日數)。"""
    todo, until, r, notes = [(start + n * (hold // k), n) for n in range(k)], {}, [], []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e, *note = out(t, i); notes.append(note)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone, None)); heapq.heappush(todo, (e + gone, n))
    return r, notes


def tell(pn, deals, start, hold, cap, m):
    """win_order.tell 再加 bad：扣費後蝕 20% 或以上的買賣比例。"""
    net = np.array([(1 - SIDE) * X.money(pn, e, i, gone, p) / W.price(pn, t, i) - 1 for t, e, _, i, gone, p in deals if e < pn.T]); return X.tell(pn, deals, start, hold, cap, m) | dict(bad=float((net <= -.2).mean()))


def held(data, out, span, kind):
    """第一百一十六輪（kind 是 run）及第一百一十七輪（wait）。每個設定先計低沽空版，再用它記下的日數隨機抽籤，作為對照。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 10); place, r = [rank(s, can & ok) for s, ok in scores], {}; rng = np.random.default_rng(1160 if kind == "run" else 1170)
    for x, (h, s, ok, i) in enumerate(X.settings(scores, can, i0, random)):
        g, d, c = X.days(PICK, h); near = place[x // len(U.STARTS) % len(scores)]; go = lambda **k: plan(pn, s, ok, i, d, lambda t, j: leave(pn, t, j, g, d, c, **k)); add = lambda n, deals, **k: r.setdefault(n, []).append(tell(pn, deals, i, d, c, m) | k); add(NOW, go()[0], share=0.)
        for n in RUNS if kind == "run" else WAITS:
            yes = near < n; name = (run_name if kind == "run" else wait_name)(n); deals, notes = go(**{"stay" if kind == "run" else "wait": yes}); days = [v[0 if kind == "run" else 1] for v in notes]; days = np.array([v for v in days if v is not None], float)
            if not len(days):
                days = np.array([0. if kind == "run" else np.inf])
            key = "later" if kind == "run" else "limit"; luck = plan(pn, s, ok, i, d, lambda t, j: leave(pn, t, j, g, d, c, **{key: rng.choice(days)}))[0]
            add(name, deals, share=float((days > 0).mean() if kind == "run" else np.isfinite(days).mean())); add(name + FAKE, luck, share=0.)
    return {n: U.middle(v) for n, v in r.items()}


def allowed(pn, data, c):
    """與 win_basket.fair 相同，只是波動名次的上限改為 c。"""
    return B.whole(pn).full & H.moving(pn.AC) & (pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)) <= c)


def calms(data, out, span):
    """第一百一十八輪。各個上限用同一套評分。"""
    pn, _, i0, m, scores, random = X.load(data, out, span, 11); cans, r = {c: allowed(pn, data, c) for c in (*CALMS, HALF, *WIDE)}, {}
    for h, s, _, i in X.settings(scores, cans[HALF], i0, random):
        g, d, c = X.days(PICK, h)
        for v, can in cans.items():
            r.setdefault(calm_name(v), []).append(tell(pn, X.plan(pn, s, can & np.isfinite(s), i, g, d, c), i, d, c, m))
    return {n: U.middle(v) for n, v in r.items()}


worth = lambda v: v["yearly"] / -v["drawdown"]


def judge(r):
    """登記的標準。"""
    ok = lambda best, c: dict(chosen=best, checks={k: bool(v) for k, v in c.items()}, result="合格" if all(c.values()) else "不合格"); x = {}
    o, n = r["run_old"], r["run_new"]; b = max(map(run_name, RUNS), key=lambda v: o[v]["yearly"])
    x["第一百一十六輪"] = ok(b, {"2009-09 至 2018-07，每年回報高最少 0.5 點": o[b]["yearly"] >= o[NOW]["yearly"] + .005, "2018-08 至 2026，每年回報高最少 0.5 點": n[b]["yearly"] >= n[NOW]["yearly"] + .005, "2018-08 至 2026，勝率不低多過 3 點": n[b]["net_win"] >= n[NOW]["net_win"] - .03, "2018-08 至 2026，每年回報 ÷ 最大跌幅較高": worth(n[b]) > worth(n[NOW]), "2018-08 至 2026，每年回報高過隨機決定最少 0.5 點": n[b]["yearly"] >= n[b + FAKE]["yearly"] + .005})
    o, n = r["wait_old"], r["wait_new"]; b = max(map(wait_name, WAITS), key=lambda v: worth(o[v])); two = (o, n)
    x["第一百一十七輪"] = ok(b, {"兩段時間，每年回報都不低多過 0.5 點": all(v[b]["yearly"] >= v[NOW]["yearly"] - .005 for v in two), "兩段時間，輸的一次平均都少蝕最少 1.5 點": all(v[b]["lose"] >= v[NOW]["lose"] + .015 for v in two), "兩段時間，最大跌幅都不深多過 1 點": all(v[b]["drawdown"] >= v[NOW]["drawdown"] - .01 for v in two), "兩段時間，勝率都不低多過 4 點": all(v[b]["net_win"] >= v[NOW]["net_win"] - .04 for v in two), "2018-08 至 2026，每年回報 ÷ 最大跌幅高過隨機決定": worth(n[b]) > worth(n[b + FAKE])})
    s = {k: r[f"calm_{k}"] for k in ("old", "new", "fresh", "2008")}; a = calm_name(HALF); b = max(map(calm_name, CALMS), key=lambda v: worth(s["old"][v])); better = lambda k: worth(s[k][b]) > worth(s[k][a]) and s[k][b]["yearly"] >= s[k][a]["yearly"] - .01
    x["第一百一十八輪"] = ok(b, {"2018-08 至 2026，每年回報 ÷ 最大跌幅較高，每年回報不低多過 1 點": better("new"), "1996-07 至 2009-08，同樣兩項都符合": better("fresh"), "2007-07 至 2010，最大跌幅淺最少 5 點": s["2008"][b]["drawdown"] >= s["2008"][a]["drawdown"] + .05, "2018-08 至 2026 及 1996-07 至 2009-08，勝率不低多過 2 點": all(s[k][b]["net_win"] >= s[k][a]["net_win"] - .02 for k in ("new", "fresh")), "2018-08 至 2026 及 1996-07 至 2009-08，輸的一次平均少蝕最少 1 點": all(s[k][b]["lose"] >= s[k][a]["lose"] + .01 for k in ("new", "fresh"))}); return x


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["run", "wait", "calm", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["fresh", *M.SPANS]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_stay.json")))} if a.stage == "judge" else {f"{a.stage}_{a.span}": calms(a.data, a.out, a.span) if a.stage == "calm" else held(a.data, a.out, a.span, a.stage)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
