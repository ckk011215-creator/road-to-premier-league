"""bot 與研究引擎必須作出相同決定。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import datetime as dt
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "research")]
try:
    import numpy as np
    import pandas as pd
    import engine as E
except ImportError:
    E = None

from safebot import config, strategy  # noqa: E402

CFG = config.load(os.path.join(ROOT, "config.json"))
A = list(CFG["strategy"]["budgets"])


def world(seed, days=1800):
    """有升有跌的隨機市況，令各種票數及換倉情況都會出現。"""
    rng = np.random.default_rng(seed)
    drift = np.repeat(rng.normal(0.0002, 0.0012, (days // 90 + 1, len(A))), 90, axis=0)[:days]
    px = pd.DataFrame(100 * np.cumprod(1 + drift + rng.normal(0, 0.009, (days, len(A))), axis=0), pd.bdate_range("2015-01-01", periods=days), A)
    return px, E.World(px, pd.Series(0.00015, px.index), [0.001] * len(A))


@unittest.skipIf(E is None, "未安裝研究用套件")
class Parity(unittest.TestCase):
    def test_same_budgets_and_rules(self):
        self.assertEqual({a: b for a, b in zip(E.CORE, E.V0["b"]) if b}, CFG["strategy"]["budgets"])
        used = [n for n, w in zip(E.LOOKBACKS, E.V0["lw"]) if w]
        self.assertEqual((used, E.V0["freq"], E.V0["band"]), (CFG["strategy"]["lookbacks"], CFG["strategy"]["check_every_sessions"], CFG["strategy"]["band"]))

    def test_every_decision_matches(self):
        """由引擎每次換倉前的持倉出發，bot 計出來的換倉結果要逐項相同。"""
        st, checks = dict(CFG["strategy"]), 0
        for seed in range(4):
            px, w = world(seed)
            r = w.run(dict(E.V0, b=list(st["budgets"].values())), px.index[260])
            post, ret, cash = r.weights.to_numpy(), w.R[260:], w.C[260:]
            for k in range(5, len(post), 5):
                grown = post[k - 1] * (1 + ret[k])
                pre = grown / (grown.sum() + (1 - post[k - 1].sum()) * (1 + cash[k]))
                closes = {a: px[a].iloc[:260 + k].tolist() for a in A}  # 只用到前一日收市的數據
                target = strategy.target_weights(closes, st)
                if sum(target.values()) > 0.98:
                    continue  # 全數投資時 bot 會留 1% 現金，與引擎不同，屬刻意設計
                price = {a: px[a].iloc[260 + k] for a in A} | {"SGOV": 100.0}
                qty = {a: pre[i] * 1e6 / price[a] for i, a in enumerate(A)} | {"SGOV": (0.99 - pre.sum()) * 1e4}
                got = dict(qty)
                for s, n in strategy.plan_orders(1e6, 1e4, qty, price, target, st):
                    got[s] += n
                after = np.array([got[a] * price[a] / 1e6 for a in A])
                if after.sum() < 0.985:
                    np.testing.assert_allclose(after, post[k], atol=2e-4, err_msg=f"seed {seed} day {k}")
                    checks += 1
        self.assertGreater(checks, 800)


if __name__ == "__main__":
    unittest.main()
