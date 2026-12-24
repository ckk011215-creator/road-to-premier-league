"""短線勝率研究：「沽空比例低」的做法。用指數以外的公司再驗證、用更嚴格的方法核實、再模擬戶口。規則見 WIN_RATE.md。

沽空比例 = 過去 20 個交易日的場外沽空成交量 ÷ 場外總成交量（美國金融業監管局每日收市後免費公布）。
先執行 win_data.py 及 win_filings.py（shorts、build），再執行：
  python win_short.py outside --data win_data 的輸出 --out win_filings 的輸出      指數以外的公司，從未用過的數據，只執行一次
  python win_short.py outside --dry …                                             用已經看過的成分股試行程式，不碰指數以外的公司
  python win_short.py check   …                                                   成分股的事後核實：不重疊計算、逐年、不同隻數
  python win_short.py path    … --span old 或 new                                 模擬戶口，與隨便抽比較
  python win_short.py longer  … --span old 或 new                                 第三輪改進：持有更久、只在大市向好時買入
  python win_short.py everyday …                                                  第三輪的核實：每一個交易日都當作買入日
"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_data as D, win_rate as R
from win_news import newey

HERE = os.path.dirname(os.path.abspath(__file__)); HOLD, STILL = 20, .004     # 持有日數；過去 15 日每日波幅低於 0.4% 當作「幾乎不動」，多數是已公布被收購、等待完成的公司
LEAST = 100                                                                        # 計全市場平均時，最少要有多過這個數目的公司
FIRST, MIDDLE, LAST = "2009-09-01", "2018-08-01", "2027-01-01"; SPANS = {"2009-09 至 2018-07": (FIRST, MIDDLE), "2018-08 至 2026": (MIDDLE, LAST), "全期": (FIRST, LAST)}
LONGER = (10, 20, 40, 60); SPLIT = {"old": (FIRST, "2018-07-31"), "new": ("2018-08-30", LAST)}           # 新一段由 8 月底開始，因為新格式的沽空數據在 8 月 1 日才有，要先儲夠 20 日
WAYS = {"2 隻，IBKR 收費": (2, "ibkr"), "5 隻，免佣券商": (5, "free"), "10 隻，免佣券商": (10, "free")}


def total(a, n, need=1):
    return pd.DataFrame(a).rolling(n, min_periods=need).sum().to_numpy()


def ratio(S, n=20, need=15):
    """S：沽空量及總成交量兩個「日 × 公司」矩陣。過去 n 日最少要有 need 日數據。"""
    a, b = (total(x, n, need) for x in S); return np.where(b > 0, a / np.where(b > 0, b, 1), np.nan)


def unusual(full, short, n=250):
    """每日全部成分股的沽空比例平均，與自己過去 n 日比較：高於平常是正數，低於平常是負數。只用當日或之前的數據。"""
    x = np.where(full, short, np.nan); k = np.isfinite(x).sum(1); m = pd.Series(np.where(k > LEAST, np.nansum(x, 1) / np.maximum(k, 1), np.nan)); return ((m - m.rolling(n).mean()) / m.rolling(n).std()).to_numpy()


def moving(AC):
    """過去 15 日每日波幅不低於 0.4%。"""
    return pd.DataFrame(np.log(AC)).diff().rolling(15).std().to_numpy() >= STILL


def apart(x, h=HOLD):
    """t 值，只用完全不重疊的時段：由 h 個不同的日子開始，每 h 日取一個，再平均。"""
    r = [y.mean() / (y.std(ddof=1) / np.sqrt(len(y))) for y in (q[np.isfinite(q)] for q in (x[o::h] for o in range(h))) if len(y) > 2]; return float(np.mean(r))


def likely(x, block=60, times=4000):
    """整段抽樣（每段 60 日）：平均數的 95% 範圍，以及平均數不高於 0 的機會。"""
    x = x[np.isfinite(x)]; g = np.random.default_rng(0); s = g.integers(0, len(x) - block + 1, (times, len(x) // block)); c = np.concatenate([[0], np.cumsum(x)]); m = (c[s + block] - c[s]).sum(1) / (s.shape[1] * block); return dict(low=float(np.quantile(m, .025)), high=float(np.quantile(m, .975)), not_above=float((m <= 0).mean()))


def place(score, can):
    """當日在可以選的公司之中的名次（0 至 1，愈高愈好）。"""
    return pd.DataFrame(np.where(can, score, np.nan)).rank(axis=1, pct=True).to_numpy()


class Group:
    """一批公司：can 是每日可以選的格；y 是之後 20 日的回報（t+1 開市買，未扣費）；short 是沽空比例。"""
    def __init__(self, days, can, y, short, vol, moves, hold=HOLD):
        self.days = days; self.can = can & np.isfinite(y) & np.isfinite(short); self.can[len(days) - hold - 2:] = False; self.y, self.short, self.moves = y, short, moves; self.calm = place(vol, can) <= .5; self.rank = place(-short, self.can)

    def gap(self, low=.8, high=1., win=False, within=None):
        """每日：沽空比例最低的五分之一，減去當日整批公司的平均。"""
        y = (self.y > 0).astype(float) if win else self.y; can = self.can if within is None else self.can & within; q = self.rank if within is None else place(-self.short, can); m = can & (q > low) & (q <= high); n, c = can.sum(1), m.sum(1); s = lambda k: np.where(k, y, 0).sum(1)
        return np.where((c > 4) & (n > 25), s(m) / np.maximum(c, 1) - s(can) / np.maximum(n, 1), np.nan)

    def spans(self, spans=SPANS, **k):
        d, w, r = self.gap(**k), self.gap(win=True, **k), {}
        for n, (a, b) in spans.items():
            g = (self.days >= a) & (self.days < b); r[n] = dict(extra=float(np.nanmean(d[g])), t=apart(d[g]), t_overlap=newey(d[g], HOLD)[1], win=float(np.nanmean(w[g])), days=int(np.isfinite(d[g]).sum())) | likely(d[g])
        return r

    def pick(self, score, can, k):
        """每日分數最低的 k 隻。傳回（日, 公司）。"""
        s = np.where(can, score, np.inf); j = np.argpartition(s, k, axis=1)[:, :k]; ok = np.isfinite(np.take_along_axis(s, j, 1)); t = np.repeat(np.arange(len(s))[:, None], k, 1); return t[ok], j[ok]

    def small(self, spans, still=False, draws=20, name="沽空比例低"):
        """小額做法：每日買沽空比例最低的幾隻，各自持有 20 日，扣除收費；對照是在同一批公司隨便抽。still：是否保留幾乎不動的公司。"""
        r = {}
        for pool, calm in (("較平穩的一半", self.calm), ("全部", True)):
            can = self.can & calm & (self.moves | still)
            for way, (k, fee) in WAYS.items():
                cost = R.round_trip(k, *R.costs()[fee]); x = {}
                for n, scores in [(name, [self.short])] + [("隨便抽", (np.random.default_rng(s).random(self.short.shape) for s in range(draws)))] * (draws > 0):
                    q = []
                    for s in scores:
                        t, i = self.pick(s, can, k); v = self.y[t, i] - cost; d = self.days[t]; q.append([[float((u > 0).mean()), float(u.mean()), len(u)] for u in (v[(d >= a) & (d < b)] for a, b in spans.values())])
                    x[n] = {p: dict(zip(("net_win", "net", "trades"), z)) for p, z in zip(spans, np.mean(q, axis=0).tolist())}
                r[f"{pool}，{way}"] = x
        return r


def outsiders(b, S, times):
    """指數以外的公司。條件全部在當日收市已知：不是成分股、有一年歷史、股價 5 元以上、過去 20 日平均每日成交 1,000 萬美元以上，
    而且場外成交佔全部成交一成至八成（用來排除代號對錯公司）。times：還原真實股價的倍數。"""
    DV = np.nan_to_num(b.DV.astype(float)); price = b.PX * np.where(np.isfinite(times), times, 1); share = total(np.nan_to_num(S[1]) * np.nan_to_num(price), 20) / np.maximum(total(DV, 20), 1)
    r = ~b.member & b.trade & b.old & np.isfinite(b.AO) & np.isfinite(b.AH) & (DV > 0) & (b.PX >= 5) & (total(DV, 20) / 20 >= 1e7) & (share > .1) & (share < .8); r[:, b.spy] = False; return r


def load(data, out, dry=False):
    b, S = D.load(data), np.load(f"{out}/short.npy").astype(float); can = b.full if dry else outsiders(b, S, np.load(f"{out}/multiple.npy")); return b, Group(b.days, can, D.forward(b, HOLD).astype(float), ratio(S), D.roll(b.R, 60).std().to_numpy(), moving(b.AC))


def verdict(r):
    """登記的判斷標準。"""
    x = r["whole"]["全期"]; way = r["small"]["較平穩的一半，2 隻，IBKR 收費"]; good = all(way["沽空比例低"][p][m] > way["隨便抽"][p][m] for p in way["隨便抽"] for m in ("net_win", "net")); return dict(signal="成立" if x["extra"] > 0 and x["t"] > 2 else "方向一致，未夠證據" if x["extra"] > 0 else "不成立", small="成立" if good else "不成立")


def outside(data, out, dry=False):
    b, g = load(data, out, dry); T = np.arange(len(b.days))[:, None]; first, last = np.where(b.member.any(0), b.member.argmax(0), 10 ** 6), len(b.days) - 1 - b.member[::-1].argmax(0); two = {k: SPANS[k] for k in list(SPANS)[:2]}; k = (b.days >= FIRST) & (b.days < LAST)
    r = dict(companies=float(g.can[k].sum(1).mean()), whole=g.spans(), small=g.small(two), fifths=[float(np.nanmean(g.gap(1 - (j + 1) / 5, 1 - j / 5)[k])) for j in range(5)])
    if not dry:
        r["before"], r["after"] = (g.spans(within=w) for w in (T < first, T > last))
    return r | dict(verdict=verdict(r))


def check(data, out):
    """成分股：看過結果之後的核實，不影響結論。"""
    b, g = load(data, out, True); d, w = g.gap(), g.gap(win=True); year = np.array([int(x[:4]) for x in b.days]); yearly = lambda x: {str(y): float(np.nanmean(x[year == y])) for y in range(2009, 2027)}; r = dict(whole=g.spans(), years=yearly(d), years_win=yearly(w), number={})
    n = g.can.sum(1); mean, win = (np.where(n > 50, np.where(g.can, v, 0).sum(1) / np.maximum(n, 1), np.nan) for v in (g.y, g.y > 0))
    for k in (1, 2, 5, 10, 20, 50, 100):
        t, i = g.pick(g.short, g.can, k); e, f = (np.where(n > 50, np.bincount(t, v[t, i], len(n)) / k - m, np.nan) for v, m in ((g.y, mean), ((g.y > 0).astype(float), win))); r["number"][str(k)] = {p: dict(extra=float(np.nanmean(e[q])), t=apart(e[q]), win=float(np.nanmean(f[q])), still=float((~g.moves[t, i])[q[t]].mean())) for p, q in ((p, (b.days >= x) & (b.days < y)) for p, (x, y) in SPANS.items())}
    two = {k: SPANS[k] for k in list(SPANS)[:1]} | {"2018-08 至 2020": (MIDDLE, "2021-01-01"), "2021 至 2026": ("2021-01-01", LAST)}; r["still_all"] = float((~g.moves)[g.can].mean()); r["small"] = {"不買幾乎不動的": g.small(two), "原本": {w: {"沽空比例低": x["沽空比例低"]} for w, x in g.small(two, True, 1).items()}}; return r


def path(data, out, span, times=200):
    """£160 模擬戶口，由 20 個不同日子開始，與隨便抽比較。"""
    first, until = SPLIT[span]; pn = R.Panel(data, until); s = ratio(np.load(f"{out}/short.npy")[:, :pn.T].astype(float)); calm = pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)) <= .5; can = pn.full & np.isfinite(s) & moving(pn.AC)
    V = {"低沽空版（較平穩的一半，2 隻）": (R.Version(s, can & calm, 2, HOLD, pn.always, "較平穩的一半"), "ibkr"), "全部成分股，2 隻": (R.Version(s, can, 2, HOLD, pn.always), "ibkr"), "較平穩的一半，10 隻，免佣": (R.Version(s, can & calm, 10, HOLD, pn.always, "較平穩的一半"), "free"), "全部成分股，10 隻，免佣": (R.Version(s, can, 10, HOLD, pn.always), "free")}
    e = R.exam(pn, V, first, times)
    for x in e["chance"].values():
        x.pop("all_totals")
    return e


def longer(data, out, span, times=60):
    """第三輪改進：低沽空版改為持有 10、20、40、60 日，以及只在標普 500 高於 200 日線時買入。對照是在同一批公司、同樣日數及條件之下隨便抽。"""
    first, until = SPLIT[span]; pn = R.Panel(data, until); s = ratio(np.load(f"{out}/short.npy")[:, :pn.T].astype(float)); can = pn.full & np.isfinite(s) & moving(pn.AC) & (pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)) <= .5); r = {}; keep = ("total", "yearly", "drawdown", "net_win", "net", "gross_win", "gross", "trades", "invested")
    for way, (k, fee) in list(WAYS.items())[::2]:
        for h in LONGER:
            for name, gate in (("任何時候", pn.always), ("大市在 200 日線之上", pn.bull)):
                v = R.Version(s, can, k, h, gate); a = R.play(pn, v, first, R.costs()[fee]); c = R.chance(pn, v, can, first, R.costs()[fee], times); r[f"{way}｜{h} 日｜{name}"] = dict(version={m: float(a[m]) for m in keep}, luck={m: float(c[m].median()) for m in keep}, beats={m: float((c[m] < a[m]).mean()) for m in ("total", "net_win", "net")})
    return r


def each_day(g, k, cost, spans, h, by_year=False, need=30):
    """每一個交易日都買 g 之中分數最低的 k 隻，持有 h 日，與同一日全部可以選的公司的平均比較（全部已扣費）。當日可以選的公司要多於 need 間才計。"""
    n = g.can.sum(1); mean = lambda v: np.where(n > need, np.where(g.can, v, 0).sum(1) / np.maximum(n, 1), np.nan); t, i = g.pick(g.short, g.can, k); each = lambda v: np.where(np.bincount(t, minlength=len(n)) == k, np.bincount(t, v[t, i], len(n)) / k, np.nan)
    a, w, p, q, x = each(g.y) - cost, each((g.y > cost).astype(float)), mean(g.y) - cost, mean(g.y > cost), {}; good = np.isfinite(a) & np.isfinite(p)
    for span, (c, e) in spans.items():
        z = (g.days >= c) & (g.days < e); d, u = (np.where(good, v, np.nan)[z] for v in (a - p, w - q)); z &= good
        if not z.any():
            continue
        x[span] = dict(net_win=float(w[z].mean()), pool_win=float(q[z].mean()), win_t=apart(u, h), net=float(a[z].mean()), pool_net=float(p[z].mean()), net_t=apart(d, h), days=int(z.sum()))
    if by_year:
        year = np.array([d[:4] for d in g.days]); x["years"] = {y: [float(v[z].mean()) for v in (w, q, a, p)] for y in sorted(set(year[g.days >= FIRST])) for z in [(year == y) & (g.days >= FIRST) & good] if z.any()}
    return x


def everyday(data, out):
    """第三輪的核實：模擬戶口只有很少買入日，運氣影響很大。這裏把每一個交易日都當作買入日。"""
    b = D.load(data); s, moves, vol = ratio(np.load(f"{out}/short.npy").astype(float)), moving(b.AC), D.roll(b.R, 60).std().to_numpy(); calm = place(vol, b.full) <= .5; m = pd.Series(b.AC[:, b.spy].astype(float)); bull, r = (m > m.rolling(200).mean()).to_numpy()[:, None], {}; two = {"2009-09 至 2018-07": (FIRST, MIDDLE), "2018-08 至 2026": ("2018-08-30", LAST), "2021 至 2026": ("2021-01-01", LAST)}              # 第三段供報告與其他模型的同一段考試比較
    for h in LONGER:
        for name, gate in (("任何時候", True), ("大市在 200 日線之上", bull)):
            g = Group(b.days, b.full & calm & moves & gate, D.forward(b, h).astype(float), s, vol, moves, h)
            for way, (k, fee) in list(WAYS.items())[::2]:
                r[f"{way}｜{h} 日｜{name}"] = each_day(g, k, R.round_trip(k, *R.costs()[fee]), two, h, h == LONGER[-1] and gate is True)
    return r


def better(r, way="2 隻，IBKR 收費"):
    """第三輪登記的四個條件：與原本版本（20 日、任何時候）比較，並勝過隨便抽。傳回 {版本: 四個條件}。"""
    base = r[f"{way}｜20 日｜任何時候"]["version"]; f = lambda x: {"勝率較高": x["version"]["net_win"] > base["net_win"], "每年回報較高": x["version"]["yearly"] > base["yearly"], "最大跌幅沒有變差": x["version"]["drawdown"] >= base["drawdown"], "勝率及每宗平均都高於隨便抽": all(x["version"][m] > x["luck"][m] for m in ("net_win", "net"))}
    return {n: f(x) for n, x in r.items() if n.startswith(way) and x["version"] is not base}


def merge(new):
    """寫入結果檔；分開同時執行時，只更新自己計算的部分。"""
    with open(f"{HERE}/results/win_rate_short.json", "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); old = f.read(); f.seek(0); f.truncate(); json.dump((json.loads(old) if old else {}) | new, f, ensure_ascii=False, indent=1)


def show(r):
    line = lambda n, x: print(f"{n:16s}", " | ".join(f"{k} {100 * v['extra']:+.2f}%（{100 * v['low']:+.2f} 至 {100 * v['high']:+.2f}）t {v['t']:.2f}／重疊 {v['t_overlap']:.2f} 勝率 {100 * v['win']:+.1f}" for k, v in x.items()))
    [line(n, r[k]) for n, k in (("全部", "whole"), ("入指數之前", "before"), ("離開指數之後", "after")) if k in r]; small = r["small"] if "2 隻" in next(iter(r["small"])) else {f"{a}｜{b}": x for a, y in r["small"].items() for b, x in y.items()}
    [print(f"{w}｜{n}：" + "；".join(f"{p} {100 * v['net_win']:.1f}% {100 * v['net']:+.2f}%（{v['trades']:.0f} 宗）" for p, v in q.items())) for w, x in small.items() for n, q in x.items()]; print({k: v for k, v in r.items() if k not in ("whole", "before", "after", "small")})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["outside", "check", "path", "longer", "everyday"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--dry", action="store_true"); ap.add_argument("--span", choices=["old", "new"], default="new"); a = ap.parse_args()
    if a.stage == "path":
        r = path(a.data, a.out, a.span); print(r["days"], r["index"]); merge({f"path_{a.span}": r})
        for n, v in r["versions"].items():
            x = v[v["home"]]; print(f"{n}：總回報 {100 * x['total']:+.0f}%（{100 * x['total_low']:+.0f} 至 {100 * x['total_high']:+.0f}），每年 {100 * x['yearly']:+.1f}%，最大跌幅 {100 * x['drawdown']:.0f}%，勝率 {100 * x['net_win']:.1f}%，每宗 {100 * x['net']:+.2f}%；贏到 {100 * v['beats']['total']:.0f}% 隨便抽")
    elif a.stage == "everyday":
        r = everyday(a.data, a.out); merge({"everyday": r})
        for n, x in r.items():
            print(n, "；".join(f"{k} 勝率 {100 * v['net_win']:.1f}%（平均 {100 * v['pool_win']:.1f}%，t {v['win_t']:.2f}）每宗 {100 * v['net']:+.2f}%（{100 * v['pool_net']:+.2f}%，t {v['net_t']:.2f}）" for k, v in x.items() if k != "years"), "｜".join(f"{y} {100 * v[0]:.0f}/{100 * v[1]:.0f}" for y, v in x.get("years", {}).items()))
    elif a.stage == "longer":
        r = longer(a.data, a.out, a.span); merge({f"longer_{a.span}": r}); q = better(r) | better(r, "10 隻，免佣券商")
        for n, x in r.items():
            u, z = x["version"], x["luck"]; print(f"{n}：勝率 {100 * u['net_win']:.1f}%（隨便抽 {100 * z['net_win']:.1f}%），每宗 {100 * u['net']:+.2f}%（{100 * z['net']:+.2f}%），每年 {100 * u['yearly']:+.1f}%（{100 * z['yearly']:+.1f}%），最大跌幅 {100 * u['drawdown']:.0f}%，持倉 {100 * u['invested']:.0f}%，合格 {sum(q[n].values()) if n in q else '原本'}")
    else:
        r = check(a.data, a.out) if a.stage == "check" else outside(a.data, a.out, a.dry); show(r)
        if not a.dry:
            merge({a.stage: r})
