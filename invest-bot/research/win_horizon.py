"""第一百四十三輪（只作描述）：持有多久才有把握賺錢、高過指數；以及要多少年才證明得到模型有真本領。規則在計算之前寫在 WIN_RATE.md。
用法：python win_horizon.py index --daily 每日指數檔案 --monthly 每月長期檔案
      python win_horizon.py play  --data 資料夾 --out 資料夾 --span all、new 或 long       all、new：沽空比例最低；long：1996-07 起，隨便買
      python win_horizon.py years
每日指數檔案是 CSV，要有 Date 及 SP500TR（連股息）；每月長期檔案要有 Date、SP500、Dividend 及 Consumer Price Index。資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。結果寫入 results/win_rate_horizon.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_core as C, win_map as M, win_order as X, win_proof as P, win_rate as R

HERE = os.path.dirname(os.path.abspath(__file__)); LENGTHS = {"1 日": 1, "1 星期": 5, "1 個月": 21, "3 個月": 63, "半年": 126, "1 年": 252, "3 年": 756, "5 年": 1260, "10 年": 2520}
MONTHS = {"1 個月": 1, "1 年": 12, "3 年": 36, "5 年": 60, "10 年": 120, "20 年": 240}; WAYS = {"十隻分開買，賺 3% 就賣（新賣法）": X.PICK, "十隻分開買，各持有 60 日": X.BASE, "十隻分開買，各持有 20 日": M.SHORT}; CORE = "大公司組合（第一百三十四輪）"
FROM = {"all": M.SPANS["old"][0], "new": M.SPANS["new"][0], "long": M.FRESH[0]}; EDGES, POWER = (.01, .02, .03, .05, .10), {"一半機會": 0., "八成機會": .8416}


def merge(r):
    p = f"{HERE}/results/win_rate_horizon.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def chance(v, m=None, lengths=LENGTHS, spare=252):
    """v：每日（或每月）總值。由每一日開始，持有一段時間：賺錢的機會、中間、最差 5%、最差一次；m：指數，最後一日與 v 相同，另計高過指數的機會。開始日不足 spare 個的長度略過。"""
    r = {}
    for n, d in lengths.items():
        if len(v) >= d + spare:
            x = v[d:] / v[:-d]; r[n] = dict(win=float((x > 1).mean()), middle=float(np.median(x) - 1), low=float(np.quantile(x, .05) - 1), worst=float(x.min() - 1))
            if m is not None:
                w = m[-len(v):]; r[n]["beat"] = float((x > w[d:] / w[:-d]).mean())
    return r


def monthly(path):
    """長期每月指數，連股息；real 再扣除通脹。欠缺的股息及物價沿用最後一次。"""
    d = pd.read_csv(path); p, y, c = (d[k].astype(float).ffill().to_numpy() for k in ("SP500", "Dividend", "Consumer Price Index")); v = np.cumprod(np.r_[1., (p[1:] + y[1:] / 12) / p[:-1]]); return d["Date"].to_numpy(str), v, v / c


def index(daily, month):
    d = pd.read_csv(daily, usecols=["Date", "SP500TR"]).dropna(); a, v, real = monthly(month); k = int(np.searchsorted(a, "1950-01-01")); go = lambda x: chance(x, lengths=MONTHS, spare=120)
    return {"每日": dict(first=str(d.Date.iloc[0]), last=str(d.Date.iloc[-1])) | chance(d.SP500TR.to_numpy(float)), "每月（1871 年起）": dict(first=str(a[0]), last=str(a[-1])) | go(v), "每月（1871 年起，扣除通脹）": go(real), "每月（1950 年起）": go(v[k:]), "每月（1950 年起，扣除通脹）": go(real[k:])}


def total(x):
    """逐個設定的中位數。"""
    return {n: {k: float(np.median([v[n][k] for v in x])) for k in x[0][n]} for n in x[0] if all(n in v for v in x)}


def play(data, out, span):
    pn = R.Panel(data, None); can, i0, m = B.fair(data)(pn), int(np.searchsorted(pn.days, FROM[span])), pn.AC[:, pn.spy].astype(float); own = span != "long"; scores, random = (M.scores(pn, out), None) if own else ([(None, True)] * 3, M.random(pn, 34)); res = {n: [] for n in WAYS}; far = {n: [] for n in WAYS}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for n, rule in WAYS.items():
            g, d, c = X.days(rule, h); v = X.account(pn, X.plan(pn, s, ok, i, g, d, c), i)[d // X.K * (X.K - 1) - 1:]; res[n].append(chance(v, m)); far[n].append(C.against(v, np.empty(0), m))
    if own:
        pn, a, m, V, s, can = P.load(data, out, "new" if span == "new" else "both"); f = C.biggest(V, can, s, *P.RULE[:2]); v = [C.hold(pn, f, a + j, P.RULE[2])[0] for j in C.begin(P.RULE[2])]; res[CORE] = [chance(x, m) for x in v]; far[CORE] = [C.against(x, np.empty(0), m) for x in v]
    return {n: total(x) | {"成績": {k: float(np.median([v[k] for v in far[n]])) for k in ("yearly", "market", "extra", "track")}} for n, x in res.items()}


def need(edge, track, power=0.):
    """每年真正多 edge、與指數相差的波動是 track：要多少年，t 值才有一半（power 是 0）或更大的機會達到 2。"""
    return float(((2 + power) * track / edge) ** 2)


def years(r):
    return {n: {"相差的波動": v["成績"]["track"]} | {k: {f"{e:.0%}": need(e, v["成績"]["track"], z) for e in EDGES} for k, z in POWER.items()} for n, v in r["play_all"].items()}


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["index", "play", "years"]); ap.add_argument("--daily"); ap.add_argument("--monthly"); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=list(FROM)); a = ap.parse_args()
    r = {"index": index(a.daily, a.monthly)} if a.stage == "index" else {f"play_{a.span}": play(a.data, a.out, a.span)} if a.stage == "play" else {"years": years(json.load(open(f"{HERE}/results/win_rate_horizon.json")))}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
