"""由已調整的股價，反推當日的真實股價。

免費股價數據通常已按之後的拆股、合股及分拆業務調整，所以計不到當時的市值。
真實收市價必定是整數美仙。只要找到一個倍數，令一段時間內每日的「調整後股價 × 倍數」都是整數美仙，那就是調整倍數。
由最後一日向前逐段尋找，倍數改變的日子就是拆股、合股或分拆業務。

用法：python win_rawprice.py --data win_data 的輸出 --out 資料夾 [--only AAPL,GE]
"""
import argparse, json, os, time
from concurrent.futures import ProcessPoolExecutor
import numba as nb, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); START = "2009-06-01"
USUAL = [2, 3, 1.5, 4, 5, 6, 7, 8, 10, 15, 20, 25, 50, 1.25, 1.2, 1.1, 1.05, .5, 1 / 3, .25, .2, 1 / 6, 1 / 7, .125, .1, 1 / 12, 1 / 15, .05, 1 / 25, 1 / 30, .02]
PARTS = [60, 50, 40, 30, 25, 20, 15, 12, 10, 8, 7, 6, 5, 4, 3, 2]
PILOT = ("2016-10-03", "2018-10-02")                   # 美國試驗期：部分股票的最小價位是 5 美仙，所以這段時間「全部是 5 的倍數」不代表合股


@nb.njit(cache=True)
def search(v, low, step, count, tol):
    """逐個倍數試，找出令 v × 倍數 × 100 最接近整數的一個。"""
    best, arg = 1e9, 0.
    for k in range(count):
        a, s = low * np.exp(k * step), 0.
        for x in v:
            q = x * a * 100; e = abs(q - np.rint(q)); s += e if e < tol else 4 * e
            if s > best:
                break
        if s < best:
            best, arg = s, a
    return arg


def miss(v, a):
    """每日與最近的整數美仙相差多少；股價愈高，容許的誤差愈大。"""
    q = v * a * 100; return np.abs(q - np.rint(q)) / (1 + q * 2e-6)


def least(v, a, five):
    """倍數的兩倍、三倍也會令股價成為整數，所以要取最小的一個。"""
    while True:
        m = next((m for m in PARTS if (five or m % 5) and np.median(v) * a / m * 100 > 20 and np.mean(miss(v, a / m) < .04) > .97), None)
        if m is None:
            return a
        a /= m


def polish(v, a):
    for _ in range(3):
        q = v * a * 100; k = np.rint(q); g = np.abs(q - k) < .1
        if g.sum() < 8:
            break
        a = float((k[g] * v[g]).sum() / (v[g] ** 2).sum() / 100)
    return a


def solve(v, a0, five=True):
    """找出這段股價的倍數：先試與之後一段相同，再試常見拆股比例，最後逐個搜尋。"""
    v = np.unique(v[np.isfinite(v) & (v > 0)])
    if len(v) < 10:
        return None
    if np.mean(miss(v, a0) < .04) > .75:
        return least(v, a0, five)
    for q in USUAL:
        if np.median(v) * a0 * q < 9000 and np.mean(miss(v, a0 * q) < .04) > .93:
            return least(v, a0 * q, five)
    ref = np.median(v); w = v - ref; w = w[np.abs(w) > 1e-9]; w = w[np.argsort(-np.abs(w))][:40]; big = np.abs(w).max() * a0 * 100
    for low, high in ((.85, 1.18), (.6, 3.), (.15, .6), (3., 12.), (.02, .15), (12., 60.)):
        if ref * a0 * low > 9000:
            continue
        step = min(.08 / max(big * high, 1), 1e-3); a = search(w, a0 * low, step, min(int(np.log(high / low) / step), 1_200_000), .1); fine = .02 / max(ref * a * 100, 1)       # 先用股價差粗略找，再用股價細緻找
        a = polish(v, search(v[:60], a * np.exp(-3 * step), fine, int(6 * step / fine) + 2, .1))
        if np.mean(miss(v, a) < .05) > .9:
            return least(v, a, five)
    return None


def path(p, days, first):
    """p：調整後股價，到最後一個交易日為止。傳回每日倍數，以及每次改變的日期和比例。"""
    A, a, t, events, stop = np.full(len(p), np.nan), 1., len(p), [], time.time() + 6; pilot = [int(np.searchsorted(days, d)) for d in PILOT]
    while t > first and time.time() < stop:
        b = None
        for w in (45, 90, 22):
            s = max(first, t - w); b = solve(p[s:t], a, not (t > pilot[0] and s < pilot[1]))
            if b is not None:
                break
        if b is None:
            events.append((str(days[t - 1]), None)); break
        for w in (90, 200, 500):
            g = p[max(first, t - w):t]
            if np.mean(miss(g, b) < .25) > .9 and b != 1:
                b = polish(g, b)
        if abs(b / a - 1) < 3e-5:
            b = a
        elif t < len(p):
            events.append((str(days[t]), b / a))
        elif b != 1:
            events.append(("最後一段", b))
        a, x = b, p[first:t]; q = np.rint(x * a * 100); bad = (miss(x, a) > .08).astype(int); c = np.r_[0, bad.cumsum()]; k = np.arange(8, len(bad) + 1); hit = k[(c[k] - c[k - 8]) >= 6]; cut = hit.max() if len(hit) else 0
        while cut > 0 and not bad[cut - 1]:
            cut -= 1
        for m in PARTS:                                # 合股之前，股價會連續多日都是某個數的倍數
            odd = (q % m != 0).astype(int)
            if m % 5 == 0:
                odd[max(pilot[0] - first, 0):max(pilot[1] - first, 0)] = 1
            s = np.r_[0, odd.cumsum()]; k = np.arange(26, len(odd) + 1); z = k[(s[k] - s[k - 26]) == 0]
            if len(z) and z.max() > cut and len(np.unique(q[z.max() - 26:z.max()])) > 12:
                cut = z.max()
        A[first + cut:t] = a
        if first + cut >= t:
            events.append((str(days[t - 1]), None)); break
        t = first + cut
    return A, events


def _part(job):
    data, names = job; z = np.load(f"{data}/base.npz"); pos = {str(n): i for i, n in enumerate(z["names"])}; days, last, PX = z["days"], z["last"], z["PX"].astype(float); first = int(np.searchsorted(days, START)); out = []
    for n in names:
        i = pos[n]; A, events = path(PX[:last[i] + 1, i], days, first); out.append((i, n, A, events))
    return out


def run(data, out, names, workers=3):
    z = np.load(f"{data}/base.npz"); M = np.full((len(z["days"]), len(z["names"])), np.nan); events = {}
    with ProcessPoolExecutor(workers) as pool:
        for part in pool.map(_part, [(data, names[k::workers]) for k in range(workers)]):
            for i, n, A, e in part:
                M[:len(A), i] = A; events[n] = e
    np.save(f"{out}/multiple.npy", M); json.dump(events, open(f"{out}/events.json", "w"), ensure_ascii=False); return M, events


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--only"); a = ap.parse_args()
    names = a.only.split(",") if a.only else [x.split("=")[0] for x in open(f"{HERE}/filings_companies.txt", encoding="utf-8")]
    M, e = run(a.data, a.out, names); print(f"{len(e)} 隻，{sum(any(r is None for _, r in v) for v in e.values())} 隻有部分日子計不到")
    if a.only:
        print(e)
