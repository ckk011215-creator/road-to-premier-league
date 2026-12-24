"""第九十二輪：用同一把尺，比較各種玩法。只作描述，沒有合格標準。規則在計算之前寫在 WIN_RATE.md。
用法：python win_ruler.py ways  --data 資料夾 --out 資料夾 --span old 或 new      每種玩法配搭相近的設定
      python win_ruler.py crash --data 資料夾 --out 資料夾 --span 2000 或 2008    兩次大跌市，用隨機評分
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_ruler.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np
import win_basket as B, win_luck as L, win_rate as R, win_safe as S, win_short as H, win_steady as Y

HERE = os.path.dirname(os.path.abspath(__file__)); BACK, STARTS, SPANS = (15, 20, 25), L.STARTS, {"1": 21, "3": 63, "6": 126, "12": 252}                    # SPANS：幾多個月是幾多個交易日
PAIR, TEN, BASKET, QUICK, SHORT = "兩隻分開買，各持有約 60 日", "十隻分開買，各持有約 60 日", "十隻一籃，升約 3% 就全部賣", "兩隻短炒，升約 4% 就賣", "十隻分開買，各持有約 20 日"
WAYS = {PAIR: dict(hold=(55, 60, 65), k=(2,)), TEN: dict(hold=(55, 60, 65), k=(10,)), BASKET: dict(goal=(.025, .03, .035), k=(10,), hold=(55, 60, 65)), QUICK: dict(take=(.035, .04, .045), hold=(18, 20, 22), k=(2,)), SHORT: dict(hold=(18, 20, 22), k=(10,))}
PART = {f"{TEN}，只投入 {w:.0%}": w for w in (.75, .5)}


def merge(r):
    p = f"{HERE}/results/win_rate_ruler.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


def mixes(way):
    x = WAYS[way]; return [dict(zip(x, v)) for v in itertools.product(*x.values())]


def measure(v, net):
    """v：每日總值，開始時的資金是 1；net：每宗（或每籃）扣費後回報。"""
    return dict(yearly=float(v[-1] ** (252 / len(v)) - 1), drawdown=float((v / np.maximum.accumulate(v) - 1).min()), net_win=float((net > 0).mean()), **{f"good_{m}": float((v[d:] > v[:-d]).mean()) for m, d in SPANS.items() if len(v) > d})


def middle(x):
    """全部結果的中位數；每年回報及最大跌幅另列第 10 至 90 百分位。"""
    q = lambda m, a: float(np.quantile([v[m] for v in x], a)); return {m: q(m, .5) for m in x[0]} | dict(count=len(x), low=q("yearly", .1), high=q("yearly", .9), deep=q("drawdown", .1))


def every(pn, scores, can, first, way):
    """scores：每個計算日數的評分及可以選的公司。傳回 {玩法: 全部結果}，十隻分開買會另加只投入部分資金的結果。"""
    i0, r = int(np.searchsorted(pn.days, first)), {way: []} | ({n: [] for n in PART} if way == TEN else {})
    for w, (s, ok), j in itertools.product(mixes(way), scores, STARTS):
        v, net = L.path(pn, s, can & ok, i0 + j, L.TEN if way == BASKET else L.PAIR, w); r[way].append(measure(v, net))
        for n, share in PART.items() if way == TEN else ():
            r[n].append(measure(1 - share + share * v, net))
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


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["ways", "crash"]); ap.add_argument("--data", required=True); ap.add_argument("--out", required=True); ap.add_argument("--span", choices=list(S.CRASH), required=True); a = ap.parse_args()
    r = ways(a.data, a.out, a.span) if a.stage == "ways" else crash(a.data, a.span); merge({f"{a.stage}_{a.span}": r}); print(json.dumps(r, ensure_ascii=False, indent=1))
