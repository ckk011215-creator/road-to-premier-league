"""第一百二十三輪：兩篇「AI 每日自動揀股」論文的日子，簡單規則可以做到多少；同一條規則長期又如何。只作描述，沒有合格標準。規則在計算之前寫在 WIN_RATE.md。
用法：python win_papers.py daily   --data 資料夾 --out 資料夾      第一篇：每日開市換成 20 隻，按成交金額加權
      python win_papers.py monthly --data 資料夾 --out 資料夾      第二篇：每月第一個交易日開市換成 35 隻，平均投入
      python win_papers.py friday  --data 資料夾 --out 資料夾      看過結果之後補充，只作核對：第二篇改用論文的日子（每月第一個星期五收市後決定），另列固定名單
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_papers.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_basket as B, win_data as D, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); HOT, YEAR, MONTH, FEW, CALM = "熱門股", "追一年升勢", "追一個月升勢", "少人沽空", "較平穩的一半之中少人沽空"; ALL, EVEN, INDEX = "全部成分股，按成交金額加權", "全部成分股，平均投入", "標準普爾 500 指數（連股息）"
DAYS, MONTHS = ("2025-04-14", "2026-01-09"), ("2024-09-01", "2026-04-01"); BIG, MANY = 20, 35; FEES = {"未扣收費": 0., "每邊 0.05%": .0005, "每邊 0.20%": .002}; SWITCH, TIMES, DRAWS = .574, 1000, 10000                     # SWITCH：論文一平均每日換走的比例
OLD, NEW, FAR = "2009-09 至 2018-07", "2018-08 至 2026", "1996-07 至 2009-08"; SPANS = {OLD: ("2009-09-01", "2018-08-01"), NEW: ("2018-08-01", "2027-01-01")}; EARLY = {FAR: ("1996-07-01", "2009-09-01")}


def merge(r):
    p = f"{HERE}/results/win_rate_papers.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def world(data, out):
    """（市況, 開市價, 可以選的公司, 過去 20 日平均每日成交金額, 各規則的分數）。分數愈低愈先買，全部只用當日或之前的資料。沒有開市價就用收市價。"""
    b = B.whole(D.load(data)); can = b.full & H.moving(b.AC); C, size = b.C, D.roll(D.DF(np.where(b.DV > 0, b.DV, np.nan)), 20).mean().to_numpy(float); few = H.ratio(np.load(f"{out}/short.npy").astype(float)); calm = H.place(D.roll(b.R, 60).std().to_numpy(), can) <= .5
    return b, np.where(np.isfinite(b.AO), b.AO, b.AC).astype(float), can, size, {HOT: -size, YEAR: -(C.shift(21) / C.shift(252)).to_numpy(float), MONTH: -(C / C.shift(21)).to_numpy(float), FEW: few, CALM: np.where(calm, few, np.nan)}


def weights(score, can, k, size=None):
    """每一行是一次換股：分數最低的 k 隻的比重，按 size 加權；size 是 None 就平均。不足 k 隻就全部買入。"""
    s = np.where(can & np.isfinite(score) & (True if size is None else size > 0), score, np.inf); i = np.argpartition(s, k - 1, axis=1)[:, :k] if s.shape[1] > k else np.tile(np.arange(s.shape[1]), (len(s), 1)); w = np.zeros(s.shape); w[np.arange(len(s))[:, None], i] = 1.; w *= np.isfinite(s) * (1. if size is None else np.nan_to_num(size)); return w / w.sum(1, keepdims=True)


def run(w, g, fee=0.):
    """w：每一期開始時的比重；g：每隻股票在該期的回報。每期開始時換成新比重，最後全部賣出，每邊收 fee。傳回（每期完結時的總值, 平均每次換走的比例）。"""
    r = (w * g).sum(1); drift = w * (1 + g) / (1 + r)[:, None]; turn = np.concatenate([[1.], np.abs(w[1:] - drift[:-1]).sum(1)]); v = np.cumprod((1 - fee * turn) * (1 + r)); v[-1] *= 1 - fee; return v, float(turn[1:].mean() / 2)


def fall(v):
    v = np.concatenate([[1.], v]); return float((v / np.maximum.accumulate(v) - 1).min())


def moves(O, at):
    """每一期由一個開市到下一次換股的開市，每隻股票的回報。沒有價錢當作 0。"""
    with np.errstate(all="ignore"):
        return np.nan_to_num(O[at[1:]] / O[at[:-1]] - 1)


def path(w, O, AC, at):
    """每日收市的總值（未扣費），用來計最大跌幅。"""
    v, r = 1., []
    for n, (a, z) in enumerate(zip(at[:-1], at[1:])):
        i = np.flatnonzero(w[n]); q = v * w[n, i] / O[a, i]; r.append(AC[a:z][:, i] @ q); v = float(O[z, i] @ q)
    return np.concatenate(r)


def look(w, g, years):
    """一條規則的成績。years：這段時間有多少年。"""
    r = {}
    for n, fee in FEES.items():
        v, turn = run(w, g, fee); r[n] = dict(total=float(v[-1] - 1), yearly=float(v[-1] ** (1 / years) - 1))
    return r | dict(turn=turn)


def every_day(days, first, last):
    """由第一個開市到最後一個開市（全部賣出），每日換一次。"""
    a, z = (int(np.searchsorted(days, x)) for x in (first, last)); return np.arange(a, min(z, len(days) - 1) + 1)


def every_month(days, first, last):
    """每月第一個交易日；last 是最後一次全部賣出的月份的第一日，數據不夠就到最後一個完整的月份。"""
    m = np.array([str(d)[:7] for d in days]); start = np.flatnonzero(np.concatenate([[True], m[1:] != m[:-1]])); return np.array([x for x in start if first[:7] <= m[x] <= last[:7] and x > 0])


def after_friday(days, first, last):
    """每月第一個星期五收市後決定，下一個交易日開市換股；星期五休市，就用之前最近的一個交易日。"""
    m = np.arange(np.datetime64(first[:7]), np.datetime64(last[:7]) + 1); f = np.busday_offset(m.astype("datetime64[D]"), 0, roll="forward", weekmask="Fri"); return np.searchsorted(np.array(days, "datetime64[D]"), f, side="right")


def table(b, O, can, size, score, at, k, weigh, rules, extra=()):
    """各規則在同一段時間的成績。at：每次換股的開市；用前一日收市的資料決定。"""
    g, p, years = moves(O, at), at[:-1] - 1, (at[-1] - at[0]) / 252; z = size[p] if weigh else None; ways = {n: weights(score[n][p], can[p], k, z) for n in rules} | {n: weights(np.zeros(can[p].shape), can[p], can.shape[1], size[p] if n == ALL else None) for n in extra}; r = {}
    for n, w in ways.items():
        r[n] = look(w, g, years) | dict(drawdown=fall(path(w, O, b.AC.astype(float), at)), each=float((w * g).sum(1).mean()))
    m = O[:, b.spy]; r[INDEX] = dict(total=float(m[at[-1]] / m[at[0]] - 1), yearly=float((m[at[-1]] / m[at[0]]) ** (1 / years) - 1), drawdown=fall(b.AC[at[0]:at[-1], b.spy].astype(float) / m[at[0]]), each=float((m[at[1:]] / m[at[:-1]] - 1).mean())); return r


def luck(can, size, g, at, k=BIG, times=TIMES, switch=SWITCH, seed=123):
    """第一篇的對照：開始時隨便揀 k 隻，每日每隻有 switch 的機會換成另一隻，按成交金額加權。傳回每次的總升幅（未扣費）。"""
    rng = np.random.default_rng(seed); p = at[:-1] - 1; have, v = np.zeros((times, can.shape[1]), bool), np.ones(times)
    for n, t in enumerate(p):
        ok = can[t] & (size[t] > 0); keep = have & ok & (rng.random(have.shape) >= switch); key = np.where(ok & ~(have & ~keep), rng.random(have.shape), np.inf); key[keep] = -1; i = np.argpartition(key, k - 1, axis=1)[:, :k]; have = np.zeros_like(have); have[np.arange(times)[:, None], i] = True; w = size[t][i]; v *= 1 + (w * g[n][i]).sum(1) / w.sum(1)
    return v - 1


def chance(can, g, at, k=MANY, times=DRAWS, seed=123):
    """第二篇的對照：每月隨便揀 k 隻，平均投入。傳回每次的平均每月回報（未扣費）。"""
    rng = np.random.default_rng(seed); r = np.zeros(times)
    for n, t in enumerate(at[:-1] - 1):
        x = g[n][can[t]]; r += x[np.argpartition(rng.random((times, len(x))), k - 1, axis=1)[:, :k]].mean(1) / (len(at) - 1)
    return r


def spread(x, values):
    return {str(q): float(np.quantile(x, q / 100)) for q in (5, 50, 95, 99)} | dict(highest=float(x.max()), below={n: float((x < v).mean()) for n, v in values.items()})


def first(b, O, can, size, score):
    """第一篇：每日換股。"""
    at = every_day(b.days, *DAYS); r = {"論文的日子": table(b, O, can, size, score, at, BIG, True, score, (ALL, EVEN))}; x = luck(can, size, moves(O, at), at); r["隨便買（每日換走 57.4%）"] = spread(x, {n: v["未扣收費"]["total"] for n, v in r["論文的日子"].items() if "未扣收費" in v}) | dict(times=len(x)); r["日數"] = len(at) - 1
    return r | {s: table(b, O, can, size, score, every_day(b.days, *x), BIG, True, score, (ALL, EVEN)) for s, x in SPANS.items()}


def second(b, O, can, size, score):
    """第二篇：每月換股。"""
    at = every_month(b.days, *MONTHS); r = {"論文的日子": table(b, O, can, size, score, at, MANY, False, score, (EVEN,))}; x = chance(can, moves(O, at), at); r["隨便買（每月重新揀）"] = spread(x, {n: v["each"] for n, v in r["論文的日子"].items()}) | dict(times=len(x)); r["月數"] = len(at) - 1
    return r | {s: table(b, O, can, size, score, every_month(b.days, *x), MANY, False, score, (EVEN,)) for s, x in SPANS.items()} | {s: table(b, O, can, size, score, every_month(b.days, *x), MANY, False, (YEAR, MONTH), (EVEN,)) for s, x in EARLY.items()}


def friday(b, O, can, size, score):
    """第二篇，改用論文的日子。固定名單：這 19 個月之內，每次換股的時候都可以選的公司，與論文的做法相似。"""
    at = after_friday(b.days, *MONTHS); g, same = moves(O, at), can & can[at - 1].all(0); r = {n: table(b, O, c, size, score, at, MANY, False, score, (EVEN,)) for n, c in (("當時的成分股", can), ("固定名單", same))}
    for n, c in (("當時的成分股", can), ("固定名單", same)):
        r[f"隨便買，{n}"] = spread(chance(c, g, at), {k: v["each"] for k, v in r[n].items()} | {"論文的 +2.18%": .0218})
    return r | dict(月數=len(at) - 1, 固定名單公司數=int(same[at[0] - 1].sum()), 日子=[str(b.days[x - 1]) for x in at])


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["daily", "monthly", "friday"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
    r = {a.stage: dict(daily=first, monthly=second, friday=friday)[a.stage](*world(a.data, a.out))}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
