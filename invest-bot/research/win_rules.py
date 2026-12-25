"""第一百四十一及一百四十二輪：規則早已公開、有真錢基金跟隨的揀股指數，用正股重做，比較推出之前及之後的成績。規則在計算之前寫在 WIN_RATE.md。
用法：python win_rules.py rules --data 資料夾 --out 資料夾 [--rate 利率檔案]      第一百四十一輪：五條規則，推出之前及之後
      python win_rules.py rise  --data 資料夾 --out 資料夾 [--rate 利率檔案]      第一百四十二輪：升勢規則，推出之後；連小額版本、換股次數及官方月份
      python win_rules.py luck  --data 資料夾 --out 資料夾                        第一百四十二輪：與 200 套在公司之間對調的升勢分數比較
      python win_rules.py judge
規則由公開介紹重建，未能讀取官方說明書，細節可能略有不同。資料夾由 win_data.py 及 win_filings.py 產生。結果寫入 results/win_rate_rules.json，只有統計數字。"""
import argparse, fcntl, json, os, warnings
import numpy as np, pandas as pd
import win_core as C, win_more as L, win_proof as P, win_swap as W

HERE = os.path.dirname(os.path.abspath(__file__)); START, SIDE, TIMES = "1996-07-01", C.SIDE, 200
RISE, CALM, BETA, EVEN, YIELD = "升勢指數（標普 500 Momentum）", "低波幅指數（標普 500 Low Volatility）", "高敏感度指數（標普 500 High Beta）", "平均分配指數（標普 500 Equal Weight）", "高股息指數（標普 500 High Dividend）"
BORN = {EVEN: "2003-01-08", CALM: "2011-04-04", BETA: "2011-04-04", RISE: "2014-11-18", YIELD: "2015-09-21"}; STEP = {EVEN: 63, CALM: 63, BETA: 63, RISE: 126, YIELD: 126}; FEW = (20, 30)


def merge(r):
    p = f"{HERE}/results/win_rate_rules.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 規則

def cap(w, top):
    """每間公司最多佔 top（逐間不同），多出的按比例分給其餘公司；上限加起來不足 1 時，按比例放大。"""
    w = w / w.sum(); top = top / top.sum() if top.sum() < 1 else top
    for _ in range(len(w)):
        over = w > top + 1e-12
        if not over.any():
            break
        full = w >= top - 1e-12; free = w[~full].sum(); w = np.where(full, top, w * (1 - top[full].sum()) / free if free > 0 else top)
    return w / w.sum()


def strength(AC):
    """升勢：第 252 至 21 日之前的升幅，除以同一段日子每日回報的標準差。"""
    A = pd.DataFrame(AC.astype(float)); r = A.pct_change(fill_method=None); return ((A.shift(21) / A.shift(252) - 1) / r.rolling(231, min_periods=200).std().shift(21)).to_numpy()


def rise(V, can, x, part=.2, few=None):
    """分數最高的五分之一，按市值 × 分數分配，每間最多 9%，而且不超過市值比重的三倍。few：只買比重最大的幾間。"""
    def f(t):
        i = np.flatnonzero(can[t] & np.isfinite(V[t]) & np.isfinite(x[t]))
        if len(i) < 50:
            return i[:0], np.empty(0)
        z = x[t, i]; z = np.clip((z - z.mean()) / z.std(), -3, 3); s = np.where(z > 0, 1 + z, 1 / (1 - z)); k = np.argsort(-z, kind="stable")[:int(np.ceil(part * len(i)))]; size = V[t, i] / V[t, i].sum(); w = cap(size[k] * s[k], np.minimum(.09, 3 * size[k])); i = i[k]
        if few:
            j = np.argsort(-w, kind="stable")[:few]; i, w = i[j], C.limit(w[j])
        return i, w
    return f


def most(can, x, n, weight):
    """x 最大的 n 間，按 weight(x) 分配。"""
    def f(t):
        i = np.flatnonzero(can[t] & np.isfinite(x[t])); i = i[np.argsort(-x[t, i], kind="stable")[:n]]; w = weight(x[t, i]); return i, w / w.sum() if len(i) else w
    return f


def world(data, out):
    """由 1995 年起的全部市況，及五條規則。"""
    pn, _, m = C.load(data, out, "new"); V, can = C.value(data, out, pn), pn.full; r = pd.DataFrame(pn.AC.astype(float)).pct_change(fill_method=None); calm = -r.rolling(252, min_periods=200).std().to_numpy(); beta = pn.grid(np.load(f"{data}/r_beta.npy").astype(float)); paid = pd.DataFrame(L.dividends(pn.AC.astype(float), pn.PX.astype(float))).rolling(252, min_periods=200).sum().to_numpy(); x = strength(pn.AC)
    return pn, m, V, x, {EVEN: C.equal(can), CALM: most(can, calm, 100, lambda v: -1 / v), BETA: most(can, beta, 100, lambda v: np.maximum(v, .01)), RISE: rise(V, can, x), YIELD: most(can, paid, 80, np.ones_like)}


# ---------------------------------------------------------------- 計算

def path(pn, f, when, side=SIDE):
    """與 win_core.hold 相同，但換股日子由 when 列出（開市）。"""
    q, cash, V = np.zeros(len(pn.names)), 1., np.empty(pn.T - when[0]); price = lambda t: np.where(np.isnan(pn.AO[t]), pn.AC[t], pn.AO[t])
    for t, e in zip(when, list(when[1:]) + [pn.T]):
        p = price(t); have = np.where(q > 0, q * np.nan_to_num(p), 0.); worth = cash + have.sum(); i, w = f(t - 1); w = w * (pn.trade[t, i] & (p[i] > 0)); want = np.zeros(len(q)); want[i] = w * worth; worth -= side * np.abs(want - have).sum(); q = np.zeros(len(q)); q[i] = np.divide(w * worth, p[i], out=np.zeros(len(i)), where=w > 0); cash = worth * (1 - w.sum()); k = i[w > 0]; V[t - when[0]:e - when[0]] = cash + pn.AC[t:e][:, k] @ q[k]
    return V


def look(pn, f, a, z, step, m, free=None):
    """第 a 日開市至第 z 日（不包括）收市；12 個開始日。"""
    x = []
    for j in C.begin(step):
        v = path(pn, f, list(range(a + j, z, step)))[:z - a - j]; x.append(C.against(v, np.empty(0), m[:z], None if free is None else free[:z]))
    return C.middle(x) | dict(ahead=int(sum(v["extra"] > 0 for v in x)), years=float((z - a) / 252))


def third_friday(days, months=(3, 9)):
    """每年這些月份第三個星期五之後的第一個開市日。"""
    d = np.array(days, dtype="datetime64[D]"); out = []
    for y in range(int(str(d[0])[:4]), int(str(d[-1])[:4]) + 1):
        for k in months:
            one = np.datetime64(f"{y}-{k:02d}-01"); f = one + np.timedelta64((4 - (one.astype(int) + 3) % 7) % 7 + 14, "D"); t = int(np.searchsorted(d, f, side="right")); out += [t] if d[0] <= f and t < len(d) else []
    return out


def rules(data, out, rate=None):
    pn, m, V, x, r = world(data, out); free = C.interest(rate, pn); at = lambda day: int(np.searchsorted(pn.days, day, side="right")); first = {n: at(C.FULL if n == RISE else START) for n in r}
    return {n: {"推出之前": look(pn, f, first[n], at(BORN[n]), STEP[n], m, free), "推出之後": look(pn, f, at(BORN[n]), pn.T, STEP[n], m, free), "推出日期": BORN[n]} for n, f in r.items()}


def up(data, out, rate=None):
    """第一百四十二輪。官方月份由推出之後第一個換股日起計。"""
    pn, m, V, x, r = world(data, out); free = C.interest(rate, pn); a = int(np.searchsorted(pn.days, BORN[RISE], side="right")); go = lambda f, step=126: look(pn, f, a, pn.T, step, m, free); when = [t for t in third_friday(pn.days) if t >= a]; v = path(pn, r[RISE], when); y = [path(pn, r[RISE], list(range(a + j, pn.T, 126))) for j in C.begin(126)]
    year = [P.years(pn, u, pn.T - len(u), m) for u in y]
    return {"每半年換一次": go(r[RISE]), "每季換一次": go(r[RISE], 63), "每月換一次": go(r[RISE], 21), "官方月份（3 月、9 月）": C.against(v, np.empty(0), m, free) | {"逐年": P.years(pn, v, pn.T - len(v), m)}, "逐年（中位數）": {k: float(np.median([b[k] for b in year if k in b])) for k in year[0]}} | {f"只買比重最大的 {k} 間": go(rise(V, pn.full, x, few=k)) for k in FEW}


def luck(data, out):
    pn, m, V, x, r = world(data, out); a = int(np.searchsorted(pn.days, BORN[RISE], side="right")); x = np.where(pn.full, x, np.nan); x[:, pn.spy] = np.nan; score = np.full(x.shape, np.nan); rows = np.unique([t - 1 for j in C.begin(126) for t in range(a + j, pn.T, 126)]); res = {}
    for name, few in [("全部", None)] + [(f"只買比重最大的 {k} 間", k) for k in FEW]:
        go = lambda s: float(np.median([C.against(path(pn, rise(V, pn.full, s, few=few), list(range(a + j, pn.T, 126))), np.empty(0), m)["extra"] for j in C.begin(126)])); own, e = go(x), []
        for k in range(TIMES):
            score[rows] = W.swap(x[rows], [142, k], pn.spy); e.append(go(score))
        res[name] = W.spread(own, np.array(e))
    return res


def judge(r):
    """只判斷每半年換一次的完整版本。"""
    a = r["rise"]["每半年換一次"]; checks = {"每年回報高過標普 500 指數最少 1 點": a["extra"] >= .01, "最大跌幅不深過標普 500 指數多過 2 點": a["drawdown"] >= a["market_low"] - .02, "高過 95% 的對調評分": r["luck"]["全部"]["beats"] >= .95, "12 個換股時間之中最少 9 個高過指數": a["ahead"] >= 9}; return dict(checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["rules", "rise", "luck", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--rate"); a = ap.parse_args()
    r = {"judged": judge(json.load(open(f"{HERE}/results/win_rate_rules.json")))} if a.stage == "judge" else {"luck": luck(a.data, a.out)} if a.stage == "luck" else {a.stage: dict(rules=rules, rise=up)[a.stage](a.data, a.out, a.rate)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
