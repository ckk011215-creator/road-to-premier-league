"""第一百零二輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np
    import win_lstm as W
try:
    import torch
except ImportError:
    torch = None


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Lstm(base.Sample):
    def test_windows_never_include_the_day_being_guessed(self):
        X, y = W.windows(np.arange(100.), 60); self.assertEqual(len(X), 40); self.assertEqual((X[0, 0], X[0, -1], y[0]), (0, 59, 60)); self.assertEqual((X[-1, -1], y[-1]), (98, 99))

    def test_marks_by_hand(self):
        p = np.array([10., 10., 11., 11., 9.9, 12.]); guess = np.array([10.5, 10., 12., 9.95]); m = W.marks(p, 2, guess); real, last = p[2:], p[1:-1]
        self.assertAlmostEqual(m["right"], 2 / 3); self.assertAlmostEqual(m["always_up"], 2 / 3); self.assertAlmostEqual(m["said_up"], .75); s = 1 - W.SIDE; self.assertAlmostEqual(m["follow"], 1.1 * s * s * .9 * s * (12 / 9.9) * s - 1); self.assertAlmostEqual(m["hold"], 1.2 * s * s - 1); self.assertEqual(m["trades"], 4)
        self.assertAlmostEqual(m["error_same"], np.mean(np.abs(last / real - 1))); self.assertAlmostEqual(W.marks(p, 2, last)["r2"], m["r2_same"])

    def test_firms_are_chosen_with_earlier_days_only(self):
        b = self.b; day = str(b.days[700]); d, i = W.chosen(b, day, 5); self.assertEqual(d, 700); self.assertEqual(len(set(i)), 5); self.assertNotIn(b.spy, i); self.assertTrue(b.full[699, i].all()); DV = b.DV.copy(); DV[700:] = 0
        with mock.patch.object(b, "DV", DV):
            np.testing.assert_array_equal(W.chosen(b, day, 5)[1], i)
        p, cut = W.series(b, i[0], 700); np.testing.assert_allclose(p[cut], b.PX[700, i[0]]); self.assertTrue(np.isfinite(p).all())

    @unittest.skipIf(torch is None, "未安裝 PyTorch")
    def test_guess_uses_only_earlier_prices(self):
        torch.set_num_threads(1); p = 50 + np.cumsum(np.random.default_rng(0).normal(size=300)); a = W.predict(p, 200, 1, most=1, units=4); q = p.copy(); q[250:] += 30; b = W.predict(q, 200, 1, most=1, units=4); self.assertEqual(len(a), 100); np.testing.assert_allclose(a[:51], b[:51]); self.assertFalse(np.allclose(a[51:], b[51:]))


if __name__ == "__main__":
    unittest.main()
