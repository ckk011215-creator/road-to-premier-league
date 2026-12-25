"""第一百五十三輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_five as F, win_longer as G, win_order as X


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Longer(unittest.TestCase):
    market = other.Luck.market

    def test_parts_join_up(self):
        """買入之後的每一段連起來，等於由買入至最後一日的升跌；買入當日停牌就不計。"""
        rng = np.random.default_rng(1); p = np.exp(np.cumsum(rng.normal(0, .02, (400, 6)), 0)); trade = np.ones(p.shape, bool); trade[101, 2] = False; x = [G.part(p, trade, a, b) for a, b in ((0, 20), (20, 60), (60, 120))]
        self.assertAlmostEqual((1 + x[0][50, 1]) * (1 + x[1][50, 1]) * (1 + x[2][50, 1]), p[171, 1] / p[51, 1]); self.assertTrue(all(np.isnan(v[100, 2]) for v in x)); self.assertTrue(np.isnan(x[2][400 - 121:]).all() and np.isfinite(x[2][:400 - 121, 0]).all())

    def test_a_signal_that_dies_after_sixty_days(self):
        """人造訊號：每 60 日重新抽籤一次，沽空比例低的一批，只在該 60 日之內每日多升 0.1%。"""
        rng = np.random.default_rng(3); T, n = 1800, 150; s = np.repeat(rng.random((T // 60, n)), 60, 0); low = s < np.quantile(s, .2, 1)[:, None]; r = rng.normal(.0003, .01, (T, n)); r[1:][low[:-1]] += .001; p = np.exp(np.cumsum(r, 0)); can = np.ones((T, n), bool); days = np.array([str(x) for x in np.datetime64("2010-01-01") + np.arange(T)])
        with mock.patch.object(G, "GROUPS", {"最低五分之一": .2}):
            f = G.fade(days, p, can, can, s, {"全部": ("2010-01-01", "2030-01-01")}, ((0, 20), (60, 120), (120, 250)))["最低五分之一"]
        a, b, c = (f[k]["全部"] for k in f); self.assertGreater(a["gap"], .008); self.assertGreater(a["t"], 5); self.assertLess(abs(b["gap"]), .006); self.assertLess(abs(c["t"]), 2.5); self.assertAlmostEqual(c["per_60"], c["gap"] * 60 / 130)

    def test_lowest_ones_are_chosen(self):
        s = np.tile(np.arange(120.), (3, 1)); can = np.ones(s.shape, bool); can[0, :2] = False; can[2, 60:] = False; x = G.chosen(s, can, 5); self.assertEqual(list(np.flatnonzero(x[0])), [2, 3, 4, 5, 6]); self.assertEqual(x[1].sum(), 5); self.assertEqual(x[2].sum(), 0); self.assertEqual(G.chosen(s, can, .2)[1].sum(), 24)

    def test_accounts_and_judgement(self):
        pn, s, can = self.market(T=1500, n=40); m = pn.AC[:, pn.spy].astype(float)
        with mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            r = {d: G.one_way(pn, can, [(s, True)] * 3, 300, m, 5, d, .0005) for d in G.HOLDS}; dear = G.one_way(pn, can, [(s, True)] * 3, 300, m, 5, 60, .0105)
        sold = {d: [e - t for t, e, *_ in X.plan(pn, s, can, 300, None, h[1], h[1], k=5) if e < pn.T] for d, h in G.HOLDS.items()}; self.assertEqual({d: int(np.median(v)) for d, v in sold.items()}, {d: h[1] for d, h in G.HOLDS.items()}); self.assertEqual([r[d]["count"] for d in G.HOLDS], [18] * 3); self.assertGreater(r[60]["yearly"] - dear["yearly"], .05)
        y = lambda v, e=0.: {F.PIECE: dict(yearly=v, extra=e)}; old = {n: y(.1) for n in G.WAYS} | {"5 隻，各持有 120 日": y(.2)}; new = {n: y(.1) for n in G.WAYS} | {"5 隻，各持有 120 日": y(.12, -.03)}; f = lambda g, t: {k: dict(gap=g, t=t) for k in (*G.N.TWO, G.BOTH)}; z = dict(old=old, new=new, luck=dict(yearly=dict(beats=.97)), fade={"最低五分之一": {"第 1 至 20 日": f(.1, 3), "第 21 至 60 日": f(.1, 3), "第 61 至 120 日": f(.1, 2.5), "第 121 至 250 日": f(.1, 1)}})
        j = G.judge(z); self.assertEqual((j["way"], j["result"], j["late"]), ("5 隻，各持有 120 日", "較適合小額資金，但未能高過指數", {"第 61 至 120 日": True, "第 121 至 250 日": False})); z["luck"]["yearly"]["beats"] = .9; self.assertEqual(G.judge(z)["result"], "不合格")


if __name__ == "__main__":
    unittest.main()
