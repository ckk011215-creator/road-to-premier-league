"""第一百四十九輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_few as G, win_order as X


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Few(unittest.TestCase):
    market = other.Luck.market

    def test_groups_by_rank(self):
        rng = np.random.default_rng(3); T, n = 900, 150; days = np.arange(T).astype("datetime64[D]"); s = rng.random((T, n)); y = -.1 * s + rng.normal(0, .001, (T, n)); can = np.ones((T, n), bool); r = G.steps(days, y, can, s, {"全部": (days[0], days[-1] + 1)}, cost=0.)["全部"]
        gap = [x["gap"] for x in r]; self.assertEqual(len(gap), 7); self.assertEqual(gap, sorted(gap, reverse=True)); self.assertGreater(r[0]["t"], 5); size = [2, 3, 5, 10, 20, 40, 70]; self.assertAlmostEqual(sum(a * b for a, b in zip(size, gap)), 0, places=6); self.assertEqual((r[0]["ranks"], r[-1]["ranks"]), ("第 1 至 2 名", "第 81 名之後"))

    def test_days_with_few_companies_are_skipped(self):
        T, n = 700, 120; s = np.random.default_rng(1).random((T, n)); can = np.zeros((T, n), bool); can[:, :50] = True; can[:300] = True; y = -s; days = np.arange(T).astype("datetime64[D]"); a, b = (G.steps(days[:k], y[:k], can[:k], s[:k], {"全部": (days[0], days[-1] + 1)})["全部"][0]["gap"] for k in (300, 700)); self.assertAlmostEqual(a, b)

    def test_ways_and_judge(self):
        self.assertEqual([k for _, k in G.WAYS.values()], [3, 3, 5, 5]); new = {n: {"yearly": {"beats": q}} for n, q in zip(G.WAYS, (.99, .95, .92, .5))}; up = [dict(gap=.01)] * 7; x = G.judge({"account_new": new, "rank": {"a": up, "b": up}}); self.assertEqual([x[n]["result"] for n in G.WAYS], ["通過", "通過", "勉強", "未能排除運氣"]); self.assertTrue(x["第 1 至 10 名每組都高過平均"])
        pn, s, can = self.market(T=700, n=40); m = pn.AC[:, pn.spy]; r = G.W.accounts(pn, can, [(s, True)] * 3, 60, m, {"三隻": (X.BASE, 3)}); self.assertEqual(list(r), ["三隻"]); self.assertTrue(np.isfinite(r["三隻"]).all())


if __name__ == "__main__":
    unittest.main()
