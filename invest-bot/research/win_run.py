"""第一百四十七輪：蝕就賣、賺就留。與「賺 3% 就賣」相反，定期檢查一次，虧蝕的賣走，賺錢的繼續持有。規則在計算之前寫在 WIN_RATE.md。
用法：python win_run.py real --data 資料夾 --out 資料夾 --span old、new、fresh、old_random 或 new_random
      python win_run.py judge
old、new 用沽空比例；fresh（1996-07 至 2009-08）、old_random 及 new_random 用隨機評分，只看賣法本身。資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_run.json，只有統計數字。"""
import argparse, fcntl, heapq, json, os, warnings
import numpy as np
import win_core as C, win_map as M, win_match as A, win_order as X, win_wait as W

HERE = os.path.dirname(os.path.abspath(__file__)); K, SIDE = X.K, X.SIDE; PAID, MARK = "高過買入價就留", "高過上一次檢查就留"
RULES = {f"每 {step} 日檢查，{kind}，最長 {step * n} 日": (step, n, kind == MARK) for step, times in ((60, (2, 4, 8)), (20, (3, 6, 12))) for kind in (PAID, MARK) for n in times}
SIXTY, TWENTY, QUICK = "一律持有 60 日（現有）", "一律持有 20 日", "賺 3% 就賣（新賣法）"; FIXED = {SIXTY: X.BASE, TWENTY: M.SHORT, QUICK: X.PICK}


def merge(r):
    p = f"{HERE}/results/win_rate_run.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def leave(pn, t, i, step, times, mark, side=SIDE):
    """在 t 開市買入，每 step 日檢查一次，在哪一日開市賣出（未計停牌及除牌）。檢查日之前一日收市，扣除兩邊收費後賺錢，就再持有 step 日，否則在檢查日賣出；最多持有 step × times 日。mark：第二次檢查起，要高過上一次檢查時的收市價。"""
    paid = level = W.price(pn, t, i) / (1 - side) ** 2
    for n in range(1, times):
        e = t + n * step
        if e >= pn.T or e > pn.last[i] or pn.AC[e - 1, i] <= (level if mark else paid):
            return e
        level = pn.AC[e - 1, i]
    return t + times * step


def plan(pn, score, can, start, step, times, mark, k=K, side=SIDE):
    """與 win_order.plan 相同（收市後看、不用限價單），只是何時賣出由上面的 leave 決定。"""
    todo, until, r = [(start + n * (step // k), n) for n in range(k)], {}, []
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        s = np.where(can[t - 1], score[t - 1], np.nan); s[[i for i, e in until.items() if e >= t]] = np.nan; i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            heapq.heappush(todo, (t + 1, n)); continue
        e = leave(pn, t, i, step, times, mark, side)
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:
            e += 1
        gone = bool(pn.last[i] < min(e, pn.T - 1)); e = int(pn.last[i]) + 1 if gone else e; until[i] = e; r.append((t, e, n, i, gone, None)); heapq.heappush(todo, (e + gone, n))
    return r


def tell(pn, deals, start, step, m):
    v = X.account(pn, deals, start)[step // K * (K - 1) - 1:]; done = [x for x in deals if x[1] < pn.T]; net = np.array([(1 - SIDE) * X.money(pn, e, i, gone, p) / W.price(pn, t, i) - 1 for t, e, _, i, gone, p in done])
    return C.against(v, net, m) | dict(net=float(net.mean()), gain=float(net[net > 0].mean()), lose=float(net[net <= 0].mean()), held=float(np.mean([e - t for t, e, *_ in done])), monthly=len(net) / (len(v) / 21))


def real(data, out, span):
    when = span.split("_")[0]; pn, can, i0, m, scores, random = X.load(data, out, when, 35); random = M.random(pn, 35) if span.endswith("random") else random; r = {n: [] for n in [*FIXED, *RULES]}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for n, rule in FIXED.items():
            g, d, c = X.days(rule, h); r[n].append(tell(pn, X.plan(pn, s, ok, i, g, d, c), i, d, m))
        for n, (step, times, mark) in RULES.items():
            d = M.HOLDS[step][h]; r[n].append(tell(pn, plan(pn, s, ok, i, d, times, mark), i, d, m))
    return {n: A.total(x) for n, x in r.items()}


def judge(r):
    """只看 2009-09 至 2018-07 沽空比例的每年回報，揀一種；再用其餘時段確認。"""
    n = max(RULES, key=lambda x: r["old"][x]["yearly"]); x, now, quick = (r["new"][k] for k in (n, SIXTY, QUICK)); many = sum(r["new"][k]["yearly"] > r["new"][SIXTY if v[0] == 60 else TWENTY]["yearly"] for k, v in RULES.items())
    checks = {"每年回報高過「一律持有 60 日」最少 1 點": x["yearly"] >= now["yearly"] + .01, "每年回報高過新賣法": x["yearly"] > quick["yearly"], "最大跌幅不深過「一律持有 60 日」多過 2 點": x["drawdown"] >= now["drawdown"] - .02, "1996-07 至 2009-08（隨便買）每年回報不低過「一律持有 60 日」": r["fresh"][n]["yearly"] >= r["fresh"][SIXTY]["yearly"], "12 種之中最少 8 種高過同一檢查日數的一律持有": many >= 8}
    return dict(name=n, many=many, checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new", "fresh", "old_random", "new_random"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_run.json")))} if a.stage == "judge" else {a.span: real(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
