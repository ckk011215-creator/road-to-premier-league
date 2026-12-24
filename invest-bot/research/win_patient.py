"""第一百零七輪：十隻一籃，升夠目標就全部賣；期滿仍然虧蝕，就等到整籃不蝕才賣。規則在計算之前寫在 WIN_RATE.md。
用法：python win_patient.py real   --data 資料夾 --out 資料夾 --span old 或 new      沽空比例最低的股票
      python win_patient.py luck   --data 資料夾 --out 資料夾 --span old 或 new      隨便買
      python win_patient.py choose                                               只看 2009-09 至 2018-07，揀出賣法
      python win_patient.py crash  --data 資料夾 --span 2000、2008 或 long          隨機評分，只計揀中的賣法及現有做法
      python win_patient.py judge                                                按登記的標準判斷
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_patient.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np
import win_goal as G, win_map as M, win_ruler as U, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE, HOLDS, EVEN = 10, W.SIDE, (55, 60, 65), 1 / (1 - W.SIDE) ** 2 - 1; GOALS, CAPS = (None, .02, .03, .05, .10), (60, 120, 250); RULES = [(g, c) for c in CAPS for g in GOALS]; NOW = (.03, 60)


def name(rule):
    g, c = rule; return ("" if g is None else f"整籃升 {g:.0%} 就賣；") + ("最長持有 60 日" if c == 60 else f"第 60 日起，整籃不蝕就賣，最長 {c} 日")


def merge(r):
    p = f"{HERE}/results/win_rate_patient.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def ladder(goal, hold, cap):
    """由買入當日收市起，每日收市的目標（未扣費的升幅）。期滿前一日收市起，目標變成剛好夠付兩邊收費。cap 等於 hold 時，目標一直不變，期滿就賣。"""
    q = np.arange(cap); top = 9. if goal is None else goal; return np.full(cap, top) if cap == hold else np.where(q < hold - 1, top, min(top, EVEN))


def path(pn, s, can, start, goal, hold, cap, index=None):
    """一個戶口。strict：完結時仍未賣出、又已經過了期滿日的一籃，當作輸。"""
    v, log = G.crew(pn, s, can, start, ladder(goal, hold, cap), K, cap, side=SIDE); net = np.array([x[2] for x in log]); days = np.array([x[1] - x[0] for x in log]); stuck = int(pn.T - log[-1][1] > hold)
    return U.later(v, net, index) | dict(net=float(net.mean()), strict=float((net > 0).sum() / (len(net) + stuck)), held=float(days.mean()), late=float((days > hold + 5).mean()), longest=float(days.max()), lose=float(net[net <= 0].mean()) if (net <= 0).any() else 0., gain=float(net[net > 0].mean()) if (net > 0).any() else 0., baskets=len(net))


def every(pn, scores, can, first, index, rules, fresh=None):
    i0, x = int(np.searchsorted(pn.days, first)), {r: [] for r in rules}
    for m, (hold, (s, ok), j) in enumerate(itertools.product(HOLDS, scores, U.STARTS)):
        s = s if fresh is None else fresh(m); [x[g, c].append(path(pn, s, can & ok, i0 + j, g, hold, hold if c == 60 else c, index)) for g, c in rules]
    return {name(r): U.middle(v) for r, v in x.items()}


def random(pn, q):
    return lambda m: np.random.default_rng([107, q, m]).random((pn.T, len(pn.names)))


def real(data, out, span):
    first, pn, can, m = W.load(data, span); return every(pn, M.scores(pn, out), can, first, m, RULES)


def luck(data, out, span):
    first, pn, can, m = W.load(data, span); ok = np.logical_and.reduce([x[1] for x in M.scores(pn, out)]); return every(pn, [(None, ok)] * 3, can, first, m, RULES, random(pn, 0))


def choose(r):
    """只看 2009-09 至 2018-07。條件與第一百零五輪相同，現有做法是升 3% 就賣、最長 60 日。"""
    x, by = r["real_old"], {name(q): q for q in RULES}; n = max((n for n, v in x.items() if M.allowed(v, x[name(NOW)])), key=lambda n: x[n]["net_win"]); return dict(rule=list(by[n]), name=n, base=name(NOW))


def crash(data, span, chosen):
    first, pn, can, m = W.load(data, span); return every(pn, [(None, True)] * 3, can, first, m, list(dict.fromkeys([NOW, tuple(chosen["rule"])])), random(pn, 1))


def judge(r):
    """與第一百零五輪相同的四項標準。"""
    return M.judge(r | dict(chosen={"十隻一籃": r["chosen"]}))["十隻一籃"]


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "luck", "choose", "crash", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=list(W.SPANS)); a = ap.parse_args(); old = json.load(open(f"{HERE}/results/win_rate_patient.json")) if a.stage in ("choose", "crash", "judge") else {}
    r = {"chosen" if a.stage == "choose" else "judged": choose(old) if a.stage == "choose" else judge(old)} if a.stage in ("choose", "judge") else {f"{a.stage}_{a.span}": crash(a.data, a.span, old["chosen"]) if a.stage == "crash" else dict(real=real, luck=luck)[a.stage](a.data, a.out, a.span)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
