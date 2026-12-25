"""第一百二十一及一百二十二輪：大市轉弱時逐級減少持股；閒錢收利息之後，最穩守的組合值不值得。規則在計算之前寫在 WIN_RATE.md。
用法：python win_steps.py step --data 資料夾 --out 資料夾 --span old、new、2000、2008 或 long                       第一百二十一輪
      python win_steps.py cash --data 資料夾 --out 資料夾 --rates 指數檔案 --span old、new、2000、2008 或 long        第一百二十二輪
      python win_steps.py judge                                                                              第一百二十一輪的判斷
資料夾由 win_data.py 及 win_short.py 產生；指數檔案由 fetch_data.py 下載，有三個月美國國庫券的利率。old、new 用沽空比例；其餘時段用隨機評分。結果寫入 results/win_rate_steps.json，只有統計數字。"""
import argparse, fcntl, heapq, json, os, warnings
import numpy as np
import win_map as M, win_order as X, win_ruler as U, win_safe as S, win_shelter as Z, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, PICK, ALWAYS, STOP = M.K, M.SIDE, X.PICK, X.ALWAYS, X.STOP; STEPS, HALF = "甲：按四條平均線逐級減少", "乙：標普 500 低於 200 日線，最多持有 5 隻"
LINES, MOST = (63, 126, 189, 252), (0, 3, 5, 8, 10); PARTS, LESS, RESET = (1., .75, .5), .5, 21; EARN, FLAT = "計利息", "不計利息"; CASH, INDEX = "全部放現金收利息", "一半買指數，一半收利息（只作比較）"                       # LESS：利率減幾多點；RESET：多少個交易日調整一次
part = lambda name, w: name if w == 1 else f"{name}；投入 {w:.0%}"


def merge(r):
    p = f"{HERE}/results/win_rate_steps.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def limits(m, k=K):
    """{做法: 每日收市後，下一個開市最多可以持有多少隻}。m 是標普 500（連股息）；未夠日數的平均線當作高於。"""
    high = ~Z.below(m, 200); return {ALWAYS: None, STOP: np.where(high, k, 0), STEPS: np.array(MOST)[sum((~Z.below(m, n)).astype(int) for n in LINES)], HALF: np.where(high, k, k // 2)}


def plan(pn, score, can, start, goal, hold, cap, most=None, k=K, side=SIDE):
    """與 win_map.plan 相同，另加 most：該日收市後，下一個開市最多可以持有多少隻；持股已經夠數，就不買，下一日再看。不會因此賣出。傳回的格式與 win_order.plan 相同。"""
    todo, until, r = [(start + n * (hold // k), n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i] or (most is not None and sum(e > t for e in until.values()) >= most[t - 1]):
            heapq.heappush(todo, (t + 1, n)); continue
        e = M.leave(pn, t, i, goal, hold, cap, side)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone, None)); heapq.heappush(todo, (e + gone, n))
    return r


def growth(days, rates, less=LESS):
    """1 元現金每日收市時累積到多少。rates：{日期: 三個月國庫券利率（%）}；每日用前一個交易日的利率減 less 點（最低 0），按曆日計算。沒有數字的日子用之前最近的一個。"""
    known = sorted((d, v) for d, v in rates.items() if np.isfinite(v)); j = np.searchsorted([d for d, _ in known], [str(d) for d in days], side="right") - 1; r = np.maximum(np.array([known[max(x, 0)][1] for x in j]) - less, 0) / 100
    gap = np.diff(np.array(days, "datetime64[D]")).astype(int); return np.concatenate([[1.], np.cumprod(1 + r[:-1] * gap / 365)])


def account(pn, deals, start, part=1., pooled=False, G=None, k=K, side=SIDE):
    """與 win_order.account 相同（只有開市買賣），另加 G：現金每日收市時的累積增長。"""
    G = np.ones(pn.T) if G is None else G; V, u = G[start:] / G[start], start; have, cash = {}, {n: part / k for n in range(k)} | {-1: 1 - part}
    line = sorted([(t, n, 1, i, False) for t, _, n, i, *_ in deals] + [(e, n, 0, i, gone) for _, e, n, i, gone, *_ in deals if e < pn.T])
    for j, (t, n, buy, i, gone) in enumerate(line):
        if t > u:
            cash, u = {x: c * (G[t] / G[u]) for x, c in cash.items()}, t
        if not buy:
            q = have.pop(n)[1]; cash[n] = cash.get(n, 0.) + q * (pn.AC[t, i] if gone else (1 - side) * W.price(pn, t, i))
        else:
            if pooled:
                free = sum(cash.values()); spend = min(free, part / k * (free + sum(q * W.price(pn, t, x) for x, q in have.values()))); cash = {-1: free - spend}
            else:
                spend, cash[n] = cash[n], 0.
            have[n] = i, spend * (1 - side) / W.price(pn, t, i)
        z = line[j + 1][0] if j + 1 < len(line) else pn.T
        if z > t:
            V[t - start:z - start] = sum(cash.values()) * (G[t:z] / G[t]) + (pn.AC[t:z][:, [x for x, _ in have.values()]] @ np.array([q for _, q in have.values()]) if have else 0.)
    return V


def steps(data, out, span):
    """第一百二十一輪。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 13); ways, r = limits(m), {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        g, d, c = X.days(PICK, h)
        for n, most in ways.items():
            deals = plan(pn, s, ok, i, g, d, c, most)
            for w in PARTS if n == ALWAYS else (1., .5):
                r.setdefault(part(n, w), []).append(X.tell(pn, deals, i, d, c, m, w, w < 1))
    return {n: U.middle(v) for n, v in r.items()}


def half(m, G, start, every=RESET):
    """一半買指數，一半收利息，每隔 every 個交易日調整回一半一半。"""
    V = np.ones(len(m) - start)
    for a in range(start, len(m) - 1, every):
        d = np.arange(a + 1, min(a + every, len(m) - 1) + 1); V[d - start] = V[a - start] * (.5 * m[d] / m[a] + .5 * G[d] / G[a])
    return V


def look(v, index):
    """只要戶口的數字，沒有逐宗買賣。"""
    r = U.later(v / v[0], np.zeros(1), index); r.pop("net_win"); return r


def interest(data, out, span, rates):
    """第一百二十二輪。每個設定由同一日起計。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 14); ways, G, r = limits(m), growth(pn.days, rates), {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        g, d, c = X.days(PICK, h); a = d // K * (K - 1) - 1
        for n in (ALWAYS, STOP):
            deals = plan(pn, s, ok, i, g, d, c, ways[n])
            for w in PARTS:
                for name, x in ((FLAT, None), (EARN, G)):
                    r.setdefault(f"{part(n, w)}；{name}", []).append(look(account(pn, deals, i, w, w < 1, x)[a:], m))
        for name, v in ((CASH, G[i + a:]), (INDEX, half(m, G, i + a)), ("標準普爾 500 指數（連股息）", m[i + a:])):
            r.setdefault(name, []).append(look(v, m))
    return {n: U.middle(v) for n, v in r.items()}


def judge(r):
    """第一百二十一輪的標準，與第一百一十一輪相同：五項都要符合。"""
    old, new, y2000, y2008, long = (r[f"step_{s}"] for s in ("old", "new", "2000", "2008", "long")); x, worth = {}, Z.worth
    for a in (STEPS, HALF):
        c = {"兩次大跌市的最大跌幅都淺最少 8 點": all(v[a]["drawdown"] >= v[ALWAYS]["drawdown"] + .08 for v in (y2000, y2008)), "1996-07 至 2026，每年回報不低多過 0.5 點": long[a]["yearly"] >= long[ALWAYS]["yearly"] - .005, "2009-09 之後兩段時間，每年回報都不低多過 1.5 點": all(v[a]["yearly"] >= v[ALWAYS]["yearly"] - .015 for v in (old, new)), "2009-09 之後兩段時間，勝率都不低多過 1 點": all(v[a]["net_win"] >= v[ALWAYS]["net_win"] - .01 for v in (old, new)), "1996-07 至 2026，每年回報 ÷ 最大跌幅高過只投入 75%": worth(long[a]) > worth(long[part(ALWAYS, .75)])}
        x[f"第一百二十一輪：{a}"] = dict(checks={k: bool(v) for k, v in c.items()}, result="合格" if all(c.values()) else "不合格")
    return x


def bills(path):
    """讀取指數檔案的 Date 及 TBILL3M 兩欄。"""
    import pandas as pd
    d = pd.read_csv(path, usecols=["Date", "TBILL3M"]); return dict(zip(d["Date"].astype(str), d["TBILL3M"].astype(float)))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["step", "cash", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--rates"); ap.add_argument("--span", choices=list(M.SPANS)); a = ap.parse_args()
    if a.stage == "judge":
        r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_steps.json")))}
    else:
        r = {f"{a.stage}_{a.span}": steps(a.data, a.out, a.span) if a.stage == "step" else interest(a.data, a.out, a.span, bills(a.rates))}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
