"""第一百四十五輪（只作描述）：隨便揀標普 500 成分股，持有一段時間，高過指數的機會有多大？要買多少隻才貼近指數？規則在計算之前寫在 WIN_RATE.md。
用法：python win_odds.py --data 資料夾
資料夾由 win_data.py 產生。結果寫入 results/win_rate_odds.json，只有統計數字。"""
import argparse, json, os, warnings
import numpy as np
import win_basket as B, win_map as M, win_rate as R

HERE = os.path.dirname(os.path.abspath(__file__)); LENGTHS = {"1 年": 252, "3 年": 756, "5 年": 1260, "10 年": 2520}; COUNTS, TRIES, STEP = (1, 2, 5, 10, 20, 50, 100), 400, 21                  # TRIES：每個開始日每種隻數隨機抽多少組
SPANS = {"1996-07 至 2026": (M.FRESH[0], None), "1996-07 至 2009-08": M.FRESH, "2009-09 至 2018-07": M.SPANS["old"], "2018-08 至 2026": M.SPANS["new"]}


def after(pn, t, d):
    """第 t 日收市時全部成分股，持有 d 日之後是多少倍（連股息，未扣收費）。中途除牌的，以最後收市價變成現金。"""
    i = np.flatnonzero(pn.full[t] & (pn.AC[t] > 0)); i = i[i != pn.spy]; return pn.AC[t + d, i] / pn.AC[t, i]


def one(x, w, rng):
    """x：每隻股票是多少倍；w：指數是多少倍。"""
    n, y = len(x), np.sort(x)[::-1]; pick = np.argsort(rng.random((TRIES, n)), 1); rest = lambda part: float(y[int(np.ceil(part * n)):].mean() - w)
    return dict(beat=float((x > w).mean()), win=float((x > 1).mean()), half=float((x < .5).mean()), middle=float(np.median(x) - 1), mean=float(x.mean() - 1), market=float(w - 1), without_5=rest(.05), without_10=rest(.1)) | {f"{k} 隻": float((x[pick[:, :k]].mean(1) > w).mean()) for k in COUNTS if k <= n} | {f"{k} 隻，賺錢": float((x[pick[:, :k]].mean(1) > 1).mean()) for k in COUNTS if k <= n}


def real(data):
    pn = R.Panel(data, None); B.whole(pn); m, r = pn.AC[:, pn.spy].astype(float), {}
    for s, (a, b) in SPANS.items():
        i, j = int(np.searchsorted(pn.days, a)), pn.T if b is None else int(np.searchsorted(pn.days, b, side="right")); r[s] = {}
        for n, d in LENGTHS.items():
            days = [t for t in range(i, j, STEP) if t + d < pn.T]
            if len(days) >= 24:
                x = [one(after(pn, t, d), m[t + d] / m[t], np.random.default_rng([145, d, t])) for t in days]; r[s][n] = {k: float(np.mean([v[k] for v in x])) for k in x[0]} | dict(starts=len(days), first=str(pn.days[days[0]]), last=str(pn.days[days[-1]]))
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); a = ap.parse_args(); r = real(a.data); json.dump(r, open(f"{HERE}/results/win_rate_odds.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
