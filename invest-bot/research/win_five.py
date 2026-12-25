"""第一百五十二輪（只作描述）：只買 3 隻或 5 隻，風險有多大？與 10 隻用同一把尺比較。做法、判斷及預期在計算之前寫在 WIN_RATE.md。
用法：python win_five.py real  --data 資料夾 --out 資料夾 --span old、new 或 long
      python win_five.py judge
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_five.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_core as C, win_map as M, win_match as A, win_order as X, win_range as G, win_rate as R, win_safe as S

HERE = os.path.dirname(os.path.abspath(__file__)); SIZES, RULES, CAPITAL = (3, 5, 10), {"新賣法": X.PICK, "各持有 60 日": X.BASE}, 160; SMALL, PIECE = "每單最少 0.35 美元，最多成交額 1%", "碎股，成交額 1%"; LOW, ANY = "沽空比例最低", "隨便買"
FEES = {"每邊 0.05%": .0005, "每邊 0.10%": .001, "每邊 0.20%": .002, SMALL: None, PIECE: .0105}; MAIN = "每邊 0.05%"; FULL, HALF, SAFE, INDEX = "全數投入", "投入 50%", "投入 50%，標普 500 低於 200 日線就停止買入", "標準普爾 500 指數（連股息）"


def merge(r):
    p = f"{HERE}/results/win_rate_five.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def side(fee, k):
    """每邊收費佔成交額的比例。每單最少 0.35 美元、最多成交額 1%：以 CAPITAL 英鎊分成 k 份計算，另加買賣差價等每邊 0.05%。"""
    return FEES[fee] if FEES[fee] else FEES[MAIN] + min(.35 / (CAPITAL * R.FX / k), .01)


def name(k, rule):
    return f"{k} 隻，{rule}"


def wins(pn, deals, c):
    """每宗已賣出的扣費後回報。"""
    return np.array([(1 - c) * X.money(pn, e, i, gone, p, c) / X.W.price(pn, t, i) - 1 for t, e, _, i, gone, p in deals if e < pn.T])


def accounts(pn, score, ok, i, h, high):
    """一個設定：逐種隻數、賣法、收費及投入比例，傳回（名稱, 收費, 投入, 每日總值, 每宗回報）。總值由買齊 k 隻那日起計。"""
    for k in SIZES:
        for r, rule in RULES.items():
            g, d, cap = X.days(rule, h); a = d // k * (k - 1) - 1
            for f in FEES:
                c = side(f, k); deals = X.plan(pn, score, ok, i, g, d, cap, k=k, side=c); yield name(k, r), f, FULL, X.account(pn, deals, i, 1., k, c)[a:], wins(pn, deals, c)
                if f == MAIN:
                    yield name(k, r), f, HALF, X.account(pn, deals, i, .5, k, c, pooled=True)[a:], wins(pn, deals, c); deals = X.plan(pn, score, ok, i, g, d, cap, k=k, side=c, gate=high); yield name(k, r), f, SAFE, X.account(pn, deals, i, .5, k, c, pooled=True)[a:], wins(pn, deals, c)


def by_year(days, v):
    """每個曆年的回報；開始及最後一年不足 200 個交易日就不計。days 與 v 同一段日子。"""
    y = np.array([int(str(d)[:4]) for d in days]); r = {}
    for k in np.unique(y):
        z = np.flatnonzero(y == k)
        if len(z) >= 200 and z[0] > 0:
            r[int(k)] = float(v[z[-1]] / v[z[0] - 1] - 1)
    return r


def run(pn, can, i0, m, scores, random):
    high = ~S.under(pn); marks, spans, years, index = {}, {}, {}, {}
    for h, s, ok, i in X.settings(scores, can, i0, random):
        for n, f, part, v, net in accounts(pn, s, ok, i, h, high):
            marks.setdefault((n, f, part), []).append(C.against(v, net, m))
            if f == MAIN:
                [spans.setdefault((n, part), {}).setdefault(k, []).append(G.windows(v, d)) for k, d in G.LENGTHS.items()]
                if part == FULL:
                    [years.setdefault(n, {}).setdefault(y, []).append(x) for y, x in by_year(pn.days[-len(v):], v).items()]
                    if n == name(10, "新賣法"):
                        [index.setdefault(k, []).append(G.windows(m[-len(v):], d)) for k, d in G.LENGTHS.items()]
    out = dict(marks={}, spans={INDEX: {k: G.tell(p) for k, p in index.items()}}, years={n: {y: float(np.median(x)) for y, x in v.items()} for n, v in years.items()} | {INDEX: by_year(pn.days[i0:], m[i0:])})
    for (n, f, part), x in marks.items():
        out["marks"].setdefault(n, {})[f if part == FULL else part] = A.total(x)
    for (n, part), v in spans.items():
        out["spans"].setdefault(n, {})[part] = {k: G.tell(p) for k, p in v.items()}
    return out


def real(data, out, span):
    pn, can, i0, m, scores, random = X.load(data, out, span, 38); own = random is None; same = np.logical_and.reduce([ok for _, ok in scores]) if own else True; r = {LOW: run(pn, can, i0, m, scores, None)} if own else {}
    return r | {ANY: run(pn, can, i0, m, [(None, same)] * 3, random or M.random(pn, 38))}


def judge(r):
    """預先寫下的判斷：新賣法、沽空比例最低、每邊 0.05%、全數投入，兩段時間都要符合。"""
    out = {}
    for k in SIZES[:2]:
        c = {}
        for s, t in (("old", "2009-09 至 2018-07"), ("new", "2018-08 至 2026")):
            x, y = (r[s][LOW]["marks"][name(q, "新賣法")][MAIN] for q in (k, 10)); u, v = (r[s][LOW]["spans"][name(q, "新賣法")][FULL]["一年"]["end"]["5"] for q in (k, 10)); c |= {f"{t}，每年回報高過 10 隻": bool(x["yearly"] > y["yearly"]), f"{t}，一年後最差 5% 不差過 10 隻多過 5 點": bool(u >= v - .05), f"{t}，最大跌幅不深過 10 隻多過 5 點": bool(x["drawdown"] >= y["drawdown"] - .05)}
        out[f"{k} 隻"] = dict(checks=c, result="較可取" if all(c.values()) else "沒有明顯較好")
    return out


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["real", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=["old", "new", "long"]); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_five.json")))} if a.stage == "judge" else {a.span: real(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
