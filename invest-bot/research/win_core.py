"""第一百三十二及一百三十四輪：近八年為甚麼輸給標準普爾 500 指數；買大公司、剔除較多人沽空的公司、按公司大小分配。規則在計算之前寫在 WIN_RATE.md。
用法：python win_core.py parts --data 資料夾 --out 資料夾 --span old、new 或 fresh [--rate 利率檔案]      第一百三十二輪：逐步拆開
      python win_core.py core  --data 資料夾 --out 資料夾 --span old 或 new [--rate 利率檔案]            第一百三十四輪：18 種設定
      python win_core.py luck  --data 資料夾 --out 資料夾 --span old 或 new                             第一百三十四輪：揀中的設定，與 200 套隨機評分比較
      python win_core.py judge                                                                        第一百三十四輪的判斷
資料夾由 win_data.py、win_filings.py 及 win_short.py 產生。利率檔案是 CSV，要有 Date 及 TBILL3M（百分比）兩欄，只用來計算扣除大市影響後的回報；沒有就當作 0。結果寫入 results/win_rate_core.json，只有統計數字。"""
import argparse, fcntl, itertools, json, os, warnings
import numpy as np, pandas as pd
import win_basket as B, win_filings as F, win_map as M, win_rate as R, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); SIDE, LIMIT, WRONG, KEEP, LUCK = M.SIDE, .10, 30, 250, 200                                 # LIMIT：每間公司最多佔多少；WRONG：市值與成交額的比例離開中位數幾多倍當作錯誤；KEEP：市值最多沿用多少日
SIZES, PARTS, STEPS = (50, 100, 200), (.3, .5, .7), (20, 60); SETS = list(itertools.product(SIZES, PARTS, STEPS)); WHOLE = [(n, 1., h) for n in SIZES for h in STEPS]
MARKET, WEIGHTED, REST, EQUAL, CALM, LOW = "標普 500 指數", "全部成分股，按公司大小分配", "剔除市值最大 10 間，其餘按公司大小分配", "全部成分股，平均分配", "較平穩的一半，平均分配", "較平穩的一半之中沽空比例最低的五分之一，平均分配"
FULL = "2010-10-01"; SPANS = {"old": (FULL, M.SPANS["old"][1]), "new": M.SPANS["new"], "fresh": M.FRESH}                                                    # FULL：成交額最大 100 間公司由這日起都有市值資料


def name(x):
    n, part, step = x; return f"市值最大 {n} 間" + ("" if part == 1 else f"，保留沽空比例最低的 {part:.0%}") + f"，每 {step} 日換一次"


def merge(r):
    p = f"{HERE}/results/win_rate_core.json"
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); old = json.load(open(p)) if os.path.exists(p) else {}; json.dump(old | r, open(p, "w"), ensure_ascii=False, indent=1)
    os.remove(f"{p}.lock"); return old | r


# ---------------------------------------------------------------- 市值

def clean(raw, PX, turn, full, twins):
    """整理市值表（日 × 公司）。(一) 市值相當於幾多日成交額，與當日中位數相差 WRONG 倍以上的當作錯誤；(二) 欠缺的日子用最近一次的市值乘以之後的股價變化，最多 KEEP 日；(三) 同一間公司有多過一類股份時，只留過去 60 日成交額較大的一類。turn：過去 60 日平均成交額；twins：同一間公司的各類股份。"""
    with np.errstate(all="ignore"):
        r = raw / turn; mid = np.nanmedian(np.where(full, r, np.nan), 1)[:, None]; V = np.where((r < WRONG * mid) & (r > mid / WRONG), raw, np.nan)
    V = pd.DataFrame(V / PX).ffill(limit=KEEP).to_numpy() * PX
    for c in twins:
        t = np.where(np.isfinite(V[:, c]) & full[:, c], np.nan_to_num(turn[:, c]), -1.); V[:, c] = np.where(t == t.max(1, keepdims=True), V[:, c], np.nan)
    return V


def value(data, out, pn):
    z = np.load(f"{data}/base.npz"); turn = pd.DataFrame(z["DV"][:pn.T].astype(float)).rolling(60, min_periods=20).mean().to_numpy(); raw = np.full(turn.shape, np.nan); a = int(np.searchsorted(pn.days, F.START)); x = np.load(f"{out}/value.npy", mmap_mode="r"); raw[a:] = x[:pn.T - a]
    at, by = {str(n): i for i, n in enumerate(pn.names)}, {}
    for n, ids in F.companies().items():
        if n in at:
            by.setdefault(ids[-1][0], []).append(at[n])
    return clean(raw, pn.PX, turn, pn.full, [c for c in by.values() if len(c) > 1])


# ---------------------------------------------------------------- 一個大組合

def limit(w, top=LIMIT):
    """每間公司最多佔 top，多出的按比例分給其餘公司。公司太少時，上限改為平均分配。"""
    w = w / w.sum(); top = max(top, 1 / len(w))
    while (w > top + 1e-12).any():
        full = w >= top - 1e-12; free = w[~full].sum(); w = np.where(full, top, w * (1 - top * full.sum()) / free if free > 0 else top)
    return w


def biggest(V, can, score=None, n=None, part=1., top=LIMIT, skip=0):
    """傳回 f(t)：t 日收市後，在可以買的公司之中取市值最大的 n 間（先略過最大的 skip 間），保留評分最低的 part，按市值分配。"""
    def f(t):
        v = np.where(can[t] & np.isfinite(V[t]) & (True if score is None else np.isfinite(score[t])), V[t], np.nan); i = np.argsort(-np.nan_to_num(v), kind="stable")[skip:None if n is None else skip + n]; i = i[np.isfinite(v[i])]
        if part < 1:
            i = i[np.argsort(score[t, i], kind="stable")[:int(np.ceil(part * len(i)))]]
        return i, limit(v[i], top) if len(i) else v[i]
    return f


def equal(can, score=None, part=1.):
    def f(t):
        i = np.flatnonzero(can[t] & (True if score is None else np.isfinite(score[t]))); i = i if part == 1 else i[np.argsort(score[t, i], kind="stable")[:int(np.ceil(part * len(i)))]]; return i, np.full(len(i), 1 / max(len(i), 1))
    return f


def hold(pn, f, start, step, side=SIDE):
    """由 start 開市起，每 step 日按前一日收市的名單 f 換一次，只買賣相差的部分。停牌的不買，留作現金；除牌的以最後收市價計算，下一次換股時當作現金。傳回每日收市總值（開始前是 1），以及每隻股票每一期扣費後的回報。"""
    V, cash, q, net = np.empty(pn.T - start), 1., np.zeros(len(pn.names)), []; price = lambda t: np.where(np.isnan(pn.AO[t]), pn.AC[t], pn.AO[t])
    for t in range(start, pn.T, step):
        p = price(t); have = np.where(q > 0, q * np.nan_to_num(p), 0.); worth = cash + have.sum(); i, w = f(t - 1); w = w * (pn.trade[t, i] & (p[i] > 0)); want = np.zeros(len(q)); want[i] = w * worth; worth -= side * np.abs(want - have).sum(); q = np.zeros(len(q)); q[i] = np.divide(w * worth, p[i], out=np.zeros(len(i)), where=w > 0); cash = worth * (1 - w.sum()); e = min(t + step, pn.T); k = i[w > 0]
        V[t - start:e - start] = cash + pn.AC[t:e][:, k] @ q[k]
        if t + step < pn.T:
            net.append(price(t + step)[k] / p[k] * (1 - side) ** 2 - 1)
    return V, np.concatenate(net) if net else np.empty(0)


# ---------------------------------------------------------------- 與指數比較

def link(v, w, free, gap=21):
    """每 gap 日一期、不重疊，由 gap 個不同的日子開始再平均：大市敏感度、扣除大市影響後的每年回報、t 值。free：每日短期利率累計值。"""
    out = []
    for a in range(gap):
        x, y, z = (u[a::gap][1:] / u[a::gap][:-1] - 1 for u in (w, v, free)); X = np.column_stack([np.ones(len(x)), x - z]); b, *_ = np.linalg.lstsq(X, y - z, rcond=None); e = y - z - X @ b; s = np.sqrt(e @ e / (len(x) - 2) * np.linalg.inv(X.T @ X)[0, 0]); out.append((b[1], b[0] * 252 / gap, b[0] / s if s > 1e-9 else 0.))
    return dict(zip(("beta", "alpha", "alpha_t"), map(float, np.mean(out, 0))))


def against(v, net, m, free=None):
    """v：每日總值；m：指數，最後一日與 v 相同。兩者由同一日起計。"""
    w = m[-len(v):]; free = np.ones(len(v)) if free is None else free[-len(v):]; year = lambda x: float((x[-1] / x[0]) ** (252 / len(x)) - 1); low = lambda x: float((x / np.maximum.accumulate(x) - 1).min()); d = v[1:] / v[:-1] - w[1:] / w[:-1]; far = float(d.std() * np.sqrt(252))
    return dict(yearly=year(v), market=year(w), extra=year(v) - year(w), drawdown=low(v), market_low=low(w), track=far, ratio=float(d.mean() * 252 / far) if far > 1e-9 else 0., net_win=float((net > 0).mean()) if len(net) else 0., good_12=float((v[252:] > v[:-252]).mean()), beat_12=float((v[252:] / v[:-252] > w[252:] / w[:-252]).mean())) | link(v, w, free)


def middle(x):
    e = [v["extra"] for v in x]; return {k: float(np.median([v[k] for v in x])) for k in x[0]} | dict(count=len(x), extra_low=float(np.min(e)), extra_high=float(np.max(e)))


def begin(step):
    """12 個開始日，平均分布在一期之內。"""
    return [n * step // 12 for n in range(12)]


def look(pn, f, i0, step, m, free=None):
    return middle([against(*hold(pn, f, i0 + j, step), m, free) for j in begin(step)])


def load(data, out, span):
    first, until = SPANS[span]; pn = R.Panel(data, until); B.whole(pn); return pn, int(np.searchsorted(pn.days, first)), pn.AC[:, pn.spy].astype(float)


def short(pn, out):
    return H.ratio(np.load(f"{out}/short.npy")[:, :pn.T].astype(float))


def interest(path, pn):
    """每日短期利率的累計值。"""
    if not path:
        return None
    d = pd.read_csv(path, usecols=["Date", "TBILL3M"]).set_index("Date")["TBILL3M"].astype(float).ffill(); return np.cumprod(1 + d.reindex([str(x) for x in pn.days]).ffill().bfill().to_numpy() / 100 / 252)


# ---------------------------------------------------------------- 第一百三十二輪

def parts(data, out, span, rate=None):
    pn, i0, m = load(data, out, span); free = interest(rate, pn); calm = B.fair(data)(pn); full = pn.full; r = {EQUAL: equal(full), CALM: equal(calm)}
    if span != "fresh":
        V, s = value(data, out, pn), short(pn, out); r = {WEIGHTED: biggest(V, full, top=1.), REST: biggest(V, full, top=1., skip=10)} | r | {LOW: equal(calm, s, .2)}
    x = {n: look(pn, f, i0, 60, m, free) for n, f in r.items()}
    if span != "fresh":
        t = np.arange(i0, pn.T, 60); own = lambda f: np.array([len(f(k)[0]) for k in t]); x["數量"] = {n: float(own(f).mean()) for n, f in r.items()}; x["最大 10 間佔全部市值"] = float(np.mean([np.sort(np.nan_to_num(np.where(full[k], V[k], 0)))[-10:].sum() / np.nansum(np.where(full[k], V[k], 0)) for k in t]))
    return x


# ---------------------------------------------------------------- 第一百三十四輪

def core(data, out, span, rate=None):
    pn, i0, m = load(data, out, span); free = interest(rate, pn); V, s = value(data, out, pn), short(pn, out); can = pn.full & H.moving(pn.AC) & np.isfinite(s); return {name(x): look(pn, biggest(V, can, s, x[0], x[1]), i0, x[2], m, free) for x in SETS + WHOLE}


def pick(r):
    """只看 2010-10 至 2018-07，揀每年超額回報與波動的比例最高的一種。"""
    return max(SETS, key=lambda x: r["core_old"][name(x)]["ratio"])


def luck(data, out, span, x):
    """同一設定，評分改為隨機，共 LUCK 套。"""
    pn, i0, m = load(data, out, span); V, s = value(data, out, pn), short(pn, out); can = pn.full & H.moving(pn.AC) & np.isfinite(s); n, part, step = x; go = lambda score: look(pn, biggest(V, can, score, n, part), i0, step, m)["extra"]; own = go(s)
    e = np.array([go(np.where(np.isfinite(s), np.random.default_rng([25, k]).random(s.shape), np.nan)) for k in range(LUCK)]); return dict(name=name(x), own=own, low=float(np.quantile(e, .05)), middle=float(np.median(e)), high=float(np.quantile(e, .95)), beats=float((own > e).mean()))


def judge(r):
    x = pick(r); a = r["core_new"][name(x)]; many = sum(r["core_new"][name(y)]["extra"] > 0 for y in SETS); checks = {"每年回報高過標普 500 指數最少 1 點": a["extra"] >= .01, "最大跌幅不深過標普 500 指數多過 2 點": a["drawdown"] >= a["market_low"] - .02, "高過 95% 的隨機評分": r["luck_new"]["beats"] >= .95, "18 種設定之中最少 12 種高過標普 500 指數": many >= 12}
    return dict(name=name(x), rule=list(x), many=many, checks={k: bool(v) for k, v in checks.items()}, result="合格" if all(checks.values()) else "不合格")


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["parts", "core", "luck", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--span", choices=list(SPANS)); ap.add_argument("--rate"); a = ap.parse_args(); old = json.load(open(f"{HERE}/results/win_rate_core.json")) if a.stage in ("luck", "judge") else {}
    r = {"judged": judge(old)} if a.stage == "judge" else {f"{a.stage}_{a.span}": luck(a.data, a.out, a.span, pick(old)) if a.stage == "luck" else dict(parts=parts, core=core)[a.stage](a.data, a.out, a.span, a.rate)}
    merge(r); print(json.dumps(r, ensure_ascii=False, indent=1))
