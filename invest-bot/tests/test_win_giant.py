"""第一百五十一輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_giant as G


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Giant(unittest.TestCase):
    market = other.Luck.market

    def test_biggest_with_equal_parts(self):
        V = np.array([[5., 9, 1, np.nan, 7]]); can = np.array([[True, True, True, True, False]]); i, w = G.even(V, can, 2)(0); self.assertEqual(i.tolist(), [1, 0]); np.testing.assert_allclose(w, .5); i, w = G.even(V, can, 9, 1)(0); self.assertEqual(i.tolist(), [0, 2]); i, w = G.even(V, can & False, 3)(0); self.assertEqual((len(i), len(w)), (0, 0))

    def test_every_way_and_the_yearly_table(self):
        pn, _, can = self.market(T=900, n=30); pn.names = [f"公司{i}" for i in range(30)]; m = pn.AC[:, pn.spy].astype(float); V = pn.AC * np.arange(1, 31); r = G.every(pn, V, can, 300, m); self.assertEqual(len(r), 4 * 2 * 3 + 1); self.assertTrue(all(np.isfinite(v["extra"]) for v in r.values()))
        pn.days = np.datetime64("2009-06-01") + np.arange(900); y = G.yearly(pn, V, can, m, 2010, 5); self.assertEqual([x["year"] for x in y], [2010, 2011]); self.assertTrue(all(len(x["names"]) == 5 for x in y)); a = int(np.flatnonzero(pn.days == np.datetime64("2010-01-01"))[0]); i = np.argsort(-np.where(can[a - 1], V[a - 1], -1))[:5]; self.assertAlmostEqual(y[0]["big"], float(np.mean(pn.AC[a + 364, i] / np.where(np.isnan(pn.AO[a, i]), pn.AC[a, i], pn.AO[a, i]) - 1)))


if __name__ == "__main__":
    unittest.main()
