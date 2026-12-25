"""第一百四十五及一百四十六輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_bigai as A, win_odds as O


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Odds(unittest.TestCase):
    market = other.Luck.market

    def test_after_ignores_the_index_and_keeps_the_last_price(self):
        pn, _, _ = self.market(T=400, n=20); pn.AC[250:, 3] = pn.AC[249, 3]; pn.full = np.ones(pn.AC.shape, bool); pn.full[:, 5] = False; x = O.after(pn, 200, 100); keep = [i for i in range(20) if i not in (5, pn.spy)]
        np.testing.assert_allclose(x, (pn.AC[300] / pn.AC[200])[keep]); self.assertAlmostEqual(x[keep.index(3)], pn.AC[249, 3] / pn.AC[200, 3])

    def test_one_by_hand(self):
        x = np.array([3., 1.2, 1.1, .9, .4] * 40); r = O.one(x, 1.15, np.random.default_rng(1)); self.assertAlmostEqual(r["beat"], .4); self.assertAlmostEqual(r["win"], .6); self.assertAlmostEqual(r["half"], .2); self.assertAlmostEqual(r["middle"], .1); self.assertAlmostEqual(r["mean"], .32); self.assertAlmostEqual(r["without_5"], (x.sum() - 30) / 190 - 1.15); self.assertAlmostEqual(r["1 隻"], .4, delta=.08); self.assertGreater(r["100 隻"], .95); self.assertLess(r["1 隻"], r["20 隻"])

    def test_ai_scores_line_up(self):
        pn, s, can = self.market(T=60, n=12); pn.names = [str(i) for i in range(12)]; t, i = np.nonzero(np.ones((60, 12), bool)); g = np.random.default_rng(2).random((60, 12)); same = can & np.isfinite(s)
        with tempfile.TemporaryDirectory() as d:
            np.savez(f"{d}/rows.npz", t=t, i=i); np.savez(f"{d}/base.npz", days=np.arange(60)); np.save(f"{d}/v.npy", g[t, i]); ok, q = A.scores(d, f"{d}/v.npy", pn, s, same)
        day = 50; j = np.flatnonzero(ok[day]); self.assertEqual(j[np.nanargmin(q[A.AI][day, j])], j[np.argmax(g[day, j])]); self.assertEqual(j[np.nanargmin(q[A.NOW][day, j])], j[np.argmin(s[day, j])]); np.testing.assert_allclose(q[A.BOTH][day, j], (q[A.AI][day, j] + q[A.NOW][day, j]) / 2)

    def test_judge(self):
        a = lambda e: dict(extra=e, yearly=.14 + e, ratio=e, drawdown=-.3, market_low=-.33, ahead=10); r = dict(old={A.NOW: a(.05), A.AI: a(.01), A.BOTH: a(.02)}, new={A.NOW: a(.01), A.AI: a(.09), A.BOTH: a(.02)}, luck=dict(beats=.97)); x = A.judge(r); self.assertEqual((x["name"], x["result"]), (A.BOTH, "合格")); r["luck"]["beats"] = .9; self.assertEqual(A.judge(r)["result"], "不合格")


if __name__ == "__main__":
    unittest.main()
