"""第五十八至六十輪：減少收費，以及訊號特別強才買。規則在計算之前寫在 WIN_RATE.md。
用法：python win_cost.py fees  --data 資料夾 --out 資料夾 --span old 或 new      第五十八輪：每邊收費 0.20%、0.10%、0.05%
      python win_cost.py keep  --data 資料夾 --out 資料夾 --span old 或 new      第五十九輪：換股時，仍然合格的股票不賣
      python win_cost.py force --data 資料夾 --out 資料夾                        第六十輪：訊號特別強才買
      python win_cost.py after --data 資料夾 --out 資料夾                        報告用，只作描述：任何一年之後的範圍
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_cost.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_basket as B, win_entry as E, win_goal as G, win_next as N, win_quick as Q, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, MARKET, KEEP = N.OLD, N.NEW, B.MARKET, "保留現有做法"
SIDES = {"每邊 0.20%（每次兌換）": .002, "每邊 0.10%": .001, "每邊 0.05%（戶口保留美元）": .0005}; EXCHANGE, HALF, DOLLAR = SIDES                                        # 第五十八輪
PAIRS = {"2 隻，持有滿 60 日": (60, 9., Y.STEP), "2 隻，每隻升 5% 就賣，最多 60 日": (60, .05, Y.STEP), "2 隻，每隻升 4% 就賣，最多 20 日": (20, .04, 10)}                  # 持有日數、止賺、相隔日數
TURNS = {"每 6 日買 1 隻，共 10 隻，持有 60 日": (6, 60), "每 2 日買 1 隻，共 10 隻，持有 20 日": (2, 20)}                                                              # 相隔日數、持有日數
WHOLES = {"10 隻一籃，升 3% 就賣，最多 60 日": (.03, 60), "10 隻一籃，升 2% 就賣，最多 20 日": (.02, 20), "10 隻一籃，持有滿 20 日": (9., 20)}                          # 目標、最多持有日數


def merge(r):
    p = f"{HERE}/results/win_rate_cost.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 第五十八輪

def fees(data, out, span):
    """account 是戶口；daily 是把每一個交易日都當作買入日，pool 是同一範圍隨便買。"""
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); name = OLD if span == "old" else NEW; zone = {name: N.TWO[name]}; p = N.Pool(data, out, fix=B.whole); hands = {h: E.picks(p, h) for h in (60, 20)}; r = {}
    for side, x in SIDES.items():
        r[side] = {}
        for n, (hold, take, step) in PAIRS.items():
            d = Q.deal(p, *hands[hold], zone, hold, take, 2 * x)[name]; r[side][n] = dict(account=Y.look(pn, s, can, None, first, step, False, hold=hold, take=0. if take > 1 else take, fee=(x, 0.)), daily=dict(win=d["net_win"], net=d["net"], pool_win=d["pool_win"], pool=d["pool_net"]))
        for n, (step, hold) in TURNS.items():
            r[side][n] = dict(account=Y.look(pn, s, can, None, first, step, False, k=10, hold=hold, fee=(x, 0.)))
        for n, (goal, hold) in WHOLES.items():
            ts, v = G.every(pn, can, {"a": (goal, None)}, first, s, hold=hold, side=x); d = G.tell(pn, ts, v, ["a"], {name: (first, "2100-01-01")}, hold)["a"][name]; r[side][n] = dict(account=G.account(pn, s, can, first, goal=goal, hold=hold, side=x), daily=dict(win=d["net_win"], net=d["net"], pool_win=d["luck_win"], pool=d["luck"]))
    return r | {MARKET: Y.index(pn, first)}


# ---------------------------------------------------------------- 第五十九輪

def swap(pn, score, can, start, goal=.03, k=10, hold=60, side=G.SIDE, keep=True):
    """整籃買賣，但換籃的時候，仍然屬於新一籃的股票不賣，亦不調整金額；其餘賣出，收回的錢平均買入新股票。升跌由換籃之後的總值計起。傳回每日總值及紀錄（換籃日, 下一次換籃日, 扣費後回報, 保留了幾多隻）。"""
    T, v, have, cash, t, log = pn.T, np.ones(pn.T - start), {}, 1., start, []; price = lambda d, j: pn.AC[d, j] if np.isnan(pn.AO[d, j]) else pn.AO[d, j]; last = None
    while t < T:
        s = np.where(can[t - 1] & pn.trade[t], score[t - 1], np.inf); i = np.argpartition(s, k)[:k]; i = i if np.isfinite(s[i]).all() else []; stay = [j for j in i if keep and j in have]; cash += sum(q * price(t, j) for j, q in have.items() if j not in stay) * (1 - side); rest = sum(have[j] * price(t, j) for j in stay)
        if last:
            log.append((last[0], t, (cash + rest) / last[1] - 1, len(stay))); last = None
        if not len(i):
            have, v[t - start:] = {}, cash; t += 1; continue
        last = (t, cash + rest); new = [j for j in i if j not in stay]; have = {j: have[j] for j in stay} | {j: cash * (1 - side) / len(new) / price(t, j) for j in new}; cash = 0.
        path = sum(q * pn.AC[t:min(t + hold, T), j] for j, q in have.items()); base = sum(q * price(t, j) for j, q in have.items()); hit = np.flatnonzero(path[:hold - 1] / base - 1 >= goal); x = t + (int(hit[0]) + 1 if len(hit) else hold); v[t - start:min(x, T) - start] = path[:x - t]; t = x
    return v, log


def basket(pn, score, can, first, shifts=Y.SHIFTS, **way):
    i0, r = int(np.searchsorted(pn.days, first)), []
    for j in range(shifts):
        v, log = swap(pn, score, can, i0 + j, **way); w = np.array([x[2] for x in log]); year = v[252:] / v[:-252] - 1; r.append(dict(net_win=(w > 0).mean(), net=w.mean(), trades=len(w), kept=np.mean([x[3] for x in log]) / way.get("k", 10), yearly=v[-1] ** (252 / len(v)) - 1, drawdown=(v / np.maximum.accumulate(v) - 1).min(), good_year=(year > 0).mean(), bad_year=np.quantile(year, .1)))
    return {m: float(np.mean([x[m] for x in r])) for m in r[0]}


def again(pn, score, can, first, step, hold, shifts=Y.SHIFTS):
    """分開買的做法，到期時繼續持有同一隻的比例。"""
    i0, r = int(np.searchsorted(pn.days, first)), []
    for j in range(0, shifts, 6):
        log = Y.ladder(pn, score, can, None, i0 + j, step, False, 10, hold, fee="free", again=True, keep=True)[1]; bought = {(x[0], x[2]) for x in log}; r.append(np.mean([(x[1], x[2]) in bought for x in log if x[1] < pn.T - hold]))
    return float(np.mean(r))


def keep(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = B.prepare(data, out, until); r = {}
    for side in (EXCHANGE, DOLLAR):
        x = SIDES[side]; r[side] = {}
        for n, (step, hold) in TURNS.items():
            go = lambda **k: Y.look(pn, s, can, None, first, step, False, k=10, hold=hold, fee=(x, 0.), **k); r[side][n] = dict(before=go(), after=go(again=True, keep=True) | dict(kept=again(pn, s, can, first, step, hold)))
        for n, (goal, hold) in WHOLES.items():
            r[side][n] = {w: basket(pn, s, can, first, goal=goal, hold=hold, side=x, keep=y) for w, y in (("before", False), ("after", True))}
    return r


def settle(old, new, side=EXCHANGE):
    """第五十九輪登記的標準：每種做法分開判斷，兩段都要符合。"""
    r = {}
    for n in old[side]:
        ok = {name: all(f(x[side][n]["after"], x[side][n]["before"]) for x in (old, new)) for name, f in {"每年回報高至少 0.3 點": lambda a, b: a["yearly"] >= b["yearly"] + .003, "任何一年賺錢的機會沒有低超過 1 點": lambda a, b: a["good_year"] >= b["good_year"] - .01, "平均最大跌幅沒有深超過 1 點": lambda a, b: a["drawdown"] >= b["drawdown"] - .01}.items()}; r[n] = dict(checks=ok, result="採用" if all(ok.values()) else KEEP)
    return r


# ---------------------------------------------------------------- 第六十輪

def strength(short, can, low=.2):
    """當日沽空比例的中位數，減去最低五分之一的平均，再除以第 25 至第 75 百分位的距離。愈高代表最低的一批與其他公司相差愈遠。"""
    r = np.full(len(short), np.nan)
    for t in np.flatnonzero(can.sum(1) > 30):
        x = np.sort(short[t, can[t]]); a, m, b = np.quantile(x, [.25, .5, .75]); r[t] = (m - x[:max(int(len(x) * low), 1)].mean()) / (b - a)
    return r


def thirds(x, back=250):
    """與之前 back 日比較：2 是最強三分之一，1 是中間，0 是最弱三分之一，−1 是沒有足夠紀錄。"""
    r = np.full(len(x), -1)
    for t in range(back, len(x)):
        w = x[t - back:t]
        if np.isfinite(x[t]) and np.isfinite(w).all():
            p = (w < x[t]).mean(); r[t] = 2 if p > 2 / 3 else 0 if p <= 1 / 3 else 1
    return r


def contrast(d, a, b, h):
    """兩組日子的平均之差，以及只用不重疊時段的 t 值（由 h 個不同日子開始，再平均）。"""
    r = []
    for o in range(h):
        x, u, w = d[o::h], a[o::h], b[o::h]; x, y = x[u & np.isfinite(x)], x[w & np.isfinite(x)]
        if len(x) > 2 and len(y) > 2:
            r.append((x.mean() - y.mean()) / np.sqrt(x.var(ddof=1) / len(x) + y.var(ddof=1) / len(y)))
    return dict(gap=float(np.nanmean(d[a]) - np.nanmean(d[b])), t=float(np.mean(r)))


GROUPS = {"最強三分之一": 2, "中間": 1, "最弱三分之一": 0}


def force(data, out):
    p = N.Pool(data, out, fix=B.whole); pn, s, can = B.prepare(data, out); b = p.b; g = {h: p.group(h) for h in (20, 60)}; part = thirds(strength(np.where(np.isfinite(p.short), p.short, np.nan), p.can & np.isfinite(p.short))); gap = {h: g[h].gap() for h in g}; ts, v = G.every(pn, can, {"a": (9., None)}, H.FIRST, s); own, luck = (np.full(pn.T, np.nan) for _ in range(2)); own[ts], luck[ts] = v[:, 0, 0, 0], v[:, 0, 0, 1:].mean(1); r = {}
    for name, z in N.inside(b.days, N.TWO | E.LATE).items():
        r[name] = {w: dict(days=int((z & (part == q)).sum()), extra20=float(np.nanmean(gap[20][z & (part == q)])), extra60=float(np.nanmean(gap[60][z & (part == q)]))) | same(own, luck, z & (part == q)) for w, q in GROUPS.items()} | {"全部": same(own, luck, z & (part >= 0))} | {f"強減弱，{h} 日": contrast(np.where(z, gap[h], np.nan), part == 2, part == 0, h) for h in (20, 60)}
    return r


def same(own, luck, z):
    x, y = own[z & np.isfinite(own)], luck[z & np.isfinite(own)]; return dict(win=float((x > 0).mean()), net=float(x.mean()), pool=float(y.mean()))


def picky(r):
    """第六十輪登記的標準。"""
    a, b, d = r[OLD], r[NEW], "強減弱，20 日"; ok = {"揀選段：強的日子額外回報較高，t 值至少 2.0": a[d]["gap"] > 0 and a[d]["t"] >= 2, "確認段：方向相同，t 值至少 1.5": b[d]["gap"] > 0 and b[d]["t"] >= 1.5, "確認段：勝率高至少 3 點": b["最強三分之一"]["win"] >= b["全部"]["win"] + .03}; return dict(checks=ok, result="只在訊號強的日子買" if all(ok.values()) else KEEP)


# ---------------------------------------------------------------- 報告用，只作描述

def after(data, out, qs=(.1, .5, .9)):
    """2018-08 至 2026，由任何一日開始，一年之後的升跌：第 10、50、90 百分位。另外列出 2 隻、不設止賺，2021 至 2026 的勝率。"""
    first, until = H.SPLIT["new"]; pn, s, can = B.prepare(data, out, until); r = {}; i0 = int(np.searchsorted(pn.days, first))
    for side in (EXCHANGE, DOLLAR):
        x = SIDES[side]; go = lambda step, hold, **k: Y.look(pn, s, can, None, first, step, False, hold=hold, fee=(x, 0.), qs=qs, **k)["after"]
        r[side] = {n: go(step, hold, take=0. if take > 1 else take) for n, (hold, take, step) in PAIRS.items()}; r[side]["10 隻，每 6 日買 1 隻，持有 60 日"] = go(6, 60, k=10); r[side]["10 隻，投入 75%"] = go(6, 60, k=10, part=np.full(pn.T, .75))
        for n, (goal, hold) in WHOLES.items():
            v = [G.crew(pn, s, can, i0 + j, goal=goal, hold=hold, side=x)[0] for j in range(Y.SHIFTS)]; r[side][n] = Y.after(np.concatenate([w[252:] / w[:-252] - 1 for w in v]), qs)["after"]
    p = N.Pool(data, out, fix=B.whole); late = lambda h, x: Q.deal(p, *E.picks(p, h), E.LATE, h, 9., 2 * x)["2021 至 2026"]["net_win"]
    return r | {"2 隻，2021 至 2026 的勝率": {n: {f"持有 {h} 日": late(h, x) for h in (20, 60)} for n, x in SIDES.items()}}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["fees", "keep", "force", "after"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args(); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4) if isinstance(x, float) else x
    one = {"force": force, "after": after}.get(a.stage); x = one(a.data, a.out) if one else dict(fees=fees, keep=keep)[a.stage](a.data, a.out, a.span); r = merge({a.stage + ("" if one else f"_{a.span}"): x})
    if a.stage == "force":
        v = picky(x); merge({"force_verdict": v}); print(v)
    if a.stage == "keep" and {"keep_old", "keep_new"} <= set(r):
        v = settle(r["keep_old"], r["keep_new"]); merge({"keep_verdict": v}); [print(n, y) for n, y in v.items()]
    for n, y in x.items():
        print("==", n); [print("  ", m, q(z)) for m, z in y.items()]
