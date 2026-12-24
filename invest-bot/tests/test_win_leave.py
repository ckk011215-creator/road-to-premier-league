"""第七十八至八十輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np
    import win_goal as G, win_leave as W


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Leave(unittest.TestCase):
    def market(self, T=420, n=45, seed=8):
        rng = np.random.default_rng(seed); AC = 50 * np.exp(np.cumsum(rng.normal(.0008, .015, (T, n)), 0)); AO = AC * np.exp(rng.normal(0, .003, (T, n))); AO[rng.random((T, n)) < .02] = np.nan; can = rng.random((T, n)) < .9; can[:, -1] = False; trade = rng.random((T, n)) < .98
        return SimpleNamespace(T=T, AC=AC, AO=AO, trade=trade, days=np.arange(T).astype("datetime64[D]"), spy=n - 1), rng.random((T, n)), can

    def held(self, rule, *paths, hold=8):
        d = np.array(paths).T; return W.first(rule(d, 0, None), hold).tolist()

    def test_trailing_exit_by_hand(self):
        """升夠 3% 才開始計最高位；回落 1 點就在下一個開市賣出。未升夠之前的下跌不算。"""
        a = [.01, .031, .05, .041, .039, .06, .07]; b = [.02, .005, .029, .0, .028, .029, .01]; c = [.03, .02, .05, .06, .07, .08, .09]; e = [.04, .035, .0301, .05, .06, .049, .1]
        self.assertEqual(self.held(W.trail(.03, .01), a, b, c, e), [5, 8, 2, 6]); self.assertEqual(self.held(W.trail(.03, .02), a, b, c, e), [8, 8, 8, 8]); self.assertEqual(self.held(W.trail(.04, .01), a, b, c, e), [5, 8, 8, 6])

    def test_first_fall_by_hand(self):
        a = [.01, .031, .05, .041, .039, .06, .07]; b = [.029, .02, .029, .0, .028, .029, .01]; c = [.03, .02, .05, .06, .07, .08, .09]; e = [.03, .03, .04, .04, .05, .06, .07]; self.assertEqual(self.held(W.dip(.03), a, b, c, e), [4, 8, 2, 8])

    def test_visits_by_hand(self):
        """只在第 3、6 日檢查；「有賺」要先扣除兩邊收費。"""
        cost = 1 / (1 - W.SIDE) ** 2 - 1; a = [.05, .05, -.01, .05, .05, .0011, .05]; b = [.05, .05, .02, 0, 0, 0, 0]; c = [0, 0, cost * .9, 0, 0, cost * 1.1, 0]; self.assertEqual(self.held(W.visit(3), a, b, c), [6, 3, 6]); self.assertEqual(self.held(W.visit(3, .02), a, b, c), [8, 3, 8]); self.assertEqual(self.held(W.visit(10), a, b, c), [8, 8, 8])

    def test_goal_follows_known_volatility_only(self):
        pn, _, _ = self.market(); t = 200; i = np.array([np.arange(10), np.arange(10, 20)]); v = W.bumps(pn, t, i); w = pn.AC[t - 61:t, :10]; r = (w[1:] / w[:-1] - 1).mean(1); self.assertAlmostEqual(v[0], r.std() * 20 ** .5); after = pn.AC.copy(); after[t:] *= 3; self.assertEqual(W.bumps(SimpleNamespace(AC=after), t, i).tolist(), v.tolist()); self.assertTrue(np.isnan(W.bumps(pn, 40, i)).all())
        d = np.full((5, 2), .0149); self.assertFalse(W.swing(pn, 1e-9, True)(d, t, i).any()); self.assertTrue(W.swing(pn, 1e-9, True)(d + .0002, t, i).all()); self.assertFalse(W.swing(pn, 1e9, True)(np.full((5, 2), .0599), t, i).any()); self.assertTrue(W.swing(pn, 1e9, False)(np.full((5, 2), .0601), t, i).all()); times = .03 / v[0]; self.assertTrue(W.swing(pn, times, True)(np.full((1, 2), .0301), t, i)[0, 0]); self.assertFalse(W.swing(pn, times, True)(np.full((1, 2), .0299), t, i)[0, 0])

    def test_same_as_the_existing_program_when_the_rule_is_the_same(self):
        """賣出規則是「升 3% 就賣」時，戶口及逐日計的結果要與第五十三至五十七輪的程式完全相同。"""
        pn, s, can = self.market(); a, b = W.crew(pn, s, can, 70, W.fixed(.03), hold=30), G.crew(pn, s, can, 70, goal=.03, hold=30, side=W.SIDE); np.testing.assert_allclose(a[0], b[0], rtol=1e-12); self.assertEqual([x[:2] for x in a[1]], [x[:2] for x in b[1]]); np.testing.assert_allclose([x[2] for x in a[1]], [x[2] for x in b[1]])
        x, y = W.every(pn, can, {"甲": W.fixed(.03)}, pn.days[70], s, hold=30, draws=5), G.every(pn, can, {"甲": (.03, None)}, pn.days[70], s, hold=30, draws=5, side=W.SIDE); np.testing.assert_array_equal(x[0], y[0]); np.testing.assert_allclose(x[1], y[1]); self.assertEqual(x[2].shape, (len(x[0]), 6))
        m, q = W.account(pn, s, can, pn.days[70], W.fixed(.03), 3, hold=30), G.account(pn, s, can, pn.days[70], 3, goal=.03, hold=30, side=W.SIDE); [self.assertAlmostEqual(m[k], q[k]) for k in m]

    def test_later_prices_never_change_an_earlier_exit(self):
        rng = np.random.default_rng(2); pn, _, _ = self.market(); i = np.arange(10)[None]
        for rule in [f for w in W.rules(pn, {W.OWN: .7, W.INDEX: .7}).values() for f in w.values()]:
            for _ in range(30):
                d = np.cumsum(rng.normal(.002, .01, (59, 1)), 0); x = int(W.first(rule(d, 100, i), 60)[0]); e = d.copy(); e[x:] = rng.normal(0, .2, e[x:].shape); self.assertEqual(int(W.first(rule(e, 100, i), 60)[0]), x)

    def test_choice_and_decision(self):
        r = {W.NOW: dict(net_win=.8, yearly=.1, drawdown=-.5), "甲": dict(net_win=.76, yearly=.3, drawdown=-.5), "乙": dict(net_win=.78, yearly=.12, drawdown=-.5)}; self.assertEqual(W.choose(r), "乙"); r["乙"]["yearly"] = .09; self.assertEqual(W.choose(r), W.NOW)
        cell = lambda p, y, d, w: dict(daily=dict(per_day=p, net_win=w), account=dict(yearly=y, drawdown=d)); old = {"trail": {W.NOW: cell(1, .1, -.3, .8), "甲": cell(2, .1, -.309, .771)}}; good = W.judge({"trail": "甲"}, old, old)["trail"]; self.assertTrue(all(good["checks"].values())); self.assertNotIn("保留", good["result"]); new = {"trail": {W.NOW: cell(1, .1, -.3, .8), "甲": cell(2, .1, -.311, .771)}}; self.assertIn("保留", W.judge({"trail": "甲"}, old, new)["trail"]["result"]); self.assertIn("保留", W.judge({"trail": W.NOW}, old, old)["trail"]["result"])


if __name__ == "__main__":
    unittest.main()
