"""短線勝率研究，第五、六、九、十、十一輪改進：分開日子買入、分散行業；三項資料合計；更平穩的股票及多一兩隻；大市轉差時減少風險；止賺及止蝕。規則見 WIN_RATE.md。

用法：python win_steady.py ladder --data win_data 的輸出 --out win_filings 的輸出 --span old 或 new      第五輪：更穩守的買入方法
      python win_steady.py three  --data … --out …                                                  第六輪：三項資料合計，持有 60 日
      python win_steady.py calmer --data … --out … --span old 或 new                                第九輪：更平穩的股票、多一兩隻股票
      python win_steady.py safer  --data … --out … --span old 或 new                                第十輪：大市轉差時停買或離場
      python win_steady.py exits  --data … --out … --span old 或 new                                第十一輪：止賺及止蝕
      python win_steady.py daily  --data … --out …                                                  核實第九、十一輪：每一個交易日都當作買入日
"""
import argparse, fcntl, heapq, json, os, warnings
import numpy as np, pandas as pd
import win_blend as B, win_data as D, win_filings_test as T, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); HOLD, STEP, SHIFTS = 60, 30, 60           # 持有日數；兩注相隔的日數；由幾多個不同日子開始
WAYS = {"原本": (0, False), "分開日子": (STEP, False), "不同行業": (0, True), "兩樣都做": (STEP, True)}
CALM, SIZES, NOW = (.5, .3, .2), (2, 3, 4), "最平穩 50%，2 隻"
SAME = "現有：任何時候都買"
PLAIN, EXITS = "現有：揸滿 60 日", {"止賺 5%": (.05, 0), "止賺 10%": (.1, 0), "止賺 15%": (.15, 0), "止賺 20%": (.2, 0), "止蝕 10%": (0, .1), "止蝕 15%": (0, .15), "止蝕 20%": (0, .2), "止賺 10%，止蝕 10%": (.1, .1), "止賺 15%，止蝕 15%": (.15, .15), "止賺 20%，止蝕 20%": (.2, .2)}


def target(pn, t, e, i, p, take, cut):
    """t 日開市以 p 買入之後，e 日開市之前第一次到價的日子及成交價；沒有到價就傳回 None。"""
    on = pn.trade[t:e, i]; down = on & (pn.AL[t:e, i] <= p * (1 - cut)) if cut else np.zeros(e - t, bool); up = on & (pn.AH[t:e, i] >= p * (1 + take)) if take else np.zeros(e - t, bool); hit = down | up
    if not hit.any():
        return None
    x = int(np.argmax(hit)); o = pn.AO[t + x, i] if x and np.isfinite(pn.AO[t + x, i]) else p; return t + x, float(min(o, p * (1 - cut)) if down[x] else max(o, p * (1 + take)))


def ladder(pn, score, can, kind, start, step=0, spread=False, k=2, hold=HOLD, capital=R.CAPITAL, stop=None, leave=None, take=0., cut=0., fee="ibkr", part=None, ways=None, wait=False, starts=None, most=1, again=False, keep=False):
    """k 注各自獨立：第 n 注在 start + n × step 那日開市買入，持有 hold 日後在開市賣出，同一個開市再買下一隻。score 愈細愈先買，用前一日收市的資料。
    spread：不可以與其他注正在持有的股票屬於同一行業。stop：前一日收市有警號就不買；leave：收市有警號，下一個開市就賣出。
    take、cut：盤中止賺及止蝕（0 代表不設），同一日兩個價位都到，當作先止蝕。fee：ibkr 或 free（免佣券商），或者（每邊百分比, 0）。part：每日收市時決定的投入比例，餘下的留作現金。ways：期滿之前的盤中賣出，可以分幾次，傳回 [(日子, 成交價, 份額)]。wait：盤中賣出之後，等到原定期滿那日才再買（第四十四輪用）。starts：每一注在 start 之後第幾日買入，代替 n × step；most：spread 時同一行業最多幾隻；again：當日期滿的股票可以即時再買（第五十二輪用）；keep：再買的正好是期滿的那一隻，就當作繼續持有，不付收費（第五十九輪用，每宗的扣費後回報仍然照計收費）。傳回每日總值（由 start 起）及交易紀錄（買入日, 賣出日, 公司, 未扣費, 扣費後）。"""
    pct, usd = fee if isinstance(fee, tuple) else R.costs(capital)[fee]; full = [None] * k; stake = capital * R.FX / k; cash = [stake] * k; V = np.full((k, pn.T - start), stake); have = [(-1, -1)] * k; until = {}; log = []; todo = [(start + (n * step if starts is None else starts[n]), n) for n in range(k)]
    while todo:
        t, n = heapq.heappop(todo)
        if t >= pn.T:
            continue
        if stop is not None and stop[t - 1]:
            V[n, t - start:] = cash[n]; heapq.heappush(todo, (t + 1, n)); continue
        s = np.where(can[t - 1], score[t - 1], np.nan); others = [i for m, (i, e) in enumerate(have) if m != n and e > t]
        s[[i for i, e in until.items() if e >= t + again]] = np.nan                                              # 昨日收市時仍持有的，今日不會再買
        if spread and others:
            s[np.isin(kind, np.flatnonzero(np.bincount(kind[others]) >= most))] = np.nan
        i = int(np.nanargmin(s)) if np.isfinite(s).any() else -1
        if i < 0 or not pn.trade[t, i]:
            V[n, t - start:] = cash[n]; heapq.heappush(todo, (t + 1, n)); continue
        p = pn.AC[t, i] if np.isnan(pn.AO[t, i]) else pn.AO[t, i]; v = cash[n] * (1. if part is None else part[t - 1]); c = R.fee(v, v / pn.PX[t, i], pct, usd); v = min(v, cash[n] - c); v, c, cash[n] = (full[n][0], 0., cash[n] + full[n][1]) if keep and have[n] == (i, t) and full[n] else (v, c, cash[n]); left = cash[n] - v - c; q = v / p; e = t + hold
        if leave is not None and leave[t:e - 1].any():
            e = t + int(np.argmax(leave[t:e - 1])) + 1
        while e < pn.T and e <= pn.last[i] and not pn.trade[e, i]:                                        # 停牌：等下一個真實成交價
            e += 1
        hit = target(pn, t, min(e, pn.T), i, p, take, cut) if take or cut else None
        if hit:                                                                                           # 盤中賣出，下一個開市再買另一隻
            x, out = hit; w = q * out; f = R.fee(w, w / pn.PX[x, i], pct, usd); V[n, t - start:x - start] = left + q * pn.AC[t:x, i]; cash[n] = left + w - f; V[n, x - start:] = cash[n]; have[n] = (i, x); until[i] = e; log.append((t, x, i, out / p - 1, (w - f) / (v + c) - 1)); heapq.heappush(todo, (max(e, x + 1) if wait else x + 1, n)); continue
        a, rest, got, back = t, 1., 0., 0.                                                               # 由哪日起、餘下份額、已收回的錢、已收回的部分佔買入價多少
        for x, out, part_sold in ways(pn, t, min(e, pn.T), i, p) if ways else ():
            V[n, a - start:x - start] = left + got + rest * q * pn.AC[a:x, i]; w = q * part_sold * out; got += w - R.fee(w, w / pn.PX[x, i], pct, usd); back += part_sold * out; rest -= part_sold; a = x
        if rest < 1e-9:                                                                                   # 全部在期滿之前賣出，下一個開市再買另一隻
            cash[n] = left + got; V[n, a - start:] = cash[n]; have[n] = (i, a); until[i] = e; log.append((t, a, i, back / p - 1, got / (v + c) - 1)); heapq.heappush(todo, (max(e, a + 1) if wait else a + 1, n)); continue
        left += got; q *= rest; gone = pn.last[i] < min(e, pn.T - 1); e = int(pn.last[i]) + 1 if gone else e; V[n, a - start:] = left + q * pn.AC[a:, i][:pn.T - a]; have[n] = (i, e); until[i] = e
        if e < pn.T:
            out = pn.AC[e, i] if gone or np.isnan(pn.AO[e, i]) else pn.AO[e, i]; w = q * out; f = 0. if gone else R.fee(w, w / pn.PX[e, i], pct, usd); full[n] = None if gone else (w, f); cash[n] = left + w - f; V[n, e - start:] = cash[n]; log.append((t, e, i, (back + rest * out) / p - 1, (got + w - f) / (v + c) - 1)); heapq.heappush(todo, (e + gone, n))
    return V.sum(0), log


def after(year, qs):
    """任何一年（252 個交易日）之後的升跌，第幾百分位。"""
    return dict(after={f"{100 * q:g}": float(np.quantile(year, q)) for q in qs}) if qs else {}


def look(pn, score, can, kind, first, step, spread, shifts=SHIFTS, k=2, idle=0., qs=(), rate=None, busy=False, **alarm):
    """由 shifts 個相鄰的日子分別開始。全部由最後一注買入那日起計，所以沒有買齊之前的日子不計。idle：一直沒有投入的現金（美元），不計利息。qs：另外列出一年後的百分位。rate：每日 1 單位其他貨幣兌多少美元，用來換算總值。busy：另外列出平均有幾多成時間持有股票（只計已經賣出的）。"""
    i0 = int(np.searchsorted(pn.days, first)); r, every = [], []; ready = max((step * (k - 1) if alarm.get("starts") is None else max(alarm["starts"])) - 1, 0)
    for j in range(shifts):
        v, log = ladder(pn, score, can, kind, i0 + j, step, spread, k, **alarm); held = sum(x[1] - x[0] for x in log) / (k * len(v)); v = v if rate is None else v / rate[i0 + j:]; v = (v[ready:] + idle) / (v[ready] + idle); w = np.array([x[4] for x in log]); year = v[252:] / v[:-252] - 1; every.append(year); r.append(dict(total=v[-1] - 1, yearly=v[-1] ** (252 / len(v)) - 1, drawdown=(v / np.maximum.accumulate(v) - 1).min(), net_win=(w > 0).mean(), net=w.mean(), trades=len(w), good_month=(v[21:] > v[:-21]).mean(), good_quarter=(v[60:] > v[:-60]).mean(), good_year=(year > 0).mean(), bad_year=np.quantile(year, .1)) | (dict(busy=held) if busy else {}))
    return {m: float(np.mean([x[m] for x in r])) for m in r[0]} | dict(worst_tenth=float(np.quantile([x["total"] for x in r], .1)), best_tenth=float(np.quantile([x["total"] for x in r], .9)), worst_drawdown=float(min(x["drawdown"] for x in r))) | after(np.concatenate(every), qs)


def prepare(data, out, until=None, calm=.5):
    pn = R.Panel(data, until); s = H.ratio(np.load(f"{out}/short.npy")[:, :pn.T].astype(float)); return pn, s, pn.full & np.isfinite(s) & H.moving(pn.AC) & (pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)) <= calm)


def index(pn, first, qs=(), rate=None):
    a = int(np.searchsorted(pn.days, first)) - 1; m = pn.AC[a:, pn.spy] / (1. if rate is None else rate[a:]); m = m / m[0]; y = m[252:] / m[:-252] - 1; return dict(yearly=float(m[-1] ** (252 / (len(m) - 1)) - 1), drawdown=float((m / np.maximum.accumulate(m) - 1).min()), good_month=float((m[21:] > m[:-21]).mean()), good_year=float((y > 0).mean()), bad_year=float(np.quantile(y, .1))) | after(y, qs)


def rounds(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = prepare(data, out, until); kind = T.industry(T.Panel(data, out)); return {n: look(pn, s, can, kind, first, *w) for n, w in WAYS.items()} | {"標普 500 指數（比較）": index(pn, first)}


def choose(old, new=None):
    """第五輪登記的規則：勝率不可以低超過 1 點，選平均最大跌幅最小的；確認時跌幅要較小，勝率及每年回報不可以低超過 1 點。"""
    ok = {n: old[n] for n in WAYS if old[n]["net_win"] >= old["原本"]["net_win"] - .01}; best = max(ok, key=lambda n: ok[n]["drawdown"]); r = dict(chosen=best)
    if new:
        a, b = new[best], new["原本"]; r["checks"] = {"最大跌幅較小": a["drawdown"] > b["drawdown"], "勝率沒有低超過 1 點": a["net_win"] >= b["net_win"] - .01, "每年回報沒有低超過 1 點": a["yearly"] >= b["yearly"] - .01}; r["result"] = "採用" if best != "原本" and all(r["checks"].values()) else "保留原本做法"
    return r


def calmer(data, out, span):
    """第九輪：三個平穩程度 × 三個隻數，每注相隔 60 ÷ 隻數 日買入。"""
    first, until = H.SPLIT[span]; r = {}
    for c in CALM:
        pn, s, can = prepare(data, out, until, c); r |= {f"最平穩 {100 * c:.0f}%，{k} 隻": look(pn, s, can, None, first, HOLD // k, False, k=k) for k in SIZES}
    return r


def steadier(old, new=None):
    """第九輪登記的規則：每年回報不可以低超過 3 點，選任何一年賺錢機會最高的；相差少於 0.5 點時選跌幅較小的。"""
    ok = {n: x for n, x in old.items() if x["yearly"] >= old[NOW]["yearly"] - .03}; top = max(x["good_year"] for x in ok.values()); best = max((n for n in ok if ok[n]["good_year"] > top - .005), key=lambda n: ok[n]["drawdown"]); r = dict(chosen=best)
    if new:
        a, b = new[best], new[NOW]; r["checks"] = {"任何一年賺錢的機會較高": a["good_year"] > b["good_year"], "平均最大跌幅較小": a["drawdown"] > b["drawdown"], "每宗勝率沒有低超過 1 點": a["net_win"] >= b["net_win"] - .01}; r["result"] = "採用" if best != NOW and all(r["checks"].values()) else "保留現有版本"
    return r


def alarms(pn):
    """第十輪的兩種警號，全部只用當日收市前的指數。"""
    m = pd.Series(pn.AC[:, pn.spy]); v = m.pct_change().rolling(20).std(); return {"標普 500 低於 200 日線": (m < m.rolling(200).mean()).to_numpy(), "大市波幅高": (v > v.rolling(250).quantile(.8)).to_numpy()}


def safer(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = prepare(data, out, until); r = {SAME: look(pn, s, can, None, first, STEP, False)}
    for n, a in alarms(pn).items():
        r |= {f"{n}：停買": look(pn, s, can, None, first, STEP, False, stop=a), f"{n}：離場": look(pn, s, can, None, first, STEP, False, stop=a, leave=a)}
    return r


def calmest(old, new=None):
    """第十輪登記的規則：每年回報不可以低超過 3 點，選平均最大跌幅最小的；確認時跌幅要少至少 3 點，任何一年賺錢的機會不可以較低。"""
    ok = {n: x for n, x in old.items() if x["yearly"] >= old[SAME]["yearly"] - .03}; best = max(ok, key=lambda n: ok[n]["drawdown"]); r = dict(chosen=best)
    if new:
        a, b = new[best], new[SAME]; r["checks"] = {"平均最大跌幅少至少 3 點": a["drawdown"] >= b["drawdown"] + .03, "每年回報沒有低超過 3 點": a["yearly"] >= b["yearly"] - .03, "任何一年賺錢的機會沒有較低": a["good_year"] >= b["good_year"]}; r["result"] = "採用" if best != SAME and all(r["checks"].values()) else "保留現有做法"
    return r


def exits(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = prepare(data, out, until); return {PLAIN: look(pn, s, can, None, first, STEP, False)} | {n: look(pn, s, can, None, first, STEP, False, take=a, cut=b) for n, (a, b) in EXITS.items()}


def surest(old, new=None):
    """第十一輪登記的規則：每年回報至少有現有做法的三分之二，跌幅不可以差超過 1 點，選每宗勝率最高的；確認時勝率要高至少 3 點。"""
    fine = lambda x, a: x["yearly"] >= a["yearly"] * 2 / 3 and x["drawdown"] >= a["drawdown"] - .01; ok = {n: x for n, x in old.items() if fine(x, old[PLAIN])}; best = max(ok, key=lambda n: ok[n]["net_win"]); r = dict(chosen=best)
    if new:
        a, b = new[best], new[PLAIN]; r["checks"] = {"每宗勝率高至少 3 點": a["net_win"] >= b["net_win"] + .03, "每年回報至少有三分之二": a["yearly"] >= b["yearly"] * 2 / 3, "平均最大跌幅沒有差超過 1 點": a["drawdown"] >= b["drawdown"] - .01}; r["result"] = "採用" if best != PLAIN and all(r["checks"].values()) else "保留現有做法"
    return r


def outcomes(pn, t, i, take, cut, cost, hold=HOLD):
    """逐宗計算：t 日收市決定，次日開市買入 i，最多持有 hold 日。傳回（扣費後回報, 持有日數）。"""
    r = np.empty((len(t), 2))
    for n, (d, j) in enumerate(zip(t + 1, i)):
        p = pn.AO[d, j] if np.isfinite(pn.AO[d, j]) else pn.AC[d, j]; e = d + hold; hit = target(pn, d, e, j, p, take, cut); r[n] = (hit[1] / p - 1 - cost, hit[0] - d + 1) if hit else ((pn.AO[e, j] if np.isfinite(pn.AO[e, j]) else pn.AC[e, j]) / p - 1 - cost, hold)
    return r


def daily(data, out):
    """看過第九、十一輪結果之後的核實：每一個交易日都當作買入日，買賣宗數多很多，不受換股先後影響。
    calm：平穩程度及隻數；exits：同一批買入，只改變賣出方法，所以可以逐宗比較。per_day：每宗平均除以平均持有日數（提早賣出可以早些再用資金）。"""
    b = D.load(data); pn = R.Panel(data); s, moves, vol = H.ratio(np.load(f"{out}/short.npy").astype(float)), H.moving(b.AC), D.roll(b.R, 60).std().to_numpy(); q, y = H.place(vol, b.full), D.forward(b, HOLD).astype(float); spans = {"2009-09 至 2018-07": (H.FIRST, H.MIDDLE), "2018-08 至 2026": (H.MIDDLE, H.LAST), "2021 至 2026": ("2021-01-01", H.LAST)}
    calm = {f"最平穩 {100 * c:.0f}%，{k} 隻": H.each_day(H.Group(b.days, b.full & moves & (q <= c), y, s, vol, moves, HOLD), k, R.round_trip(k, *R.costs()["ibkr"]), spans, HOLD) for c in CALM for k in SIZES}
    g = H.Group(b.days, b.full & moves & (q <= .5), y, s, vol, moves, HOLD); t, i = g.pick(g.short, g.can, 2); ok = (np.bincount(t, minlength=len(b.days)) == 2)[t] & (g.can.sum(1) > 30)[t] & (b.days[t] >= H.FIRST); t, i = t[ok], i[ok]; cost = R.round_trip(2, *R.costs()["ibkr"]); base = outcomes(pn, t, i, 0, 0, cost); r = {}
    for n, (take, cut) in ({PLAIN: (0, 0)} | EXITS).items():
        x = outcomes(pn, t, i, take, cut, cost); r[n] = {}
        for span, (a, c) in spans.items():
            z = (b.days[t] >= a) & (b.days[t] < c); v, d = x[z, 0], x[z, 1]; gap = np.bincount(t[z], (v - base[z, 0]) / 2, len(b.days)); on = np.bincount(t[z], minlength=len(b.days)) > 0; gap = np.where(on, gap, np.nan)[(b.days >= a) & (b.days < c)]
            r[n][span] = dict(net_win=float((v > 0).mean()), net=float(v.mean()), days=float(d.mean()), per_day=float(v.mean() / d.mean()), worst=float(np.quantile(v, .05)), change=float((v - base[z, 0]).mean()), change_t=H.apart(gap, HOLD), trades=int(z.sum()))
    z = np.flatnonzero((b.days >= H.FIRST) & (g.can.sum(1) > 30)); m, j = np.nonzero(g.can[z]); m = z[m]; luck = {}                                       # 對照：同一範圍全部公司，逐日平均
    for n in (PLAIN, "止賺 5%", "止賺 10%", "止蝕 10%"):
        x = outcomes(pn, m, j, *EXITS.get(n, (0, 0)), cost); size = np.maximum(np.bincount(m, minlength=len(b.days)), 1); day = [np.bincount(m, v, len(b.days)) / size for v in (x[:, 0] > 0, x[:, 0], x[:, 1])]; luck[n] = {k: dict(net_win=float(w[o].mean()), net=float(v[o].mean()), days=float(d[o].mean())) for k, (a, c) in spans.items() for o in [z[(b.days[z] >= a) & (b.days[z] < c)]] for w, v, d in [day]}
    return dict(calm=calm, exits=r, luck=luck)


def three(data, out):
    """第六輪：每一個交易日都當作買入日，比較兩個評分。"""
    p = T.Panel(data, out); b = D.load(data); low = B.short_items(p)["沽空比例（20 日）"]; both = T.three(p, low); good = p.full & np.isfinite(low) & np.isfinite(both); vol, moves = D.roll(b.R, 60).std().to_numpy(), H.moving(b.AC); can = (B.spread(b, p, np.ones(len(good)), good) == 1) & (H.place(vol, b.full) <= .5) & moves; y = D.forward(b, HOLD).astype(float); spans = {"2011-01 至 2018-07": ("2011-01-01", "2018-08-01"), "2018-08 至 2026": ("2018-08-30", "2027-01-01")}; r = {}
    for n, v in (("只用沽空比例低", low), ("三項合計", both)):
        g = H.Group(b.days, can, y, -B.spread(b, p, v, good), vol, moves, HOLD)
        for way, (k, fee) in list(H.WAYS.items())[::2]:
            r[f"{way}｜{n}"] = H.each_day(g, k, R.round_trip(k, *R.costs()[fee]), spans, HOLD)
    a, c = (r[f"2 隻，IBKR 收費｜{n}"] for n in ("三項合計", "只用沽空比例低")); r["result"] = "有改善，值得用新數據驗證" if all(a[k][m] > c[k][m] for k in spans for m in ("net_win", "net")) else "沒有改善"; return r


def merge(new):
    with open(f"{HERE}/results/win_rate_steady.json", "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); old = f.read(); r = (json.loads(old) if old else {}) | new
        if "ladder_old" in r:
            r["ladder_verdict"] = choose(r["ladder_old"], r.get("ladder_new"))
        if "calmer_old" in r:
            r["calmer_verdict"] = steadier(r["calmer_old"], r.get("calmer_new"))
        if "safer_old" in r:
            r["safer_verdict"] = calmest(r["safer_old"], r.get("safer_new"))
        if "exits_old" in r:
            r["exits_verdict"] = surest(r["exits_old"], r.get("exits_new"))
        f.seek(0); f.truncate(); json.dump(r, f, ensure_ascii=False, indent=1); return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["ladder", "three", "calmer", "safer", "exits", "daily"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args(); q = lambda x: f"{100 * x:.1f}%"
    if a.stage == "daily":
        x = daily(a.data, a.out); merge({"daily": x})
        for n, u in x["calm"].items():
            print(n, "；".join(f"{k} 勝率 {q(z['net_win'])}（平均 {q(z['pool_win'])}，t {z['win_t']:.2f}）每宗 {100 * z['net']:+.2f}%（{100 * z['pool_net']:+.2f}%，t {z['net_t']:.2f}）" for k, z in u.items()))
        for n, u in x["exits"].items():
            print(n, "；".join(f"{k} 勝率 {q(z['net_win'])} 每宗 {100 * z['net']:+.2f}%（改變 {100 * z['change']:+.2f}%，t {z['change_t']:.2f}）揸 {z['days']:.0f} 日，每日 {10000 * z['per_day']:.2f} 點子，最差 5% {q(z['worst'])}" for k, z in u.items()))
        print("同一範圍隨便買一隻：", x["luck"])
    elif a.stage != "three":
        x = dict(ladder=rounds, calmer=calmer, safer=safer, exits=exits)[a.stage](a.data, a.out, a.span); v = merge({f"{a.stage}_{a.span}": x})[f"{a.stage}_verdict"]
        for n, u in x.items():
            print(n, {k: (q(z) if k != "trades" else round(z, 1)) for k, z in u.items()})
        print(v)
    else:
        x = three(a.data, a.out); merge({"three": x})
        for n, u in x.items():
            print(n, u if n == "result" else "；".join(f"{k} 勝率 {q(z['net_win'])}（平均 {q(z['pool_win'])}，t {z['win_t']:.2f}）每宗 {100 * z['net']:+.2f}%（{100 * z['pool_net']:+.2f}%，t {z['net_t']:.2f}）" for k, z in u.items()))
