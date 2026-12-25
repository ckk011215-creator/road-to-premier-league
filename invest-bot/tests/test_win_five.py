"""第一百五十二輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_five as G, win_order as X


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Five(unittest.TestCase):
    market = other.Luck.market

    def test_smallest_fee_depends_on_the_size_of_each_order(self):
        self.assertEqual(G.side(G.MAIN, 3), .0005); a, b, c = (G.side(G.SMALL, k) for k in (3, 5, 10)); self.assertAlmostEqual((b - .0005) / (a - .0005), 5 / 3); self.assertAlmostEqual(b, .0005 + .35 / (160 * G.R.FX / 5)); self.assertAlmostEqual(c, .0105); self.assertEqual(G.side(G.PIECE, 3), .0105)

    def test_number_of_shares_held(self):
        pn, s, can = self.market(T=900, n=40); pn.names = [str(i) for i in range(40)]; high = np.ones(900, bool)
        for k in G.SIZES:
            for rule in G.RULES.values():
                g, d, cap = X.days(rule, 1); held = np.zeros(900, int)
                for t, e, *_ in X.plan(pn, s, can, 300, g, d, cap, k=k): held[t:e] += 1
                self.assertEqual(held.max(), k); self.assertEqual(held[300 + d // k * (k - 1) + 1], k)
        x = list(G.accounts(pn, s, can, 300, 1, high)); self.assertEqual(len(x), 3 * 2 * (5 + 2)); half = [v for n, f, p, v, _ in x if p == G.HALF][0]; full = [v for n, f, p, v, _ in x if p == G.FULL and f == G.MAIN][0]; self.assertLess(np.std(np.diff(half) / half[:-1]), np.std(np.diff(full) / full[:-1]))

    def test_calendar_years(self):
        d = np.datetime64("2019-06-01") + np.arange(900); v = 1.001 ** np.arange(900); r = G.by_year(d, v); self.assertEqual(list(r), [2020, 2021 - 0] if len([x for x in d if str(x)[:4] == "2021"]) >= 200 else [2020]); self.assertAlmostEqual(r[2020], 1.001 ** 366 - 1)

    def test_run_and_judge(self):
        pn, s, can = self.market(T=1300, n=40); pn.days = np.array([str(x) for x in np.datetime64("2016-01-01") + np.arange(1300)]); m = pn.AC[:, pn.spy].astype(float)
        with mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            r = G.run(pn, can, 300, m, [(s, True)] * 3, None)
        self.assertEqual(set(r["marks"]), {G.name(k, n) for k in G.SIZES for n in G.RULES}); self.assertEqual(set(r["marks"][G.name(3, "新賣法")]), set(G.FEES) | {G.HALF, G.SAFE}); a = r["marks"][G.name(10, "各持有 60 日")]; self.assertGreater(a[G.MAIN]["yearly"], a["每邊 0.20%"]["yearly"]); self.assertGreater(a["每邊 0.20%"]["yearly"], a[G.SMALL]["yearly"]); self.assertEqual(set(r["spans"][G.name(5, "新賣法")]), {G.FULL, G.HALF, G.SAFE})
        x = {k: {G.LOW: dict(marks={G.name(q, "新賣法"): {G.MAIN: dict(yearly=y, drawdown=-.3)} for q, y in ((3, .1), (5, .3), (10, .2))}, spans={G.name(q, "新賣法"): {G.FULL: {"一年": dict(end={"5": z})}} for q, z in ((3, .9), (5, .9), (10, .94))})} for k in ("old", "new")}; self.assertEqual([v["result"] for v in G.judge(x).values()], ["沒有明顯較好", "較可取"])


if __name__ == "__main__":
    unittest.main()
