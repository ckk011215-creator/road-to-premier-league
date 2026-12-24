"""短線勝率研究：回測引擎、收費、候選比較及最後考試。規則見 WIN_RATE.md。

時間：t 日收市後決定，t+1 日開市買入，持有滿日數後在開市時賣出。
勝率及每宗淨回報都已扣除買賣兩邊的佣金、差價及兌換費。
"""
import json, os
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
from numba import njit
import win_data as D

HERE = os.path.dirname(os.path.abspath(__file__))
FX = 1.2764                                            # 1 英鎊兌美元，只影響最低收費佔成交額的比例
SLIP, FX_FEE, FREE = .0005, .0003, .0020               # 每邊差價；IBKR 自動兌換；免佣券商每邊合計（0.05% 差價加 0.15% 兌換費）
STARTS = 20                                            # 由 20 個不同的日子開始，再取平均，避免單靠一個開始日的運氣
CAPITAL = 160.0                                        # 模擬資金（英鎊）
EVERYONE = "全部成分股"


def costs(capital=CAPITAL):
    """名稱 -> (每邊按百分比計的收費, 本金美元；本金 0 代表沒有每單最低收費)。"""
    return {"ibkr": (SLIP + FX_FEE, capital * FX), "free": (FREE, 0.0), "zero": (0.0, 0.0)}


@njit(cache=True)
def fee(value, shares, pct, capital):
    """IBKR 美股階梯式：每股 0.0035 美元，最低 0.35 美元，上限為成交額 1%；另加按百分比計的收費。"""
    return value * pct if capital <= 0 else min(max(.35, .0035 * shares), .01 * value) + value * pct


def round_trip(k, pct, capital):
    """本金分 k 份時，一買一賣合計收費佔成交額的比例（假設每股價錢不低，只計每單最低收費）。"""
    v = capital / k; return 2 * (min(.35 / v, .01) if capital > 0 else 0) + 2 * pct


@njit(cache=True, nogil=True)
def simulate(AC, AO, AH, AL, PX, trade, last, gate, can, score, maxhold, k, pct, capital, i0, i1, tp, sl):
    """最多持有 k 隻，每隻佔 1/k。score 愈細愈先買；gate 為假的日子不買入。tp、sl：止賺及止蝕（0 代表不設）。

    傳回每日回報、每日持倉比例，以及交易紀錄（買入日, 賣出日, 公司, 未扣費回報, 扣費後回報, 原因：0 到期、1 止賺、2 止蝕）。
    """
    N = AC.shape[1]; n = i1 - i0; ret = np.zeros(n); expo = np.zeros(n); log = []; cash = capital if capital > 0 else 1.0; prev = cash; sh = np.zeros(N); since = np.zeros(N, np.int64); px0 = np.zeros(N); spent = np.zeros(N); sell = np.zeros(N, np.bool_); buy = np.full(k, -1); held = [0]; held.pop()
    for t in range(i0 - 1, i1):
        if t >= i0:
            for i in held.copy():                                        # 開市：先賣
                if sell[i] or t > last[i]:
                    gone = t > last[i]
                    if not (gone or trade[t, i]):
                        continue                                         # 停牌：等下一個真實成交價
                    p = AC[t, i] if gone or np.isnan(AO[t, i]) else AO[t, i]; v = sh[i] * p; c = 0.0 if gone else fee(v, v / PX[t, i], pct, capital); cash += v - c
                    log.append((since[i], t, i, p / px0[i] - 1, (v - c) / spent[i] - 1, 0)); sh[i] = 0; sell[i] = False; held.remove(i)
            eq = cash
            for i in held:
                eq += sh[i] * (AO[t, i] if not np.isnan(AO[t, i]) else AC[t - 1, i])
            for j in range(k):                                           # 再買
                i = buy[j]
                if i >= 0 and sh[i] == 0 and trade[t, i]:
                    p = AC[t, i] if np.isnan(AO[t, i]) else AO[t, i]; v = min(eq / k, cash); c = fee(v, v / PX[t, i], pct, capital); v = min(v, cash - c)
                    if v > 1e-9 * eq:
                        sh[i] = v / p; cash -= v + c; since[i] = t; px0[i] = p; spent[i] = v + c; held.append(i)
            if tp > 0 or sl > 0:                                         # 日內止賺止蝕；同一日兩個價位都到，當作先止蝕
                for i in held.copy():
                    if not trade[t, i] or np.isnan(AH[t, i]):
                        continue
                    o = AO[t, i] if since[i] < t else px0[i]; why = 0; p = 0.0
                    if sl > 0 and AL[t, i] <= px0[i] * (1 - sl):
                        p = min(o, px0[i] * (1 - sl)); why = 2
                    elif tp > 0 and AH[t, i] >= px0[i] * (1 + tp):
                        p = max(o, px0[i] * (1 + tp)); why = 1
                    if why:
                        v = sh[i] * p; c = fee(v, v / PX[t, i], pct, capital); cash += v - c; log.append((since[i], t, i, p / px0[i] - 1, (v - c) / spent[i] - 1, why)); sh[i] = 0; sell[i] = False; held.remove(i)
            inv = 0.0
            for i in held:
                inv += sh[i] * AC[t, i]
            eq = cash + inv; ret[t - i0] = eq / prev - 1; expo[t - i0] = inv / eq; prev = eq
        buy[:] = -1; keep = 0                                            # 收市：決定明日買賣
        for i in held:
            if t - since[i] + 1 >= maxhold:
                sell[i] = True
            keep += not sell[i]
        got = 0
        while gate[t] and got < k - keep:
            b = -1
            for i in range(N):
                if can[t, i] and sh[i] == 0 and not np.isnan(score[t, i]) and (b < 0 or score[t, i] < score[t, b]):
                    taken = False
                    for j in range(got):
                        taken = taken or buy[j] == i
                    if not taken:
                        b = i
            if b < 0:
                break
            buy[got] = b; got += 1
    return ret, expo, log


class Panel:
    def __init__(self, path, until=None):
        b = D.load(path); T = len(b.days) if until is None else int(np.searchsorted(b.days, until, side="right")); self.T, self.names, self.spy = T, b.names, b.spy
        self.AC, self.AO, self.AH, self.AL, self.PX = (getattr(b, k)[:T].astype(np.float64) for k in ("AC", "AO", "AH", "AL", "PX")); self.days, self.trade, self.ok, self.full, self.last = b.days[:T], b.trade[:T], b.ok[:T], b.full[:T], np.minimum(b.last, T - 1)
        z = np.load(f"{path}/rows.npz"); n = int((z["t"] < T).sum()); self.t, self.i, self.n = z["t"][:n], z["i"][:n], n; c = pd.DataFrame(self.AC); m = c.iloc[:, self.spy]
        self.always, self.bull = np.ones(T, bool), (m > m.rolling(200).mean()).to_numpy(); self.day_ret = c.pct_change(fill_method=None).to_numpy(); self.high250 = (c >= c.rolling(250).max()).to_numpy()

    def grid(self, v):
        """由逐格資料變回「日 × 公司」矩陣。"""
        a = np.full(self.ok.shape, np.nan); a[self.t, self.i] = v[:self.n]; return a

    def current(self):
        """正在進行七日虛擬交易的模型：大市在 200 日線之上，買創 250 日新高而當日升得最多的 5 隻，持有 15 日。"""
        return Version(-self.day_ret, self.full & self.high250 & (self.day_ret > 0), 5, 15, self.bull, "創一年新高而當日上升")


class Version:
    """score 愈細愈先買；can：當日可以買的公司；pool：這個範圍的名稱；gate：可以買入的日子。"""
    def __init__(self, score, can, k, hold, gate, pool=EVERYONE):
        self.score, self.can, self.k, self.hold, self.gate, self.pool = score, can, k, hold, gate, pool


def play(pn, v, first, cost, starts=STARTS, tp=0.0, sl=0.0):
    """由 starts 個相鄰的日子分別開始，傳回平均成績。"""
    i0, out = int(np.searchsorted(pn.days, first)), []
    for j in range(starts):
        r, e, log = simulate(pn.AC, pn.AO, pn.AH, pn.AL, pn.PX, pn.trade, pn.last, v.gate, v.can, v.score, v.hold, v.k, *cost, i0 + j, pn.T, tp, sl); g, w = (np.array([x[c] for x in log]) for c in (3, 4)); nav = np.cumprod(1 + r); y = len(r) / 252
        out.append(dict(total=nav[-1] - 1, yearly=nav[-1] ** (1 / y) - 1, drawdown=(nav / np.maximum(np.maximum.accumulate(nav), 1) - 1).min(), trades=len(g), gross=g.mean(), gross_win=(g > 0).mean(), net=w.mean(), net_win=(w > 0).mean(), gain=w[w > 0].mean(), loss=w[w <= 0].mean(), invested=e.mean()))
    t = [float(x["total"]) for x in out]; return {m: float(np.mean([x[m] for x in out])) for m in out[0]} | dict(total_low=min(t), total_high=max(t))


def chance(pn, v, can, first, cost, times=200, seed=1000):
    """對照組：注數、日數及大市條件與 v 相同，但由 can 之中隨機抽。"""
    def one(s):
        return play(pn, Version(np.random.default_rng(seed + s).random(pn.ok.shape), can, v.k, v.hold, v.gate), first, cost)
    with ThreadPoolExecutor(4) as ex:
        return pd.DataFrame(list(ex.map(one, range(times))))


def exam(pn, versions, first, times=200, capital=CAPITAL):
    """versions：名稱 -> (版本, 主要收費)。每個版本以三種收費計算，再以主要收費與隨機選股比較。

    beats：贏到幾多由全部成分股隨機抽的對照；beats_pool：贏到幾多由自己的選股範圍隨機抽的對照，即扣除了「範圍」本身的作用。
    """
    C, res, rnd = costs(capital), {}, {}; jobs = [(n, c) for n in versions for c in C]
    with ThreadPoolExecutor(4) as ex:
        for (n, c), s in zip(jobs, ex.map(lambda a: play(pn, versions[a[0]][0], first, C[a[1]]), jobs)):
            res.setdefault(n, {})[c] = s
    for n, (v, home) in versions.items():
        res[n].update(home=home, pool=v.pool)
        for part, pool, can in (("beats", EVERYONE, pn.full), ("beats_pool", v.pool, v.can)):
            key = f"{v.k} 注 {v.hold} 日，{home}，{pool}{'' if v.gate is pn.always else '，大市在 200 日線之上'}"
            if key not in rnd:
                rnd[key] = chance(pn, v, can, first, C[home], times)
            res[n][part] = dict(control=key) | {m: float((rnd[key][m] < res[n][home][m]).mean()) for m in ("total", "net", "net_win", "gross_win")}
    i0 = int(np.searchsorted(pn.days, first)); idx = pn.AC[i0:, pn.spy] / pn.AC[i0 - 1, pn.spy]
    return dict(days=[str(pn.days[i0]), str(pn.days[-1])], capital=capital, versions=res, index=dict(total=float(idx[-1] - 1), yearly=float(idx[-1] ** (252 / len(idx)) - 1), drawdown=float((idx / np.maximum.accumulate(idx) - 1).min())),
                chance={k: {m: [float(q) for q in np.quantile(x[m], (.05, .5, .9, .95))] for m in x} | dict(all_totals=[round(float(v), 4) for v in np.sort(x["total"])]) for k, x in rnd.items()})


def verdict(res, name, base="現有模型"):
    """WIN_RATE.md 登記的四個條件，全部符合才算有證據顯示改善。"""
    a, b = res["versions"][name], res["versions"][base]; x, y = a["ibkr"], b["ibkr"]
    c = {"總回報高於 0": x["total"] > 0, "勝率高於現有模型": x["net_win"] > y["net_win"], "每宗平均淨回報高於現有模型": x["net"] > y["net"], "贏到九成以上的隨機選股": a["beats"]["total"] >= .9}; return c, all(c.values())
