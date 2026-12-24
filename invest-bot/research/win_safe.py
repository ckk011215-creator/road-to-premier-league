"""短線勝率研究，第四十四至四十九輪改進：穩守的做法，以及怎樣判斷真假。規則見 WIN_RATE.md「第四十四至四十八輪改進」及「第四十九輪改進」。

用法：python win_safe.py wait  --data win_data 的輸出 --out win_filings 的輸出 --span old 或 new      第四十四輪：賣出之後，等到原定日子才再買
      python win_safe.py power …                                                             第四十五輪：虛擬交易滿一年，有幾大機會分得出真假，只作描述
      python win_safe.py crash … --span 2000、2008、old 或 new                                第四十六輪：大跌市，只作描述；old、new 用來檢查「隨便買」可否代替低沽空版
      python win_safe.py batch …                                                             第四十七輪：一次買多幾隻，當作一批計算
      python win_safe.py mix   … --span old 或 new                                           第四十八輪：穩守組合
      python win_safe.py gauge …                                                             第四十九輪：哪一個數字最快分辨真假
結果寫入 results/win_rate_entry.json。
"""
import argparse, functools, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import win_data as D, win_entry as E, win_guard as G, win_next as N, win_quick as Q, win_rate as R, win_short as H, win_steady as Y

OLD, NEW, NOW, SAME, MARKET, FREE = N.OLD, N.NEW, N.NOW, "固定投入同樣比例", Q.MARKET, Q.FREE; KEEP = dict(chosen=None, checks={}, result="保留現有做法")
WAIT = {f"升 {100 * x:g}% 就賣": dict(take=x) for x in (.03, .05, .075, .1)} | {"升過 5%，跌返至升 1% 賣出": dict(ways=functools.partial(G.sales, arm=.05, floor=.01))}                 # 第四十四輪
YEAR, TIMES, TRUE, FAKE = 252, 200, "真正的模型", "沒有用的模型"; TESTS = {"任何時候都買，持有 60 日": 60, "標普 500 高於 200 日線才買，持有 60 日": 60, "短炒參考版本": 20}                    # 第四十五輪
CRASH = {"2000": ("2000-01-03", "2003-12-31"), "2008": ("2007-07-02", "2010-12-31")} | H.SPLIT                                                                                 # 第四十六輪
BATCH, SIZES = "2 隻，IBKR 收費（現有）", (2, 5, 10, 20)                                                                                                                           # 第四十七輪
MIX = {"10 隻": (False, 1.), "10 隻，標普 500 低於 200 日線停買": (True, 1.), "10 隻，投入 75%": (False, .75), "10 隻，標普 500 低於 200 日線停買，投入 75%": (True, .75)}               # 第四十八輪
CALM, LUCK = "10 隻，投入 75%，免佣券商（看過結果之後補充）", "隨便買 10 隻，投入 75%（看過結果之後補充的對照）"
under = lambda pn: Y.alarms(pn)["標普 500 低於 200 日線"]; worth = lambda x: x["yearly"] / -x["drawdown"]


# ---------------------------------------------------------------- 第四十四輪

def wait(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); go = lambda **k: Y.look(pn, s, can, None, first, Y.STEP, False, busy=True, **k); r = {NOW: go()}
    for n, way in WAIT.items():
        r[n] = go(wait=True, **way); r[n][SAME] = go(part=np.full(pn.T, r[n]["busy"]))
    return r | {MARKET: Y.index(pn, first)}


def patient(old, new):
    """第四十四輪登記的規則。"""
    ok = [n for n in WAIT if old[n]["net_win"] >= old[NOW]["net_win"] + .05 and old[n]["drawdown"] > old[NOW]["drawdown"]]
    if not ok:
        return KEEP
    best = max(ok, key=lambda n: worth(old[n])); a, c = new[best], new[NOW]
    return N.decide(best, NOW, {"平均最大跌幅細至少 5 點": a["drawdown"] >= c["drawdown"] + .05, "每宗勝率高至少 5 點": a["net_win"] >= c["net_win"] + .05, "每年回報除以跌幅，高過固定投入同樣比例": worth(a) > worth(a[SAME]), "任何一年賺錢的機會不低於現有": a["good_year"] >= c["good_year"]})


# ---------------------------------------------------------------- 第四十五輪

class Daily:
    """每個訊號日的結果，與虛擬交易的計分方法相同：最低 2 隻、同一範圍的平均、最低五分之一減去全部成分股。score 可以換成其他公司的紀錄。"""
    def __init__(self, p):
        b = p.b; self.days, self.p = b.days, p; self.first = int(np.searchsorted(b.days, H.FIRST)); full = b.full & np.isfinite(p.short) & np.isfinite(p.y[60]); full[len(b.days) - 62:] = False; full[:self.first] = False; k = int(full.sum(1).max()); self.at = np.argsort(~full, 1, kind="stable")[:, :k]
        take = lambda x: np.take_along_axis(x, self.at, 1); self.full, self.can, self.y = take(full), take(full & p.can), take(p.y[60]); t, i = np.nonzero(full & p.can); fast = np.full(b.full.shape, np.nan); fast[t, i] = E.touch(b, t, i, Q.TAKE, Q.HOLD)[0]; self.fast = take(fast); m = b.AC[:, b.spy].astype(float); self.up = m > np.convolve(np.r_[np.full(199, np.nan), m], np.ones(200) / 200, "valid"); n = np.maximum(self.can.sum(1), 1)
        self.open = self.can.sum(1) > 30; mean = lambda v: np.where(self.can, v, 0).sum(1) / n; self.pool = [mean(v) for v in (self.y > N.COST, self.y - N.COST, self.fast > FREE, self.fast - FREE)]

    def run(self, firms=None):
        """firms：每間公司改用哪一間公司的紀錄。傳回每日的 [勝率, 每宗平均, 最低五分之一的額外回報, 短炒勝率, 短炒每宗平均]。"""
        s = self.p.short if firms is None else self.p.short[:, firms]; s = np.take_along_axis(s, self.at, 1); has = self.full & np.isfinite(s); two = np.argpartition(np.where(has & self.can, s, np.inf), 2, 1)[:, :2]; pick = lambda v: np.take_along_axis(v, two, 1); good = self.open & pick(has & self.can).all(1)
        n = has.sum(1); order = np.argsort(np.where(has, s, np.inf), 1); y = np.cumsum(np.where(np.take_along_axis(has, order, 1), np.take_along_axis(self.y, order, 1), 0), 1); low = np.maximum(n - np.floor(.8 * n).astype(int), 1); fifth = np.take_along_axis(y, low[:, None] - 1, 1)[:, 0] / low - y[:, -1] / np.maximum(n, 1)
        return good, [np.where(good, v, 0) for v in ((pick(self.y) > N.COST).mean(1), pick(self.y).mean(1) - N.COST, fifth, (pick(self.fast) > FREE).mean(1), pick(self.fast).mean(1) - FREE)]

    def judge(self, result, name, years):
        """result：run 的結果。由每一個交易日開始，行 years 年之後的判斷：(訊號日, 符合幾多項, 總共幾多項)。只計已滿日數的批次。"""
        good, (w, v, f, qw, qv) = result; hold = TESTS[name]; fast = hold == 20; use = good & (self.up if "200 日線" in name else True); n = YEAR * years - hold; total = lambda x: (lambda c: c[n:] - c[:-n])(np.r_[0., np.cumsum(np.where(use, x, 0))])          # 訊號日 t 至 t + n − 1
        days = total(np.ones(len(use))); t = np.arange(len(days)); ok = (t >= self.first) & (t + YEAR * years < len(use)) & (t + n + 62 <= len(use)) & (days >= 20); m = lambda x: total(x)[ok] / days[ok]; pw, pv = self.pool[2 * fast:2 * fast + 2]
        got = [m(qw) >= .6, m(qv) > 0, m(qw) > m(pw), m(qv) > m(pv)] if fast else [m(w) > m(pw), m(v) > m(pv), m(f) > 0]; return t[ok], np.sum(got, 0), len(got)


def power(p, times=TIMES):
    x = Daily(p); names = np.flatnonzero(p.b.full.any(0)); r = {}; late = int(np.searchsorted(x.days, N.TWO[NEW][0]))

    def swap(seed):
        firms = np.arange(p.b.full.shape[1]); firms[names] = np.random.default_rng(seed).permutation(names); return firms

    def one(seed):
        result = x.run(None if seed is None else swap(seed)); return {(n, y): x.judge(result, n, y) for n in TESTS for y in (1, 2, 3)}
    with ThreadPoolExecutor(4) as pool:
        true, *fake = pool.map(one, [None, *range(times)])
    share = lambda z, want: float(np.mean(np.concatenate(z) == want)) if sum(map(len, z)) else None; odds = lambda a, b: None if None in (a, b) or a + b == 0 else a / (a + b)
    for n in TESTS:
        r[n] = {}
        for y in (1, 2, 3):
            t, k, full = true[n, y]; f = [q[n, y][1] for q in fake]; a, b, c = share([k], full), share(f, full), share([k[t >= late]], full); r[n][f"滿 {y} 年"] = {TRUE: a, f"{TRUE}（只計 2018-08 之後開始）": c, FAKE: b, "全部符合之後，是真的機會": odds(a, b), "全部符合之後，是真的機會（只計 2018-08 之後開始）": odds(c, b), "全部都不符合": {TRUE: share([k], 0), FAKE: share(f, 0)}, "開始日數目": len(t)}
    return r


# ---------------------------------------------------------------- 第四十九輪

GAUGES = ("最低五分之一減全部，60 日（現有）", "最低五分之一減全部，20 日", "最低減最高五分之一，60 日", "最低減最高五分之一，20 日", "名次相關係數，60 日", "名次相關係數，20 日", "最低 20 隻減同一範圍，60 日")


class Gauge(Daily):
    """每個訊號日計七個數字。"""
    def __init__(self, p):
        super().__init__(p); take = lambda x: np.take_along_axis(x, self.at, 1); self.y2 = {60: self.y, 20: np.where(self.full, take(p.y[20]), np.nan)}; self.r2 = {h: self.order(y, self.full) for h, y in self.y2.items()}

    @staticmethod
    def order(x, has):
        """每日的名次（0 至 n − 1），沒有資料的是 0。"""
        o = np.argsort(np.where(has, x, np.inf), 1, kind="stable"); r = np.empty_like(o); np.put_along_axis(r, o, np.arange(x.shape[1])[None], 1); return np.where(has, r, 0).astype(float)

    def values(self, firms=None):
        s = self.p.short if firms is None else self.p.short[:, firms]; s = np.take_along_axis(s, self.at, 1); has = self.full & np.isfinite(s) & np.isfinite(self.y2[20]); n = np.maximum(has.sum(1), 1); r = self.order(s, has); low, high = has & (r < (n - np.floor(.8 * n))[:, None]), has & (r >= np.floor(.8 * n)[:, None]); m = lambda v, k: np.where(k, v, 0).sum(1) / np.maximum(k.sum(1), 1); out = []

        def link(a, b):
            a, b = (np.where(has, x - m(x, has)[:, None], 0) for x in (a, b)); return (a * b).sum(1) / np.maximum(np.sqrt((a * a).sum(1) * (b * b).sum(1)), 1e-12)
        for f in (lambda h: m(self.y2[h], low) - m(self.y2[h], has), lambda h: m(self.y2[h], low) - m(self.y2[h], high), lambda h: -link(r, self.r2[h])):
            out += [f(60), f(20)]
        c = has & self.can; q = self.order(s, c); out.append(m(self.y, c & (q < 20)) - m(self.y, c)); good = self.open & (c.sum(1) > 30); return good, [np.where(good, v, 0) for v in out]

    def yearly(self, result):
        """由每一個交易日開始，滿一年時七個數字的平均。60 日的只計首 192 個訊號日，20 日的計首 232 個。"""
        good, out = result; T, r = len(good), []
        for v, name in zip(out, GAUGES):
            n = YEAR - (20 if "20 日" in name else 60); c, d = (np.r_[0., np.cumsum(x)] for x in (v, good.astype(float))); t = np.arange(T); e = np.minimum(t + n, T); r.append((c[e] - c[t]) / np.maximum(d[e] - d[t], 1))
        ok = (t >= self.first) & (t + YEAR < T); return t[ok], np.array(r)[:, ok]


def gauge(p, times=TIMES):
    x = Gauge(p); names = np.flatnonzero(p.b.full.any(0)); late = int(np.searchsorted(x.days, N.TWO[NEW][0]))

    def one(seed):
        firms = None
        if seed is not None:
            firms = np.arange(p.b.full.shape[1]); firms[names] = np.random.default_rng(seed).permutation(names)
        return x.yearly(x.values(firms))
    with ThreadPoolExecutor(4) as pool:
        (t, true), *fake = pool.map(one, [None, *range(times)])
    fake = np.stack([f for _, f in fake]); r = {}
    for j, n in enumerate(GAUGES):
        r[n] = {}
        for k, z in {OLD: t < late, NEW: t >= late}.items():
            line = float(np.quantile(fake[:, j, z], .9)); a = float((true[j, z] > line).mean()); r[n][k] = dict(line=line, power=a, real=a / (a + .1), mean=float(true[j, z].mean()), below=float((true[j, z] < 0).mean()), fake_below=float((fake[:, j, z] < 0).mean()))
    return r | dict(verdict=quickest(r))


def quickest(r):
    """第四十九輪登記的規則。"""
    best = max(GAUGES, key=lambda n: r[n][OLD]["power"]); return N.decide(best, GAUGES[0], {"判斷能力比現有的訊號紀錄高至少 10 點": r[best][NEW]["power"] >= r[GAUGES[0]][NEW]["power"] + .1})


# ---------------------------------------------------------------- 第四十六輪

def crash(data, span, times=TIMES, fair=None):
    """隨便買 2 隻的戶口：每次買入都在同一範圍隨機抽。2000 及 2008 兩段全部由第一日開始；其他兩段由 60 個不同日子輪流開始，與低沽空版比較。fair：另一種選股範圍（第五十輪更正之後的）。"""
    first, until = CRASH[span]; pn = R.Panel(data, until); can = pn.full & H.moving(pn.AC) & (pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)) <= .5) if fair is None else fair(pn); i0 = int(np.searchsorted(pn.days, first)); own = span in H.SPLIT
    ways = {"任何時候都買": {}} if own else {"任何時候都買": {}, "標普 500 高於 200 日線才買": dict(stop=under(pn)), "只投入一半資金": dict(part=np.full(pn.T, .5)), "升 5% 就賣，最多 60 日": dict(take=.05), "升 4% 就賣，最多 20 日，免佣券商": dict(take=.04, hold=20, step=10, fee="free"), CALM: dict(k=10, step=6, fee="free", part=np.full(pn.T, .75))}

    def one(seed):
        s = np.random.default_rng(seed).random(can.shape); r = []
        for way in ways.values():
            way = {"step": Y.STEP, "k": 2} | way; ready = way["step"] * (way["k"] - 1) - 1; v, log = Y.ladder(pn, s, can, None, i0 + (seed % Y.SHIFTS if own else 0), **way); v = v[ready:] / v[ready]; r.append(((v / np.maximum.accumulate(v) - 1).min(), v.min() - 1, v[-1] - 1, np.mean([x[4] > 0 for x in log])))
        return r
    with ThreadPoolExecutor(4) as pool:
        x = np.array(list(pool.map(one, range(times))))
    r = {n: dict(drawdown=float(d.mean()), worst_tenth=float(np.quantile(d, .1)), lowest=float(l.mean()), end=float(np.median(e)), net_win=float(w.mean())) for n, (d, l, e, w) in zip(ways, x.transpose(1, 2, 0))}; m = pn.AC[i0 + Y.STEP - 1:, pn.spy]; m = m / m[0]
    return r | {MARKET: dict(drawdown=float((m / np.maximum.accumulate(m) - 1).min()), lowest=float(m.min() - 1), end=float(m[-1] - 1))}


# ---------------------------------------------------------------- 第四十七輪

def lots(g, score, k, cost, start):
    """每個交易日買 score 最低的 k 隻，每隻金額相同，整批的扣費後回報；不夠 k 隻或者可選的不超過 30 間就沒有。"""
    t, i = g.pick(score, g.can, k); n = np.bincount(t, minlength=len(g.days)); v = np.bincount(t, g.y[t, i], len(g.days)) / k - cost; return np.where((n == k) & (g.can.sum(1) > 30) & start, v, np.nan)


def batch(p, draws=50):
    r = {}; spans = N.TWO | E.LATE; start = p.b.days >= H.FIRST
    for hold in (60, 20):
        g = p.group(hold); z = N.inside(p.b.days, spans)
        for name, k, cost in [(BATCH, 2, N.COST)] + [(f"{k} 隻，免佣券商", k, FREE) for k in SIZES]:
            with ThreadPoolExecutor(4) as pool:
                other = list(pool.map(lambda s: lots(g, np.random.default_rng(s).random(g.y.shape), k, cost, start), range(draws)))
            v = lots(g, g.short, k, cost, start); ok = np.isfinite(v); win, net = (np.mean([np.where(ok, f(o), np.nan) for o in other], 0) for f in (lambda o: (o > 0).astype(float), lambda o: o))
            r[f"持有 {hold} 日｜{name}"] = {n: dict(net_win=float((v[q & ok] > 0).mean()), net=float(v[q & ok].mean()), pool_win=float(win[q & ok].mean()), pool_net=float(net[q & ok].mean()), win_t=H.apart(np.where(ok, (v > 0) - win, np.nan)[q], hold), bad=float(np.quantile(v[q & ok], .1)), days=int((q & ok).sum())) for n, q in z.items()}
    return r | dict(verdict=bundle(r))


def bundle(r):
    """第四十七輪登記的規則。"""
    now, best = f"持有 60 日｜{BATCH}", max((f"持有 60 日｜{k} 隻，免佣券商" for k in SIZES), key=lambda n: r[n][OLD]["net_win"]); a, c = r[best][NEW], r[now][NEW]
    return N.decide(best, now, {"整批勝率高至少 3 點": a["net_win"] >= c["net_win"] + .03, "每批平均回報至少有現有的四分之三": a["net"] >= .75 * c["net"], "整批勝率高過隨便買同樣隻數": a["net_win"] > a["pool_win"]})


# ---------------------------------------------------------------- 第四十八輪

def chance(pn, can, first, times=24):
    """在同一範圍隨便買 10 隻，投入 75%：times 個隨機組合，各由 6 個日子開始。"""
    with ThreadPoolExecutor(4) as pool:
        x = list(pool.map(lambda s: Y.look(pn, np.random.default_rng(s).random(can.shape), can, None, first, 6, False, shifts=6, k=10, fee="free", part=np.full(pn.T, .75)), range(times)))
    return {m: float(np.mean([v[m] for v in x])) for m in x[0]} | dict(best_yearly=max(v["yearly"] for v in x), best_good_year=max(v["good_year"] for v in x))


def mix(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); low = under(pn); r = {NOW: Y.look(pn, s, can, None, first, Y.STEP, False), LUCK: chance(pn, can, first)}
    return r | {n: Y.look(pn, s, can, None, first, 6, False, k=10, fee="free", stop=low if stop else None, part=None if part == 1 else np.full(pn.T, part)) for n, (stop, part) in MIX.items()} | {MARKET: Y.index(pn, first)}


def steady(old, new):
    """第四十八輪登記的規則。"""
    ok = {n: old[n] for n in MIX if old[n]["yearly"] >= old[NOW]["yearly"] * 2 / 3}
    if not ok:
        return KEEP
    top = max(x["good_year"] for x in ok.values()); best = max((n for n in ok if ok[n]["good_year"] > top - .005), key=lambda n: ok[n]["drawdown"]); a, c = new[best], new[NOW]
    return N.decide(best, NOW, {"平均最大跌幅細至少 5 點": a["drawdown"] >= c["drawdown"] + .05, "任何一年賺錢的機會高至少 5 點": a["good_year"] >= c["good_year"] + .05, "最差一成的一年好至少 5 點": a["bad_year"] >= c["bad_year"] + .05})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["wait", "power", "crash", "batch", "mix", "gauge"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=list(CRASH), default="old"); a = ap.parse_args(); q = lambda x: "無" if x is None else f"{100 * x:.1f}%"
    if a.stage in ("wait", "mix"):
        run, rule = dict(wait=(wait, patient), mix=(mix, steady))[a.stage]; x = run(a.data, a.out, a.span); r = E.merge({f"{a.stage}_{a.span}": x})
        for n, v in x.items():
            print(n, {k: q(z) if k != "trades" else round(z, 1) for k, z in v.items() if k != SAME}, *([SAME, {k: q(v[SAME][k]) for k in ("yearly", "drawdown", "net_win", "good_year")}] if SAME in v else []))
        if {f"{a.stage}_old", f"{a.stage}_new"} <= set(r):
            v = rule(r[f"{a.stage}_old"], r[f"{a.stage}_new"]); E.merge({f"{a.stage}_verdict": v}); print(v)
    elif a.stage == "crash":
        x = crash(a.data, a.span); E.merge({f"crash_{a.span}": x}); [print(n, {k: q(z) for k, z in v.items()}) for n, v in x.items()]
    else:
        p = N.Pool(a.data, a.out); x = dict(power=power, batch=batch, gauge=gauge)[a.stage](p); E.merge({a.stage: x})
        for n, v in x.items():
            print(n, v if n == "verdict" else {k: {m: z if isinstance(z, int) else q(z) if not isinstance(z, dict) else {i: q(j) for i, j in z.items()} for m, z in u.items()} for k, u in v.items()})
