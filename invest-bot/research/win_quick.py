"""短線勝率研究，第三十至三十九輪改進：集中改善短炒、高勝率及低風險的版本。規則見 WIN_RATE.md 同名的各節。

用法：python win_quick.py earnings --data win_data 的輸出 --out win_filings 的輸出     第三十輪：避開業績公布
      python win_quick.py moment …                                                  第三十一輪：甚麼時候短炒
      python win_quick.py train … --ai 資料夾 --goal win、gain 或 loss --seed 1      第三十二、三十八輪：訓練 AI，每個答案及種子各一次
      python win_quick.py ai … --ai 資料夾                                          第三十二輪：比較
      python win_quick.py curve …                                                   第三十三輪：勝率與賺錢的交換，只作描述
      python win_quick.py year … --span old 或 new                                  第三十四輪：一年之後戶口的可能範圍，只作描述
      python win_quick.py wide … --span old 或 new                                  第三十五輪：止賺加上分散
      python win_quick.py rough …                                                   第三十六輪：執行得差一點會怎樣，只作描述
      python win_quick.py yearly …                                                  第三十七輪：逐年成績，只作描述
      python win_quick.py risk … --ai 資料夾                                        第三十八輪：用 AI 預測大蝕的機會
      python win_quick.py scale … --span old 或 new                                 第三十九輪：按大市波動調整投入比例
結果寫入 results/win_rate_entry.json。
"""
import argparse, os, time, warnings
import lightgbm as lgb, numpy as np, pandas as pd
import win_chance as C, win_data as D, win_entry as E, win_filings as F, win_filings_test as T, win_model as M, win_next as N, win_rate as R, win_short as H, win_steady as Y, win_timing as W

OLD, NEW, NOW = N.OLD, N.NEW, N.NOW; HOLD, TAKE, FREE = 20, .04, W.FREE
SKIP, LEAVE = "不買快公布的", "公布前賣出"; AHEAD, SOON, MARGIN, LATE, NEVER = 25, 5, 3, 15, 10 ** 6                  # 第三十輪
LONG, SHORT, STRONG = "大市高於 200 日線", "大市高於 50 日線", "訊號特別強"                                            # 第三十一輪
WIN, GAIN, BOTH = "甲：賺錢機會", "乙：預計賺蝕", "丙：乙與沽空比例各一半"; EARLY = {"2013-01 至 2018-07": ("2013-01-01", H.MIDDLE), NEW: N.TWO[NEW]}
STEPS = {"升 2%": .02, "升 3%": .03, "升 4%": .04, "升 5%": .05, "升 7.5%": .075, "升 10%": .1, "升 15%": .15, "升 20%": .2, "不設止賺": 9.}   # 第三十三輪
YEAR = (.05, .1, .25, .5, .75, .9, .95)                                                                               # 第三十四輪
WIDE = {f"升 {100 * x:g}% 就賣，{k} 隻": (x, k) for x in (.03, .05, .075) for k in (2, 5, 10)}; MARKET = "標普 500 指數（比較）"                         # 第三十五輪
QUICK, HIGH, FULL = "升 4% 就賣，最多 20 日，免佣券商", "升 5% 就賣，最多 60 日，IBKR 收費", "持有滿 60 日，IBKR 收費"; WAYS = {FULL: (60, 9., N.COST), HIGH: (60, .05, N.COST), QUICK: (HOLD, TAKE, FREE)}
CASES = {"原本": {}, "最高價要高過止賺價 0.1% 才算成交": dict(miss=.001), "買入價貴 0.1%": dict(dear=.001), "以上兩樣，加上期滿賣出便宜 0.1%": dict(miss=.001, dear=.001, cheap=.001)}   # 第三十六輪
LONG_HOLD, BIG_LOSS, SCREEN, PICKED = 60, -.1, "AI 篩走風險高的一半", "低沽空之中選最安全的"                               # 第三十八輪
SCALED, FIXED = "按大市波動調整投入比例", "固定投入同樣的平均比例"                                                      # 第三十九輪


# ---------------------------------------------------------------- 共用

def tail(v, share=.1):
    """最差一成買賣的平均賺蝕。"""
    return float(np.sort(v)[:max(int(len(v) * share), 1)].mean())


def deal(p, two, crowd, spans=None, hold=HOLD, take=TAKE, cost=FREE, **worse):
    """用同一賣出方法計算兩組買賣。hold：持有日數；如果每宗不同，就分別給兩組。worse：執行得差一點的假設。"""
    each = hold if isinstance(hold, tuple) else (hold, hold); (x, held), (y, _) = (E.touch(p.b, t, i, take, h, **worse) for (t, i), h in zip((two, crowd), each)); return measure(p.b.days, two[0], crowd[0], x, y, held, cost, HOLD if isinstance(hold, tuple) else hold, spans)


def measure(days, t, u, x, y, held, cost, hold, spans=None):
    """t、u：兩組買賣的訊號日；x、y：未扣費回報；held：第一組每宗的持有日數。good：扣費後賺超過 1% 的比例。"""
    spans = N.TWO | E.LATE if spans is None else spans; r = E.tally(days, (t, x), (u, y), cost, hold, spans); z, w = (N.inside(days[k], spans) for k in (t, u))
    for k in spans:
        a, c = x[z[k]] - cost, y[w[k]] - cost; r[k] |= dict(held=float(held[z[k]].mean()), worst=float(np.quantile(a, .05)), tail=tail(a), pool_tail=tail(c), trades=len(a), good=float((a > .01).mean()), pool_good=float((c > .01).mean()))
    return r


# ---------------------------------------------------------------- 第三十輪

def calendar(days, names, out):
    """plan：每日收市時已知的預計公布日（第幾個交易日；沒有就是 NEVER）；real：真正公布之後第一個收市日；miss：真正減預計，相差幾多個交易日。
    預計日 = 去年同一季的公布日加 52 星期。真正公布之後就不再算；過了預計日仍未公布，之後 LATE 日仍當作隨時會公布。"""
    n = len(days); dates = np.array([F.num(str(d)) for d in days]); at = {str(x): j for j, x in enumerate(names)}; plan, real, miss = np.full((n, len(names)), NEVER, np.int32), np.zeros((n, len(names)), bool), []
    for name, ids in F.companies().items():
        done = F.announced(ids, out, dates); j = at[name]; real[done, j] = True
        for k in done:
            e = int(np.searchsorted(dates, dates[k] + 364)); e = e if e < n else k + 252; q = next((q for q in done if q >= e - 30), None); stop = min(e + LATE if q is None else min(e + LATE, q), n); a = max(e - 60, k + 1)
            if a < stop:
                plan[a:stop, j] = np.minimum(plan[a:stop, j], np.maximum(np.arange(a, stop) + 1, e))
            if q is not None and q <= e + 30:
                miss.append(q - e)
    return plan, real, np.array(miss)


def earnings(p, out):
    b = p.b; plan, real, miss = calendar(b.days, b.names, out); away = plan - np.arange(len(b.days))[:, None]; two, crowd = E.picks(p, HOLD); r = {NOW: deal(p, two, crowd), SKIP: deal(p, *E.picks(p, HOLD, p.can & (away > AHEAD)))}
    some = E.picks(p, HOLD, p.can & (away > SOON)); r[LEAVE] = deal(p, *some, hold=tuple(np.clip(away[t, i] - MARGIN - 1, 1, HOLD) for t, i in some)); c = np.cumsum(np.vstack([np.zeros((1, real.shape[1])), real]), 0)
    f = lambda t, i: c[t + HOLD + 1, i] - c[t + 2, i] > 0; net = [E.touch(b, t, i, TAKE, HOLD)[0] - FREE for t, i in (two, crowd)]; hit = [f(t, i) for t, i in (two, crowd)]                             # 說明用：第 t+2 至 t+20 日之內真正有公布業績
    split = {k: {n: dict(trades=int((m[0] & z[0]).sum()), **{q[j]: g(v[m[j] & z[j]]) for j, v in enumerate(net) for q, g in ((("net_win", "pool_win"), lambda x: float((x > 0).mean())), (("net", "pool_net"), lambda x: float(x.mean())), (("tail", "pool_tail"), tail))}) for n, m in (("期間公布業績", hit), ("期間沒有公布業績", [~h for h in hit]))} for k in N.TWO for z in [[N.inside(b.days[t], N.TWO)[k] for t in (two[0], crowd[0])]]}
    late = b.days >= H.FIRST; known = p.can & late[:, None]; return r | dict(split=split, known=dict(share=float((away[known] < 70).mean()), near=float((np.abs(miss) <= 3).mean()), early=float((miss < -MARGIN).mean())), verdict=calmer(r))


def calmer(r):
    """第三十輪登記的規則。"""
    a = r[NOW]; ok = [n for n in (SKIP, LEAVE) if r[n][OLD]["net"] >= a[OLD]["net"] - .001]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: r[n][OLD]["tail"]); x, y = r[best][NEW], a[NEW]; return N.decide(best, NOW, {"最差一成的平均虧蝕減少至少 0.5 點": x["tail"] >= y["tail"] + .005, "勝率不低於現有": x["net_win"] >= y["net_win"], "每宗平均不比現有低超過 0.1 點": x["net"] >= y["net"] - .001, "隨便買的最差一成亦減少至少 0.5 點": x["pool_tail"] >= y["pool_tail"] + .005})


# ---------------------------------------------------------------- 第三十一輪

def gates(p, n=250, need=190):
    """三個條件，全部在當日收市時已知。傳回（條件, 是否有足夠歷史）。"""
    m = pd.Series(p.b.AC[:, p.b.spy].astype(float)); s = np.sort(np.where(p.can, p.short, np.nan), axis=1); few = np.isfinite(s).sum(1) > 30; s = s[few]; z = np.full(len(few), np.nan); z[few] = (np.nanmean(s, 1) - s[:, :2].mean(1)) / np.nanstd(s, 1); z = pd.Series(z); mid = z.rolling(n, min_periods=need).median()
    return {LONG: (m > m.rolling(200).mean()).to_numpy(), SHORT: (m > m.rolling(50).mean()).to_numpy(), STRONG: (z > mid).to_numpy()}, (mid.notna() & m.rolling(200).mean().notna()).to_numpy()


def moment(p):
    g, known = gates(p); pair = E.picks(p, HOLD); spans = E.OWN | E.LATE; r = {n: deal(p, *[(t[v[t]], i[v[t]]) for t, i in pair], spans) | {"share": {k: float(v[z & known].mean()) for k, z in N.inside(p.b.days, spans).items()}} for n, v in ({NOW: known} | {n: v & known for n, v in g.items()}).items()}
    return r | dict(verdict=timely(r))


def timely(r):
    """第三十一輪登記的規則。"""
    best = max((LONG, SHORT, STRONG), key=lambda n: r[n][OLD]["net"]); a, b = r[best][NEW], r[NOW][NEW]; return N.decide(best, NOW, {"勝率高至少 2 點": a["net_win"] >= b["net_win"] + .02, "每宗平均較高": a["net"] > b["net"], "高過隨便買的差距不低於現有": a["net"] - a["pool_net"] >= b["net"] - b["pool_net"]})


# ---------------------------------------------------------------- 第三十二輪

def answers(b, t, i, full):
    """每格的答案：用短炒規則買賣，扣費後的賺蝕。次日沒有成交或者未有結果的不計。"""
    ok = full & (t < len(b.days) - HOLD - 2); ok[ok] = b.trade[t[ok] + 1, i[ok]]; y = np.full(len(t), np.nan, np.float32); y[ok] = E.touch(b, t[ok], i[ok], TAKE, HOLD)[0] - FREE; return y


def learn(tb, y, year, goal, seed, threads=2):
    """訓練日子與之前的 AI 相同：只用該年之前 8 年，而且答案在該年第一日之前已經全部知道。"""
    k = tb.rows(M.training_days(tb, year, LONG_HOLD if goal == "loss" else HOLD, seed)); k = k[np.isfinite(y[k])]; v = y[k]; label, kind = dict(win=((v > 0).astype(np.float32), "binary"), gain=(np.clip(v, -.15, .15), "regression"), loss=((v < BIG_LOSS).astype(np.float32), "binary"))[goal]
    return lgb.train(dict(M.PARAMS, objective=kind, seed=seed, num_threads=threads), lgb.Dataset(tb.matrix(k), label, free_raw_data=True), M.ROUNDS)


def train(data, out, ai, goal, seed):
    tb = C.table(T.Panel(data, out), HOLD); b = D.load(data); y = np.where(tb.full, D.forward(b, LONG_HOLD)[tb.t, tb.i], np.nan).astype(np.float32) if goal == "loss" else answers(b, tb.t, tb.i, tb.full); r = np.full(len(tb.t), np.nan, np.float32); os.makedirs(ai, exist_ok=True); t0 = time.time()
    for year in range(2013, 2027):
        k = tb.rows(np.flatnonzero(tb.year == year)); r[k] = learn(tb, y, year, goal, seed).predict(tb.matrix(k), num_threads=2)
    np.save(f"{ai}/{goal}{seed}.npy", r); print(goal, seed, round(time.time() - t0), "秒", flush=True)


def fifth(p, can, score, crowd, y, spans):
    """評分最好的五分之一，減去範圍平均。y 是 crowd 每宗用短炒規則的回報。"""
    q = H.place(-score, can)[crowd] > .8; n = len(p.b.days); d = E.by_day(y[q], crowd[0][q], n) - E.by_day(y, crowd[0], n); return {k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], HOLD)) for k, z in N.inside(p.b.days, spans).items()}


def compare(p, win, gain):
    """win、gain：每格（日, 公司）的預測。全部版本用同一批公司。"""
    can = p.can & np.isfinite(win) & np.isfinite(gain); V = {NOW: p.short, WIN: -win, GAIN: -gain, BOTH: -(H.place(gain, can) + H.place(-p.short, can)) / 2}; r = {}
    for n, s in V.items():
        two, crowd = E.picks(p, HOLD, can, s); r[n] = dict(two=deal(p, two, crowd, EARLY), fifth=fifth(p, can, s, crowd, E.touch(p.b, *crowd, TAKE, HOLD)[0], EARLY), vol=float(np.mean(p.vol[two]) / np.mean(p.vol[crowd])))
    return r | dict(verdict=smarter(r))


def smarter(r):
    """第三十二輪登記的規則。"""
    old = next(iter(EARLY)); best = max((WIN, GAIN, BOTH), key=lambda n: r[n]["two"][old]["net"]); a, b = r[best]["two"][NEW], r[NOW]["two"][NEW]
    return N.decide(best, NOW, {"每宗平均高於現有": a["net"] > b["net"], "勝率不低於現有": a["net_win"] >= b["net_win"], "最好的五分之一，t 值達到 2.5": r[best]["fifth"][NEW]["t"] >= 2.5})


# ---------------------------------------------------------------- 第三十八輪

def auc(score, bad):
    """隨便抽一間大蝕及一間沒有大蝕的公司，評分較高的是大蝕那間的機會。"""
    r = pd.Series(score).rank().to_numpy(); n = bad.sum(); return float((r[bad].sum() - n * (n + 1) / 2) / (n * (len(bad) - n)))


def risk(p, loss):
    """loss：每格（日, 公司）預測的大蝕機會。"""
    b = p.b; every = b.full & p.moves & np.isfinite(p.short) & np.isfinite(loss); can = p.can & every; safe = every & (H.place(loss, b.full & np.isfinite(loss)) <= .5); low = H.place(p.short, can)
    versions = {NOW: (can, p.short), SCREEN: (safe, p.short), PICKED: (can, np.where(np.isfinite(low), loss + 10 * (low > .1), np.nan))}; r = {n: deal(p, *E.picks(p, LONG_HOLD, c, s), EARLY, LONG_HOLD, 9., N.COST) for n, (c, s) in versions.items()}; skill = {}
    y = p.y[LONG_HOLD]; ok = b.full & np.isfinite(loss) & np.isfinite(p.vol) & np.isfinite(y); ok[len(b.days) - LONG_HOLD - 2:] = False
    for k, z in N.inside(b.days, EARLY).items():
        m = ok & z[:, None]; bad = y[m] < BIG_LOSS; skill[k] = dict(share=float(bad.mean()))
        for n, s in (("AI", loss), ("60 日波動", p.vol)):
            q = H.place(s, ok)[m]; skill[k][n] = dict(auc=float(np.mean([auc(s[d, ok[d]], y[d, ok[d]] < BIG_LOSS) for d in np.flatnonzero(z)[::20] if 0 < (y[d, ok[d]] < BIG_LOSS).sum() < ok[d].sum()])), low=float(bad[q <= .1].mean()), high=float(bad[q > .9].mean()))
    return r | dict(skill=skill, verdict=gentler(r))


def gentler(r):
    """第三十八輪登記的規則。"""
    old = next(iter(EARLY)); a = r[NOW]; ok = [n for n in (SCREEN, PICKED) if r[n][old]["net"] >= a[old]["net"] - .003]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: r[n][old]["tail"]); x, y = r[best][NEW], a[NEW]; return N.decide(best, NOW, {"最差一成的平均虧蝕減少至少 1 點": x["tail"] >= y["tail"] + .01, "勝率不低於現有": x["net_win"] >= y["net_win"], "每宗平均不比現有低超過 0.3 點": x["net"] >= y["net"] - .003})


# ---------------------------------------------------------------- 第三十九輪

def share(close, n=20, year=250):
    """每日收市時決定的投入比例：波幅的一年中位數 ÷ 現時波幅，限制在三成至全部。"""
    v = pd.Series(np.asarray(close, float)).pct_change().rolling(n).std(); return (v.rolling(year).median() / v).clip(.3, 1.).to_numpy()


def scale(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); part = share(pn.AC[:, pn.spy]); mean = float(np.nanmean(part[int(np.searchsorted(pn.days, first)):])); go = lambda x: Y.look(pn, s, can, None, first, Y.STEP, False, part=x)
    return {NOW: go(None), SCALED: go(part) | dict(share=mean), FIXED: go(np.full(len(part), mean)) | dict(share=mean), MARKET: Y.index(pn, first)}


def timed(old, new):
    """第三十九輪登記的規則。"""
    ok = lambda r: (r[SCALED]["drawdown"] >= r[FIXED]["drawdown"] + .02, r[SCALED]["yearly"] >= r[FIXED]["yearly"]); return N.decide(SCALED, NOW, {f"{n}，{k}": v for k, r in ((OLD, old), (NEW, new)) for n, v in zip(("平均最大跌幅比對照小至少 2 點", "每年回報不低於對照"), ok(r))})


# ---------------------------------------------------------------- 第三十三、三十四輪

def curve(p):
    r = {}
    for hold, fee, cost in ((HOLD, "免佣券商", FREE), (60, "IBKR 收費", N.COST)):
        two, crowd = E.picks(p, hold); r[f"最多持有 {hold} 日，{fee}"] = {n: deal(p, two, crowd, None, hold, take, cost) for n, take in STEPS.items()}
    return r


# ---------------------------------------------------------------- 第三十五至三十七輪

def wide(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); r = {NOW: Y.look(pn, s, can, None, first, Y.STEP, False)}
    return r | {n: Y.look(pn, s, can, None, first, 60 // k, False, k=k, fee="free", take=x) for n, (x, k) in WIDE.items()} | {MARKET: Y.index(pn, first)}


def safest(old, new):
    """第三十五輪登記的規則。"""
    keep = lambda r, n: (r[n]["yearly"] >= r[NOW]["yearly"] * 2 / 3, r[n]["drawdown"] >= r[NOW]["drawdown"] - .01); ok = [n for n in WIDE if all(keep(old, n))]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: old[n]["good_year"]); a, b = new[best], new[NOW]; return N.decide(best, NOW, {"每宗勝率高至少 10 點": a["net_win"] >= b["net_win"] + .1} | dict(zip(("每年回報至少有現有的三分之二", "平均最大跌幅不差超過 1 點"), keep(new, best))) | {"任何一年賺錢的機會不低於現有": a["good_year"] >= b["good_year"]})


def rough(p):
    r = {}
    for way in (QUICK, HIGH):
        hold, take, cost = WAYS[way]; two, crowd = E.picks(p, hold); r[way] = {n: deal(p, two, crowd, None, hold, take, cost, **k) for n, k in CASES.items()}
    return r


def yearly(p):
    """按買入日計，每一年的成績。count：有幾多年高於某個水平。"""
    r = {}
    for way, (hold, take, cost) in WAYS.items():
        two, crowd = E.picks(p, hold); have = sorted({str(d)[:4] for d in p.b.days[two[0]]}); x = deal(p, two, crowd, {y: (f"{y}-01-01", f"{int(y) + 1}-01-01") for y in have}, hold, take, cost)
        x = {y: {k: v[k] for k in ("net_win", "net", "pool_win", "pool_net", "tail", "pool_tail", "held", "trades")} for y, v in x.items()}; r[way] = dict(years=x, count=dict(years=len(x), win_over_half=sum(v["net_win"] > .5 for v in x.values()), win_over_crowd=sum(v["net_win"] > v["pool_win"] for v in x.values()), made_money=sum(v["net"] > 0 for v in x.values()), more_than_crowd=sum(v["net"] > v["pool_net"] for v in x.values()), worst_win=min(v["net_win"] for v in x.values())))
    return r


def show(r, title=""):
    pct = lambda x: f"{100 * x:+.2f}%"
    for n, v in r.items():
        if isinstance(v, dict) and "net_win" in v and "pool_tail" in v:
            print(f"{title}{n}：勝率 {100 * v['net_win']:.1f}%（{100 * v['pool_win']:.1f}%） 每宗 {pct(v['net'])}（{pct(v['pool_net'])}" + (f"，t {v['net_t']:.2f}" if "net_t" in v else "") + f"） 最差一成 {pct(v['tail'])}（{pct(v['pool_tail'])}）" + (f" 持有 {v['held']:.1f} 日" if "held" in v else "") + f" {v['trades']} 宗")
        elif isinstance(v, dict) and "extra" in v:
            print(f"{title}{n}：{pct(v['extra'])}（t {v['t']:.2f}）")
        elif isinstance(v, dict) and n != "verdict" and any(isinstance(x, dict) for x in v.values()):
            show(v, f"{title}{n}｜")
        else:
            print(f"{title}{n}：", v)


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["earnings", "moment", "train", "ai", "curve", "year", "wide", "rough", "yearly", "risk", "scale"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--ai"); ap.add_argument("--goal", choices=["win", "gain", "loss"], default="win"); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args()
    if a.stage == "train":
        train(a.data, a.out, a.ai, a.goal, a.seed)
    elif a.stage == "year":
        x = {n: v["after"] for n, v in W.account(a.data, a.out, a.span, YEAR).items()}; E.merge({f"year_{a.span}": x}); show(x)
    elif a.stage in ("wide", "scale"):
        x = dict(wide=wide, scale=scale)[a.stage](a.data, a.out, a.span); r = E.merge({f"{a.stage}_{a.span}": x})
        for n, v in x.items():
            print(n, {k: round(100 * z, 1) if k != "trades" else round(z, 1) for k, z in v.items()})
        if {f"{a.stage}_old", f"{a.stage}_new"} <= set(r):
            v = dict(wide=safest, scale=timed)[a.stage](r[f"{a.stage}_old"], r[f"{a.stage}_new"]); E.merge({f"{a.stage}_verdict": v}); print(v)
    else:
        p = N.Pool(a.data, a.out)
        if a.stage in ("ai", "risk"):
            f = np.load(f"{a.data}/rows.npz"); t, i = f["t"], f["i"]; V = []
            for goal in ("win", "gain") if a.stage == "ai" else ("loss",):
                g = np.full(p.b.full.shape, np.nan); g[t, i] = np.mean([np.load(f"{a.ai}/{goal}{s}.npy") for s in M.SEEDS], axis=0); V.append(g)
            x = (compare if a.stage == "ai" else risk)(p, *V)
        else:
            x = dict(earnings=lambda: earnings(p, a.out), moment=lambda: moment(p), curve=lambda: curve(p), rough=lambda: rough(p), yearly=lambda: yearly(p))[a.stage]()
        E.merge({a.stage: x}); show(x)
