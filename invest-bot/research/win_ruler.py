"""第九十二及九十六輪：用同一把尺，比較各種玩法；買多少隻才足夠。只作描述，沒有合格標準。規則在計算之前寫在 WIN_RATE.md。
用法：python win_ruler.py ways  --data 資料夾 --out 資料夾 --span old 或 new      每種玩法配搭相近的設定
      python win_ruler.py crash --data 資料夾 --out 資料夾 --span 2000 或 2008    兩次大跌市，用隨機評分
      python win_ruler.py luck  --data 資料夾 --out 資料夾 --span 四段任何一段       補充：每一個結果都用新的一套隨機評分
      python win_ruler.py more  --data 資料夾 --out 資料夾 --span old 或 new      補充：贏過大市的機會，以及每次兌換英鎊的收費
      python win_ruler.py long  --data 資料夾 --out 資料夾 --span old、new 或 all  補充：一年之後的範圍，以及兩三年之後有賺的機會
      python win_ruler.py many  --data 資料夾 --out 資料夾 --span 四段任何一段       第九十六輪：分開買 2 至 30 隻
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_ruler.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_luck as L, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); BACK, STARTS, SPANS = (15, 20, 25), L.STARTS, {"1": 21, "3": 63, "6": 126, "12": 252}                    # SPANS：幾多個月是幾多個交易日
PAIR, TEN, BASKET, QUICK, SHORT = "兩隻分開買，各持有約 60 日", "十隻分開買，各持有約 60 日", "十隻一籃，升約 3% 就全部賣", "兩隻短炒，升約 4% 就賣", "十隻分開買，各持有約 20 日"
WAYS = {PAIR: dict(hold=(55, 60, 65), k=(2,)), TEN: dict(hold=(55, 60, 65), k=(10,)), BASKET: dict(goal=(.025, .03, .035), k=(10,), hold=(55, 60, 65)), QUICK: dict(take=(.035, .04, .045), hold=(18, 20, 22), k=(2,)), SHORT: dict(hold=(18, 20, 22), k=(10,))}
KEEP = "戶口保留美元"; FEES = {KEEP: .0005, "每次兌換英鎊": .002}                                                                            # 每邊收費
SIZES = {f"{n} 隻": dict(hold=(55, 60, 65), k=(n,)) for n in (2, 3, 5, 10, 15, 20, 30)}                                            # 第九十六輪
PART = {f"{TEN}，只投入 {w:.0%}": w for w in (.75, .5)}


def merge(r):
    p = f"{HERE}/results/win_rate_ruler.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def mixes(way):
    x = (WAYS | SIZES)[way]; return [dict(zip(x, v)) for v in itertools.product(*x.values())]


def measure(v, net, m=None):
    """v：每日總值，開始時的資金是 1；net：每宗（或每籃）扣費後回報。m：指數，最後一日與 v 相同；有的話另外計算贏過指數的機會。"""
    r = {} if m is None else {f"beat_{k}": float((v[d:] / v[:-d] > m[-len(v):][d:] / m[-len(v):][:-d]).mean()) for k, d in SPANS.items() if len(v) > d}
    return r | dict(yearly=float(v[-1] ** (252 / len(v)) - 1), drawdown=float((v / np.maximum.accumulate(v) - 1).min()), net_win=float((net > 0).mean()), **{f"good_{m}": float((v[d:] > v[:-d]).mean()) for m, d in SPANS.items() if len(v) > d})


def later(v, net, m=None):
    """measure 再加：兩年、三年之後有賺（及贏過指數）的機會，以及由任何一日開始，一年之後回報的第 10、50、90 百分位。"""
    far = {k: d for k, d in dict(SPANS, **{"24": 504, "36": 756}).items() if len(v) > d}; r = measure(v, net) | {f"good_{k}": float((v[d:] > v[:-d]).mean()) for k, d in far.items()}
    if m is not None:
        w = m[-len(v):]; r |= {f"beat_{k}": float((v[d:] / v[:-d] > w[d:] / w[:-d]).mean()) for k, d in far.items()}
    return r | ({f"year_{a}": float(np.quantile(v[252:] / v[:-252] - 1, a / 100)) for a in (10, 50, 90)} if len(v) > 252 else {})


def middle(x):
    """全部結果的中位數；每年回報及最大跌幅另列第 10 至 90 百分位。"""
    q = lambda m, a: float(np.quantile([v[m] for v in x], a)); return {m: q(m, .5) for m in x[0]} | dict(count=len(x), low=q("yearly", .1), high=q("yearly", .9), deep=q("drawdown", .1))


def every(pn, scores, can, first, way, fresh=None, index=None, tell=measure):
    """scores：每個計算日數的評分及可以選的公司。傳回 {玩法: 全部結果}，十隻分開買會另加只投入部分資金的結果。fresh：由第幾個結果得出評分，代替 scores 的評分。index：指數；tell：怎樣把一個戶口變成數字，見 measure 及 later。"""
    i0, r = int(np.searchsorted(pn.days, first)), {way: []} | ({n: [] for n in PART} if way == TEN else {})
    for m, (w, (s, ok), j) in enumerate(itertools.product(mixes(way), scores, STARTS)):
        v, net = L.path(pn, s if fresh is None else fresh(m), can & ok, i0 + j, L.TEN if way == BASKET else L.PAIR, w); r[way].append(tell(v, net, index))
        for n, share in PART.items() if way == TEN else ():
            r[n].append(tell(1 - share + share * v, net, index))
    return r


def ways(data, out, span):
    first, until = H.SPLIT[span]; pn = R.Panel(data, until); X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); can = B.fair(data)(pn); real = [(s, np.isfinite(s)) for s in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in BACK)]; ok = np.logical_and.reduce([x[1] for x in real]); r = {}
    for q, way in enumerate(WAYS):
        a, b = every(pn, real, can, first, way), every(pn, luck(pn, q, ok), can, first, way); r |= {n: dict(own=middle(a[n]), random=middle(b[n])) for n in a}
    return r | {B.MARKET: index(pn, first)}


def luck(pn, q, ok):
    return [(np.random.default_rng([q, n]).random((pn.T, len(pn.names))), ok) for n in BACK]


def index(pn, first):
    a = int(np.searchsorted(pn.days, first)) - 1; m = pn.AC[a:, pn.spy].astype(float); x = measure(m / m[0], np.ones(1)); x.pop("net_win"); return x


def crash(data, span):
    first, until = S.CRASH[span]; pn = R.Panel(data, until); can = B.fair(data)(pn); r = {}
    for q, way in enumerate(WAYS):
        r |= {n: middle(v) for n, v in every(pn, luck(pn, q, True), can, first, way).items()}
    return r | {B.MARKET: index(pn, first)}


def chance(data, out, span):
    """補充：上面的隨機評分只有三套，買兩隻的時候不夠準。這裡每一個結果都用新的一套。"""
    first, until = S.CRASH[span]; pn = R.Panel(data, until); can, ok, r = B.fair(data)(pn), True, {}
    if span in H.SPLIT:
        X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); ok = np.logical_and.reduce([np.isfinite(H.ratio(X, n, int(np.ceil(.75 * n)))) for n in BACK])
    for q, way in enumerate(WAYS):
        r |= {n: middle(v) for n, v in every(pn, [(None, ok)] * len(BACK), can, first, way, lambda m: np.random.default_rng([92, q, m]).random((pn.T, len(pn.names)))).items()}
    return r


def more(data, out, span):
    """補充：保留美元（每邊 0.05%）及每次兌換英鎊（每邊 0.20%），再加任何幾個月贏過標準普爾 500 指數的機會。隨便買的每一個結果都用新的一套隨機評分。"""
    first, until = H.SPLIT[span]; pn = R.Panel(data, until); X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); can = B.fair(data)(pn); real = [(s, np.isfinite(s)) for s in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in BACK)]; ok = np.logical_and.reduce([x[1] for x in real]); m, r = pn.AC[:, pn.spy].astype(float), {}
    for fee, L.SIDE in FEES.items():
        r[fee] = {}
        for q, way in enumerate(WAYS):
            a = every(pn, real, can, first, way, index=m); b = every(pn, [(None, ok)] * len(BACK), can, first, way, lambda k: np.random.default_rng([92, q, k]).random((pn.T, len(pn.names))), m); r[fee] |= {n: dict(own=middle(a[n]), random=middle(b[n])) for n in a}
    L.SIDE = FEES[KEEP]; return r


def long(data, out, span):
    first, until = (H.FIRST, H.LAST) if span == "all" else H.SPLIT[span]; pn = R.Panel(data, until); X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); can = B.fair(data)(pn); real = [(s, np.isfinite(s)) for s in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in BACK)]; ok = np.logical_and.reduce([x[1] for x in real]); m, r = pn.AC[:, pn.spy].astype(float), {}
    for q, way in enumerate(WAYS):
        a = every(pn, real, can, first, way, index=m, tell=later); b = every(pn, [(None, ok)] * len(BACK), can, first, way, lambda k: np.random.default_rng([92, q, k]).random((pn.T, len(pn.names))), m, later); r |= {n: dict(own=middle(a[n]), random=middle(b[n])) for n in a}
    a = int(np.searchsorted(pn.days, first)) - 1; x = later(m[a:] / m[a], np.ones(1)); x.pop("net_win"); return r | {B.MARKET: x}


# ---------------------------------------------------------------- 第九十六輪

def many(data, out, span):
    """分開日子買 2 至 30 隻，各持有約 60 日。兩次大跌市沒有沽空數據，只有隨機評分。"""
    first, until = S.CRASH[span]; pn = R.Panel(data, until); can, m, r, real, ok = B.fair(data)(pn), pn.AC[:, pn.spy].astype(float), {}, None, True
    if span in H.SPLIT:
        X = np.load(f"{out}/short.npy")[:, :pn.T].astype(float); real = [(s, np.isfinite(s)) for s in (H.ratio(X, n, int(np.ceil(.75 * n))) for n in BACK)]; ok = np.logical_and.reduce([x[1] for x in real])
    for q, n in enumerate(SIZES):
        b = every(pn, [(None, ok)] * len(BACK), can, first, n, lambda k: np.random.default_rng([96, q, k]).random((pn.T, len(pn.names))), m, later)[n]; r[n] = dict(random=middle(b)) | ({} if real is None else dict(own=middle(every(pn, real, can, first, n, index=m, tell=later)[n])))
    return r


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["ways", "crash", "luck", "more", "long", "many"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=[*S.CRASH, "all"], required=True); a = ap.parse_args()
    r = crash(a.data, a.span) if a.stage == "crash" else dict(ways=ways, luck=chance, more=more, long=long, many=many)[a.stage](a.data, a.out, a.span); merge({f"{a.stage}_{a.span}": r}); print(json.dumps(r, ensure_ascii=False, indent=1))
