"""第一百一十三至一百一十五輪：大跌市跌少一點，以及要不要設止蝕。規則在計算之前寫在 WIN_RATE.md。
用法：python win_shelter.py pool --data 資料夾 --out 資料夾 --span old、new、2000、2008 或 long     第一百一十三及一百一十五輪：用這批股票自己的 200 日線決定何時停止買入，並加上只投入一部分資金
      python win_shelter.py stop --data 資料夾 --out 資料夾 --span old、new、fresh、2000 或 2008    第一百一十四輪：加止蝕
      python win_shelter.py judge                                                                第一百一十三及一百一十四輪的判斷
資料夾由 win_data.py 及 win_short.py 產生。old、new 用沽空比例；其餘時段用隨機評分。結果寫入 results/win_rate_shelter.json，只有統計數字。"""
import argparse, fcntl, heapq, json, os, warnings
import numpy as np
import win_map as M, win_order as X, win_ruler as U, win_safe as S, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, PICK, ALWAYS, MARKET = M.K, M.SIDE, X.PICK, X.ALWAYS, X.STOP; OWN, BOTH = "這批股票低於自己的 200 日線就停止買入", "標普 500 及這批股票都低於 200 日線才停止買入"
LINES, PARTS, SAFE = (150, 250), (.75, .5), "投入 75%"; STOPS, REST, NONE = (.08, .12, .16, .20, .25, .30), 20, "不設止蝕"                              # REST：止蝕賣出的公司，之後多少個交易日不再買
other = lambda name, n: name.replace("200", str(n)); part = lambda name, w: f"{name}；投入 {w:.0%}"; label = lambda x: f"蝕 {x:.0%} 就賣"


def merge(r):
    p = f"{HERE}/results/win_rate_shelter.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def index(pn, can):
    """可以買的一批股票，每日平均升跌（連股息）累積而成的指數。每日的成分用前一日收市後的名單，不會用到當日之後的資料。"""
    with np.errstate(all="ignore"):
        g = pn.AC[1:] / pn.AC[:-1] - 1
    ok = can[:-1] & np.isfinite(g); return np.concatenate([[1.], np.cumprod(1 + np.where(ok, g, 0.).sum(1) / np.maximum(ok.sum(1), 1))])


def below(v, n=200):
    """收市是否低於過去 n 日（包括當日）的平均。未夠 n 日，就當作不低於。"""
    c = np.concatenate([[0.], np.cumsum(v)]); a = np.full(len(v), -np.inf); a[n - 1:] = (c[n:] - c[:-n]) / n; return v < a


def gates(pn, can, m):
    """{做法: 每日收市後，下一個開市可不可以買入}。"""
    own = index(pn, can); r = {ALWAYS: None, MARKET: ~S.under(pn), OWN: ~below(own), BOTH: ~(below(own) & S.under(pn))}
    return r | {other(OWN, n): ~below(own, n) for n in LINES} | {other(BOTH, n): ~(below(own, n) & below(m, n)) for n in LINES}


def pool(data, out, span):
    """第一百一十三及一百一十五輪。shut：這段時間有多少比例的日子停止買入。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 8); ways, r = gates(pn, can, m), {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        g, d, c = X.days(PICK, h)
        for name, gate in ways.items():
            deals = X.plan(pn, s, ok, i, g, d, c, gate=gate); r.setdefault(name, []).append(X.tell(pn, deals, i, d, c, m))
            for w in PARTS if name in (ALWAYS, MARKET, OWN, BOTH) else ():
                r.setdefault(part(name, w), []).append(X.tell(pn, deals, i, d, c, m, w, True))
    return {n: U.middle(v) | ({} if ways.get(n) is None else dict(shut=float((~ways[n][i0:]).mean()))) for n, v in r.items()}


def leave(pn, t, i, goal, hold, cap, stop, side=SIDE):
    """與 win_map.leave 相同；另外，任何一日收市計，扣費後已經蝕夠 stop，就在下一日開市賣出。傳回（賣出日, 是否止蝕）。"""
    z = min(t + cap - 1, pn.T - 1, int(pn.last[i])); net = pn.AC[t:z + 1, i] * (1 - side) ** 2 / W.price(pn, t, i) - 1; hit = net >= 0; hit[:hold - 1] = False; hit |= net >= goal; cut = net <= -stop; out = hit | cut
    return (t + int(out.argmax()) + 1, bool(cut[out.argmax()])) if out.any() else (t + cap, False)


def plan(pn, score, can, start, goal, hold, cap, stop=np.inf, k=K, side=SIDE):
    """與 win_map.plan 相同，另加止蝕；止蝕賣出的公司，之後 REST 個交易日不再買。傳回的格式與 win_order.plan 相同。"""
    todo, until, r = [(start + n * (hold // k), n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e, cut = leave(pn, t, i, goal, hold, cap, stop, side)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e + REST * cut; r.append((t, e, n, i, gone, None)); heapq.heappush(todo, (e + gone, n))
    return r


def stops(data, out, span):
    """第一百一十四輪。"""
    pn, can, i0, m, scores, random = X.load(data, out, span, 9); r = {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        g, d, c = X.days(PICK, h)
        for name, x in [(NONE, np.inf)] + [(label(x), x) for x in STOPS]:
            r.setdefault(name, []).append(X.tell(pn, plan(pn, s, ok, i, g, d, c, x), i, d, c, m))
    return {n: U.middle(v) for n, v in r.items()}


worth = lambda v: v["yearly"] / -v["drawdown"]


def judge(r):
    """登記的標準。"""
    old, new, y2000, y2008, long = (r[f"pool_{s}"] for s in ("old", "new", "2000", "2008", "long")); x, ok = {}, lambda c: dict(checks={k: bool(v) for k, v in c.items()}, result="合格" if all(c.values()) else "不合格")
    for a in (OWN, BOTH):
        shallow, close = (lambda n, y: y2008[n]["drawdown"] >= y2008[ALWAYS]["drawdown"] + y), (lambda n, y: long[n]["yearly"] >= long[ALWAYS]["yearly"] - y)
        x[f"第一百一十三輪：{a}"] = ok({"2007-07 至 2010 的最大跌幅淺最少 8 點，2000 至 2003 不深多過 1 點": shallow(a, .08) and y2000[a]["drawdown"] >= y2000[ALWAYS]["drawdown"] - .01, "1996-07 至 2026，每年回報不低多過 0.5 點": close(a, .005), "2009-09 之後兩段時間，每年回報都不低多過 1.5 點": all(v[a]["yearly"] >= v[ALWAYS]["yearly"] - .015 for v in (old, new)), "2009-09 之後兩段時間，勝率都不低多過 1 點": all(v[a]["net_win"] >= v[ALWAYS]["net_win"] - .01 for v in (old, new)),
                                      "1996-07 至 2026，每年回報 ÷ 最大跌幅，高過用標普 500 判斷及只投入 75%": worth(long[a]) > max(worth(long[MARKET]), worth(long[part(ALWAYS, .75)])), "改用 150 日或 250 日線，第一及第二項放寬 1 點之後都符合": all(shallow(other(a, n), .07) and close(other(a, n), .015) for n in LINES)})
    s = {k: r[f"stop_{k}"] for k in ("old", "new", "fresh", "2008")}; best = max((label(v) for v in STOPS), key=lambda n: worth(s["old"][n])); better = lambda k: worth(s[k][best]) > worth(s[k][NONE]) and s[k][best]["yearly"] >= s[k][NONE]["yearly"] - .005
    return x | {"第一百一十四輪": dict(chosen=best) | ok({"2018-08 至 2026，每年回報 ÷ 最大跌幅較高，每年回報不低多過 0.5 點": better("new"), "1996-07 至 2009-08，同樣兩項都符合": better("fresh"), "2007-07 至 2010 的最大跌幅淺最少 5 點": s["2008"][best]["drawdown"] >= s["2008"][NONE]["drawdown"] + .05, "2018-08 至 2026 及 1996-07 至 2009-08，勝率不低多過 5 點": all(s[k][best]["net_win"] >= s[k][NONE]["net_win"] - .05 for k in ("new", "fresh"))})}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["pool", "stop", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["fresh", *M.SPANS]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_shelter.json")))} if a.stage == "judge" else {f"{a.stage}_{a.span}": dict(pool=pool, stop=stops)[a.stage](a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
