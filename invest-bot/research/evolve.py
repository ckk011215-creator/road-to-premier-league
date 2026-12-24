"""Evolutionary search for the allocation rule. Never reads anything after 2020-12-31 (see PROTOCOL.md).

Each island is an independent genetic algorithm. Fitness is measured on the DEV period only, across three
"worlds" (ETF portfolio 2006-2015, US stock/bond 1929-2004, five other stock markets to 2015). The VAL period
2016-2020 is recorded for every generation's champion but is never used for selection inside the search.

Round 1 evolves everything. Round 2 (--timing-only 1) keeps V0's asset budgets fixed and evolves only the timing rules,
which are supported by far more data (seven markets, up to 87 years) than the choice of assets is.

Usage: python evolve.py --data DIR --out FILE.npz [--gens 60 --pop 200 --islands 4 --seed 0 --timing-only 0]
"""
import argparse, json, time
from multiprocessing import Pool
import numpy as np
from numba import njit
import engine as E

DEV_END, VAL = "2015-12-31", ("2016-01-04", "2020-12-31")
ETF_FOLDS = [("2006-01-03", "2008-12-31"), ("2009-01-02", "2011-12-30"), ("2012-01-03", "2015-12-31")]
US_FOLDS = [("1929-01-02", "1939-12-30"), ("1940-01-02", "1961-12-29"), ("1962-01-02", "1972-12-29"),
            ("1973-01-02", "1982-12-31"), ("1983-01-03", "1994-12-30"), ("1995-01-03", "2004-12-31")]
OTHERS = {"NASDAQ": ("1972-06-01", "1994-01-01"), "NIKKEI": ("1966-06-01", "1990-01-01"), "FTSE100": ("1985-06-01", "2000-01-01"),
          "DAX": ("1989-06-01", "2002-01-01"), "HANGSENG": ("1988-06-01", "2002-01-01")}  # (start, fold split)
DIM = 25
FREQS = (1, 5, 10, 21)


TIMING_ONLY = False


def decode(x):
    x = np.clip(x, 0, 1)
    if TIMING_ONLY:
        return dict(decode_all(x), b=np.array(E.V0["b"]))
    return decode_all(x)


def decode_all(x):
    raw = np.where(x[:8] < 0.15, 0, x[:8]); raw = raw if raw.sum() > 0 else np.ones(8)
    lw = np.where(x[9:15] < 0.2, 0, x[9:15]); lw = lw if lw.sum() > 0 else np.ones(6)
    return dict(b=raw / raw.sum() * (0.5 + 0.5 * x[8]), lw=lw / lw.sum(), alpha=float(x[15]), hyst=int(min(3, x[16] * 4)), volhl=int(x[17] > .5),
                vmult=99.0 if x[18] > .8 else 0.7 + x[18] * 2.5, floor=max(0.0, x[19] * 0.7 - 0.1), pvol=9.0 if x[20] > .85 else 0.03 + x[20] * 0.14,
                band=x[21] * 0.06, freq=FREQS[int(min(3, x[22] * 4))], dd0=0.03 + x[23] * 0.2, ddk=0.0 if x[24] < .4 else (x[24] - .4) / .6)


@njit(cache=True)
def fold_sharpes(ret, cash, edges):
    out = np.zeros(len(edges))
    for f in range(len(edges)):
        a, b = edges[f]; ex = ret[a:b] - cash[a:b]; s = ex.std()
        out[f] = ex.mean() / s * np.sqrt(252) if s > 1e-7 else 0.0
    return out


@njit(cache=True)
def nav_stats(ret, cash):
    nav = 1.0; peak = 1.0; mdd = 0.0; cn = 1.0
    for r, c in zip(ret, cash):
        nav *= 1 + r; cn *= 1 + c; peak = max(peak, nav); mdd = min(mdd, nav / peak - 1)
    y = 252.0 / len(ret); ex = ret - cash; s = ex.std()
    return nav ** y - cn ** y, mdd, (ex.mean() / s * np.sqrt(252) if s > 1e-7 else 0.0)


class Judge:
    def __init__(self, data):
        self.W, *_ = E.load(data)
        for w in self.W.values():  # physically drop the holdout
            assert w.window(None, VAL[1])[1] <= len(w.index)
        w = self.W["ETF"]; self.dev = w.window(ETF_FOLDS[0][0], DEV_END); self.val = w.window(*VAL)
        self.edges = np.array([np.subtract(w.window(*f), self.dev[0]) for f in ETF_FOLDS])
        u = self.W["US"]; self.us = u.window(US_FOLDS[0][0], US_FOLDS[-1][1]); self.usedges = np.array([np.subtract(u.window(*f), self.us[0]) for f in US_FOLDS])
        self.oth = []
        for m, (a, mid) in OTHERS.items():
            w = self.W[m]; i0, i1 = w.window(a, DEV_END); im = w.window(None, mid)[1]
            self.oth.append((w, i0, i1, np.array([(0, im - i0), (im - i0, i1 - i0)])))

    def score(self, p):
        agg = lambda s: s.mean() - 0.5 * s.std()
        w = self.W["ETF"]; r, turn, _ = w.sim(p, *self.dev); c = w.C[slice(*self.dev)]
        ex, mdd, sr = nav_stats(r, c); a = agg(fold_sharpes(r, c, self.edges))
        pen = 5 * max(0, -mdd - .15) + 15 * max(0, .03 - ex)
        b = p["b"]; q = dict(p, b=np.array([b[0] + b[1] + b[2] + b[7], b[3] + b[4]]))
        u = self.W["US"]; ru, _, _ = u.sim(q, *self.us); cu = u.C[slice(*self.us)]
        exu, mddu, _ = nav_stats(ru, cu); au = agg(fold_sharpes(ru, cu, self.usedges)); pen += 2 * max(0, -mddu - .20)
        so = np.concatenate([fold_sharpes(w.sim(dict(p, b=np.array([1.0])), i0, i1)[0], w.C[i0:i1], e) for w, i0, i1, e in self.oth])
        return 0.5 * a + 0.25 * au + 0.25 * agg(so) - pen, dict(dev_sharpe=sr, dev_mdd=mdd, dev_excess=ex, turnover=turn)

    def validate(self, p):
        w = self.W["ETF"]; r, _, _ = w.sim(p, *self.val); ex, mdd, sr = nav_stats(r, w.C[slice(*self.val)])
        so = [nav_stats(w.sim(dict(p, b=np.array([1.0])), *w.window(*VAL))[0], w.C[slice(*w.window(*VAL))])[2] for w, *_ in self.oth]
        return dict(val_sharpe=sr, val_mdd=mdd, val_excess=ex, val_others=float(np.mean(so)))


def island(a):
    global TIMING_ONLY
    data, seed, pop, gens, TIMING_ONLY = a
    rng = np.random.default_rng(seed); J = Judge(data)
    X = rng.random((pop, DIM)); F = np.array([J.score(decode(x))[0] for x in X])
    log = [(x.copy(), f, 0) for x, f in zip(X, F)]; hist = []
    for g in range(gens + 1):
        o = np.argsort(-F); X, F = X[o], F[o]; best = decode(X[0])
        hist.append(dict(gen=g, fit=float(F[0]), median_fit=float(np.median(F)), **J.score(best)[1], **J.validate(best),
                         top20_val=float(np.mean([J.validate(decode(x))["val_sharpe"] for x in X[:20]]))))
        if g == gens:
            break
        n_e = pop // 20; kids = [X[:n_e]]
        t = lambda: X[np.min(rng.integers(0, pop, (pop - n_e, 4)), axis=1)]  # tournament of four (rows are sorted)
        A, B = t(), t(); mask = rng.random(A.shape) < .5; blend = rng.random((len(A), 1))
        C = np.where(rng.random((len(A), 1)) < .5, np.where(mask, A, B), blend * A + (1 - blend) * B)
        C += (rng.random(C.shape) < .15) * rng.normal(0, .18, C.shape); C += (rng.random(C.shape) < .01) * (rng.random(C.shape) - .5) * 2
        X2 = np.clip(np.vstack([kids[0], C]), 0, 1); F2 = np.array([*F[:n_e], *[J.score(decode(x))[0] for x in X2[n_e:]]])
        log += [(x.copy(), f, g + 1) for x, f in zip(X2[n_e:], F2[n_e:])]; X, F = X2, F2
    return dict(hist=hist, X=np.array([l[0] for l in log]), F=np.array([l[1] for l in log]), G=np.array([l[2] for l in log]), top=X[:20], topF=F[:20])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for k, v in dict(data="data", out="results/evolve.npz", gens=60, pop=200, islands=4, seed=0, **{"timing-only": 0}).items():
        ap.add_argument("--" + k, default=v, type=type(v))
    a = ap.parse_args(); t = time.time(); Judge(a.data).score(decode(np.full(DIM, .5)))  # compile once before forking
    with Pool(a.islands) as pool:
        R = pool.map(island, [(a.data, a.seed * 100 + i, a.pop, a.gens, bool(a.timing_only)) for i in range(a.islands)])
    np.savez_compressed(a.out, X=np.stack([r["X"] for r in R]), F=np.stack([r["F"] for r in R]), G=np.stack([r["G"] for r in R]),
                        top=np.stack([r["top"] for r in R]), topF=np.stack([r["topF"] for r in R]), hist=json.dumps([r["hist"] for r in R]))
    print(f"{sum(len(r['F']) for r in R)} versions tested in {time.time() - t:.0f}s")
    for i, r in enumerate(R):
        for h in (r["hist"][0], r["hist"][5], r["hist"][-1]):
            print(i, {k: round(v, 3) for k, v in h.items()})
