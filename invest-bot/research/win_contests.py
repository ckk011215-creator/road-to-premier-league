"""三個公開的 AI 買賣股票測試，與同一段時間的標普 500 指數及同一批股票比較。只作描述。
AI 的回報由論文的表格抄錄（百分比），次序與論文相同；大市及股票的回報由本研究的股價計算。
  StockBench（arXiv 2510.02209，表 2）：歷史數據回放，20 隻道指股票，論文的對照是平均買入持有。
  LiveTradeBench（arXiv 2511.03628，表 2）：實時測試，15 隻美國大公司，論文沒有列出對照，並註明沒有計算買賣成本。
  AI-Trader（arXiv 2512.10971，表 1）：實時測試，納指 100 股票，對照是納指 100 指數基金。
用法：python win_contests.py --data 資料夾      資料夾由 win_data.py 產生。結果寫入 results/win_rate_contests.json"""
import argparse, json, os
import numpy as np
import win_data as D

HERE = os.path.dirname(os.path.abspath(__file__)); FIFTEEN = "AAPL MSFT NVDA META JPM V XOM CAT TSLA PG KO AMZN WMT JNJ UNH".split()
CONTESTS = {
    "StockBench": dict(first="2025-03-03", last="2025-06-30", paper=.4, returns=(1.9, 2.4, 2.3, 2.5, 1.9, 2.1, 2.2, 1.1, .3, .2, .2, -.9, -2.8)),
    "LiveTradeBench": dict(first="2025-08-18", last="2025-10-24", same=FIFTEEN, returns=(3.63, 2.45, 3.93, 3.73, 3.22, 4.30, 5.15, 3.52, 1.78, 2.72, 4.65, 4.46, 3.55, 6.25, 5.31, 6.04, 2.10, 1.95, 3.07, 2.46, 2.10)),
    "AI-Trader": dict(first="2025-10-01", last="2025-11-07", paper=1.87, returns=(8.39, 9.56, 3.11, 1.56, .39, -.06)),
}


def grown(A, i, j, c):
    return A[j, c] / A[i, c] - 1


def compare(b, c, times=20000, seed=0):
    """由首日收市起，以及由前一日收市起，兩種都計，因為論文沒有寫明首日用甚麼價錢買入。"""
    days, names, A, r = b.days.astype(str), [str(x) for x in b.names], b.AC.astype(float), np.array(c["returns"]) / 100; i, j = (int(np.searchsorted(days, c[k])) for k in ("first", "last")); assert days[i] == c["first"] and days[j] == c["last"]; out = dict(models=len(r), mean=float(r.mean()), best=float(r.max()), worst=float(r.min()))
    if "paper" in c:
        out["paper"] = c["paper"] / 100; out["beat_paper"] = int((r > out["paper"]).sum())
    for n, t in (("由首日收市起", i), ("由前一日收市起", i - 1)):
        m = float(grown(A, t, j, b.spy)); k = np.flatnonzero(b.member[t] & np.isfinite(A[t]) & np.isfinite(A[j])); g = grown(A, t, j, k); q = np.random.default_rng(seed); x = np.array([q.choice(g, 10, replace=False).mean() for _ in range(times)]); out[n] = dict(index=m, beat_index=int((r > m).sum()), members=float(g.mean()), random_low=float(np.quantile(x, .05)), random_high=float(np.quantile(x, .95)), best_above=float((x < r.max()).mean()))
        if "same" in c:
            s = float(grown(A, t, j, [names.index(z) for z in c["same"]]).mean()); out[n] |= dict(same=s, beat_same=int((r > s).sum()))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); b = D.load(ap.parse_args().data); r = {n: compare(b, c) for n, c in CONTESTS.items()}; json.dump(r, open(f"{HERE}/results/win_rate_contests.json", "w"), ensure_ascii=False, indent=1)
    for n, x in r.items():
        print("==", n); [print("  ", k, v) for k, v in x.items()]
