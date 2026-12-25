"""第一百五十一輪（只作描述）：最簡單的做法，只買美國市值最大的幾間公司，每年或每季換一次。做法及預期在計算之前寫在 WIN_RATE.md。
用法：python win_giant.py --data 資料夾 --out 資料夾
資料夾由 win_data.py、win_short.py 及 win_filings.py 產生。結果寫入 results/win_rate_giant.json，只有統計數字及代號。"""
import argparse, itertools, json, os, warnings
import numpy as np
import win_core as C, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); SIZES, STEPS, YEAR = (3, 5, 10, 20), {"每年換一次": 250, "每季換一次": 60, "買入之後不再換": 10 ** 6}, 250; EVEN, BIG = "平均分配", "按公司大小分配"; REST = "第 11 至 50 名，平均分配，每年換一次"


def even(V, can, n, skip=0):
    """傳回 f(t)：t 日收市後市值最大的 n 間（先略過最大的 skip 間），每間佔一樣多。"""
    def f(t):
        v = np.where(can[t] & np.isfinite(V[t]), V[t], -1.); i = np.argsort(-v, kind="stable")[skip:skip + n]; i = i[v[i] > 0]; return i, np.full(len(i), 1 / max(len(i), 1))
    return f


def look(pn, f, i0, step, m):
    """12 個開始日，平均分布在一年或一季之內；不再換的一種亦分布在一年之內。"""
    return C.middle([C.against(*C.hold(pn, f, i0 + j, step), m) for j in C.begin(min(step, YEAR))])


def every(pn, V, can, i0, m):
    r = {f"最大 {n} 間，{s}，{a}": look(pn, even(V, can, n) if s == EVEN else C.biggest(V, can, n=n, top=1.), i0, k, m) for n, s, (a, k) in itertools.product(SIZES, (EVEN, BIG), STEPS.items())}; return r | {REST: look(pn, even(V, can, 40, 10), i0, YEAR, m)}


def yearly(pn, V, can, m, first, n=10):
    """每年第一個交易日開市，平均買入前一日收市時市值最大的 n 間，持有到同年最後一日收市。未計收費。最後一年未完。"""
    y = pn.days.astype("datetime64[Y]").astype(int) + 1970; r = []
    for k in range(first, int(y[-1]) + 1):
        t = np.flatnonzero(y == k); a, b = t[0], t[-1]; i, _ = even(V, can, n)(a - 1); p = np.where(np.isnan(pn.AO[a, i]), pn.AC[a, i], pn.AO[a, i]); g = pn.AC[b, i] / p - 1; r.append(dict(year=k, big=float(np.nanmean(g)), market=float(m[b] / m[a - 1] - 1), names=[str(pn.names[j]) for j in i]))
    return r


def tell(data, out):
    r = {}
    for span in ("old", "new"):
        pn, i0, m = C.load(data, out, span); V = C.value(data, out, pn); can = pn.full & H.moving(pn.AC); r[span] = every(pn, V, can, i0, m)
    return r | dict(yearly=yearly(pn, V, can, m, 2011))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); r = tell(a.data, a.out); json.dump(r, open(f"{HERE}/results/win_rate_giant.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
