"""Average progress of the genetic search, generation by generation, on the training and the validation period.

Usage: python evolution_history.py --round1 evo1.npz ... --round2 time11.npz ... --out results/evolution_history.json
"""
import argparse, json
import numpy as np

KEYS = ("fit", "dev_sharpe", "val_sharpe", "top20_val", "val_others", "val_mdd")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--round1", nargs="+"); ap.add_argument("--round2", nargs="+"); ap.add_argument("--out", default="results/evolution_history.json")
    a = ap.parse_args(); out = {}
    for name, files in (("round1", a.round1), ("round2", a.round2)):
        runs = [np.load(f) for f in files]; H = [h for r in runs for h in json.loads(str(r["hist"]))]; n = min(len(h) for h in H)
        out[name] = dict(islands=len(H), versions=int(sum(r["F"].size for r in runs)),
                         generations=[dict(gen=g, **{k: round(float(np.mean([h[g][k] for h in H])), 4) for k in KEYS if k in H[0][g]}) for g in range(n)])
        for g in (0, 5, n - 1): print(name, out[name]["islands"], "islands", out[name]["versions"], "versions", out[name]["generations"][g])
    json.dump(out, open(a.out, "w"), indent=1)
