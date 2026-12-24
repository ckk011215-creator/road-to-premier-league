"""Open the locked 2021-2026 period once and score the registered candidates (see PROTOCOL.md).

Usage: python holdout.py --data DIR --round1 a.npz ... --round2 b.npz ... --out results/holdout.json
"""
import argparse, json
import numpy as np, pandas as pd
import engine as E, evolve as V

START, END = "2021-01-04", "2026-12-17"


def block_p(a, b, n=4000, L=21, seed=1):
    """Share of stationary-bootstrap resamples in which strategy a's Sharpe does not beat b's (both excess of cash)."""
    rng = np.random.default_rng(seed); T = len(a); X = np.column_stack([a, b]); worse = 0
    for _ in range(n):
        idx = np.empty(T, int); i = rng.integers(T)
        jump = rng.random(T) < 1 / L; starts = rng.integers(0, T, T)
        for t in range(T):
            i = starts[t] if jump[t] else (i + 1) % T
            idx[t] = i
        Y = X[idx]; s = Y.mean(0) / Y.std(0); worse += s[0] <= s[1]
    return worse / n


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default="data"); ap.add_argument("--round1", nargs="+"); ap.add_argument("--round2", nargs="+"); ap.add_argument("--out", default="results/holdout.json")
    a = ap.parse_args(); W, etf, us, cr = E.load(a.data); w = W["ETF"]
    def champs(files, timing):
        V.TIMING_ONLY = timing; X, F = [], []
        for f in files:
            r = np.load(f); X += list(r["top"][:, 0]); F += list(r["topF"][:, 0])
        P = [V.decode(x) for x in X]; V.TIMING_ONLY = False
        return P[int(np.argmax(F))], P
    r1, r1all = champs(a.round1, False); r2, r2all = champs(a.round2, True)
    def committee(P):
        rs = [w.run(p, START, END) for p in P]
        return E.Result(sum(r.ret for r in rs) / len(rs), rs[0].cash, float(np.mean([r.turnover for r in rs])), sum(r.weights for r in rs) / len(rs))
    runs = {"V0": w.run(E.V0, START, END), "R1": w.run(r1, START, END), "R1-C": committee(r1all), "R2": w.run(r2, START, END), "R2-C": committee(r2all)}
    out = {}; nav = {}
    for k, r in list(runs.items()):
        st = w.run(dict(E.STATIC, b=r.weights.mean().to_numpy()), START, END)
        s, q = r.stats(), st.stats(); ex, ey = (r.ret - r.cash).to_numpy(), (st.ret - st.cash).to_numpy()
        out[k] = dict(s, avg_weights=r.weights.mean().round(3).to_dict(), avg_invested=float(r.weights.sum(axis=1).mean()), static=q, p_not_better_than_static=block_p(ex, ey))
        nav[k] = r.ret; nav["STATIC-" + k] = st.ret
    for k, b in {"SPY": [1, 0, 0, 0, 0, 0, 0, 0], "60/40": [.6, 0, 0, .4, 0, 0, 0, 0], "CASH": [0] * 8}.items():
        r = w.run(dict(E.STATIC, b=b), START, END); out[k] = r.stats(); nav[k] = r.ret
    base = (runs["V0"].ret - runs["V0"].cash).to_numpy()
    for k in ("R1", "R1-C", "R2", "R2-C"):
        out[k]["p_not_better_than_V0"] = block_p((runs[k].ret - runs[k].cash).to_numpy(), base)
    out["decision"] = next((k for k in sorted(("R1", "R1-C", "R2", "R2-C"), key=lambda k: -out[k]["sharpe"]) if out[k]["sharpe"] > out["V0"]["sharpe"] and out[k]["sharpe"] > out[k]["static"]["sharpe"]), "V0")
    json.dump(out, open(a.out, "w"), indent=1, default=float); pd.DataFrame(nav).to_csv(a.out.replace(".json", "_returns.csv"), float_format="%.7f")
    print(f"HOLDOUT {START} to {END}\n{'':12s} CAGR    vol  Sharpe  MaxDD  worst12m turnover  invested")
    for k, s in out.items():
        if isinstance(s, dict):
            print(f"{k:12s} {s['cagr']*100:5.1f}% {s['vol']*100:5.1f}% {s['sharpe']:6.2f} {s['maxdd']*100:6.1f}% {s['worst12m']*100:6.1f}% {s['turnover']:6.1f}x  {s.get('avg_invested', float('nan'))*100:5.0f}%")
            if "static" in s:
                q = s["static"]; print(f"  └ static   {q['cagr']*100:5.1f}% {q['vol']*100:5.1f}% {q['sharpe']:6.2f} {q['maxdd']*100:6.1f}% {q['worst12m']*100:6.1f}%          P(no better than static)={s['p_not_better_than_static']:.2f}" + (f"  P(no better than V0)={s['p_not_better_than_V0']:.2f}" if "p_not_better_than_V0" in s else ""))
    print("DECISION:", out["decision"])
