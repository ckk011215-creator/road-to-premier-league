"""第一百四十輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_order as X, win_swap as S


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Swap(unittest.TestCase):
    market = other.Luck.market

    def test_one_swap_for_every_window(self):
        s = np.tile(np.arange(40.), (25, 1)); s[:, 3] = np.nan; s[:9, 11] = np.nan; a, b = S.swap(s, [1, 2], 39), S.swap(s + 100, [1, 2], 39); np.testing.assert_array_equal(a + 100, b); np.testing.assert_array_equal(np.isfinite(a), np.isfinite(s)); self.assertTrue((a[:, 39] == 39).all()); self.assertTrue((a[9:] == a[9])[:, np.isfinite(a[9])].all())
        self.assertFalse(np.array_equal(np.nan_to_num(a), np.nan_to_num(S.swap(s, [1, 3], 39)))); ok = np.isfinite(a[9]); self.assertGreater((a[9, ok] != s[9, ok]).mean(), .8)

    def test_real_scores_give_the_usual_accounts(self):
        pn, s, can = self.market(T=900, n=45); pn.names = list(range(45)); m = pn.AC[:, pn.spy]
        with mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            r = S.accounts(pn, can, [(s, True)] * 3, 70, m); a = [X.tell(pn, X.plan(pn, s, can, i, *X.days(X.PICK, h)), i, *X.days(X.PICK, h)[1:], m) for h, _, _, i in X.settings([(s, True)] * 3, can, 70, None)]
        n = list(S.WAYS)[0]; self.assertAlmostEqual(r[n][2], np.median([v["net_win"] for v in a])); self.assertAlmostEqual(r[n][3], np.median([v["drawdown"] for v in a])); self.assertAlmostEqual(r[n][0], np.median([v["yearly"] for v in a]), 3); self.assertEqual(len(r), 3)

    def test_judge(self):
        e = [round(k / 1000, 5) for k in range(200)]; x = lambda own: dict(yearly=S.spread(own, np.array(e)), all=e); r = dict(account_old={n: x(.15) for n in S.WAYS}, account_new={n: x(y) for n, y in zip(S.WAYS, (.1955, .185, .1))}); v = S.judge(r); self.assertEqual([k["result"] for k in v.values()], ["通過", "勉強", "未能排除運氣"]); self.assertAlmostEqual(v[list(S.WAYS)[2]]["both"], .625)


if __name__ == "__main__":
    unittest.main()
