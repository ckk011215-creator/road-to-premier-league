"""測試公司財報及沽空量能否幫助選股。規則、方向及判斷標準見 WIN_RATE.md「公司財報及沽空量測試」，在計算之前已經寫下。

用法：python win_filings_test.py --data win_data 的輸出 --out win_filings 的輸出 --part-of main,short,old,more,ai [--price-ai 只用股價的預測 --filings-ai 加入財報的預測]
      main 財報及沽空逐項測試；short 沽空結果的事後分析；old 沽空舊數據驗證；more 短倉及快將公布業績；ai 加入財報的 AI。可以分開同時執行。
      python win_filings_test.py --data 同上 --out 同上 --train 資料夾 [--part 0/2]          訓練「股價加財報」的 AI，每年一次，2016 至 2026
"""
import argparse, fcntl, gzip, json, os, time, warnings
import numpy as np, pandas as pd
import win_exam as X, win_model as M, win_rate as R
from win_filings import FEATURES, NAMES, START, announced, companies, num
from win_news import newey

HERE = os.path.dirname(os.path.abspath(__file__)); LAST = 2026
MAIN = {"2011 至 2020": ("2011-01-01", "2021-01-01"), "2021 至 2026": ("2021-01-01", "2027-01-01"), "全期": ("2011-01-01", "2027-01-01")}
SHORT = {"2018-08 至 2020": ("2018-08-01", "2021-01-01"), "2021 至 2026": ("2021-01-01", "2027-01-01"), "全期": ("2018-08-01", "2027-01-01")}
INTEREST = {"2021-07 至 2023": ("2021-07-01", "2024-01-01"), "2024 至 2026": ("2024-01-01", "2027-01-01"), "全期": ("2021-07-01", "2027-01-01")}
OLD = {"2009-09 至 2018-07": ("2009-09-01", "2018-08-01")}
AI = {"2016 至 2020": ("2016-01-01", "2021-01-01"), "2021 至 2026": ("2021-01-01", "2027-01-01")}


class Panel:
    def __init__(self, data, out):
        b, r = np.load(f"{data}/base.npz"), np.load(f"{data}/rows.npz"); self.data, self.out, self.days, self.names = data, out, b["days"], b["names"]; self.t, self.i, self.full, self.T = r["t"], r["i"], r["full"], len(b["days"]); self.first = int(np.searchsorted(self.days, START)); self.k = self.t >= self.first
        self.y = {h: np.load(f"{data}/y{h}.npy").astype(float) for h in (5, 10, 20)}; self.year = np.array([int(d[:4]) for d in self.days])

    def flat(self, A):
        v = np.full(len(self.t), np.nan); v[self.k] = A[self.t[self.k] - self.first, self.i[self.k]]; return v

    def rank(self, v, by=None):
        return pd.Series(np.where(self.full, v, np.nan)).groupby([self.t] + ([] if by is None else [by])).rank(pct=True).to_numpy()

    def item(self, n):
        return np.load(f"{self.data}/r_{n}.npy").astype(float)

    def gap(self, v, h=20, low=.8, high=1., win=False):
        """每日：排在 low 至 high 之間的一組，減去當日全部有資料的成分股。"""
        y = self.y[h]; ok = self.full & np.isfinite(v) & np.isfinite(y) & (self.t < self.T - h - 2); t, y = self.t[ok], y[ok]; q = pd.Series(v[ok]).groupby(t).rank(pct=True).to_numpy(); p = (q > low) & (q <= high); y = (y > 0).astype(float) if win else y
        s = lambda m: np.bincount(t[m], y[m], self.T); n, c = np.bincount(t, minlength=self.T), np.bincount(t[p], minlength=self.T); return np.where((c > 4) & (n > 50), s(p) / np.maximum(c, 1) - s(np.ones(len(t), bool)) / np.maximum(n, 1), np.nan)

    def spans(self, v, spans, h=20):
        d, w, r = self.gap(v, h), self.gap(v, h, win=True), {}
        for n, (a, b) in spans.items():
            k = (self.days >= a) & (self.days < b); m, tv = newey(d[k], h); r[n] = dict(extra=float(m), t=float(tv), win=float(np.nanmean(w[k])), days=int(np.isfinite(d[k]).sum()))
        return r


def upcoming(p):
    """預計之後第 2 至第 20 個交易日會公布業績的股票：用去年同一季的公布日加 52 星期。已經提早公布的不計。"""
    dates = np.array([num(str(d)) for d in p.days]); A = np.zeros((p.T, len(p.names)), bool); at = {str(n): i for i, n in enumerate(p.names)}
    for n, ids in companies().items():
        real = announced(ids, p.out, dates)
        for k in real:
            e = int(np.searchsorted(dates, dates[k] + 364)); e = e if e < p.T else k + 252; a, b = max(e - 20, 0), min(e - 1, p.T); A[a:b, at[n]] = True
            for q in real:
                if e - 30 <= q < b:                                                                     # 真正公布之後（當日收市已知）就不再算
                    A[max(a, q):b, at[n]] = False
    return A


def group(p, A, spans, h=20):
    """每日：A 之中的股票，減去當日全部成分股平均。只計人數為 5 隻至一半成分股的日子。"""
    y = p.y[h]; ok = p.full & np.isfinite(y) & (p.t < p.T - h - 2); t, m = p.t[ok], A[p.t[ok], p.i[ok]]; out = {}
    for name, v in (("extra", y[ok]), ("win", (y[ok] > 0).astype(float))):
        s = lambda k: np.bincount(t[k], v[k], p.T); n, c = np.bincount(t, minlength=p.T), np.bincount(t[m], minlength=p.T); out[name] = np.where((c > 4) & (c <= n / 2), s(m) / np.maximum(c, 1) - s(np.ones(len(t), bool)) / np.maximum(n, 1), np.nan)
    r = {}
    for n, (a, b) in spans.items():
        k = (p.days >= a) & (p.days < b); mean, tv = newey(out["extra"][k], h); r[n] = dict(extra=float(mean), t=float(tv), win=float(np.nanmean(out["win"][k])), days=int(np.isfinite(out["extra"][k]).sum()))
    return r


def verdict(r):
    a, b, c = r.values(); both = a["extra"] > 0 and b["extra"] > 0; return "有證據" if both and c["t"] > 3 else "有跡象，未夠證據" if both and c["t"] > 2 else "未證明有用"


def ratio(S, n, need):
    """過去 n 日：沽空成交量佔總成交量的比例。"""
    f = lambda a: pd.DataFrame(a).rolling(n, min_periods=need).sum().to_numpy(); return f(S[0]) / f(np.where(np.isfinite(S[0]), S[1], np.nan))


def shorting(p, a, b):
    """兩個沽空訊號（愈高愈好）。只用 a 至 b 之間的沽空數據，令新舊兩段完全分開。"""
    d = p.days[p.first:]; S = np.load(f"{p.out}/short.npy")[:, p.first:]; S = np.where(((d >= a) & (d < b))[None, :, None], S, np.nan); g = (p.days[p.t] >= a) & (p.days[p.t] < b)
    return {n: np.where(g, -p.flat(x), np.nan) for n, x in (("沽空比例（20 日）", ratio(S, 20, 15)), ("沽空比例突然增加", ratio(S, 5, 4) - ratio(S, 60, 45)))}


def signals(p):
    """15 項財報資料（已按方向調整，愈高愈好）、四組平均名次、綜合分。"""
    F = np.load(f"{p.out}/filings.npy"); Z = {n: p.flat(F[j]) * FEATURES[n][1] for j, n in enumerate(NAMES)}
    G = {g: np.nanmean(np.stack([p.rank(Z[n]) for n in NAMES if FEATURES[n][0] == g]), 0) for g in dict.fromkeys(g for g, _ in FEATURES.values())}; V = np.stack(list(G.values())); return Z, G, np.where(np.isfinite(V).sum(0) >= 3, np.nanmean(V, 0), np.nan)


def three(p, s):
    """看過結果之後才選的組合：沽空比例低、淨派發率高、淨對外融資低，三項名次平均；必須有沽空比例。"""
    F, h = np.load(f"{p.out}/filings.npy", mmap_mode="r"), p.rank(s); return np.where(np.isfinite(h), np.nanmean(np.stack([h] + [p.rank(p.flat(F[NAMES.index(n)]) * FEATURES[n][1]) for n in ("淨對外融資", "淨派發率")]), 0), np.nan)


WAYS = {"2 隻，IBKR 收費": dict(k=2), "5 隻，免佣券商": dict(k=5, pct=R.FREE, capital=0.), "10 隻，免佣券商": dict(k=10, pct=R.FREE, capital=0.)}


def small(p, V, spans, pools=("較平穩的一半",), ways=("2 隻，IBKR 收費",)):
    """小額做法：每次買分數最高的幾隻，持有 20 日，扣除收費；對照是在同一批公司之中隨便抽 20 次。"""
    d = X.Desk(p.data, None, LAST, {n: (int(a[:4]), int(b[:4]) - (b[5:] == "01-01")) for n, (a, b) in spans.items()}); r = {}
    for pool in pools:
        g = (d.calm <= (.5 if pool == "較平穩的一半" else 1)) & np.isfinite(next(iter(V.values())))
        for way in ways:
            x = [d.test(np.where(g, np.random.default_rng(s).random(len(g)), np.nan), **WAYS[way]) for s in range(20)]; r[f"{pool}，{way}"] = {n: d.test(np.where(g, v, np.nan), **WAYS[way]) for n, v in V.items()} | {"隨便抽": {n: {m: float(np.mean([q[n][m] for q in x])) for m in x[0][n]} for n in x[0]}}
    return r


def industry(p):
    ids, kind = companies(), np.zeros(len(p.names), int)
    for i, n in enumerate(p.names):
        if str(n) in ids:
            kind[i] = int(json.load(gzip.open(f"{p.out}/lists/{ids[str(n)][-1][0]}.json.gz")).get("sic") or 0) // 100
    return np.select([(kind >= 60) & (kind <= 64), (kind == 65) | (kind == 67), kind == 49, kind == 28, np.isin(kind, (73, 35, 36, 38)), np.isin(kind, (13, 29)), (kind >= 50) & (kind <= 59), (kind >= 20) & (kind <= 27)], range(1, 9), 0)


def explain(p, v, spans):
    """解釋沽空結果：分五等分、逐年、不同持有日數、控制其他因素、同行業比較。"""
    cut = lambda d, a, b: d[(p.days >= a) & (p.days < b)]; whole = list(spans.values())[-1]; e = dict(fifths={n: [float(np.nanmean(cut(p.gap(v, 20, 1 - (k + 1) / 5, 1 - k / 5), a, b))) for k in range(5)] for n, (a, b) in spans.items()}); d = p.gap(v); e["years"] = {str(y): float(np.nanmean(d[p.year == y])) for y in range(int(whole[0][:4]), int(whole[1][:4]) + 1) if np.isfinite(d[p.year == y]).any()}
    e["holds"] = {str(h): dict(zip(("extra", "t"), map(float, newey(cut(p.gap(v, h), *whole), h)))) for h in (5, 10, 20)}
    Q = np.column_stack([p.rank(v), *[p.item(n) for n in ("size", "vol60", "beta", "mom12_1", "mom60")]]); Q[:, 1:] = np.where(np.isfinite(Q[:, 1:]), Q[:, 1:], .5); y = p.y[20]; out = np.full((p.T, 6), np.nan)
    for k in range(int(np.searchsorted(p.days, whole[0])), min(int(np.searchsorted(p.days, whole[1])), p.T - 22)):
        m = np.arange(np.searchsorted(p.t, k), np.searchsorted(p.t, k + 1)); m = m[p.full[m] & np.isfinite(y[m]) & np.isfinite(Q[m]).all(1)]
        if len(m) > 100:
            out[k] = np.linalg.lstsq(np.column_stack([np.ones(len(m)), Q[m]]), y[m], rcond=None)[0][1:]
    e["controlled"] = dict(zip(("extra", "t"), map(float, newey(cut(out[:, 0], *whole), 20)))); e["same_industry"] = p.spans(p.rank(v, industry(p)[p.i]), spans); return e


def train(p, out, part):
    """每年重新訓練一次；除了多了 15 項財報資料，其他設定與 AI 穩守版完全相同。"""
    tb, F = M.Table(p.data), np.load(f"{p.out}/filings.npy"); tb.X += [p.rank(p.flat(a)).astype(np.float32) for a in F]; os.makedirs(out, exist_ok=True); a, b = map(int, part.split("/"))
    for n in X.SETS["名次目標（9 個模型）"][a::b]:
        t0 = time.time(); np.save(f"{out}/{n}.npy", M.walk(tb, n, 2016, LAST)); print(n, round(time.time() - t0), "秒", flush=True)


def compare(p, price, filings):
    tb = M.Table(p.data); r = {}; y = p.y[20]; day = {}
    for n, f in (("只用股價資料", price), ("股價加財報資料", filings)):
        v = M.vote(tb, [np.load(f"{f}/{m}.npy") for m in X.SETS["名次目標（9 個模型）"]]); v[p.year[p.t] < 2016] = np.nan; g = np.isfinite(v) & np.isfinite(y) & p.full; q = pd.DataFrame(dict(t=p.t[g], a=v[g], b=y[g])); u = q.groupby("t").rank(); u -= u.groupby(q.t).transform("mean"); s = lambda x: x.groupby(q.t).sum(); w = s(u.a * u.b) / np.sqrt(s(u.a ** 2) * s(u.b ** 2)); x = np.full(p.T, np.nan); x[w.index] = w; day[n] = x
        r[n] = dict(link={k: dict(zip(("mean", "t"), map(float, newey(x[(p.days >= a) & (p.days < b)], 20)))) for k, (a, b) in AI.items()}, small=small(p, {n: v}, AI))
    d = day["股價加財報資料"] - day["只用股價資料"]; r["名次相關的分別"] = {k: dict(zip(("mean", "t"), map(float, newey(d[(p.days >= a) & (p.days < b)], 20)))) for k, (a, b) in AI.items()}; return r


def merge(new):
    """寫入結果檔；分開同時執行時，只更新自己計算的部分。"""
    path = f"{HERE}/results/win_rate_filings.json"
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); old = f.read(); f.seek(0); f.truncate(); json.dump((json.loads(old) if old else {}) | new, f, ensure_ascii=False, indent=1)


def show(title, r):
    for way, x in r.items():
        for n, u in x.items():
            print(f"{title}{way}｜{n}：" + "；".join(f"{k} 扣費後勝率 {100 * q['net_win']:.1f}%，每宗 {100 * q['net']:+.2f}%，{q['trades']:.0f} 宗" for k, q in u.items()))


def line(n, r, end=""):
    print(f"{n:14s}", " | ".join(f"{k} {100 * x['extra']:+.2f}% (t {x['t']:.2f}) 勝率 {100 * x['win']:+.1f}" for k, x in r.items()), end)


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--part-of", default="main,short,old"); ap.add_argument("--train"); ap.add_argument("--part", default="0/1"); ap.add_argument("--price-ai"); ap.add_argument("--filings-ai"); a = ap.parse_args(); p = Panel(a.data, a.out); parts = a.part_of.split(",")
    if a.train:
        train(p, a.train, a.part); raise SystemExit
    if "main" in parts:
        Z, G, score = signals(p); S = shorting(p, *SHORT["全期"]); r = dict(score=p.spans(score, MAIN), groups={n: p.spans(v, MAIN) for n, v in G.items()}, single={n: p.spans(v, MAIN) for n, v in Z.items()} | {n: p.spans(v, SHORT) for n, v in S.items()}); r["verdict"] = {n: verdict(x) for n, x in ({"財報綜合分": r["score"]} | r["single"]).items()}
        [line(n, x, r["verdict"][n]) for n, x in ({"財報綜合分": r["score"]} | r["single"]).items()]; r["small"] = small(p, {"財報綜合分": score}, {k: MAIN[k] for k in list(MAIN)[:2]}); show("", r["small"]); merge(r)
    for part, spans in (("short", SHORT), ("old", OLD)):
        if part in parts:
            S = shorting(p, *(SHORT["全期"] if part == "short" else ("2009-08-03", OLD["2009-09 至 2018-07"][1]))); v = S["沽空比例（20 日）"]; c = three(p, v); few = {k: spans[k] for k in list(spans)[:2]}; r = dict(single={n: p.spans(x, spans) for n, x in S.items()}, combo=p.spans(c, spans | ({"2011-01 至 2018-07": ("2011-01-01", "2018-08-01")} if part == "old" else {})), **explain(p, v, spans), small=small(p, {"沽空比例低": v, "三項組合": c}, few, ("較平穩的一半", "全部成分股"), WAYS))
            [line(n, x) for n, x in (r["single"] | {"三項組合": r["combo"], "同行業比較": r["same_industry"]}).items()]; show("", r["small"]); print({k: r[k] for k in ("fifths", "years", "holds", "controlled")}); merge({part: r})
    if "more" in parts:
        I = np.load(f"{p.out}/interest.npy")[:, p.first:]; V = {"短倉佔公司股數": -p.flat(I[0]), "短倉相當於多少日成交量": -p.flat(I[1])}; r = dict(single={n: p.spans(v, INTEREST) for n, v in V.items()}, small=small(p, V, {k: INTEREST[k] for k in list(INTEREST)[:2]}, ("較平穩的一半", "全部成分股"), WAYS)); r["fifths"] = {n: [float(np.nanmean(p.gap(v, 20, 1 - (k + 1) / 5, 1 - k / 5)[p.days >= "2021-07-01"])) for k in range(5)] for n, v in V.items()}; A = upcoming(p); r["single"]["快將公布業績"] = group(p, A, MAIN)
        [line(n, x, verdict(x)) for n, x in r["single"].items()]; show("", r["small"]); print(r["fifths"]); merge({"more": r})
    if "ai" in parts:
        r = compare(p, a.price_ai, a.filings_ai); [(print(n, x["link"]), show(n, x["small"])) for n, x in r.items() if "link" in x]; print("名次相關的分別", r["名次相關的分別"]); merge({"ai": r})
