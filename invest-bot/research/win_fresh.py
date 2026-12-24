"""短線勝率研究，第十七至十九輪改進，用新的資料。規則見 WIN_RATE.md「第十七至十九輪改進」。

用法：python win_fresh.py dividend --data win_data 的輸出 --out win_filings 的輸出     第十七輪：買即將派息的公司
      python win_fresh.py offex …                                                  第十八輪：場外成交佔比（要先執行 win_rawprice.py）
      python win_fresh.py fear …                                                   第十九輪：恐慌指數
      python win_fresh.py fees …                                                   收費對照
結果寫入 results/win_rate_next.json。
"""
import argparse, warnings
import numpy as np, pandas as pd
import win_data as D, win_next as N, win_rate as R, win_short as H

OLD, NEW = N.OLD, N.NEW
PAID = {"2003 至 2018-07": ("2003-01-01", H.MIDDLE), NEW: (H.MIDDLE, H.LAST)}
FIRST, WHOLE = "1996-07 至 2009-08", "2009-09 至 2026"; BEFORE = {FIRST: ("1996-07-01", H.FIRST)}
FEAR, GAP = "恐慌指數高於平常才買", "恐慌溢價高於平常才買"
ITEMS = ("場外成交佔比", "場外成交突然增加", "場外沽空佔全部成交")


# ---------------------------------------------------------------- 第十七輪：派息

def paid(b):
    """除息日：已調整股息的升跌，比實際股價的升跌多 0.05% 至 5%。"""
    a, p = b.AC.astype(float), b.PX.astype(float); g = np.zeros(a.shape); g[1:] = (a[1:] / a[:-1]) / (p[1:] / p[:-1]) - 1; return (g > .0005) & (g < .05)


def upcoming(ex, ahead=20, year=252, active=100, quiet=40):
    """t 日收市時：(預計未來 20 個交易日之內會除息, 仍有派息)。只用 t 日或之前的除息紀錄。"""
    T = len(ex); c = np.vstack([np.zeros((1, ex.shape[1]), int), np.cumsum(ex, axis=0)]); t = np.arange(T); between = lambda x, y: c[np.clip(y + 1, 0, T)] - c[np.clip(x, 0, T)]            # x 日至 y 日（包括首尾）的除息次數
    pays = between(t - active + 1, t) > 0; return (between(t - year + 1, t - year + ahead) > 0) & pays & (between(t - quiet + 1, t) == 0), pays


def versus(y, a, c, days, hold, few=5, many=30):
    """每日：a 組平均減去 c 組平均，以及勝率的分別。"""
    ok = np.isfinite(y); ok[len(days) - hold - 2:] = False; a, c = a & ok, c & ok; n, m = a.sum(1), c.sum(1); mean = lambda v, k, z: np.where(k, v, 0).sum(1) / np.maximum(z, 1); return [np.where((n >= few) & (m >= many), mean(v, a, n) - mean(v, c, m), np.nan) for v in (y, (y > 0).astype(float))]


def tell(d, w, days, spans, hold):
    return {k: dict(extra=float(np.nanmean(d[z])), t=H.apart(d[z], hold), win=float(np.nanmean(w[z])), days=int(np.isfinite(d[z]).sum())) for k, z in N.inside(days, spans).items()}


def strong(x):
    """兩段都高於 0，而且兩段的 t 值都達到 2。"""
    return all(v["extra"] > 0 and v["t"] >= 2 for v in x.values())


def dividend(p):
    b = p.b; soon, pays = upcoming(paid(b)); r = dict(right={}, number={})
    for n, h in (("持有 20 日", 20), ("持有 10 日（參考）", 10)):
        y = D.forward(b, h).astype(float); r[n] = tell(*versus(y, b.full & soon, b.full & pays & ~soon, b.days, h), b.days, PAID, h); r[f"{n}，與全部成分股比較"] = tell(*versus(y, b.full & soon, b.full, b.days, h), b.days, PAID, h)
    ex = paid(b); c = np.vstack([np.zeros((1, ex.shape[1]), int), np.cumsum(ex, axis=0)]); T = len(ex); t = np.arange(T); real = c[np.clip(t + 21, 0, T)] - c[t + 1] > 0
    for k, z in N.inside(b.days, PAID).items():
        z = z & (t < T - 21); g = b.full & z[:, None]; r["right"][k] = float(real[g & soon].mean()); r["number"][k] = float((g & soon).sum(1)[z].mean())
    good = strong(r["持有 20 日"]); r["verdict"] = dict(passed=good)
    if good:                                                                                                                                                          # 登記：第一步合格才做
        near = p.can & (H.place(-p.short, p.can) > .8) & soon; new = p.buy(20, near, need=5); g = p.group(20, near); on = (g.can.sum(1) > 5)[:, None]; now = p.buy(20, p.can & on); r["combined"] = {"低沽空，即將派息": new, "現有（同一批日子）": now}; r["verdict"]["result"] = "有改善，值得用新數據驗證" if all(new[k][m] > now[k][m] for k in N.TWO for m in ("net_win", "net")) else "沒有改善"
    return r


# ---------------------------------------------------------------- 第十八輪：場外成交

def outside_share(b, S, times):
    """三項資料。FINRA 的股數以當日實際股數計，所以要乘當日實際股價，再除以全部成交金額。佔比低於 5% 或高於 90% 當作資料有錯。"""
    price = np.nan_to_num(b.PX * np.where(np.isfinite(times), times, 1).astype(float)); DV = np.nan_to_num(b.DV.astype(float)); f = lambda x, n: H.total(np.nan_to_num(x) * price, n) / np.maximum(H.total(DV, n), 1); a = f(S[1], 20); ok = (a > .05) & (a < .9); q = f(S[1], 60); return dict(zip(ITEMS, (np.where(ok, v, np.nan) for v in (a, f(S[1], 5) / np.where(q > 0, q, np.nan), f(S[0], 20)))))


def offex(p, out):
    b = p.b; X = outside_share(b, p.S, np.load(f"{out}/multiple.npy")); y = p.y[20]; full = b.full & np.isfinite(p.short) & np.logical_and.reduce([np.isfinite(v) for v in X.values()]); r = {}
    for n, v in (X | {"沽空比例（現有）": p.short}).items():
        g = H.Group(b.days, full, y, v, p.vol, p.moves, 20); r[n] = tell(g.gap(), g.gap(win=True), b.days, N.TWO, 20)
    now = r["沽空比例（現有）"]; best = ITEMS[2]; return r | dict(verdict=dict(passed=[n for n in ITEMS if strong(r[n])], replace=strong(r[best]) and all(r[best][k]["extra"] > now[k]["extra"] for k in now)))


# ---------------------------------------------------------------- 第十九輪：恐慌指數

def alarm(vix, close, n=250):
    """兩個條件，只用當日或之前的數據。恐慌溢價 = 恐慌指數的平方 − 標普 500 過去 20 日實際波幅的平方（年率）。"""
    v = pd.Series(np.asarray(vix, float)); real = pd.Series(np.asarray(close, float)).pct_change().rolling(20).std() * np.sqrt(252); gap = (v / 100) ** 2 - real ** 2; high = lambda x: (x > x.rolling(n).median()).to_numpy(); return {GAP: high(gap), FEAR: high(v)}, (v.rolling(n).median().notna() & gap.rolling(n).median().notna()).to_numpy()


def anyone(y, can, days, spans, hold, need=30):
    """每日全部可以選的公司的平均（扣費後），即是隨便買。"""
    can = can & np.isfinite(y); can[len(days) - hold - 2:] = False; n = can.sum(1); f = lambda v: np.where(n > need, np.where(can, v, 0).sum(1) / np.maximum(n, 1), np.nan); a, w = f(y - N.COST), f((y > N.COST).astype(float)); return {k: dict(net_win=float(np.nanmean(w[z])), net=float(np.nanmean(a[z])), days=int(np.isfinite(a[z]).sum())) for k, z in N.inside(days, spans).items()}


def gated(p, gates, known):
    """只在符合條件的日子買入：之前用範圍內隨便買（不需要沽空數據），之後用低沽空版。"""
    b = p.b; calm = b.full & (H.place(p.vol, b.full) <= .5) & p.moves; every = {"任何時候": known} | {n: g & known for n, g in gates.items()}; spans = {WHOLE: (H.FIRST, H.LAST)} | N.TWO
    return {n: dict(before=anyone(p.y[60], calm & g[:, None], b.days, BEFORE, 60), after=H.each_day(p.group(60, p.can & g[:, None]), 2, N.COST, spans, 60), share={k: float(g[z].mean()) for k, z in N.inside(b.days, BEFORE | spans).items()}) for n, g in every.items()}


def fear(p, data):
    r = gated(p, *alarm(pd.read_pickle(f"{data}/market.pkl")["m_vix"], p.b.AC[:, p.b.spy])); return r | dict(verdict=scared(r))


def scared(r, names=(GAP, FEAR)):
    """第十九輪登記的規則，第二十七輪亦用同一規則。"""
    base = r["任何時候"]["after"]; best = max(names, key=lambda n: r[n]["before"][FIRST]["net"]); a = r[best]["after"]
    return N.decide(best, N.NOW, {"勝率高至少 2 點": a[WHOLE]["net_win"] >= base[WHOLE]["net_win"] + .02, "每宗平均較高": a[WHOLE]["net"] > base[WHOLE]["net"], "隨便買的每宗平均亦較高": a[WHOLE]["pool_net"] > base[WHOLE]["pool_net"], "兩段的勝率都沒有較低": all(a[k]["net_win"] >= base[k]["net_win"] for k in N.TWO)})


# ---------------------------------------------------------------- 收費對照

def fees(p):
    ways = {f"£{c:,}，IBKR 收費": R.costs(c)["ibkr"] for c in (160, 500, 1000)} | {"£160，免佣券商": R.costs()["free"], "完全沒有收費": R.costs()["zero"]}; r = {}
    for n, w in ways.items():
        cost = R.round_trip(2, *w); r[n] = dict(cost=float(cost)) | {f"持有 {h} 日": H.each_day(p.group(h), 2, cost, N.TWO | {"2021 至 2026": ("2021-01-01", H.LAST)}, h) for h in (20, 60)}
    return r


def show(stage, r):
    pct = lambda x: f"{100 * x:+.2f}%"; line = lambda v: "；".join(f"{k} {pct(z['extra'])}（t {z['t']:.2f}，勝率 {100 * z['win']:+.1f}）" for k, z in v.items()); trade = lambda v: "；".join(f"{k} 勝率 {100 * z['net_win']:.1f}%" + (f"（平均 {100 * z['pool_win']:.1f}%，t {z['win_t']:.2f}）" if "pool_win" in z else "") + f" 每宗 {pct(z['net'])}" + (f"（{pct(z['pool_net'])}，t {z['net_t']:.2f}）" if "pool_net" in z else "") + f" {z['days']} 日" for k, z in v.items())
    for n, v in r.items():
        if n in ("verdict", "right", "number"):
            print(n, v)
        elif n == "combined":
            [print(m, trade(x)) for m, x in v.items()]
        elif stage == "fear":
            print(n, "｜隨便買：", trade(v["before"]), "｜低沽空版：", trade(v["after"]), "｜佔", {k: round(x, 2) for k, x in v["share"].items()})
        elif stage == "fees":
            print(n, f"來回 {100 * v['cost']:.2f}%"); [print("   ", h, trade(v[h])) for h in v if h != "cost"]
        else:
            print(n, line(v))


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["dividend", "offex", "fear", "fees"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); a = ap.parse_args(); p = N.Pool(a.data, a.out)
    x = dict(dividend=lambda: dividend(p), offex=lambda: offex(p, a.out), fear=lambda: fear(p, a.data), fees=lambda: fees(p))[a.stage](); N.merge({a.stage: x}); show(a.stage, x)
