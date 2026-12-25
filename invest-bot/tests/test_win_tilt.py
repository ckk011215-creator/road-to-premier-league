"""第一百三十六至一百三十九輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_core as C, win_half as F, win_order as X, win_tilt as W


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Tilt(unittest.TestCase):
    market = other.Luck.market

    def test_tilt(self):
        rng = np.random.default_rng(1); V, s, can = np.exp(rng.normal(3, .3, (9, 60))), rng.random((9, 60)), np.ones((9, 60), bool); i, w = W.tilt(V, can, s, 40, 1)(4); b, u = C.biggest(V, can, s, 40, top=1.)(4); self.assertAlmostEqual(w.sum(), 1); np.testing.assert_array_equal(i, b); more = w / u
        self.assertTrue((np.diff(more[np.argsort(s[4, i])]) < 0).all()); j, x = W.tilt(V, can, s, 40, 2)(4); self.assertGreater((x / u).max(), more.max()); s[5:] = 0; V[5:] = 1; k, y = W.tilt(V, can, s, 40, 1)(4); np.testing.assert_allclose(w, y)

    def test_few(self):
        rng = np.random.default_rng(2); V, s, can = rng.random((3, 300)), rng.random((3, 300)), np.ones((3, 300), bool); i, _ = C.biggest(V, can, s, 200, .3)(1); j, w = W.few(V, can, s, 15)(1); self.assertEqual(len(j), 15); self.assertTrue(set(j) <= set(i)); self.assertGreaterEqual(V[1, j].min(), np.sort(V[1, i])[-15]); np.testing.assert_allclose(W.few(V, can, s, 10)(1)[1], .1)

    def test_ranks_use_only_the_past(self):
        pn, s, can = self.market(T=400, n=30); vol = np.random.default_rng(3).random(s.shape); pn.grid = lambda x: x
        with mock.patch.object(np, "load", lambda *_: vol):
            a = W.ranks(pn, "", s, can); pn.AC = pn.AC.copy(); pn.AC[351:] *= 3; b = W.ranks(pn, "", s, can)
        for k in a:
            np.testing.assert_array_equal(a[k][:351], b[k][:351])
        t = 350; year = pn.AC[t - 21] / pn.AC[t - 252]; ok = can[t]; self.assertEqual(np.nanargmin(a[W.YEAR][t]), np.flatnonzero(ok)[np.argmax(year[ok])])

    def test_judge(self):
        good = dict(extra=.02, ratio=.1, drawdown=-.3, market_low=-.34, yearly=.16, ahead=12); r = {}
        for k, names in (("scores", W.SCORES), ("tilt", W.TILTS), ("few", W.FEW)):
            r[f"{k}_old"] = {n: dict(good, ratio=j) for j, n in enumerate(names)}; r[f"{k}_new"] = {n: dict(good) for n in names}
        r["scores_old"][W.NOW]["ratio"] = 99; r["scores_new"][list(W.SCORES)[-1]]["yearly"] = .17; r |= dict(luck_tilt_new=dict(beats=.96), luck_few_new=dict(beats=.9)); v = W.judge(r); self.assertEqual([x["result"] for x in v.values()], ["合格", "合格", "不合格"]); self.assertEqual(v["第一百三十六輪"]["name"], list(W.SCORES)[-1])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Half(unittest.TestCase):
    market = other.Luck.market

    def test_mix(self):
        rng = np.random.default_rng(4); m = np.cumprod(1 + rng.normal(.0004, .01, 900)); v = np.cumprod(1 + rng.normal(.0004, .01, 700)); w = m[-700:] * 3; r, near, more = F.mix(v, w, m); self.assertAlmostEqual(r["全部買大公司"]["extra"], 0); self.assertAlmostEqual(r["全部做短線"]["yearly"], C.against(v, np.empty(0), m)["yearly"]); x = .5 * v / v[0] + .5 * w / w[0]; self.assertAlmostEqual(r["一半買大公司"]["drawdown"], (x / np.maximum.accumulate(x) - 1).min()); self.assertLess(abs(near), .5)

    def test_every(self):
        pn, s, can = self.market(T=900, n=45); pn.names = list(range(45)); V = np.exp(np.random.default_rng(5).normal(3, 1, s.shape)); m = pn.AC[:, pn.spy]
        with mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            r = F.every(pn, can, [(s, True)] * 3, C.biggest(V, can, s, 30, .5), 70, m)
        self.assertEqual(r["全部做短線"]["count"], 18); self.assertEqual(set(F.PARTS) <= set(r), True); self.assertAlmostEqual(r["全部做短線"]["market"], r["全部買大公司"]["market"])


if __name__ == "__main__":
    unittest.main()
