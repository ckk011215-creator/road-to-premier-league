"""第一百二十九輪（只作描述）：由任何一日開始，三個月、一年及三年之後，戶口可能變成多少，中途最低會跌到哪裏。規則在計算之前寫在 WIN_RATE.md。
用法：python win_range.py --data 資料夾 --out 資料夾 --span old、new 或 long
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_range.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np
import win_map as M, win_order as X, win_safe as S

HERE = os.path.dirname(os.path.abspath(__file__)); LENGTHS = {"三個月": 63, "一年": 252, "三年": 756}; STEP, MARKS = 5, (1, 5, 25, 50, 75, 95, 99)
FULL, HALF, SAFE, INDEX = "新賣法，全數投入", "新賣法，投入 50%", "最穩守的組合（投入 50%，標普 500 低於 200 日線就停止買入）", "標準普爾 500 指數（連股息）"


def merge(r):
    p = f"{HERE}/results/win_rate_range.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def windows(v, n, step=STEP):
    """每隔 step 日開始一次，n 個交易日之後變成開始時的幾倍，以及中途最低是幾倍。"""
    w = np.lib.stride_tricks.sliding_window_view(v, n + 1)[::step]; return w[:, -1] / w[:, 0], w.min(1) / w[:, 0]


def tell(parts):
    """全部設定、全部開始日合在一起。"""
    end, low = (np.concatenate(x) for x in zip(*parts)); return dict(end={str(a): float(np.quantile(end, a / 100)) for a in MARKS}, low={str(a): float(np.quantile(low, a / 100)) for a in MARKS}, worst=float(end.min()), lose=float((end < 1).mean()), lose_10=float((end < .9).mean()), lose_20=float((end < .8).mean()), dip_10=float((low < .9).mean()), dip_20=float((low < .8).mean()), count=int(len(end)))


def accounts(pn, scores, can, i0, m, random):
    """逐個設定的每日戶口總值，由買齊十隻起計；指數用同一段日子。"""
    high = ~S.under(pn)
    for h, s, ok, i in X.settings(scores, can, i0, random):
        g, d, c = X.days(X.PICK, h); a = d // X.K * (X.K - 1) - 1; deals = X.plan(pn, s, ok, i, g, d, c); r = {FULL: X.account(pn, deals, i), HALF: X.account(pn, deals, i, .5, pooled=True), SAFE: X.account(pn, X.plan(pn, s, ok, i, g, d, c, gate=high), i, .5, pooled=True)}; r = {n: v[a:] for n, v in r.items()}; yield r | {INDEX: m[-len(r[FULL]):]}


def run(data, out, span):
    pn, can, i0, m, scores, random = X.load(data, out, span, 20); own, r = random is None, {}; same = np.logical_and.reduce([ok for _, ok in scores]) if own else True
    for kind, x, fresh in ([("沽空比例最低", scores, None)] if own else []) + [("隨便買", [(None, same)] * len(scores), random or M.random(pn, 21))]:
        z = {}
        for y in accounts(pn, x, can, i0, m, fresh):
            for n, v in y.items():
                for k, d in LENGTHS.items():
                    z.setdefault(n, {}).setdefault(k, []).append(windows(v, d))
        r[kind] = {n: {k: tell(p) for k, p in v.items()} for n, v in z.items()}
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", required=True, choices=["old", "new", "long"]); a = ap.parse_args()
    r = {a.span: run(a.data, a.out, a.span)}; merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
