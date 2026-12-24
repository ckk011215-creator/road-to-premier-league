"""短線勝率研究，第二十至二十五輪改進。規則見 WIN_RATE.md「第二十至二十五輪改進」。

用法：python win_entry.py own   --data win_data 的輸出 --out win_filings 的輸出     第二十輪：沽空比例與自己平常比較
      python win_entry.py entry …                                                第二十一輪：怎樣買入
      python win_entry.py quick …                                                第二十二輪：短炒止賺，最多持有 20 日
      python win_entry.py month …                                                第二十三輪：每月哪一日買入
      python win_entry.py luck  …                                                第二十四輪：試過很多次之後的校正
      python win_entry.py more  … --span old 或 new                              第二十五輪：免佣券商，買多幾隻
結果寫入 results/win_rate_entry.json。
"""
import argparse, fcntl, json, os, warnings
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import numpy as np, pandas as pd
import win_data as D, win_filings_test as T, win_fresh as V, win_next as N, win_rate as R, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); OLD, NEW, NOW = N.OLD, N.NEW, N.NOW; LATE = {"2021 至 2026": ("2021-01-01", H.LAST)}
OWN = {OLD: ("2010-10-01", H.MIDDLE), NEW: N.TWO[NEW]}; OTHERS = ("比自己平常低", "比平常低，再除以平常的波動", "兩樣各一半")
CLOSE, LIMITS = "次日收市", {"限價低 0.5%": .005, "限價低 1%": .01, "限價低 2%": .02, "限價低 3%": .03}
FULL, TAKES = "揸滿 20 日", {"升 3% 就賣": .03, "升 4% 就賣": .04, "升 5% 就賣": .05}
FIRST = V.FIRST; MONTHS = V.BEFORE | {OLD: (H.FIRST, H.MIDDLE), NEW: (H.MIDDLE, H.LAST)}; ANY, TURNS, LONG = "任何一日", {"倒數第 3 個交易日": 3, "倒數第 2 個交易日": 2, "倒數第 1 個交易日": 1}, 25
SIZES = {f"免佣，{k} 隻，持有 {h} 日": (k, h) for h in (60, 20) for k in (2, 5, 10)}; LOW = "沽空比例（20 日）｜低"


# ---------------------------------------------------------------- 共用

def by_day(v, t, days):
    n = np.bincount(t, minlength=days); return np.where(n > 0, np.bincount(t, v, days) / np.maximum(n, 1), np.nan)


def picks(p, hold, can=None, score=None):
    """每一個交易日的買入：評分（預設是沽空比例）最低的 2 隻，以及同一範圍的全部公司（隨便買）。傳回兩組（訊號日, 公司）。"""
    g = p.group(hold, can, score); days = len(g.days); z = (g.can.sum(1) > 30) & (g.days >= H.FIRST); t, i = g.pick(g.short, g.can, 2); ok = (np.bincount(t, minlength=days) == 2)[t] & z[t]; return (t[ok], i[ok]), np.nonzero(g.can & z[:, None])


def tally(days, two, crowd, cost, hold, spans, now=None):
    """two、crowd：（訊號日, 未扣費回報）。每日先平均，再平均。now：現有做法的回報，用來計每宗改變了多少。"""
    n = len(days); mean = lambda x, f: by_day(f(x[1]).astype(float), x[0], n); net, win = (lambda v: v - cost), (lambda v: v > cost); a, w, c, u = mean(two, net), mean(two, win), mean(crowd, net), mean(crowd, win); good = np.isfinite(a) & np.isfinite(c); x = {}
    for k, z in N.inside(days, spans).items():
        g = z & good; t = lambda v: H.apart(np.where(good, v, np.nan)[z], hold); x[k] = dict(net_win=float(w[g].mean()), net=float(a[g].mean()), pool_win=float(u[g].mean()), pool_net=float(c[g].mean()), win_t=t(w - u), net_t=t(a - c), days=int(g.sum()))
        if now is not None:
            d = by_day(two[1] - now[0], two[0], n); x[k] |= dict(change=float(d[g].mean()), change_t=t(d), pool_change=float(by_day(crowd[1] - now[1], crowd[0], n)[g].mean()))
    return x


def price(b, t, i):
    """t 日開市價；沒有開市價就用收市價。"""
    o = b.AO[t, i]; return np.where(np.isfinite(o), o, b.AC[t, i])


# ---------------------------------------------------------------- 第二十輪

def back(x, n):
    return np.vstack([np.full((n, x.shape[1]), np.nan), x[:-n]])


def own(S, short, n=20, long=250, need=190):
    """與自己再之前 250 日（不包括最近 20 日）比較：沽空比例低了多少，以及再除以平常的波動。"""
    gap = short - back(H.ratio(S, long, need), n); sd = back(pd.DataFrame(short).rolling(long, min_periods=need).std().to_numpy(), n); return gap, np.where(sd > 0, gap / np.where(sd > 0, sd, 1), np.nan)


def versions(p, can):
    gap, z = own(p.S, p.short); can = can & np.isfinite(gap) & np.isfinite(z) & np.isfinite(p.short); return can, {NOW: p.short} | dict(zip(OTHERS, (gap, z, 1 - (H.place(-p.short, can) + H.place(-gap, can)) / 2)))


def table(p, can, X, spans):
    """每種資料：最低五分之一的額外回報，以及每次買最低 2 隻，持有 20 日及 60 日。全部用同一批公司。"""
    r = {}
    for n, s in X.items():
        r[n] = {}
        for h in (20, 60):
            g = p.group(h, can, s); d = g.gap(); r[n][f"持有 {h} 日"] = dict(fifth={k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], h)) for k, z in N.inside(p.b.days, spans).items()}, two=H.each_day(g, 2, N.COST, spans, h))
    return r


def compared(p):
    r = table(p, *versions(p, p.can), OWN); return r | dict(verdict=unusual(r))


def unusual(r):
    """第二十輪登記的規則。"""
    best = max(OTHERS, key=lambda n: r[n]["持有 20 日"]["fifth"][OLD]["t"]); a, b = ({h: r[n][f"持有 {h} 日"] for h in (20, 60)} for n in (best, NOW)); t, u = (x[20]["fifth"][NEW]["t"] for x in (a, b))
    return N.decide(best, NOW, {"t 值達到 2.5，而且高於現有": t >= 2.5 and t > u, "持有 20 日的勝率高至少 2 點": a[20]["two"][NEW]["net_win"] >= b[20]["two"][NEW]["net_win"] + .02, "持有 60 日的勝率及每宗平均都不低於現有": all(a[60]["two"][NEW][m] >= b[60]["two"][NEW][m] for m in ("net_win", "net"))})


# ---------------------------------------------------------------- 第二十一輪

def limit(b, t, i, below, wait=5):
    """訊號日 t 收市後，以當日收市價低 below 落限價單，由次日起最多等 wait 日；沒有成交就在最後一日收市買入。傳回（買入價, 是否以限價單成交）。"""
    goal = b.AC[t, i] * (1 - below); paid, done = b.AC[t + wait, i].astype(float), np.zeros(len(t), bool)
    for d in range(1, wait + 1):
        o, on = b.AO[t + d, i], b.trade[t + d, i] & ~done; cheap = on & np.isfinite(o) & (o <= goal); hit = on & ~cheap & (b.AL[t + d, i] < goal); paid = np.where(cheap, o, np.where(hit, goal, paid)); done |= cheap | hit
    return paid, done


def entries(p):
    b, r = p.b, {}
    for h in (60, 20):
        two, crowd = picks(p, h); out = [price(b, t + 1 + h, i) for t, i in (two, crowd)]; now = [e / price(b, t + 1, i) - 1 for e, (t, i) in zip(out, (two, crowd))]; x = {NOW: tally(b.days, (two[0], now[0]), (crowd[0], now[1]), N.COST, h, N.TWO)}
        for n, below in ({CLOSE: None} | LIMITS).items():
            (c, f), (d, _) = ((b.AC[t + 1, i], np.zeros(len(t), bool)) if below is None else limit(b, t, i, below) for t, i in (two, crowd)); x[n] = tally(b.days, (two[0], out[0] / c - 1), (crowd[0], out[1] / d - 1), N.COST, h, N.TWO, now)
            if below is not None:
                for k, z in N.inside(b.days[two[0]], N.TWO).items():
                    x[n][k]["filled"] = float(f[z].mean())
        r[f"持有 {h} 日"] = x
    return r | dict(verdict=cheapest(r["持有 60 日"]))


def cheapest(x):
    """第二十一輪登記的規則。"""
    best = max([n for n in x if n != NOW], key=lambda n: x[n][OLD]["net"]); a, b = x[best], x[NOW]
    return N.decide(best, NOW, {"兩段的每宗平均都高於現有": all(a[k]["net"] > b[k]["net"] for k in N.TWO), "確認段的勝率不低於現有": a[NEW]["net_win"] >= b[NEW]["net_win"], "隨便買亦有改善": a[NEW]["pool_net"] > b[NEW]["pool_net"]})


# ---------------------------------------------------------------- 第二十二輪

def touch(b, t, i, take, hold, dear=0., miss=0., cheap=0., close=False):
    """t 日收市決定，次日開市買入，盤中升到 take 就賣，否則持有滿 hold 日後在開市賣；take 及 hold 都可以每宗不同。
    dear：買入價貴多少；miss：最高價要高過止賺價多少才算成交；cheap：期滿賣出便宜多少（第三十六輪用）；close：改為次日收市買入（第四十二輪用）。與 win_steady.outcomes 相同，但一次過計算。傳回（未扣費回報, 持有日數）。"""
    d = t + 1; p = (b.AC[d, i] if close else price(b, d, i)) * (1 + dear); goal = p * (1 + take); hold = np.broadcast_to(hold, len(t)); out, held, wait = price(b, d + hold, i) * (1 - cheap), hold.copy(), np.ones(len(t), bool)
    for x in range(int(close), int(hold.max(initial=0))):
        hit = wait & (x < hold) & b.trade[d + x, i] & (b.AH[d + x, i] >= goal * (1 + miss)); o = b.AO[d + x, i]; out = np.where(hit, np.maximum(np.where(np.isfinite(o) & (x > 0), o, p), goal), out); held = np.where(hit, x + 1, held); wait &= ~hit
    return out / p - 1, held


def quick(p, hold=20):
    b, (two, crowd), costs, r = p.b, picks(p, hold), {"IBKR 收費": N.COST, "免佣券商": R.round_trip(2, *R.costs()["free"])}, {}
    for n, take in ({FULL: 9.} | TAKES).items():
        (x, held), (y, _) = (touch(b, t, i, take, hold) for t, i in (two, crowd)); r[n] = {}
        for fee, cost in costs.items():
            r[n][fee] = tally(b.days, (two[0], x), (crowd[0], y), cost, hold, N.TWO | LATE)
            for k, z in N.inside(b.days[two[0]], N.TWO | LATE).items():
                r[n][fee][k] |= dict(held=float(held[z].mean()), worst=float(np.quantile(x[z] - cost, .05)))
    return r | dict(verdict={f"{n}，{fee}": useful(r[n][fee]) for n in TAKES for fee in costs})


def useful(x):
    """第二十二輪登記的規則：四項兩段都要符合。"""
    c = {"勝率達到六成": all(x[k]["net_win"] >= .6 for k in N.TWO), "每宗平均高於 0": all(x[k]["net"] > 0 for k in N.TWO), "勝率高於隨便買": all(x[k]["net_win"] > x[k]["pool_win"] for k in N.TWO), "每宗平均高於隨便買": all(x[k]["net"] > x[k]["pool_net"] for k in N.TWO)}; return dict(checks=c, passed=all(c.values()))


# ---------------------------------------------------------------- 第二十三輪

def from_end(days):
    """每個交易日是當月倒數第幾個交易日（1 = 最後一個）。交易日曆早已公布，所以買入時已經知道。"""
    m = pd.Series([str(d)[:7] for d in days]); return (m.groupby(m).transform("size") - m.groupby(m).cumcount()).to_numpy()


def month(p):
    b = p.b; n = len(b.days); left = from_end(b.days); buy = np.append(left[1:], 0); calm = b.full & (H.place(p.vol, b.full) <= .5) & p.moves; y = D.forward(b, LONG).astype(float); gates = {ANY: np.ones(n, bool)} | {k: buy == v for k, v in TURNS.items()}; r = {}
    for k, g in gates.items():
        r[k] = dict(everyone=V.anyone(y, calm & g[:, None], b.days, MONTHS, LONG), low={s: dict(net_win=float(w[z].mean()), net=float(a[z].mean()), days=int(z.sum())) for a, w in [two_a_day(p, y, g)] for s, z in ((s, z & np.isfinite(a)) for s, z in N.inside(b.days, N.TWO).items())})
    was = np.vstack([np.zeros((1, calm.shape[1]), bool), calm[:-1]]) & np.isfinite(b.R.to_numpy()); size = was.sum(1); each = np.where(size > 30, np.where(was, b.R.to_numpy(float), 0).sum(1) / np.maximum(size, 1), np.nan); first = pd.Series([str(d)[:7] for d in b.days]); first = first.groupby(first).cumcount().to_numpy(); turn = (left == 1) | (first < 3)
    r["days"] = {s: {name: float(np.nanmean(each[z & g])) for name, g in (("轉月四日", turn), ("其他日子", ~turn))} for s, z in N.inside(b.days, MONTHS).items()}; return r | dict(verdict=turning(r))


def two_a_day(p, y, gate):
    """低沽空版：gate 的日子買最低 2 隻，扣費後每日的平均及勝率。"""
    g = H.Group(p.b.days, p.can & gate[:, None], y, p.short, p.vol, p.moves, LONG); n = len(p.b.days); t, i = g.pick(g.short, g.can, 2); ok = (np.bincount(t, minlength=n) == 2)[t] & (g.can.sum(1) > 30)[t]; t, i = t[ok], i[ok]; return by_day(y[t, i] - N.COST, t, n), by_day((y[t, i] > N.COST).astype(float), t, n)


def turning(r):
    """第二十三輪登記的規則。"""
    best = max(TURNS, key=lambda n: r[n]["everyone"][FIRST]["net"]); a, b = r[best], r[ANY]
    return N.decide(best, ANY, {"每宗平均都高至少 0.2%": all(a["everyone"][k]["net"] >= b["everyone"][k]["net"] + .002 for k in N.TWO), "勝率都高至少 2 點": all(a["everyone"][k]["net_win"] >= b["everyone"][k]["net_win"] + .02 for k in N.TWO), "低沽空版的每宗平均亦較高": all(a["low"][k]["net"] > b["low"][k]["net"] for k in N.TWO)})


# ---------------------------------------------------------------- 第二十四輪

def two_sides(v, y, full, few=5, many=25):
    """每日：v 最高及最低五分之一的平均，減去當日全部公司的平均。v 是真假值的話，就是「有」及「沒有」。傳回（高, 低）。"""
    can = full & np.isfinite(y) & (np.ones(y.shape, bool) if v.dtype == bool else np.isfinite(v)); n = can.sum(1)
    if v.dtype == bool:
        sides = can & v, can & ~v
    else:
        q = pd.DataFrame(np.where(can, v, np.nan)).rank(axis=1).to_numpy(); m = np.maximum(n, 1)[:, None]; sides = can & (q / m > .8), can & ((n[:, None] + 1 - q) / m > .8)
    every = np.where(can, y, 0).sum(1) / np.maximum(n, 1); return [np.where((c >= few) & (n > many), np.where(s, y, 0).sum(1) / np.maximum(c, 1) - every, np.nan) for s in sides for c in [s.sum(1)]]


def shuffle(X, times=5000, block=60, seed=0):
    """X：日 × 資料，每格是當日的額外回報。假設全部沒有用（減去自己的平均），以 block 日為一段隨機重組，全部資料用相同的日子。
    傳回每項的（平均, t 值, 單獨看的機會, 計入全部資料之後的機會）。"""
    ok = np.isfinite(X); v = np.where(ok, X, 0); mean = v.sum(0) / ok.sum(0); n = len(X); ring = lambda a: np.vstack([np.zeros((1, a.shape[1])), np.cumsum(np.vstack([a, a[:block]]), axis=0)]); s, c = ring(v), ring(ok.astype(float)); g = np.random.default_rng(seed); M = np.empty((times, X.shape[1]))
    for k in range(times):
        a = g.integers(0, n, int(np.ceil(n / block))); M[k] = (s[a + block] - s[a]).sum(0) / np.maximum((c[a + block] - c[a]).sum(0), 1)
    sd = M.std(0); t = mean / sd; Z = (M - mean) / sd; top = np.sort(Z.max(1)); return mean, t, (Z >= t).mean(0), 1 - np.searchsorted(top, t, side="left") / times


_all = {}


def _side(n):
    v = _all["make"][n](); return n, two_sides(v[_all["z"]], _all["y"], _all["full"])


def everything(p, data, out, workers=4):
    """全部試過而可以在 2009-09 至 2026 計算的選股資料。傳回（名稱, 日 × 名稱）。"""
    b = p.b; z = b.days >= H.FIRST; f = np.load(f"{data}/rows.npz"); rows = {k: f[k] for k in "ti"}; shape = b.full.shape; full = b.full
    def grid(v):
        a = np.full(shape, np.nan); a[rows["t"], rows["i"]] = v; return a
    q = T.Panel(data, out); money = T.signals(q)[0]; hit, listed = N.recent(b.names, b.days, out); can, X = versions(p, full); outside = V.outside_share(b, p.S, np.load(f"{out}/multiple.npy")); soon = V.upcoming(V.paid(b))[0]
    make = {f"股價資料 {f}": (lambda f=f: grid(np.load(f"{data}/r_{f}.npy").astype(float))) for f in D.FEATURES} | {f"沽空比例（{n} 日）": (lambda n=n: H.ratio(p.S, n, int(np.ceil(.75 * n)))) for n in N.WINDOWS} | {n: (lambda n=n: np.where(can, X[n], np.nan)) for n in OTHERS} | {n: (lambda n=n: outside[n]) for n in outside} | {f"公告：{name}": (lambda k=k: hit[k]) for k, name in N.KINDS.items()} | {f"財報：{n}": (lambda n=n: grid(money[n])) for n in money} | {"即將派息": lambda: soon}
    _all.update(make=make, z=z, y=p.y[20][z], full=full[z]); names, cols = [], []
    with ProcessPoolExecutor(workers, mp_context=get_context("fork")) as ex:
        for n, (hi, lo) in ex.map(_side, make):
            yes = v_is_flag(n); names += [f"{n}｜{'有' if yes else '高'}", f"{n}｜{'沒有' if yes else '低'}"]; cols += [hi, lo]
    A = np.stack(cols, 1); good = np.isfinite(A).sum(0) >= 500; return [n for n, g in zip(names, good) if g], A[:, good], [n for n, g in zip(names, good) if not g]


def v_is_flag(n):
    return n.startswith("公告：") or n == "即將派息"


def luck(p, data, out):
    names, A, few = everything(p, data, out); mean, t, alone, fair = shuffle(A[: len(A) - 22]); order = np.argsort(-t); j = names.index(LOW); row = lambda k: dict(name=names[k], extra=float(mean[k]), t=float(t[k]), alone=float(alone[k]), corrected=float(fair[k]))
    return dict(tested=len(names), too_few=few, low=row(j) | dict(place=int(np.flatnonzero(order == j)[0]) + 1), best=[row(k) for k in order[:15]], verdict=believe(float(fair[j])))


def believe(x):
    return "仍然可信" if x < .05 else "有跡象，不能排除運氣" if x <= .2 else "不能排除運氣"


# ---------------------------------------------------------------- 第二十五輪

def more(data, out, span):
    first, until = H.SPLIT[span]; pn, s, can = Y.prepare(data, out, until); r = {NOW: Y.look(pn, s, can, None, first, Y.STEP, False)}
    return r | {n: Y.look(pn, s, can, None, first, h // k, False, k=k, hold=h, fee="free") for n, (k, h) in SIZES.items()}


def spread(old, new=None):
    """第二十五輪登記的規則。"""
    calm = lambda a, b: a["drawdown"] >= b["drawdown"] + .03; fine = lambda a, b: a["yearly"] >= b["yearly"] - .01; ok = [n for n in SIZES if calm(old[n], old[NOW]) and fine(old[n], old[NOW])]
    if not ok:
        return dict(chosen=None, checks={}, result="保留現有做法")
    best = max(ok, key=lambda n: old[n]["good_year"])
    if not new:
        return dict(chosen=best)
    a, b = new[best], new[NOW]; return N.decide(best, NOW, {"平均最大跌幅細至少 3 點": calm(a, b), "任何一年賺錢的機會不低於現有": a["good_year"] >= b["good_year"], "每年回報沒有低超過 1 點": fine(a, b)})


# ---------------------------------------------------------------- 輸出

def merge(new):
    with open(f"{HERE}/results/win_rate_entry.json", "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX); f.seek(0); old = f.read(); r = (json.loads(old) if old else {}) | new
        if "more_old" in r:
            r["more_verdict"] = spread(r["more_old"], r.get("more_new"))
        f.seek(0); f.truncate(); json.dump(r, f, ensure_ascii=False, indent=1); return r


def show(r, title=""):
    pct = lambda x: f"{100 * x:+.2f}%"
    for n, v in r.items():
        if not isinstance(v, dict) or n in ("verdict", "days", "low") and "net" not in str(v)[:200]:
            print(title, n, v)
        elif all(isinstance(x, dict) and "net_win" in x for x in v.values()):
            print(title, n, "；".join(f"{k} 勝率 {100 * z['net_win']:.1f}%" + (f"（{100 * z['pool_win']:.1f}%，t {z['win_t']:.2f}）" if "pool_win" in z else "") + f" 每宗 {pct(z['net'])}" + (f"（{pct(z['pool_net'])}，t {z['net_t']:.2f}）" if "pool_net" in z else "") + (f" 改變 {pct(z['change'])}（t {z['change_t']:.2f}；隨便買 {pct(z['pool_change'])}）" if "change" in z else "") + (f" 限價成交 {100 * z['filled']:.0f}%" if "filled" in z else "") + (f" 揸 {z['held']:.1f} 日，最差 5% {pct(z['worst'])}" if "held" in z else "") for k, z in v.items()))
        elif all(isinstance(x, dict) and "extra" in x for x in v.values()):
            print(title, n, "；".join(f"{k} {pct(z['extra'])}（t {z['t']:.2f}）" for k, z in v.items()))
        else:
            show(v, f"{title}{n}｜")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["own", "entry", "quick", "month", "luck", "more"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=["old", "new"], default="old"); a = ap.parse_args()
    if a.stage == "more":
        x = more(a.data, a.out, a.span); v = merge({f"more_{a.span}": x})["more_verdict"]
        for n, u in x.items():
            print(n, {k: round(100 * z, 1) if k != "trades" else round(z, 1) for k, z in u.items()})
        print(v)
    else:
        p = N.Pool(a.data, a.out); x = dict(own=lambda: compared(p), entry=lambda: entries(p), quick=lambda: quick(p), month=lambda: month(p), luck=lambda: luck(p, a.data, a.out))[a.stage](); merge({a.stage: x}); show(x)
