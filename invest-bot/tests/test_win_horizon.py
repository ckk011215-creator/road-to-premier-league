"""第一百四十三輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_horizon as G


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Horizon(unittest.TestCase):
    market = other.Luck.market

    def test_chance_by_hand(self):
        v = np.array([1., 2, 1, 3, 2]); m = np.array([9., 1, 1, 2, 2, 2]); r = G.chance(v, m, {"一": 1, "二": 2, "長": 9}, spare=2); self.assertEqual(set(r), {"一", "二"})
        self.assertAlmostEqual(r["一"]["win"], .5); self.assertAlmostEqual(r["一"]["beat"], .5); self.assertAlmostEqual(r["二"]["win"], 2 / 3); self.assertAlmostEqual(r["二"]["worst"], 0); self.assertAlmostEqual(r["一"]["worst"], -.5)

    def test_longer_is_safer_when_it_drifts_up(self):
        v = np.cumprod(1 + np.random.default_rng(1).normal(.0005, .01, 9000)); r = G.chance(v); x = [r[n]["win"] for n in G.LENGTHS]; self.assertLess(x[0], .55); self.assertGreater(x[-1], .95); self.assertLess(x[0], x[5]); self.assertLess(x[5], x[7])

    def test_monthly_adds_dividends(self):
        with tempfile.TemporaryDirectory() as d:
            open(f"{d}/m.csv", "w").write("Date,SP500,Dividend,Consumer Price Index\n2000-01-01,100,12,1\n2000-02-01,100,12,1.01\n2000-03-01,110,,\n"); a, v, real = G.monthly(f"{d}/m.csv")
        np.testing.assert_allclose(v, [1, 1.01, 1.01 * 1.11]); np.testing.assert_allclose(real, [1, 1, 1.11]); self.assertEqual(a[0], "2000-01-01")

    def test_need_matches_simulation(self):
        for z, hope in ((0., .5), (.8416, .8)):
            n = G.need(.05, .10, z); x = np.random.default_rng(2).normal(.05 / 12, .10 / 12 ** .5, (20000, round(n * 12))); t = x.mean(1) / x.std(1, ddof=1) * x.shape[1] ** .5; self.assertAlmostEqual(float((t >= 2).mean()), hope, delta=.03)

    def test_total_and_years(self):
        a, b = {"1 年": dict(win=.8, beat=.4)}, {"1 年": dict(win=.6, beat=.6), "3 年": dict(win=1., beat=1.)}; self.assertEqual(G.total([a, b]), {"1 年": dict(win=.7, beat=.5)}); r = G.years({"play_all": {"甲": {"成績": dict(track=.1)}}}); self.assertAlmostEqual(r["甲"]["一半機會"]["5%"], 16); self.assertGreater(r["甲"]["八成機會"]["1%"], 800)

    def test_play_uses_the_same_account(self):
        pn, s, can = self.market(T=1500, n=40); pn.names = [str(i) for i in range(40)]; pn.days = np.array([f"{i:05d}" for i in range(1500)]); C = G.C
        with mock.patch.object(G.R, "Panel", lambda *a: pn), mock.patch.object(G.B, "fair", lambda d: lambda p: can), mock.patch.object(G.M, "scores", lambda p, o: [(s, np.isfinite(s))] * 3), mock.patch.object(G.X.U, "STARTS", G.X.U.STARTS[::6]), mock.patch.dict(G.FROM, all="00300"), mock.patch.object(G.P, "load", lambda d, o, x: (pn, 300, pn.AC[:, pn.spy].astype(float), np.where(can, 1., np.nan), can, np.where(can, s, np.nan)) if False else (pn, 300, pn.AC[:, pn.spy].astype(float), np.ones(s.shape), s, can)):
            r = G.play("", "", "all")
        self.assertEqual(set(r), {*G.WAYS, G.CORE}); x = r["十隻分開買，各持有 60 日"]; self.assertTrue(all(0 <= x[n]["win"] <= 1 for n in x if n != "成績")); self.assertIn("1 年", x); self.assertNotIn("10 年", x); self.assertGreater(x["成績"]["track"], 0)


if __name__ == "__main__":
    unittest.main()
