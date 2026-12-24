"""第七十一輪（邊做邊學的 AI）的測試。學習部分需要 PyTorch 及 stable-baselines3，沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research")]
try:
    import numpy as np, pandas as pd
    import win_data as D, win_robot as R
except ImportError:
    np = None
try:
    import stable_baselines3 as S
except ImportError:
    S = None


def town(T=700, n=14, seed=0, cut=None):
    """假的市況：隨機升跌，最後一欄是大市。cut：只有首 cut 日的資料。"""
    q = np.random.default_rng(seed); r = q.normal(.0005, .015, (T, n + 1)); C = 50 * np.exp(np.cumsum(r, 0)); O = C * np.exp(q.normal(0, .004, C.shape)); H, L = np.maximum(O, C) * 1.004, np.minimum(O, C) * .996; V = np.tile(1e6 * (1 + np.arange(n + 1.)), (T, 1)) * q.uniform(.9, 1.1, C.shape); k = cut or T
    m = np.ones((T, n + 1), bool); m[:, 2] = False; C[:100, 4] = np.nan; return D.prepare(SimpleNamespace(days=pd.bdate_range("2015-01-01", periods=T).strftime("%Y-%m-%d").to_numpy(str)[:k], names=np.array([f"S{j}" for j in range(n)] + ["SPY"]), AC=C[:k], AO=O[:k], AH=H[:k], AL=L[:k], DV=V[:k], member=m[:k], trade=np.ones((k, n + 1), bool)))


@unittest.skipIf(np is None, "未安裝研究用套件")
class Robot(unittest.TestCase):
    def setUp(self):
        self.old = R.TOP, R.YEAR, R.YEARS, R.QUARTER; R.TOP, R.YEAR, R.YEARS, R.QUARTER = 5, 40, 3, 20; self.b = town(); self.v = R.View(self.b, 300, 400)

    def tearDown(self):
        R.TOP, R.YEAR, R.YEARS, R.QUARTER = self.old

    def test_list_uses_only_the_past(self):
        """名單是之前一年成交金額最大、歷史齊全的成分股；切走之後的數據，名單、資料及警號都不變。"""
        v = self.v; self.assertEqual(v.names.tolist(), [9, 10, 11, 12, 13]); self.assertEqual(v.lo, 300 - 20 - 120); b = town(); b.AC[200, 12] = np.nan; b.member[299, 13] = False; self.assertEqual(R.View(b, 300, 400).names.tolist(), [7, 8, 9, 10, 11]); w = R.View(town(cut=340), 300, 340); np.testing.assert_array_equal(w.names, v.names); np.testing.assert_allclose(w.X, v.X[:340], atol=1e-6); np.testing.assert_allclose(w.storm[:339], v.storm[:339]); self.assertAlmostEqual(w.gate(319), v.gate(319))
        b = town(); b.AC[350:, 9] = np.nan; w = R.View(b, 300, 400); self.assertTrue(np.isfinite(w.C[300:]).all()); np.testing.assert_allclose(w.C[360, 0], b.AC[349, 9])

    def test_signs_and_storm_by_hand(self):
        c = np.linspace(100, 130, 90)[:, None]; x = R.signs(c + 1, c - 1, c); self.assertAlmostEqual(x[-1, 0], (130 / c[-60:].mean() - 1) * 5, places=5); self.assertAlmostEqual(x[-1, 2], 1, places=5); p = c[-30:, 0]; self.assertAlmostEqual(x[-1, 3], (130 - p.mean()) / (.015 * np.abs(p - p.mean()).mean()) / 200, places=5); self.assertAlmostEqual(x[-1, 4], 3., places=5); self.assertTrue(np.isfinite(x).all())
        C = self.v.C; r = C[1:] / C[:-1] - 1; d = 250; s = R.storm(C, 160, 300, n=40); w = r[d - 41:d - 1]; e = r[d - 1] - w.mean(0); self.assertAlmostEqual(s[d], e @ np.linalg.inv(np.cov(w.T)) @ e, places=6); self.assertTrue(np.isnan(s[:201]).all())

    def test_gate(self):
        v = self.v; v.storm = np.full(700, 1.); v.storm[201:280] = np.arange(79.); past = np.arange(79.); v.storm[280:300] = 50.; self.assertEqual(v.gate(299), 78.); v.storm[280:300] = 75.; self.assertAlmostEqual(v.gate(299), np.quantile(past, .9))

    def test_purse_by_hand(self):
        v = SimpleNamespace(names=np.arange(3), C=np.array([[10., 20, 40]] * 4), O=np.array([[10., 20, 40], [10, 20, 40], [11, 20, 40], [10, 20, 40]]), X=np.zeros((4, 15), np.float32)); p = R.Purse(v); f = R.SIDE; p.act(np.array([1., .5, -1]), 0); np.testing.assert_allclose(p.q, [.001, .00025, 0]); self.assertAlmostEqual(p.cash, 1 - .015 * (1 + f)); p.act(np.array([-1., 0, 0]), 1); self.assertAlmostEqual(p.q[0], .001 - .01 * p.worth(0) / 11, places=5); p.act(np.zeros(3), 2, True); self.assertEqual(p.q.sum(), 0); self.assertAlmostEqual(p.worth(3), p.cash)
        p = R.Purse(v, cash=.012); p.q = np.array([.1, 0, 0]); w = p.worth(0); p.act(np.array([0, .6, 1.]), 0); a = .01 * w; self.assertAlmostEqual(p.q[2] * 40, a, places=6); self.assertAlmostEqual(p.q[1] * 20, .012 / (1 + f) - a if .012 / (1 + f) - a < .6 * a else .6 * a, places=6); self.assertGreaterEqual(p.cash, -1e-12)
        p = R.Purse(v); p.even(1); np.testing.assert_allclose(p.q * v.O[1], (1 - f) / 3); p.even(2); w = (1 - f) / 3 * (1.1 + 1 + 1); m = np.abs(w / 3 - (1 - f) / 3 * np.array([1.1, 1, 1])).sum(); self.assertAlmostEqual(float(p.q @ v.O[2]), w - m * f)
        n = SimpleNamespace(names=np.array([1, 2, 7]), C=v.C, O=v.O); q = p.q.copy(); x = q[0] * v.O[3, 0]; p.move(n, 3); np.testing.assert_allclose(p.q, [q[1], q[2], 0]); self.assertAlmostEqual(p.cash, x * (1 - f)); self.assertIs(p.v, n)

    def test_follow_and_live(self):
        """兩種固定做法：每日全力買入、完全不買。上升的季由全力買入操作。警號之後第二日全部是現金。"""
        v = self.v; v.storm[:] = 0.; p = R.Purse(v); w = R.follow(p, lambda s: np.ones(5), range(299, 330), 1.); self.assertGreater(1 - p.cash / p.worth(330), .98); v.storm[310] = 2.; p = R.Purse(v); w = R.follow(p, lambda s: np.ones(5), range(299, 311), 1.); self.assertEqual(p.q.sum(), 0); self.assertAlmostEqual(w[-1], p.cash)
        self.assertEqual([len(x) for x in R.terms(v)], [20] * 5); self.assertEqual(R.terms(v)[0][0], 299); self.assertEqual(R.terms(v)[-1][-1], 398); self.assertEqual(R.sharpe(np.ones(9)), 0.); self.assertGreater(R.sharpe(np.array([1.01, 1.03, 1.04])), 0)
        a, z = R.View(self.b, 300, 400), R.View(self.b, 400, 480); every = {2016: a, 2017: z}; ai = dict(買=lambda s: np.ones(5), 等=lambda s: np.zeros(5)); w, who, turn, used = R.live(every, lambda y: ai); self.assertEqual(len(w), 1 + 100 + 80); s = R.sharpe(R.follow(R.Purse(a), ai["買"], np.arange(279, 299), a.gate(299))); self.assertEqual(who[0], "買" if s > 0 else "等"); self.assertEqual(len(who), 9)
        h, turn = R.hold(every, False); self.assertEqual(len(h), 181); g = a.C[399] / a.O[300]; self.assertAlmostEqual(h[100], (1 - R.SIDE) * g.mean()); g, turn = R.hold(every, True); self.assertEqual(len(g), 181); a.storm[:] = 0.; z.storm[:] = 0.; a.storm[350] = z.storm[279 + 100] = 9.; g, _ = R.hold(every, True); self.assertTrue(np.isfinite(g).all())

    def test_tell_and_rules(self):
        d = np.array(["2018-07-30", "2018-07-31", "2018-08-01", "2018-08-02"]); r = R.tell(np.array([1., 1.1, .99, 1.2]), d); self.assertAlmostEqual(r[R.OLD]["total"], .1); self.assertAlmostEqual(r[R.NEW]["total"], 1.2 / 1.1 - 1); self.assertAlmostEqual(r[R.NEW]["drawdown"], -.1); self.assertAlmostEqual(r[R.ALL]["total"], .2)
        f = lambda y, q: {s: dict(yearly=y, ratio=q) for s in (R.OLD, R.NEW)}; h, a = f(.1, .3), f(.09, .4); self.assertEqual(R.passed([f(.11, .5)] * 2 + [f(.105, .3)], h, a)["result"], "合格")
        for bad in ([f(.11, .5), f(.105, .3), f(.105, .5) | {R.NEW: dict(yearly=.2, ratio=.39)}], [f(.1, .5)] * 3, [f(.11, .4)] * 3, [f(.11, .35)] * 3):
            self.assertEqual(R.passed(bad, h, a)["result"], "不合格")

    @unittest.skipIf(S is None, "未安裝 stable-baselines3")
    def test_school(self):
        """學習環境合乎規格，獎勵加起來等於戶口的變化，最後一日在驗證期之前。三種 AI 都可以學習及操作。"""
        from stable_baselines3.common.env_checker import check_env
        e = R.school(self.v); check_env(e); s, _ = e.reset(); self.assertEqual(s.shape, (31,)); total, end = 0., False
        while not end:
            s, r, _, end, _ = e.step(np.ones(5, np.float32)); total += r
        self.assertAlmostEqual(total, (e.p.worth(e.d) - 1) * 100, places=6); self.assertEqual(e.d, 300 - 20 - 1)
        for n in R.STEPS:
            m = getattr(S, n)("MlpPolicy", R.school(self.v), seed=1, device="cpu", **(dict(buffer_size=200) if n == "DDPG" else dict(n_steps=32))); m.learn(150); self.assertEqual(m.predict(s, deterministic=True)[0].shape, (5,))


if __name__ == "__main__":
    unittest.main()
