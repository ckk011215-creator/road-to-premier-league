"""第一百三十一至一百三十四輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_claims as Q, win_core as C, win_map as M, win_order as X, win_scope as S


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Core(unittest.TestCase):
    market = other.Luck.market

    def small(self, T=40, n=4):
        AC = np.cumprod(np.r_[np.full((1, n), 10.), np.tile([1.01, .99, 1.02, 1.], (T - 1, 1))], 0); return SimpleNamespace(T=T, AC=AC, AO=AC.copy(), PX=AC, trade=np.ones((T, n), bool), names=list("abcd"), last=np.full(n, T - 1), full=np.ones((T, n), bool))

    def test_limit(self):
        w = C.limit(np.array([50., 20, 10, 5, 5, 4, 3, 1, 1, .5, .3, .2])); self.assertAlmostEqual(w.sum(), 1); self.assertLessEqual(w.max(), .1 + 1e-9); self.assertTrue((np.diff(w) <= 1e-12).all()); self.assertAlmostEqual(w[-1] / w[-2], .2 / .3)
        np.testing.assert_allclose(C.limit(np.array([9., 1, 1])), 1 / 3); np.testing.assert_allclose(C.limit(np.array([3., 1.]), 1.), [.75, .25])

    def test_company_value_is_cleaned(self):
        T = 30; PX = np.outer(1.01 ** np.arange(T), np.ones(5)); raw = np.tile([100., 200, 300, 120, 5e6], (T, 1)); raw[10:, 0] = np.nan; full = np.ones((T, 5), bool); turn = np.tile([1., 2, 3, 1.2, 4], (T, 1)); turn[20:, 1] = 9
        V = C.clean(raw, PX, turn, full, [[1, 2]]); self.assertTrue(np.isnan(V[:, 4]).all()); self.assertAlmostEqual(V[15, 0], 100 * 1.01 ** 6)                       # 錯誤的不用；欠缺的按股價推算
        self.assertTrue(np.isnan(V[5, 1]) and np.isfinite(V[5, 2]) and np.isfinite(V[25, 1]) and np.isnan(V[25, 2]))                                     # 兩類股份只留成交額較大的一類
        with mock.patch.object(C, "KEEP", 3):
            self.assertTrue(np.isnan(C.clean(raw, PX, turn, full, [])[15, 0]))

    def test_one_share_is_just_its_price(self):
        pn = self.small(); V, net = C.hold(pn, lambda t: (np.array([0]), np.ones(1)), 5, 100); np.testing.assert_allclose(V, (1 - C.SIDE) * pn.AC[5:, 0] / pn.AC[5, 0], rtol=1e-6); self.assertEqual(len(net), 0)

    def test_only_the_difference_is_charged(self):
        pn = self.small(); pn.AC = pn.AO = np.full((40, 4), 10.); f = lambda t: (np.array([0, 1]), np.array([.5, .5])); V, net = C.hold(pn, f, 1, 5); np.testing.assert_allclose(V, 1 - C.SIDE); self.assertEqual(len(net), 14)
        g = lambda t: (np.array([0, 1 + t // 5 % 2]), np.array([.5, .5])); self.assertAlmostEqual(C.hold(pn, g, 1, 5)[0][-1], (1 - C.SIDE) ** 8)                     # 每次只換一半：賣半份、買半份

    def test_stopped_and_delisted_shares(self):
        pn = self.small(); pn.trade[5, 1] = False; f = lambda t: (np.array([0, 1]), np.array([.5, .5])); V, _ = C.hold(pn, f, 5, 100); self.assertAlmostEqual(V[-1], .5 * (1 - C.SIDE / 2) / .5 * .5 * (1 + pn.AC[-1, 0] / pn.AC[5, 0]), 3)
        pn = self.small(); pn.AC[12:, 2] = pn.AC[11, 2]; pn.AO[12:, 2] = np.nan; V, net = C.hold(pn, lambda t: (np.array([2]), np.ones(1)) if t < 11 else (np.array([], int), np.array([])), 5, 10); self.assertAlmostEqual(V[-1], (1 - C.SIDE) ** 2 * pn.AC[11, 2] / pn.AC[5, 2], 6)

    def test_lists_do_not_look_ahead(self):
        rng = np.random.default_rng(3); V, s, can = rng.random((60, 40)), rng.random((60, 40)), rng.random((60, 40)) < .9; f = [C.biggest(V, can, s, 20, .3), C.biggest(V, can, skip=5, top=1.), C.equal(can, s, .2)]; a = [g(30) for g in f]; V[31:], s[31:], can[31:] = 0, 0, True
        for g, (i, w) in zip(f, a):
            j, u = g(30); np.testing.assert_array_equal(i, j); np.testing.assert_allclose(w, u); self.assertAlmostEqual(w.sum(), 1); self.assertTrue(can[30, i].all())
        i, _ = a[0]; big = np.argsort(-np.where(can[30], V[30], -1))[:20]; self.assertEqual(set(i), set(big[np.argsort(s[30, big])[:6]]))

    def test_against_itself(self):
        rng = np.random.default_rng(4); m = np.cumprod(1 + rng.normal(.0004, .01, 900)); r = C.against(m[100:] * 5, np.array([.1, -.1]), m); self.assertAlmostEqual(r["extra"], 0); self.assertAlmostEqual(r["beta"], 1); self.assertAlmostEqual(r["alpha"], 0); self.assertEqual(r["net_win"], .5)
        half = np.cumprod(1 + .5 * np.r_[0, m[1:] / m[:-1] - 1]); self.assertAlmostEqual(C.against(half, np.ones(1), m)["beta"], .5, 2); self.assertLess(C.against(half, np.ones(1), m, 1.0002 ** np.arange(900))["alpha"], C.against(half, np.ones(1), m)["alpha"])

    def test_judge(self):
        good = dict(extra=.02, ratio=.1, drawdown=-.3, market_low=-.34); r = dict(core_old={C.name(x): good | dict(ratio=.5 if x == (100, .3, 60) else .1) for x in C.SETS}, core_new={C.name(x): dict(good) for x in C.SETS}, luck_new=dict(beats=.97)); v = C.judge(r); self.assertEqual((v["rule"], v["result"], v["many"]), ([100, .3, 60], "合格", 18))
        r["luck_new"]["beats"] = .9; self.assertEqual(C.judge(r)["result"], "不合格"); self.assertEqual(len(C.SETS), 18); self.assertEqual(len(set(C.begin(20))), 12); self.assertEqual(C.begin(60), list(range(0, 60, 5)))


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Scope(unittest.TestCase):
    market = other.Luck.market

    def test_scopes(self):
        rng = np.random.default_rng(5); V, vol, ok = rng.random((20, 60)), rng.random((20, 60)), rng.random((20, 60)) < .9; big = S.top(V, ok, 15); self.assertTrue((big.sum(1) == 15).all() and (big <= ok).all()); self.assertGreaterEqual(V[3][big[3]].min(), V[3][ok[3] & ~big[3]].max())
        a = S.calmer(vol, big); self.assertTrue((a.sum(1) == 7).all()); self.assertLess(vol[3][a[3]].max(), vol[3][big[3] & ~a[3]].min()); kind = np.arange(60) % 3; b = S.calmer(vol, ok, kind)
        for k in range(3):
            n = (ok & (kind == k)).sum(1); np.testing.assert_array_equal((b & (kind == k)).sum(1), n // 2)

    def test_same_account_as_before(self):
        pn, s, can = self.market(T=700, n=45); pn.names = list(range(45)); m = pn.AC[:, pn.spy]
        with mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            r = S.play(pn, can, [(s, True)] * 3, 70, m, None); a = [X.tell(pn, X.plan(pn, s, can, i, *X.days(X.PICK, h)), i, *X.days(X.PICK, h)[1:], m) for h, _, _, i in X.settings([(s, True)] * 3, can, 70, None)]
        x = r[M.name(X.PICK)]; [self.assertAlmostEqual(x[k], np.median([v[k] for v in a])) for k in ("yearly", "drawdown", "net_win")]; self.assertEqual(x["count"], len(a))

    def test_judge(self):
        n = M.name(X.PICK); at = lambda y, w=.88, d=-.34: {n: dict(yearly=y, net_win=w, drawdown=d)}; real = {f"{s}｜{t}": {S.OWN: at(.14), S.LUCK: at(.11)} for s in S.SCOPES for t in ("old", "new")}; real[f"{S.WIDE}｜old"][S.OWN] = at(.2); real[f"{S.WIDE}｜new"][S.OWN] = at(.16); v = S.judge(dict(real=real)); self.assertEqual((v["name"], v["result"]), (S.WIDE, "合格"))
        real[f"{S.WIDE}｜new"][S.OWN] = at(.16, d=-.37); self.assertEqual(S.judge(dict(real=real))["result"], "不合格")


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Claims(unittest.TestCase):
    def test_paper_numbers(self):
        self.assertAlmostEqual(Q.plain(100 * np.log(1.5), "log", 99), .5); self.assertAlmostEqual(Q.plain(40, "year", 126), .2); self.assertEqual(Q.plain(10, "plain", 5), .1); self.assertAlmostEqual(Q.best(.5, 3), .875)

    def test_coin(self):
        rng = np.random.default_rng(6); r = rng.normal(0, .02, 120)
        with mock.patch.object(Q, "TIMES", 4000):
            x = Q.sides(rng, 200, 5, True); self.assertAlmostEqual((x[:, 1:] != x[:, :-1]).mean(), .1, 2); self.assertEqual(set(np.unique(Q.sides(rng, 20, 1, False))), {0, 1}); c = Q.coin(r, -.99, 9., rng); self.assertEqual((c["beat"], c["reach"]), (1., 0.))
        p = Q.right(r, 0., rng); self.assertAlmostEqual(p, .5, 1); self.assertGreater(Q.right(r, .5, rng), p); self.assertIsNone(Q.right(r, 1e6, rng))


if __name__ == "__main__":
    unittest.main()
