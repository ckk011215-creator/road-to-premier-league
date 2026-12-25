"""第一百三十五輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_core as C, win_proof as P


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Proof(unittest.TestCase):
    market = other.Luck.market

    def test_swapped_scores_keep_their_persistence(self):
        rng = np.random.default_rng(1); s = np.tile(np.arange(30.), (20, 1)); s[:, 3] = np.nan; s[:8, 9] = np.nan; x = P.swap(s, rng); self.assertTrue((np.isfinite(x) == np.isfinite(s)).all()); self.assertTrue((x[8:] == x[8]).all() | np.isnan(x[8:]).any()); ok = np.isfinite(x[8]); self.assertTrue((x[8:, ok] == x[8, ok]).all())
        self.assertGreater((x[8, ok] != s[8, ok]).mean(), .8); kind = np.arange(30) % 3; y = P.swap(s, rng, kind); ok = np.isfinite(y[10]); np.testing.assert_array_equal(y[10, ok].astype(int) % 3, kind[ok])

    def test_same_as_a_plain_account_book(self):
        """另一種寫法：逐隻股票記帳，要與 win_core.hold 完全相同。"""
        pn, s, can = self.market(T=300, n=30); pn.names = list(range(30)); V = np.exp(np.random.default_rng(2).normal(3, 1, s.shape)); f = C.biggest(V, can, s, 15, .4); start, step, side = 40, 20, .001; v, _ = C.hold(pn, f, start, step, side); cash, have, own = 1., {}, []
        for t in range(start, pn.T):
            if (t - start) % step == 0:
                worth = cash + sum(q * pn.AO[t, i] for i, q in have.items()); i, w = f(t - 1); want = {k: x * worth for k, x in zip(i, w) if pn.trade[t, k]}; fee = side * sum(abs(want.get(k, 0) - have.get(k, 0) * pn.AO[t, k]) for k in set(want) | set(have)); have = {k: x * (worth - fee) / worth / pn.AO[t, k] for k, x in want.items()}; cash = worth - fee - sum(q * pn.AO[t, k] for k, q in have.items())
            own.append(cash + sum(q * pn.AC[t, i] for i, q in have.items()))
        np.testing.assert_allclose(v, own, rtol=1e-9)

    def test_inside_each_industry(self):
        rng = np.random.default_rng(4); V, s, can, kind = rng.random((5, 40)), rng.random((5, 40)), np.ones((5, 40), bool), np.arange(40) % 4; i, w = P.inside(V, can, s, 40, .3, kind)(2); b, u = C.biggest(V, can, s, 40)(2); self.assertEqual(len(i), 12); self.assertAlmostEqual(w.sum(), 1)
        for k in range(4):
            j = np.flatnonzero(kind == k); self.assertEqual(set(i[kind[i] == k]), set(j[np.argsort(s[2, j])[:3]]))

    def test_years_and_book(self):
        days = np.arange(np.datetime64("2020-12-29"), np.datetime64("2022-01-05")); v = np.linspace(1, 2, len(days)); pn = SimpleNamespace(days=days); y = P.years(pn, v, 0, np.ones(len(days))); self.assertEqual(list(y), [2020, 2021, 2022]); self.assertAlmostEqual(y[2020], v[2] / v[0] - 1); self.assertAlmostEqual((1 + y[2020]) * (1 + y[2021]) * (1 + y[2022]), 2)
        pn = SimpleNamespace(T=200, AC=np.ones((200, 10)), names=list(range(10))); f = lambda t: (np.arange(4), np.full(4, .25)); r = P.book(pn, f, 20, 60, np.zeros(10, int), f); self.assertEqual((r["平均有多少間"], r["每次換走"], r["最大一間"]), (4., 0., .25)); self.assertAlmostEqual(sum(r["各行業多買或少買"].values()), 0)

    def test_judge(self):
        r = dict(swap_new={P.ANY: dict(beats=.93)}, look_new={"每邊收費 0.20%": dict(extra=.001)}); v = P.judge(r); self.assertEqual((v["對調評分"], v["每邊收費 0.20% 仍然高過指數"]), ("勉強", True))


if __name__ == "__main__":
    unittest.main()
