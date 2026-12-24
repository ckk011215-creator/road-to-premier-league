"""第八十一輪：讓程式自己演化出選股公式（進化演算法，又稱遺傳編程）。規則在計算之前寫在 WIN_RATE.md。
用法：python win_evolve.py pack  --data 資料夾 --out 資料夾 --keep 資料夾                       整理資料，只需要一次
      python win_evolve.py grow  --keep 資料夾 --seed 1 [--mixed]                              演化一次；--mixed：先把每日的回報在公司之間隨機調亂，作為對照
      python win_evolve.py judge --data 資料夾 --out 資料夾 --keep 資料夾                       揀選一條公式，再用確認段比較
資料夾由 win_data.py 及 win_short.py 產生。結果寫入 results/win_rate_evolve.json。
一條公式是一棵樹：整數代表第幾項資料；其他是（運算, 部分, 部分…）。每項資料先轉為當日名次，再減 0.5，所以 0 就是中間。"""
import argparse, json, os, time, warnings
import numpy as np, pandas as pd
import win_basket as B, win_data as D, win_entry as E, win_flow as F, win_next as N, win_short as H

HERE = os.path.dirname(os.path.abspath(__file__)); NEW, NOW = N.NEW, N.NOW; GROW, CHOOSE, FOUND = "2009-09 至 2014-12", "2015-01 至 2018-07", "演化出來的公式"
SPANS = {GROW: (H.FIRST, "2015-01-01"), CHOOSE: ("2015-01-01", H.MIDDLE), NEW: N.TWO[NEW]}; STEP, HOLD = 5, 20; SIZE, GENS, PARTS, PRICE, TOP, SAME = 800, 25, 15, .05, 50, .9; BEST, FIGHT = 10, 10       # 每代直接保留的條數；每次抽多少條比較
KINDS = {"加": 2, "減": 2, "乘": 2, "較大": 2, "較小": 2, "相反": 1, "絕對值": 1, "名次": 1, "如果": 3}; SEEDS, MIXED = (1, 2, 3), (101, 102, 103)


# ---------------------------------------------------------------- 22 項資料

def items(b, S):
    """全部在當日收市後已知。"""
    C, R = b.C, b.R; back = lambda n: C / C.shift(n) - 1; DV = pd.DataFrame(np.where(b.DV > 0, b.DV, np.nan).astype(float)); V = DV / b.PX.astype(float); s = {n: H.ratio(S, n, int(np.ceil(.75 * n))) for n in (5, 20, 60)}
    x = {f"過去 {n} 日回報": back(n) for n in (1, 5, 10, 21, 63, 126, 252)} | {"第 252 至 21 日前的回報": C.shift(21) / C.shift(252) - 1} | {f"{n} 日波動": D.roll(R, n).std() for n in (20, 60)} | {"20 日之內最大單日升幅": D.roll(R, 20).max()}
    x |= {f"收市價相對 {n} 日最高位": C / D.roll(C, n).max() for n in (20, 250)} | {f"收市價相對 {n} 日平均線": C / D.roll(C, n).mean() for n in (50, 200)} | {"5 日相對 60 日成交量": D.roll(V, 5).mean() / D.roll(V, 60).mean(), "成交額": D.roll(DV, 20).mean(), "每元成交額的股價變動": D.roll(R.abs() / DV, 20).mean()}
    return {n: np.asarray(v, float) for n, v in x.items()} | {f"{n} 日沽空比例": s[n] for n in s} | {"5 日減 60 日沽空比例": s[5] - s[60]}


class Grid:
    """只留下指定日子之中可以選的公司，令計算快一點。X：資料 × 日 × 位置；i：每個位置是哪一間公司；M：有沒有公司。沒有資料的格當作中間。"""
    def __init__(self, x, ok, days, y=None):
        self.days, self.n = days, ok[days].sum(1); K = int(self.n.max()); self.i = np.argsort(~ok[days], axis=1, kind="stable")[:, :K]; self.M = np.arange(K) < self.n[:, None]; self.names = list(x); self.X = np.zeros((len(x), len(days), K), np.float32)
        for k, v in enumerate(x.values()):
            q = pd.DataFrame(np.where(ok[days], v[days], np.nan)); m = q.notna().sum(1).to_numpy()[:, None]; self.X[k] = np.where(self.M, np.nan_to_num(np.take_along_axis(q.rank(axis=1).to_numpy() / np.maximum(m, 1) - .5, self.i, 1)), 0)
        self.tie = np.random.default_rng(0).random(self.M.shape).astype(np.float32) * 1e-6                                                      # 分數完全相同時，用固定的隨機小數分先後
        if y is not None:
            self.fill(np.take_along_axis(y[days], self.i, 1))

    def fill(self, y):
        self.y = np.where(self.M, y, 0.).astype(float); self.mean = self.y.sum(1) / self.n; return self

    def mix(self, seed):
        """每日把回報在公司之間隨機調亂。"""
        rng = np.random.default_rng(seed); y = self.y.copy()
        for d, n in enumerate(self.n):
            y[d, :n] = y[d, rng.permutation(n)]
        return self.fill(y)

    def spot(self, v):
        """由低至高的位置，1 至 n；沒有公司的格是 0 或以下。"""
        o = np.argsort(np.where(self.M, v + self.tie, -np.inf), axis=1); r = np.empty_like(o); np.put_along_axis(r, o, np.arange(1, o.shape[1] + 1)[None], 1); return r - (o.shape[1] - self.n)[:, None]

    def place(self, v):
        """當日名次，0 至 1。"""
        return np.where(self.M, self.spot(v) / self.n[:, None], .5).astype(np.float32)

    def gap(self, v):
        """每日：分數最高的五分之一，減去當日全部公司的平均。"""
        m = self.spot(v) * 5 > 4 * self.n[:, None]; return (self.y * m).sum(1) / m.sum(1) - self.mean


def sample(days, begin, end, hold=HOLD, step=STEP):
    """每 step 日取一日，而且最後一次的回報在 end 之前已經完結。"""
    a, z = np.searchsorted(days, [begin, end]); return np.arange(a, z - hold - 1, step)


# ---------------------------------------------------------------- 公式

def parts(f):
    return 1 if isinstance(f, int) else 1 + sum(map(parts, f[1:]))


def value(f, g):
    if isinstance(f, int):
        return g.X[f]
    a = [value(q, g) for q in f[1:]]; k = f[0]
    return a[0] + a[1] if k == "加" else a[0] - a[1] if k == "減" else a[0] * a[1] if k == "乘" else np.maximum(*a) if k == "較大" else np.minimum(*a) if k == "較小" else -a[0] if k == "相反" else np.abs(a[0]) if k == "絕對值" else g.place(a[0]) - .5 if k == "名次" else np.where(g.place(a[0]) > .5, a[1], a[2])


def text(f, names):
    if isinstance(f, int):
        return f"［{names[f]}］"
    a = [text(q, names) for q in f[1:]]; sign = {"加": "＋", "減": "－", "乘": "×"}.get(f[0])
    return f"（{a[0]} {sign} {a[1]}）" if sign else f"如果 {a[0]} 高於中間就用 {a[1]}，否則用 {a[2]}" if f[0] == "如果" else f"{f[0]}（{'，'.join(a)}）"


def spots(f, path=()):
    """全部部分的位置。"""
    return [path] + ([] if isinstance(f, int) else [q for k, a in enumerate(f[1:], 1) for q in spots(a, path + (k,))])


def at(f, path):
    return f if not path else at(f[path[0]], path[1:])


def put(f, path, new):
    return new if not path else f[:path[0]] + (put(f[path[0]], path[1:], new),) + f[path[0] + 1:]


def plant(rng, deep, n, full=False):
    """隨機公式。deep：最多幾層。"""
    if deep == 0 or (not full and rng.random() < .3):
        return int(rng.integers(n))
    k = list(KINDS)[rng.integers(len(KINDS))]; return (k,) + tuple(plant(rng, deep - 1, n, full) for _ in range(KINDS[k]))


def anywhere(rng, f):
    q = spots(f); return q[rng.integers(len(q))]


def cross(rng, a, b, n):
    """把甲的一部分換成乙的一部分。"""
    return put(a, anywhere(rng, a), at(b, anywhere(rng, b)))


def branch(rng, a, _, n):
    """把一部分換成新的隨機公式。"""
    return put(a, anywhere(rng, a), plant(rng, int(rng.integers(0, 3)), n))


def point(rng, a, _, n):
    """只改一點：換一項資料，或者換一個部分數目相同的運算。"""
    p = anywhere(rng, a); f = at(a, p)
    if isinstance(f, int):
        return put(a, p, int(rng.integers(n)))
    same = [k for k, c in KINDS.items() if c == KINDS[f[0]]]; return put(a, p, (same[rng.integers(len(same))],) + f[1:])


def shrink(rng, a, _, n):
    """用某一部分代替包着它的部分。"""
    p = anywhere(rng, a); f = at(a, p); return put(a, p, at(f, anywhere(rng, f)))


WAYS = ((.70, cross), (.85, branch), (.95, point), (1., shrink))


# ---------------------------------------------------------------- 演化

def mark(f, g):
    """成績：t 值，只用不重疊的時段。"""
    return H.apart(g.gap(value(f, g)), HOLD // STEP)


def evolve(g, seed, size=SIZE, gens=GENS, tell=None):
    """傳回最後一代（由好至差）、每一代的最好成績，以及每條公式的 t 值。"""
    rng, n, memo, story = np.random.default_rng(seed), len(g.X), {}, []
    def fit(f):
        k = repr(f); memo[k] = memo[k] if k in memo else mark(f, g); return memo[k] - PRICE * parts(f)
    now = {}
    while len(now) < size:
        f = plant(rng, int(rng.integers(2, 5)), n, rng.random() < .5); now.update({repr(f): f} if parts(f) <= PARTS else {})
    now = list(now.values())
    for k in range(gens):
        m = np.array([fit(f) for f in now]); o = np.argsort(-m, kind="stable"); now = [now[j] for j in o]; story.append(dict(best=float(m[o[0]]), t=memo[repr(now[0])], middle=float(np.median(m)), tried=len(memo)))
        if tell:
            tell(k + 1, story[-1])
        if k == gens - 1:
            return now, story, memo
        new = {repr(f): f for f in now[:BEST]}; pick = lambda: now[int(rng.integers(0, size, FIGHT).min())]
        while len(new) < size:
            u = rng.random(); f = next(w for q, w in WAYS if u < q)(rng, pick(), pick(), n); new.update({repr(f): f} if parts(f) <= PARTS else {})
        now = list(new.values())


def different(now, g, top=TOP, same=SAME):
    """由好至差，只留下與之前每一條的平均每日名次相關都低過 0.9 的公式。"""
    keep, seen = [], []
    for f in now:
        r = np.where(g.M, g.place(value(f, g)), 0.); r = np.where(g.M, r - r.sum(1, keepdims=True) / g.n[:, None], 0.); r = (r / np.sqrt((r ** 2).sum(1, keepdims=True))).ravel()
        if all(float(r @ q) / len(g.n) < same for q in seen):
            keep.append(f); seen.append(r)
        if len(keep) == top:
            break
    return keep


def world(data, out):
    """可以選的公司與現有做法相同，但只用有成交額的公司。"""
    p = N.Pool(data, out, fix=B.whole); can = p.can & (p.b.DV > 0); return p, can, items(p.b, p.S)


def grids(p, can, x, seed=None):
    r = {k: Grid(x, can & np.isfinite(p.y[HOLD]), sample(p.b.days, *z), p.y[HOLD]) for k, z in SPANS.items()}; return r if seed is None else {k: g.mix(mixer(seed, k)) for k, g in r.items()}


def mixer(seed, span):
    """調亂回報用的種子，每段不同。"""
    return seed * 10 + list(SPANS).index(span)


def pack(data, out, keep):
    """把演化段的資料存成一個小檔案，令每次演化不用再載入全部股價。"""
    os.makedirs(keep, exist_ok=True); g = grids(*world(data, out))[GROW]; np.savez(f"{keep}/grid.npz", **{k: np.array(v) for k, v in vars(g).items()})


def unpack(keep):
    z = np.load(f"{keep}/grid.npz"); g = object.__new__(Grid); g.__dict__.update({k: z[k] for k in z.files}); g.names = [str(n) for n in g.names]; return g


def grow(keep, seed, mixed):
    t0 = time.time(); g = unpack(keep); g = g.mix(mixer(seed, GROW)) if mixed else g; now, story, memo = evolve(g, seed, tell=lambda k, s: print(seed, k, {a: round(b, 2) for a, b in s.items()}, round(time.time() - t0), "秒", flush=True))
    json.dump(dict(mixed=mixed, story=story, formulas=different(now, g)), open(f"{keep}/{seed}.json", "w"), ensure_ascii=False)


# ---------------------------------------------------------------- 揀選及確認

def tree(f):
    return f if isinstance(f, int) else (f[0],) + tuple(tree(q) for q in f[1:])


def family(files, g):
    """幾次演化合計：每條公式在三段的 t 值，用揀選段選一條。"""
    x = [(q, tree(f)) for q in files for f in q["formulas"]]; t = {k: np.array([mark(f, v) for _, f in x]) for k, v in g.items()}; j = int(np.argmax(t[CHOOSE])); return x[j][1], dict(count=len(x), best={k: float(v[j]) for k, v in t.items()}, top={k: float(v.max()) for k, v in t.items()}, average={k: float(v.mean()) for k, v in t.items()}, above={k: float((v > 2).mean()) for k, v in t.items()}, tried=[q["story"][-1]["tried"] for q in files], story=[[s["t"] for s in q["story"]] for q in files])


def judge(data, out, keep):
    p, can, x = world(data, out); g = grids(p, can, x); read = lambda q: json.load(open(f"{keep}/{q}.json")); f, real = family([read(q) for q in SEEDS], g); names = list(x); r = {"真實": real | dict(formula=text(f, names), parts=parts(f))}
    fake = [family([read(q)], grids(p, can, x, q))[1] for q in MIXED]; r["調亂回報之後"] = fake; now = names.index("20 日沽空比例"); r["現有"] = {k: mark(("相反", now), v) for k, v in g.items()}
    every = np.arange(np.searchsorted(p.b.days, SPANS[GROW][0]), len(p.b.days)); a = Grid(x, can, every[can[every].any(1)]); v = np.full(can.shape, np.nan); d, k = np.nonzero(a.M); v[a.days[d], a.i[d, k]] = -value(f, a)[d, k]; m = can & np.isfinite(v)
    r["每次買 2 隻"] = E.table(p, m, {NOW: p.short, FOUND: v}, {NEW: N.TWO[NEW]}); r["與現有評分的相關"] = {k: F.alike(np.where(m, v, np.nan), np.where(m, p.short, np.nan), (p.b.days >= z[0]) & (p.b.days < z[1]) & m.any(1)) for k, z in SPANS.items()}; r["用了多少次"] = uses([tree(q) for s in SEEDS for q in read(s)["formulas"]], names)
    return r | dict(verdict=decide(r))


def uses(fs, names):
    """每項資料在多少條公式之中出現。"""
    has = lambda f: {f} if isinstance(f, int) else set().union(*map(has, f[1:])); return {n: float(np.mean([k in has(f) for f in fs])) for k, n in enumerate(names)}


def decide(r):
    """登記的確認標準。"""
    t, u = r["真實"]["best"][NEW], r["現有"][NEW]; x, y = ({h: r["每次買 2 隻"][n][f"持有 {h} 日"]["two"][NEW] for h in (20, 60)} for n in (FOUND, NOW))
    return N.decide(FOUND, NOW, {"t 值達到 2.5，而且高於現有": t >= 2.5 and t > u, "持有 60 日的勝率及每宗平均都高於現有": all(x[60][m] > y[60][m] for m in ("net_win", "net")), "持有 20 日的勝率不低於現有": x[20]["net_win"] >= y[20]["net_win"]})


if __name__ == "__main__":
    warnings.simplefilter("ignore"); ap = argparse.ArgumentParser(); ap.add_argument("stage", choices=["pack", "grow", "judge"]); ap.add_argument("--data"); ap.add_argument("--out"); ap.add_argument("--keep", required=True); ap.add_argument("--seed", type=int, default=1); ap.add_argument("--mixed", action="store_true"); a = ap.parse_args()
    if a.stage == "pack":
        pack(a.data, a.out, a.keep)
    elif a.stage == "grow":
        grow(a.keep, a.seed, a.mixed)
    else:
        r = judge(a.data, a.out, a.keep); json.dump(r, open(f"{HERE}/results/win_rate_evolve.json", "w"), ensure_ascii=False, indent=1); print(json.dumps(r, ensure_ascii=False, indent=1))
