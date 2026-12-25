"""第一百四十四輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_both as Y, win_core as C


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Both(unittest.TestCase):
    market = other.Luck.market

    def world(self):
        pn, s, can = self.market(T=1400, n=40); pn.names = [str(i) for i in range(40)]; s = np.where(np.isfinite(s), s, np.nan); V = np.exp(np.random.default_rng(3).normal(2, 1, 40)) * np.ones(s.shape); big = can & np.isfinite(s); return pn, can, s, V, big

    def test_same_numbers_as_against(self):
        rng = np.random.default_rng(1); v, m = (np.cumprod(1 + rng.normal(.0005, .01, 900)) for _ in range(2)); a, b = C.against(v, np.empty(0), m), Y.tell(v, m); np.testing.assert_allclose(b, [a[k] for k in Y.KEEP])

    def test_half_is_the_average_of_the_two_accounts(self):
        pn, can, s, V, big = self.world(); m = pn.AC[:, pn.spy].astype(float); seen = []
        with mock.patch.object(Y.X.U, "STARTS", Y.X.U.STARTS[:1]), mock.patch.object(Y, "tell", lambda v, m: seen.append(v / v[0]) or (0., 0., 0., 0.)):
            Y.accounts(pn, can, [(s, np.isfinite(s))], big, V, s, 300, m)
        for k in range(0, len(seen), 5):
            short, half, core, long, other = seen[k:k + 5]; np.testing.assert_allclose(half, .5 * short + .5 * core); self.assertEqual(len(core), len(short)); self.assertEqual(len(long), len(other))

    def test_swap_moves_both_parts_together(self):
        pn, can, s, V, big = self.world(); m = pn.AC[:, pn.spy].astype(float); Y.WORLD = pn, can, [(s, np.isfinite(s))], big, V, s, 300, m
        with mock.patch.object(Y.X.U, "STARTS", Y.X.U.STARTS[:1]):
            a, b, c = Y.one(1), Y.one(1), Y.one(2)
        np.testing.assert_array_equal(a, b); self.assertFalse(np.allclose(a, c)); self.assertEqual(a.shape, (len(Y.NAMES), len(Y.KEEP)))
        x, y = Y.W.swap(s, [144, 1], pn.spy), Y.W.swap(s * 2, [144, 1], pn.spy); np.testing.assert_allclose(y, x * 2)

    def test_judge(self):
        x = lambda b: {n: dict(yearly=dict(own=.2, beats=b), extra=dict(own=.01), all=[.1, .3]) for n in Y.NAMES}; r = Y.judge(dict(old=x(.5), new=x(.93))); self.assertEqual(r[Y.MAIN]["result"], "勉強"); self.assertEqual(r[Y.MAIN]["both"], .5); self.assertIn(Y.MAIN, Y.NAMES)


if __name__ == "__main__":
    unittest.main()
