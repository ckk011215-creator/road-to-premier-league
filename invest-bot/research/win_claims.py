"""第一百三十一輪：網上最多人用的 AI 交易程式，論文的成績有多大說服力。只作描述，沒有合格標準。規則在計算之前寫在 WIN_RATE.md。
用法：python win_claims.py --data 資料夾
AI 的回報抄自論文的表格（見 PAPERS）；股價用本研究的數據。資料夾由 win_data.py 產生。結果寫入 results/win_rate_claims.json，只有統計數字。"""
import argparse, json, os, warnings
import numpy as np, pandas as pd
import win_data as D

HERE = os.path.dirname(os.path.abspath(__file__)); TIMES, TRIES = 20000, (1, 3, 10)                                                  # TIMES：每隻股票模擬多少個擲銀仔程式；TRIES：試多少個版本，再公布最好的一個
# items：{股票: (AI 的回報, 論文列出的買入持有)}，百分比。kind：log 是每日對數回報相加；year 是期內回報按 252 日放大；plain 是期內回報。FinCon 另有 NIO，本研究沒有它的股價
PAPERS = {
    "FinMem": dict(paper="arXiv 2311.13743 表 2", first="2022-10-06", last="2023-04-10", kind="log", total=5, items=dict(TSLA=(61.7758, -18.6312), NFLX=(36.4485, 35.5111), AMZN=(4.8850, -10.7739), MSFT=(23.2613, 14.6949), COIN=(34.9832, -30.0071))),
    "FinAgent": dict(paper="arXiv 2402.18485 表 4", first="2023-06-01", last="2024-01-01", kind="year", total=5, items=dict(AAPL=(31.9, 13.0), AMZN=(65.1, 42.33), GOOGL=(56.15, 22.47), MSFT=(44.74, 22.49), TSLA=(92.27, 37.4))),
    "FinCon": dict(paper="arXiv 2407.06567 表 2", first="2022-10-05", last="2023-06-10", kind="log", total=8, items=dict(TSLA=(82.871, 6.425), AMZN=(24.848, 2.030), MSFT=(31.625, 27.856), AAPL=(27.352, 22.315), GOOG=(25.077, 22.420), NFLX=(69.239, 57.338), COIN=(57.045, -21.756))),
    "TradingAgents": dict(paper="arXiv 2412.20138 表 1", first="2024-01-01", last="2024-03-29", kind="plain", total=3, items=dict(AAPL=(26.62, -5.23), GOOGL=(24.36, 7.78), AMZN=(23.21, 17.1))),
}


def plain(x, kind, days):
    """論文的數字變成一般的升幅。days：交易日數。"""
    x = x / 100; return float(np.expm1(x) if kind == "log" else x * days / 252 if kind == "year" else x)


def sides(rng, days, keep, short):
    """擲銀仔程式：每日收市後，有 1/keep 的機會重新擲一次，決定下一日做多，還是沽空（short 是 True）或離場。"""
    new = np.where(rng.random((TIMES, days)) < .5, 1, -1 if short else 0); again = rng.random((TIMES, days)) < 1 / keep; again[:, 0] = True; at = np.maximum.accumulate(np.where(again, np.arange(days), 0), 1); return np.take_along_axis(new, at, 1)


def coin(r, own, claim, rng, keep=1, short=True):
    """擲銀仔程式贏過買入持有的機會，以及達到論文成績的機會。r：每日回報。"""
    x = np.log1p(sides(rng, len(r), keep, short) * r).sum(1); return dict(beat=float((x > np.log1p(own)).mean()), reach=float((x >= np.log1p(claim)).mean()), middle=float(np.expm1(np.median(x))))


def best(p, k):
    """試 k 個版本，最好的一個贏過的機會。"""
    return 1 - (1 - p) ** k


def right(r, claim, rng, times=4000):
    """每日要估中升跌的比例有多高，結果的中位數才達到論文成績。估升就做多，估跌就沽空。"""
    a = np.abs(r); u = rng.random((times, len(r))); got = lambda p: np.median(np.where(u < p, np.log1p(a), np.log1p(-a)).sum(1)); low, high = 0., 1.
    if got(1.) < np.log1p(claim):
        return None
    for _ in range(30):
        mid = (low + high) / 2; low, high = (mid, high) if got(mid) < np.log1p(claim) else (low, mid)
    return float(high)


def test(b, p, q):
    """一篇論文。b：win_data 的市況。由第一個交易日收市起計，直至最後一個交易日收市。"""
    k = np.flatnonzero((b.days >= p["first"]) & (b.days <= p["last"])); a, z = k[0], k[-1]; at = {str(n): i for i, n in enumerate(b.names)}; AC = b.AC.astype(float); every = np.where(b.full[a], AC[z] / AC[a] - 1, np.nan); every = every[np.isfinite(every)]
    turn = np.nan_to_num(b.DV[a - 60:a].astype(float)).mean(0) * b.full[a - 1]; place = lambda x: float((every < x).mean()); r = dict(days=[str(b.days[a]), str(b.days[z])], count=int(z - a + 1), stocks=p["total"], market=float(AC[z, b.spy] / AC[a, b.spy] - 1), equal=float(every.mean()), items={})
    for j, (n, (claim, own)) in enumerate(p["items"].items()):
        i = at[n]; x = AC[a + 1:z + 1, i] / AC[a:z, i] - 1; real, said = float(AC[z, i] / AC[a, i] - 1), plain(claim, p["kind"], len(k)); rng = np.random.default_rng([25, q, j]); c = {"每日擲一次": coin(x, real, said, rng), "平均五日擲一次": coin(x, real, said, rng, 5), "每日擲一次，只做多或離場": coin(x, real, said, rng, 1, False)}
        r["items"][n] = dict(claim=said, own_paper=plain(own, p["kind"], len(k)), own=real, place=place(real), claim_place=place(said), turnover_rank=int((turn > turn[i]).sum()) + 1, right=right(x, said, rng), up=float((x > 0).mean()), move=float(np.abs(x).mean()), coin={m: v | {f"best_{t}": best(v["beat"], t) for t in TRIES} for m, v in c.items()})
    v = r["items"].values(); r["all"] = {f"試 {t} 個版本": float(np.prod([x["coin"]["每日擲一次"][f"best_{t}"] for x in v])) for t in TRIES}; r["mean"] = dict(claim=float(np.mean([x["claim"] for x in v])), own=float(np.mean([x["own"] for x in v]))); r["mean"]["own_place"] = place(r["mean"]["own"]); return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); a = ap.parse_args(); b = D.load(a.data); r = {n: dict(paper=p["paper"]) | test(b, p, q) for q, (n, p) in enumerate(PAPERS.items())}
    json.dump(r, open(f"{HERE}/results/win_rate_claims.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
