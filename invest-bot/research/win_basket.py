"""短線勝率研究，第五十至五十三輪改進：更正漏計的公司，以及籃子版怎樣才最穩陣。規則見 WIN_RATE.md「第五十至五十三輪改進」。

用法：python win_basket.py fix    --data win_data 的輸出 --out win_filings 的輸出      第五十輪：補回之後被收購或倒閉的公司，逐宗比較
      python win_basket.py path   … --span old 或 new                                第五十輪：現有做法及穩守組合的戶口
      python win_basket.py crash  … --span 2000 或 2008                              第五十輪：兩次大跌市
      python win_basket.py cover  …                                                 第五十一輪：三十年的保險，只作描述
      python win_basket.py ways   … --span old 或 new                                第五十二輪：一次過買還是分開買，行業上限
      python win_basket.py goal   … --span old 或 new                                第五十三輪：整籃止賺
      python win_basket.py daily  …                                                 第五十三輪：每個交易日都當作買入日，以及一年後的判斷有多可靠
結果寫入 results/win_rate_basket.json。
"""
import argparse, fcntl, json, os, warnings
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import win_entry as E, win_filings_test as T, win_next as N, win_quick as Q, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW, FREE, MARKET, KEEP = N.OLD, N.NEW, N.NOW, Q.FREE, Q.MARKET, S.KEEP; BEFORE, AFTER = "原本（漏計）", "更正之後"
WHOLE, SEEDS = {"1996-06 至 2026": ("1996-06-03", "2100-01-01"), "1996-06 至 2009-08": ("1996-06-03", "2009-09-01"), "2009-09 至 2026": ("2009-09-01", "2100-01-01")}, 60                         # 第五十一輪
DAILY = "每 6 日買 1 隻（現有）"; BUYS = {DAILY: {}, "每 12 日買 2 隻": dict(starts=[n // 2 * 12 for n in range(10)], again=True), "每 30 日買 5 隻": dict(starts=[n // 5 * 30 for n in range(10)], again=True), "一次過買 10 隻": dict(starts=[0] * 10, again=True)}; TIMES = {"一次過買 10 隻": 4, "每 30 日買 5 隻": 8, "每 12 日買 2 隻": 21, DAILY: 42}   # 每年大約有多少個買賣日
CAP = "每 6 日買 1 隻，同一行業最多 3 隻"                                                                          # 第五十二輪；again：人手操作時，到期的股票仍然是最低的 10 隻就可以繼續持有，計算之前決定
NONE, GOALS = "沒有目標，持有滿 60 日", {"整籃升 3% 就賣": .03, "整籃升 5% 就賣": .05, "整籃升 8% 就賣": .08}                   # 第五十三輪


# ---------------------------------------------------------------- 共用

def whole(b):
    """更正：之後除牌的公司早年只有收市價，不再因此篩走。沒有最高、最低價就用收市價代替；沒有開市價時，共用程式本身會用收市價。b：win_data 的市況，或者 win_rate.Panel。"""
    b.full = b.ok.copy(); b.AH, b.AL = (np.where(np.isfinite(x), x, b.AC) for x in (b.AH, b.AL)); return b


def fair(data):
    """更正之後可以選的公司（未計沽空數據）：較平穩的一半、不是幾乎不動。r_vol60 本身已經是全部公司的名次。"""
    return lambda pn: whole(pn).full & H.moving(pn.AC) & (pn.grid(np.load(f"{data}/r_vol60.npy").astype(float)) <= .5)


def prepare(data, out, until=None):
    pn = R.Panel(data, until); s = H.ratio(np.load(f"{out}/short.npy")[:, :pn.T].astype(float)); return pn, s, fair(data)(pn) & np.isfinite(s)


def merge(r):
    p = f"{HERE}/results/win_rate_basket.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 第五十輪

def fix(data, out):
    """低沽空版逐宗：原本與更正之後，並列出最低五分之一的額外回報。"""
    r = {}
    for name, change in ((BEFORE, lambda b: b), (AFTER, whole)):
        p = N.Pool(data, out, fix=change); r[name] = {}
        for way, hold, take, cost in (("持有滿 60 日，IBKR 收費", 60, 9., N.COST), ("持有滿 20 日，IBKR 收費", 20, 9., N.COST), ("升 4% 就賣，最多 20 日，免佣券商", 20, .04, FREE)):
            r[name][way] = Q.deal(p, *E.picks(p, hold), None, hold, take, cost)
        r[name]["可以選的公司"] = {k: float(p.can[z].sum(1).mean()) for k, z in N.inside(p.b.days, N.TWO | E.LATE).items()}
        for hold in (60, 20):
            d = H.Group(p.b.days, p.b.full, p.y[hold], p.short, p.vol, p.moves, hold).gap(); r[name][f"最低五分之一的額外回報，{hold} 日"] = {k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], hold)) for k, z in N.inside(p.b.days, N.TWO | E.LATE).items()}
    return r


def path(data, out, span):
    """更正之後的戶口：現有做法，以及第四十八輪的穩守組合。"""
    first, until = H.SPLIT[span]; pn, s, can = prepare(data, out, until); return {NOW: Y.look(pn, s, can, None, first, Y.STEP, False), "10 隻，投入 75%": Y.look(pn, s, can, None, first, 6, False, k=10, fee="free", part=np.full(pn.T, .75)), MARKET: Y.index(pn, first)}


# ---------------------------------------------------------------- 第五十一輪

def cover(data, seeds=SEEDS):
    """隨便買 10 隻，每 6 個交易日買一隻：五種做法，三段時間。每個隨機組合由不同日子開始，每段的第一日重新由 1 計起。"""
    pn = R.Panel(data); can = fair(data)(pn); low, i0 = S.under(pn), int(np.searchsorted(pn.days, "1996-06-03")); flat = lambda x: dict(part=np.full(pn.T, x)); base = dict(k=10, step=6, fee="free")
    ways = {"任何時候都買": {}, "標普 500 低於 200 日線：不買新的": dict(stop=low), "標普 500 低於 200 日線：全部賣出": dict(stop=low, leave=low), "投入 75%": flat(.75), "投入 50%": flat(.5)}

    def judge(v, a):
        r = {}
        for n, (x, y) in WHOLE.items():
            z = (pn.days[a:] >= x) & (pn.days[a:] < y); w = v[z]; year = w[252:] / w[:-252] - 1; r[n] = [(w[-1] / w[0]) ** (252 / (len(w) - 1)) - 1, (w / np.maximum.accumulate(w) - 1).min(), (year > 0).mean(), np.quantile(year, .1), year.min()]
        return r

    def one(seed):
        s = np.random.default_rng(seed).random(can.shape, np.float32).astype(float); a = i0 + seed % Y.SHIFTS; ready = 6 * 9 - 1; return [judge(Y.ladder(pn, s, can, None, a, **base | way)[0][ready:], a + ready) for way in ways.values()]
    with ThreadPoolExecutor(4) as pool:
        x = list(pool.map(one, range(seeds)))
    keys = ("yearly", "drawdown", "good_year", "bad_year", "worst_year"); r = {w: {n: dict(zip(keys, map(float, np.mean([y[j][n] for y in x], 0)))) for n in WHOLE} for j, w in enumerate(ways)}
    return r | {MARKET: {n: dict(zip(keys, map(float, v))) for n, v in judge(pn.AC[i0:, pn.spy], i0).items()}}


# ---------------------------------------------------------------- 第五十二輪

def ways(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = prepare(data, out, until); kind = T.industry(T.Panel(data, out)); go = lambda spread=False, **k: Y.look(pn, s, can, kind, first, 6, spread, k=10, fee="free", **k)
    return {n: go(**k) for n, k in BUYS.items()} | {CAP: go(True, most=3), MARKET: Y.index(pn, first)}


def simplest(old, new):
    """第五十二輪登記的規則：較簡單的買法。"""
    ok = [n for n in TIMES if n != DAILY and all(x[n][m] >= x[DAILY][m] - .02 for x in (old, new) for m in ("good_year", "drawdown"))]; best = min(ok, key=TIMES.get) if ok else DAILY; return dict(chosen=best, fits=ok, result="可以代替現有做法" if ok else "保留現有做法")


def capped(old, new):
    """第五十二輪登記的規則：行業上限。"""
    return N.decide(CAP, DAILY, {f"{n}：平均最大跌幅細至少 2 點": x[CAP]["drawdown"] >= x[DAILY]["drawdown"] + .02 for n, x in ((OLD, old), (NEW, new))} | {f"{n}：任何一年賺錢的機會沒有較低": x[CAP]["good_year"] >= x[DAILY]["good_year"] for n, x in ((OLD, old), (NEW, new))})


# ---------------------------------------------------------------- 第五十三輪

def bundle(pn, score, can, start, goal=9., k=10, hold=60, side=FREE / 2):
    """一次過買 score 最低的 k 隻，金額相同；收市時整籃升幅達到 goal，下一個開市全部賣出，否則持有滿 hold 日。賣出的同一個開市買下一籃。傳回每日總值（由 start 起，開始時是 1）及紀錄（買入日, 賣出日, 扣費後回報）。"""
    v, cash, t, log = np.ones(pn.T - start), 1., start, []; price = lambda d, i: np.where(np.isnan(pn.AO[d, i]), pn.AC[d, i], pn.AO[d, i])
    while t < pn.T:
        s = np.where(can[t - 1] & pn.trade[t], score[t - 1], np.inf); i = np.argpartition(s, k)[:k]
        if not np.isfinite(s[i]).all():
            v[t - start:] = cash; t += 1; continue
        p = price(t, i); gain = (pn.AC[t:min(t + hold, pn.T), i] / p).mean(1); hit = np.flatnonzero(gain[:hold - 1] - 1 >= goal); x = t + (int(hit[0]) + 1 if len(hit) else hold); put = cash * (1 - side); v[t - start:min(x, pn.T) - start] = put * gain[:x - t]
        if x >= pn.T:
            break
        out = float((price(x, i) / p).mean()) * (1 - side); cash = put * out; log.append((t, x, (1 - side) * out - 1)); t = x
    return v, log


def account(pn, score, can, first, goal, shifts=60):
    i0, r = int(np.searchsorted(pn.days, first)), []
    for j in range(shifts):
        v, log = bundle(pn, score, can, i0 + j, goal); w = np.array([x[2] for x in log]); year = v[252:] / v[:-252] - 1; r.append(dict(net_win=(w > 0).mean(), net=w.mean(), trades=len(w), held=np.mean([x[1] - x[0] for x in log]), yearly=v[-1] ** (252 / len(v)) - 1, drawdown=(v / np.maximum.accumulate(v) - 1).min(), good_year=(year > 0).mean(), bad_year=np.quantile(year, .1)))
    return {m: float(np.mean([x[m] for x in r])) for m in r[0]}


def goal(data, out, span, seeds=24):
    first, until = H.SPLIT[span]; pn, s, can = prepare(data, out, until); r = {}
    for n, g in ({NONE: 9.} | GOALS).items():
        with ThreadPoolExecutor(4) as pool:
            x = list(pool.map(lambda q: account(pn, np.random.default_rng(q).random(can.shape), can, first, g, 6), range(seeds)))
        r[n] = account(pn, s, can, first, g) | {"隨便買": {m: float(np.mean([v[m] for v in x])) for m in x[0]}}
    return r | {MARKET: Y.index(pn, first)}



def daily(p, sizes=(10,), rises=(.03,), hold=60, draws=20, fee=FREE / 2, spans=None):
    """每個交易日都當作買入日的整籃止賺，與虛擬交易的計分方法相同。對照：同一範圍隨機抽同樣隻數，用同一個賣出方法。"""
    b, r = p.b, {}; spans = N.TWO | E.LATE if spans is None else spans; T = len(b.days); g = p.group(hold); O = np.where(np.isfinite(b.AO), b.AO, b.AC).astype(float); start = int(np.searchsorted(b.days, H.FIRST)); ts = [t for t in range(start, T - hold - 2) if g.can[t].sum() > 30]; z = N.inside(b.days, spans)
    keep = lambda g: (1 - fee) ** 2 * (1 + g) - 1

    def sell(t, i, rise):
        """t：訊號日；i：每行一籃。傳回（扣費後回報, 持有日數）。"""
        q = O[t + 1][i]; path = (b.AC[t + 1:t + hold][:, i] / q).mean(2); hit = path - 1 >= rise; first = np.where(hit.any(0), hit.argmax(0) + 1, hold); return keep((O[t + 1 + first][np.arange(len(first))[:, None], i] / q).mean(1) - 1), first

    def one(t, k, rise):
        c = np.flatnonzero(g.can[t]); luck = np.random.default_rng(t); i = np.vstack([c[np.argsort(p.short[t, c], kind="stable")[:k]]] + [luck.choice(c, k, replace=False) for _ in range(draws)]); v, held = sell(t, i, rise); return v[0], held[0], v[1:].mean(), (v[1:] > 0).mean()
    for k in sizes:
        for rise in rises:
            with ThreadPoolExecutor(4) as pool:
                x = np.array(list(pool.map(lambda t: one(t, k, rise), ts)))
            v = np.full((4, T), np.nan); v[:, ts] = x.T; r[f"{k} 隻，升 {100 * rise:g}% 就賣"] = {n: dict(net_win=float((v[0, q & np.isfinite(v[0])] > 0).mean()), net=float(np.nanmean(v[0, q])), held=float(np.nanmean(v[1, q])), luck=float(np.nanmean(v[2, q])), luck_win=float(np.nanmean(v[3, q])), win_t=H.apart(np.where(np.isfinite(v[0]), (v[0] > 0) - v[3], np.nan)[q], hold), net_t=H.apart((v[0] - v[2])[q], hold), gain=float(v[0, q & (v[0] > 0)].mean()), loss=float(v[0, q & (v[0] <= 0)].mean()), days=int(np.isfinite(v[0, q]).sum())) for n, q in z.items()}
    return r



def trust(p, times=200, rise=.03, k=10, hold=60, draws=20):
    """滿一年時，「勝率及每籃平均都高過隨機對照」分不分得出真假。沒有用的模型：把沽空比例的紀錄隨機調換公司。與第四十五輪相同，只計已滿 60 日的批次。"""
    b = p.b; T = len(b.days); g = p.group(hold); O = np.where(np.isfinite(b.AO), b.AO, b.AC).astype(float); start = int(np.searchsorted(b.days, H.FIRST)); ts = [t for t in range(start, T - hold - 2) if g.can[t].sum() > 30]; names = np.flatnonzero(b.full.any(0)); firms = [np.arange(b.full.shape[1]) for _ in range(times)]
    for n, f in enumerate(firms):
        f[names] = np.random.default_rng(n).permutation(names)
    firms = np.array([np.arange(b.full.shape[1])] + firms)

    def one(t):
        c = np.flatnonzero(g.can[t]); s = np.where(np.isfinite(p.short[t][firms[:, c]]), p.short[t][firms[:, c]], np.inf); luck = np.random.default_rng(t); i = np.vstack([c[np.argpartition(s, k, axis=1)[:, :k]]] + [luck.choice(c, k, replace=False)[None] for _ in range(draws)])
        q = O[t + 1][i]; path = (b.AC[t + 1:t + hold][:, i] / q).mean(2); hit = path - 1 >= rise; first = np.where(hit.any(0), hit.argmax(0) + 1, hold); v = (1 - FREE / 2) ** 2 * (O[t + 1 + first][np.arange(len(first))[:, None], i] / q).mean(1) - 1; return v
    with ThreadPoolExecutor(4) as pool:
        x = np.array(list(pool.map(one, ts)))
    full = np.full((T, x.shape[1]), np.nan); full[ts] = x; good = np.isfinite(full[:, 0]); total = lambda v: np.vstack([np.zeros(v.shape[1]), np.cumsum(np.where(good[:, None], v, 0), 0)]); n = S.YEAR - hold; t = np.arange(start, T - S.YEAR); count = total(good[:, None].astype(float)); m = lambda v: (lambda c: (c[t + n] - c[t]) / np.maximum(count[t + n] - count[t], 1))(total(v))
    win, net = m((full > 0).astype(float)), m(np.nan_to_num(full)); a = times + 1; both = (win[:, :a] > win[:, a:].mean(1, keepdims=True)) & (net[:, :a] > net[:, a:].mean(1, keepdims=True)); r = {}
    for name, z in {"全部開始日": np.ones(len(t), bool), "2018-08 之後開始": b.days[t] >= N.TWO[NEW][0]}.items():
        true, fake = float(both[z, 0].mean()), float(both[z, 1:].mean()); r[name] = dict(true=true, fake=fake, real=true / (true + fake), win=float(win[z, 0].mean()), low=float(np.quantile(win[z, 0], .1)), lose_year=float((net[z, 0] <= 0).mean()))
    return r


def bundled(old, new):
    """第五十三輪登記的規則。"""
    ok = [n for n in GOALS if old[n]["net_win"] >= old[NONE]["net_win"] + .05]
    if not ok:
        return KEEP
    best = max(ok, key=lambda n: S.worth(old[n])); a, c = new[best], new[NONE]
    return N.decide(best, NONE, {"整籃勝率高至少 5 點": a["net_win"] >= c["net_win"] + .05, "每年回報除以跌幅不低於沒有目標": S.worth(a) >= S.worth(c), "任何一年賺錢的機會不低於沒有目標": a["good_year"] >= c["good_year"], "每籃平均高過隨便買用同一個目標": a["net"] > a["隨便買"]["net"]})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["fix", "path", "crash", "cover", "ways", "goal", "daily"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=list(S.CRASH), default="old"); a = ap.parse_args(); q = lambda x: {k: q(v) for k, v in x.items()} if isinstance(x, dict) else round(x, 4)
    if a.stage in ("fix", "cover", "daily"):
        whole_pool = lambda: N.Pool(a.data, a.out, fix=whole); x = fix(a.data, a.out) if a.stage == "fix" else cover(a.data) if a.stage == "cover" else (lambda p: daily(p) | dict(trust=trust(p)))(whole_pool()); merge({a.stage: x})
    else:
        x = S.crash(a.data, a.span, fair=fair(a.data)) if a.stage == "crash" else dict(path=path, ways=ways, goal=goal)[a.stage](a.data, a.out, a.span); r = merge({f"{a.stage}_{a.span}": x})
        for stage, rules in (("ways", (("simple", simplest), ("cap", capped))), ("goal", (("goal", bundled),))):
            if a.stage == stage and {f"{stage}_old", f"{stage}_new"} <= set(r):
                [print(merge({f"{n}_verdict": f(r[f"{stage}_old"], r[f"{stage}_new"])})[f"{n}_verdict"]) for n, f in rules]
    [print(n, q(v)) for n, v in x.items()]
