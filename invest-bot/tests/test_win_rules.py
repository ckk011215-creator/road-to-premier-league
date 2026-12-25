"""第一百四十一及一百四十二輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_core as C, win_rules as R


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Rules(unittest.TestCase):
    market = other.Luck.market

    def test_cap(self):
        w = R.cap(np.array([.5, .3, .1, .1]), np.array([.3, .9, .9, .9])); np.testing.assert_allclose(w, [.3, .42, .14, .14]); np.testing.assert_allclose(R.cap(np.array([.6, .4]), np.array([.1, .3])), [.25, .75])

    def test_path_is_the_same_as_hold(self):
        pn, s, can = self.market(T=300, n=30); pn.names = list(range(30)); f = C.equal(can, s, .4); np.testing.assert_allclose(R.path(pn, f, list(range(40, 300, 20))), C.hold(pn, f, 40, 20)[0], rtol=1e-12)
        g = R.path(pn, f, [40, 55, 130]); np.testing.assert_allclose(g[:15], R.path(pn, f, [40])[:15]); self.assertEqual(len(g), 260)

    def test_rise_weights_and_no_look_ahead(self):
        pn, _, _ = self.market(T=400, n=120); x = R.strength(pn.AC); V = np.exp(np.random.default_rng(1).normal(3, 1, x.shape)); can = np.ones(x.shape, bool); i, w = R.rise(V, can, x)(330); self.assertEqual(len(i), 24); self.assertAlmostEqual(w.sum(), 1); t = 330
        r = pn.AC[t - 251:t - 20] / pn.AC[t - 252:t - 21] - 1; by_hand = (pn.AC[t - 21] / pn.AC[t - 252] - 1) / r.std(0, ddof=1); np.testing.assert_allclose(x[t], by_hand, rtol=1e-5); self.assertEqual(set(i), set(np.argsort(-by_hand)[:24])); size = V[t] / V[t].sum(); self.assertTrue((w <= max(.09, 3 * size[i].max()) / min(1, np.minimum(.09, 3 * size[i]).sum()) + 1e-9).all())
        A = pn.AC.copy(); A[331:] *= 5; V2 = V.copy(); V2[331:] = 1; j, u = R.rise(V2, can, R.strength(A))(330); np.testing.assert_array_equal(i, j); np.testing.assert_allclose(w, u); k, y = R.rise(V, can, x, few=10)(330); self.assertEqual(len(k), 10); self.assertTrue(set(k) <= set(i))

    def test_most(self):
        x = np.array([[1., 5, 3, np.nan, 4]]); i, w = R.most(np.ones((1, 5), bool), x, 3, lambda v: v)(0); np.testing.assert_array_equal(i, [1, 4, 2]); np.testing.assert_allclose(w, [5 / 12, 4 / 12, 3 / 12])

    def test_third_friday(self):
        d = np.arange(np.datetime64("2024-01-01"), np.datetime64("2025-01-01")); d = d[np.is_busday(d)]; self.assertEqual([str(d[t]) for t in R.third_friday([str(x) for x in d])], ["2024-03-18", "2024-09-23"])

    def test_look_before_and_after(self):
        pn, _, _ = self.market(T=900, n=40); pn.names = list(range(40)); m = pn.AC[:, pn.spy].astype(float); one = lambda t: (np.array([pn.spy]), np.ones(1)); pn.trade[:, pn.spy] = True; r = R.look(pn, one, 300, 700, 63, m); self.assertLess(abs(r["extra"]), .02); self.assertAlmostEqual(r["years"], 400 / 252); self.assertAlmostEqual(r["beta"], 1, 3)

    def test_judge(self):
        a = dict(extra=.02, drawdown=-.3, market_low=-.33, ahead=9); r = dict(rise={"每半年換一次": a}, luck={"全部": dict(beats=.96)}); self.assertEqual(R.judge(r)["result"], "合格"); r["luck"]["全部"]["beats"] = .94; self.assertEqual(R.judge(r)["result"], "不合格")


if __name__ == "__main__":
    unittest.main()
