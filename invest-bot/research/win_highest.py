"""第一百三十輪：把勝率推到最高，代價是甚麼。規則在計算之前寫在 WIN_RATE.md。
用法：python win_highest.py part --data 資料夾 --out 資料夾 --span old、new 或 fresh --kind real 或 luck --goal 0、1 或 2
      python win_highest.py judge
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_highest.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_map as M, win_order as X, win_ruler as U

HERE = os.path.dirname(os.path.abspath(__file__)); GOALS, HOLD, CAPS = (.01, .02, .03), 60, (60, 120, 250, 500, 2520); NOW = X.PICK; HIGH, BIG = .95, -.2


def name(rule):
    return f"賺 {rule[0]:.0%} 就賣；第 {HOLD} 日起，不蝕就賣，永不認輸" if rule[2] == CAPS[-1] else M.name(rule)


def merge(r):
    p = f"{HERE}/results/win_rate_highest.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def tell(pn, deals, start, hold, cap, index):
    """win_order.tell 再加：最差一次、最差百分之一、蝕多過 20% 的比例、最長持有日數，以及完結時已過期滿日而仍未賣出的隻數及帳面平均。"""
    done = [x for x in deals if x[1] < pn.T]; net = np.array([(1 - X.SIDE) * X.money(pn, e, i, gone, p) / X.W.price(pn, t, i) - 1 for t, e, _, i, gone, p in done]); left = [(t, i) for t, e, _, i, *_ in deals if e >= pn.T and pn.T - t > hold]; paper = [pn.AC[pn.T - 1, i] / X.W.price(pn, t, i) * (1 - X.SIDE) ** 2 - 1 for t, i in left]
    return X.tell(pn, deals, start, hold, cap, index) | dict(worst=float(net.min()), one=float(np.quantile(net, .01)), big=float((net < BIG).mean()), longest=float(max(min(e, pn.T) - t for t, e, *_ in deals)), left=float(len(left)), paper=float(np.mean(paper)) if paper else 0.)


def part(data, out, span, kind, goal):
    pn, can, i0, m, scores, random = X.load(data, out, span, 22); r = {}
    if kind == "luck" and random is None:
        same = np.logical_and.reduce([ok for _, ok in scores]); scores, random = [(None, same)] * len(scores), M.random(pn, 23)
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for cap in CAPS:
            g, d, c = X.days((GOALS[goal], HOLD, cap), h); r.setdefault(name((GOALS[goal], HOLD, cap)), []).append(tell(pn, X.plan(pn, s, ok, i, g, d, c), i, d, c, m))
    return {n: U.middle(v) for n, v in r.items()}


def judge(r):
    """只看 2009-09 至 2018-07，在勝率 95% 或以上的賣法之中揀每年回報最高的一種，再用其餘時段判斷。"""
    old, new, fresh = (dict(x for g in range(len(GOALS)) for x in r[f"{s}_{g}"].items()) for s in ("old_real", "new_real", "fresh_luck")); high = [n for n, v in old.items() if v["net_win"] >= HIGH]
    if not high:
        return dict(chosen=None, checks={}, result="不合格")
    best = max(high, key=lambda n: old[n]["yearly"]); a, b, c, d = new[best], new[name(NOW)], fresh[best], fresh[name(NOW)]; checks = {"2018-08 至 2026，勝率仍有 95% 或以上": a["net_win"] >= HIGH, "2018-08 至 2026，每年回報不低過現有多過 1 點": a["yearly"] >= b["yearly"] - .01, "2018-08 至 2026，最大跌幅不深多過 2 點": a["drawdown"] >= b["drawdown"] - .02, "1996-07 至 2009-08，每年回報不低過現有多過 1 點": c["yearly"] >= d["yearly"] - .01}
    return dict(chosen=best, checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["part", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new", "fresh"]); ap.add_argument("--kind", choices=["real", "luck"]); ap.add_argument("--goal", type=int, choices=range(len(GOALS))); a = ap.parse_args()
    r = dict(judged=judge(json.load(open(f"{HERE}/results/win_rate_highest.json")))) if a.stage == "judge" else {f"{a.span}_{a.kind}_{a.goal}": part(a.data, a.out, a.span, a.kind, a.goal)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
