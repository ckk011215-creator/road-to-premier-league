"""「與指數比較要用同一段日子」的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_map as M, win_match as C, win_order as X, win_ruler as U


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Match(unittest.TestCase):
    market = other.Luck.market

    def test_by_hand(self):
        m = np.r_[np.full(300, 50.), 100 * 1.001 ** np.arange(253)]; v = 1.0005 ** np.arange(253); r = C.against(v, np.array([.1, -.1, .2, 0]), m); self.assertAlmostEqual(r["market"], 1.001 ** (252 * 252 / 253) - 1); self.assertAlmostEqual(r["extra"], r["yearly"] - r["market"]); self.assertLess(r["extra"], 0); self.assertEqual((r["drawdown"], r["market_low"], r["net_win"]), (0, 0, .5))                        # 之前的 50 不可以計入
        self.assertAlmostEqual(C.against(v, np.ones(1), np.r_[1., v * 7])["extra"], 0); t = C.total([dict(yearly=.1, extra=e) for e in (-.1, 0., .1, .2)]); self.assertEqual((t["count"], t["ahead"], t["yearly"]), (4, .5, .1)); self.assertAlmostEqual(t["extra"], .05)

    def test_same_accounts_as_before(self):
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); m = pn.AC[:, pn.spy]; fake = lambda *_: (pn, can, 70, m, [(s, np.ones_like(can))] * 3, None)
        with mock.patch.object(X, "load", fake), mock.patch.object(U, "STARTS", U.STARTS[::6]), mock.patch.object(X.U, "STARTS", U.STARTS[::6]), mock.patch.dict(M.SPANS, {"new": (pn.days[70], None)}):
            r = C.compare("", "", "new"); a = [X.tell(pn, X.plan(pn, s, can, i, *X.days(X.PICK, h)), i, *X.days(X.PICK, h)[1:], m) for h, _, _, i in X.settings([(s, True)] * 3, can, 70, None)]
        self.assertEqual(list(r), ["沽空比例最低", "隨便買"]); x = r["沽空比例最低"]; self.assertAlmostEqual(x[C.NEW]["yearly"], np.median([v["yearly"] for v in a])); self.assertAlmostEqual(x[C.NEW]["net_win"], np.median([v["net_win"] for v in a])); self.assertAlmostEqual(x[C.NEW]["drawdown"], np.median([v["drawdown"] for v in a])); self.assertTrue(set(U.WAYS) <= set(x)); self.assertIn(C.SAFEST, x); self.assertGreater(x[f"{C.NEW}；投入 50%"]["drawdown"], x[C.NEW]["drawdown"])
        self.assertNotAlmostEqual(x[C.NEW]["yearly"], r["隨便買"][C.NEW]["yearly"]); self.assertAlmostEqual(x[C.NEW]["market"], x[f"{C.NEW}；投入 50%"]["market"])


if __name__ == "__main__":
    unittest.main()
