"""第六十二至六十五輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_calm as W, win_fresh as V, win_goal as J


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Team(base.Goal):
    """第六十三輪。"""
    test_one_basket_is_the_registered_method = test_stop_fading_goal_and_teams_by_hand = test_account_and_yearly_table = test_rules_match_the_registration = None

    def test_closest_by_hand(self):
        """每一步都與直接計算所有選擇相同。"""
        rng = np.random.default_rng(4); x = rng.normal(0, 1, (250, 12)) * rng.uniform(.5, 2, 12) + rng.normal(0, 1, (250, 1)) * rng.uniform(0, 1.5, 12); v = np.cov(x.T); v = np.where(np.eye(12) > 0, v, v * .7); got = W.closest(x, 6); self.assertEqual(got[0], int(np.argmin(np.diag(v))))
        for k in range(1, 6):
            var = [v[np.ix_([*got[:k], j], [*got[:k], j])].sum() if j not in got[:k] else np.inf for j in range(12)]; self.assertEqual(got[k], int(np.argmin(var)))
        self.assertEqual(len(set(W.closest(x, 12))), 12)

    def test_prefers_unrelated_shares(self):
        """兩組各自一齊升跌的股票，波動相同：應該兩組都揀，不會只揀一組。"""
        rng = np.random.default_rng(1); f = rng.normal(0, 1, (250, 2)); x = np.repeat(f, 5, 1) + rng.normal(0, .1, (250, 10)); got = W.closest(x, 4); self.assertEqual((got < 5).sum(), 2)

    def test_quiet_only_uses_the_list_and_the_past(self):
        pn, p = self.panel(), self.pool(); back = W.moves(pn); q = W.quiet(pn, back, p.short, p.can, 14, 400); seen = 0
        for t in range(400, 700, 37):
            c = np.flatnonzero(p.can[t])
            if len(c) >= 30:
                seen += 1; low = c[np.argsort(p.short[t, c], kind="stable")[:14]]; got = np.flatnonzero(q[t] < 10); self.assertEqual(len(got), 10); self.assertTrue(set(got) <= set(low)); rest = c[np.isin(c, got, invert=True)]; self.assertTrue((q[t, rest] >= 100).all()); self.assertTrue(np.isinf(q[t][~p.can[t]]).all()); np.testing.assert_array_equal(np.argsort(q[t, rest]), np.argsort(p.short[t, rest], kind="stable"))
        self.assertGreater(seen, 4); other = pn.AC.copy(); other[501:] *= np.random.default_rng(0).uniform(.5, 1.5, other[501:].shape); pn.AC = other; np.testing.assert_array_equal(W.quiet(pn, W.moves(pn), p.short, p.can, 14, 400)[:501], q[:501])

    def test_every_uses_the_given_choice(self):
        """隨機籃子由 choose 決定，只會是當日可以買的公司。"""
        pn, p = self.panel(), self.pool(); seen = []

        def choose(t, c, rng):
            i = c[:10]; seen.append((t, set(i))); return i
        ts, x = J.every(pn, p.can, {"a": (.03, None)}, "2011-06-01", p.short, draws=2, choose=choose); self.assertEqual(x.shape[-1], 3); np.testing.assert_allclose(x[..., 1], x[..., 2]); self.assertTrue(all((p.can[t] & pn.trade[t + 1])[list(i)].all() for t, i in seen)); self.assertFalse(np.allclose(x[:, 0, 0, 0], x[:, 0, 0, 1]))

    def test_part_by_hand(self):
        """只投入一部分：每次換籃按總值重新分配；全部投入就與原本相同。"""
        v = np.array([.99, 1.05, 1.1, 1.08, .9, 1.2]); log = [(100, 102, .08), (102, 105, .1)]; np.testing.assert_allclose(W.part(v, log, 100, 1.), v); np.testing.assert_allclose(W.part(v, log, 100, 0.), 1); r = W.part(v, log, 100, .5); np.testing.assert_allclose(r[:2], [.995, 1.025]); w = 1.04; np.testing.assert_allclose(r[2:5], w * (.5 * v[2:5] / 1.08 + .5)); self.assertAlmostEqual(r[5], w * 1.05 * (.5 * 1.2 / (1.08 * 1.1) + .5))
        pn, p = self.panel(), self.pool(); a, la = J.crew(pn, p.short, p.can, 300, .03); np.testing.assert_allclose(W.part(a, la, 300, 1.), a); low = lambda u: (u / np.maximum.accumulate(u) - 1).min(); self.assertGreater(low(W.part(a, la, 300, .5)), low(a)); x = W.pooled(pn, p.short, p.can, pn.days[300], 1., 3); y = J.account(pn, p.short, p.can, pn.days[300], 3, goal=.03, side=W.SIDE); [self.assertAlmostEqual(x[k], y[k]) for k in x]


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Event(unittest.TestCase):
    """第六十四輪。"""
    def make(self, T=400, n=8):
        d = pd.bdate_range("2012-01-02", periods=T).strftime("%Y-%m-%d").to_numpy(str); return SimpleNamespace(AC=np.full((T, n), 50.), PX=np.full((T, n), 50.), member=np.ones((T, n), bool), days=d, names=np.array([f"A{j}" for j in range(n)]))

    def pay(self, b, j, t, each):
        """t 日除息：之前的調整後股價按比例降低。"""
        b.AC[:t, j] *= 1 - each / b.PX[t - 1, j]

    def test_dividends(self):
        b = self.make(); [self.pay(b, 0, t, e) for t, e in ((50, .3), (113, .3), (176, .33), (239, .3))]; self.pay(b, 1, 50, .3); self.pay(b, 1, 250, .5); r = W.happened(b, {}); self.assertEqual(np.argwhere(r[W.UP]).tolist(), [[176, 0]]); self.assertEqual(np.argwhere(r[W.DOWN]).tolist(), [[239, 0]]); self.pay(b, 2, 90, 5.); r = W.happened(b, {}); self.assertEqual(np.argwhere(r[W.BIG]).tolist(), [[90, 2]]); self.assertFalse(r[W.SPLIT].any())

    def test_records_are_known_late(self):
        """反推的日期可能早了，所以 15 個交易日之後才當作已知；合股及「最後一段」不計。"""
        b = self.make(); r = W.happened(b, {"A3": [[str(b.days[100]), 4.00000001], [str(b.days[60]), .25], [str(b.days[70]), None], ["最後一段", 3.]], "A4": [[str(b.days[200]), 1.281], [str(b.days[395]), 2.]], "沒有這間": [["2012-05-01", 2.]]}); self.assertEqual(np.argwhere(r[W.SPLIT]).tolist(), [[115, 3]]); self.assertEqual(np.argwhere(r[W.BIG]).tolist(), [[215, 4]])

    def test_joining(self):
        b = self.make(); b.member[:80, 5] = False; b.member[300:, 6] = False; r = W.happened(b, {}); self.assertEqual(np.argwhere(r[W.JOIN]).tolist(), [[80, 5]])

    def test_useful(self):
        x = lambda a, b, c, d: {V.FIRST: dict(extra=a, t=a), W.OLD: dict(extra=b, t=b), W.NEW: dict(extra=c, t=c), V.WHOLE: dict(extra=d, t=d)}; r = {W.UP: x(2.6, 1, 1, 2.1), W.DOWN: x(-2.6, -1, 1, -2.5), W.JOIN: x(2.4, 3, 3, 4), W.SPLIT: x(0, 2.6, 2.1, 0), W.BIG: x(0, -2.6, -1.9, 0)}; v = W.useful(r); self.assertEqual(v["chosen"], [W.UP, W.DOWN, W.SPLIT, W.BIG]); self.assertEqual(v["passed"], [W.UP, W.SPLIT]); self.assertIn("沒有", W.useful({W.JOIN: x(2.4, 3, 3, 4)})["result"])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Rule(unittest.TestCase):
    def test_length(self):
        day = dict(net_win=.6, luck_win=.55, net=.01, luck=.005); f = lambda y, g=.9: dict(account=dict(yearly=y, good_year=g), daily=day); make = lambda a, b, c, long=.5: {W.C.DOLLAR: {"5 日": f(a), "10 日": f(b), "20 日": f(c), "60 日": f(long)}, W.MARKET: dict(yearly=.13, good_year=.85)}; v = W.short_enough(make(.1, .2, .15), make(0, .131, 0)); self.assertEqual(v["chosen"], "10 日"); self.assertIn("有改善", v["result"]); self.assertIn("保留", W.short_enough(make(.1, .2, .15), make(.5, .129, .5))["result"])

    def test_team(self):
        f = lambda y=.1, d=-.3, g=.9, w=.8, l=.75: dict(account=dict(yearly=y, drawdown=d, good_year=g), daily=dict(net_win=w, luck_win=l)); a, b, c = W.LISTS; old = {W.NOW: f(), a: f(.095, -.27), b: f(.0899, -.1), c: f(.12, -.28)}; good = f(.0901, -.2799, .8901); go = lambda x: W.calmest(old, {W.NOW: f(), a: x}); self.assertEqual(go(good)["chosen"], a); self.assertIn("有改善", go(good)["result"])
        for bad in (f(.0899, -.2), f(.1, -.2801), f(.1, -.2, .8899), f(.1, -.2, .9, .74)):
            self.assertIn("保留", go(bad)["result"])
        self.assertIsNone(W.calmest({W.NOW: f()} | {n: f(.05) for n in W.LISTS}, {})["chosen"])

    def test_steady(self):
        f = lambda y, d, g: dict(yearly=y, drawdown=d, good_year=g); base_ = f(.1, -.25, .9); good = f(.1051, -.2599, .9); go = lambda x, y: W.steadiest({W.APART: base_, W.WHOLE: x}, {W.APART: base_, W.WHOLE: y})["result"]; self.assertEqual(go(good, good), "以乙取代甲")
        for bad in (f(.1049, -.2, 1.), f(.2, -.2601, 1.), f(.2, -.2, .899)):
            self.assertEqual({go(good, bad), go(bad, good)}, {"保留甲"})


if __name__ == "__main__":
    unittest.main()
