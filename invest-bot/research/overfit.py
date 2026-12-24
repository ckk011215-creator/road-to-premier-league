"""Was the evolutionary search finding skill or luck? Uses data up to 2020-12-31 only.

  * rank correlation between training fitness and validation Sharpe over every version tested
  * PBO, the probability of backtest overfitting (Bailey, Borwein, Lopez de Prado & Zhu, CSCV with 16 blocks)
  * DSR, the deflated Sharpe ratio of the champion (Bailey & Lopez de Prado)

Usage: python overfit.py --data DIR --runs a.npz b.npz ... --out results/overfit.json
"""
import argparse, itertools, json
from multiprocessing import Pool
import numpy as np
from scipy import stats as ss
import evolve as V, engine as E

J = None
def _init(data):
    global J; J = V.Judge(data)
def _val(x):
    p = V.decode(x); return J.validate(p)["val_sharpe"], J.validate(p)["val_mdd"], J.score(p)[1]["dev_sharpe"]
def _ret(x):
    w = J.W["ETF"]; i0, i1 = w.window("2006-01-03", "2020-12-31"); return w.sim(V.decode(x), i0, i1)[0] - w.C[i0:i1]


def pbo(M, blocks=16):
    T = M.shape[0] // blocks * blocks; B = M[:T].reshape(blocks, -1, M.shape[1])
    s1, s2, n = B.sum(1), (B ** 2).sum(1), B.shape[1]
    lose = []; oos_of_best = []; oos_med = []
    for c in itertools.combinations(range(blocks), blocks // 2):
        m = np.zeros(blocks, bool); m[list(c)] = True
        sr = lambda k: (s1[k].sum(0) / (k.sum() * n)) / np.sqrt(np.maximum(s2[k].sum(0) / (k.sum() * n) - (s1[k].sum(0) / (k.sum() * n)) ** 2, 1e-12)) * 252 ** .5
        a, b = sr(m), sr(~m); i = a.argmax(); rank = (b < b[i]).mean(); lose.append(rank < .5); oos_of_best.append(b[i]); oos_med.append(np.median(b))
    return float(np.mean(lose)), float(np.mean(oos_of_best)), float(np.mean(oos_med))


def dsr(ret, trial_sr, n_trials):
    T = len(ret); sr = ret.mean() / ret.std(); sd = np.std(trial_sr) / 252 ** .5; g = 0.5772156649
    z = ss.norm.ppf; e_max = sd * ((1 - g) * z(1 - 1 / n_trials) + g * z(1 - 1 / (n_trials * np.e)))
    d = np.sqrt(1 - ss.skew(ret) * sr + (ss.kurtosis(ret, fisher=False) - 1) / 4 * sr ** 2)
    return dict(sharpe=sr * 252 ** .5, luck_benchmark=e_max * 252 ** .5, prob_real=float(ss.norm.cdf((sr - e_max) * np.sqrt(T - 1) / d)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--runs", nargs="+"); ap.add_argument("--out", default="results/overfit.json")
    a = ap.parse_args(); R = [np.load(f) for f in a.runs]; rng = np.random.default_rng(7)
    X = np.concatenate([r["X"].reshape(-1, V.DIM) for r in R]); F = np.concatenate([r["F"].ravel() for r in R]); G = np.concatenate([r["G"].ravel() for r in R])
    pick = rng.choice(len(X), min(6000, len(X)), replace=False)
    champs = np.concatenate([r["top"][:, 0] for r in R])
    with Pool(4, _init, (a.data,)) as pool:
        v = np.array(pool.map(_val, X[pick], chunksize=50)); M = np.array(pool.map(_ret, X[pick[:600]], chunksize=20)).T
        CR = np.array(pool.map(_ret, champs)).T
    out = dict(versions_tested=len(X), spearman_train_vs_val=float(ss.spearmanr(F[pick], v[:, 0])[0]))
    top = F[pick] >= np.quantile(F[pick], .5); out["spearman_top_half"] = float(ss.spearmanr(F[pick][top], v[:, 0][top])[0])
    out["by_generation"] = [dict(gen=[int(lo), int(hi)], train_fit=float(F[pick][k].mean()), dev_sharpe=float(v[k, 2].mean()), val_sharpe=float(v[k, 0].mean()), val_mdd=float(v[k, 1].mean()), n=int(k.sum()))
                            for lo, hi in ((0, 0), (1, 5), (6, 15), (16, 30), (31, 60), (61, 200)) if (k := (G[pick] >= lo) & (G[pick] <= hi)).sum()]
    p = pbo(M); out["pbo"] = dict(probability=p[0], oos_sharpe_of_is_best=p[1], oos_sharpe_median=p[2], strategies=M.shape[1])
    w = E.load(a.data)[0]["ETF"]; n = w.window("2006-01-03", V.DEV_END); n = n[1] - n[0]
    ci = int(np.argmax(np.concatenate([r["topF"][:, 0] for r in R])))
    out["dsr_champion_dev"] = dsr(CR[:n, ci], v[:, 2], len(X))
    json.dump(out, open(a.out, "w"), indent=1); print(json.dumps(out, indent=1))
