"""第一百一十六至一百一十八輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_basket as B, win_map as M, win_order as X, win_stay as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Stay(unittest.TestCase):
    market = other.Luck.market

    def flat(self, T=200, n=2):
        pn, _, _ = self.market(T=T, n=n); pn.trade[:] = True; pn.last[:] = T - 1; pn.AO[:] = pn.AC[:] = 10.; pn.PX = pn.AC.copy(); return pn

    def test_rank_by_hand(self):
        s = np.array([[.3, .1, .2, .9], [.5, np.nan, .4, .1]]); can = np.array([[1, 1, 1, 0], [1, 1, 1, 1]], bool); r = Y.rank(s, can); np.testing.assert_allclose(r[0, :3], [2 / 3, 0, 1 / 3]); self.assertTrue(np.isinf(r[0, 3])); self.assertTrue(np.isinf(r[1, 1])); np.testing.assert_allclose(r[1, [0, 2, 3]], [2 / 3, 1 / 3, 0])
        self.assertEqual(int((Y.rank(np.random.default_rng(0).random((1, 200)), np.ones((1, 200), bool)) < .1).sum()), 20); self.assertTrue(np.isinf(Y.rank(s, np.zeros((2, 4), bool))).all())

    def test_same_as_before_without_a_choice(self):
        pn, s, can = self.market(T=700, n=40)
        for q in ((.03, 60, 120), (.03, 60, 60), (.05, 20, 60)):
            g, d, c = q; a, notes = Y.plan(pn, s, can, 70, d, lambda t, i: Y.leave(pn, t, i, g, d, c)); self.assertEqual(a, X.plan(pn, s, can, 70, *q)); self.assertTrue(all(x in (0, None) for x, _ in notes)); self.assertTrue(any(y == np.inf for _, y in notes))
            no, yes = np.zeros((pn.T, 40), bool), np.ones((pn.T, 40), bool); self.assertEqual(Y.plan(pn, s, can, 70, d, lambda t, i: Y.leave(pn, t, i, g, d, c, stay=no, wait=yes))[0], a)
            never = Y.plan(pn, s, can, 70, d, lambda t, i: Y.leave(pn, t, i, g, d, c, stay=yes))[0]; self.assertEqual(never, X.plan(pn, s, can, 70, 99., d, c)); quick = Y.plan(pn, s, can, 70, d, lambda t, i: Y.leave(pn, t, i, g, d, c, wait=no))[0]; done = lambda x: [(t, min(e, pn.T), n, i) for t, e, n, i, *_ in x]; self.assertEqual(done(quick), done(X.plan(pn, s, can, 70, g, d, d)))        # 永遠繼續持有＝不設止賺；永遠不等＝期滿就賣；到數據完結仍未賣出的，日期不同但都是未賣出
            self.assertEqual(Y.plan(pn, s, can, 70, d, lambda t, i: Y.leave(pn, t, i, g, d, c, later=999))[0], never); self.assertEqual(Y.plan(pn, s, can, 70, d, lambda t, i: Y.leave(pn, t, i, g, d, c, limit=0))[0], quick)

    def test_by_hand(self):
        pn = self.flat(); stay = np.zeros((200, 2), bool); go = lambda **k: Y.leave(pn, 10, 0, .03, 60, 120, **k); pn.AC[14:, 0] = 10.5; self.assertEqual(go(), (15, 0, None)); stay[14:20, 0] = True; self.assertEqual(go(stay=stay), (21, 6, None))                       # 第 14 日收市賺夠，第 20 日不再少人沽空，第 21 日開市賣
        pn.AC[20, 0] = 10.; self.assertEqual(go(stay=stay), (22, 6, None)); self.assertEqual(go(later=6), (22, 0, None)); self.assertEqual(go(later=5), (20, 0, None))                                                                             # 不再少人沽空那日剛好未賺夠，就等到賺夠
        stay[14:, 0] = True; self.assertEqual(go(stay=stay), (70, 116, None)); pn.AC[14:, 0] = 9.; self.assertEqual(go(), (130, None, np.inf)); pn.AC[90:, 0] = 10.1; self.assertEqual(go(), (91, None, np.inf))                               # 第 60 日起不蝕就賣，不理會沽空
        wait = np.ones((200, 2), bool); wait[75:, 0] = False; wait[:30, 0] = False; self.assertEqual(go(wait=wait), (76, None, 6)); self.assertEqual(go(limit=6), (76, None, np.inf)); wait[69, 0] = False; self.assertEqual(go(wait=wait), (70, None, 0)); self.assertEqual(go(limit=0)[0], 70)                                                                 # 第 60 日之前的沽空變化不影響
        pn.last[0] = 40; self.assertEqual(go(wait=wait)[1:], (None, None))

    def test_never_uses_later_data(self):
        pn, s, can = self.market(T=700, n=40); place = Y.rank(s, can); a = Y.plan(pn, s, can, 70, 60, lambda t, i: Y.leave(pn, t, i, .03, 60, 120, stay=place < .5, wait=place < .5))[0]; cut = 400; s, pn.AC, pn.AO = s.copy(), pn.AC.copy(), pn.AO.copy(); s[cut:] = 1 - s[cut:]; pn.AC[cut:] *= 1.4; pn.AO[cut:] *= 1.4; place = Y.rank(s, can)
        b = Y.plan(pn, s, can, 70, 60, lambda t, i: Y.leave(pn, t, i, .03, 60, 120, stay=place < .5, wait=place < .5))[0]; early = lambda x: [(t, e, n, i) if e < cut else (t, n, i) for t, e, n, i, *_ in x if t < cut]; self.assertEqual(early(a), early(b)); self.assertNotEqual(a, X.plan(pn, s, can, 70, .03, 60, 120))

    def test_volatility_limit(self):
        pn, _, _ = self.market(T=300, n=30); pn.ok = pn.trade.copy(); v = np.random.default_rng(5).random((300, 30)); v[:, 3] = np.nan; pn.grid = lambda x: v
        with mock.patch.object(Y.np, "load", lambda p: np.zeros(1)):
            np.testing.assert_array_equal(Y.allowed(pn, "", .5), B.fair("")(pn)); a, b, c = (Y.allowed(pn, "", x) for x in (.2, .5, 1.)); self.assertTrue((a <= b).all() and (b <= c).all()); self.assertGreater(b.sum(), 2 * a.sum()); self.assertFalse(c[:, 3].any())

    def test_rounds_run_and_judge(self):
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); fake = lambda *_: (pn, can, 70, pn.AC[:, 0], [(s, True)] * 2, None)
        with mock.patch.object(X, "load", fake), mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]), mock.patch.object(Y, "allowed", lambda p, d, c: can & (np.arange(45) < 45 * c)):
            a, b, c = Y.held("", "", "new", "run"), Y.held("", "", "new", "wait"), Y.calms("", "", "new")
        self.assertEqual(len(a), 7); self.assertEqual(len(b), 7); self.assertEqual(list(c), [Y.calm_name(x) for x in (.2, .3, .4, .5, .7, 1.)]); self.assertEqual(a[Y.NOW], b[Y.NOW]); big, small = Y.run_name(.2), Y.run_name(.05); self.assertGreater(a[big]["share"], a[small]["share"]); self.assertGreater(a[big]["held"], a[Y.NOW]["held"]); self.assertLess(b[Y.wait_name(.2)]["held"], b[Y.NOW]["held"]); self.assertEqual(a[Y.NOW]["count"], 12)
        r = {f"run_{x}": a for x in ("old", "new")} | {f"wait_{x}": b for x in ("old", "new")} | {f"calm_{x}": c for x in ("old", "new", "fresh", "2008")}; j = Y.judge(r); self.assertEqual(len(j), 3); good = lambda **k: dict(net_win=.8, yearly=.1, drawdown=-.3, lose=-.1) | k
        for x in ("old", "new"):
            r[f"run_{x}"] = {k: good() for k in a} | {small: good(yearly=.12)}; r[f"wait_{x}"] = {k: good() for k in b} | {Y.wait_name(.4): good(lose=-.08, drawdown=-.28)}
        for x in ("old", "new", "fresh", "2008"):
            r[f"calm_{x}"] = {k: good() for k in c} | {Y.calm_name(.3): good(lose=-.08, drawdown=-.24)}
        j = Y.judge(r); self.assertEqual([v["result"] for v in j.values()], ["合格"] * 3); self.assertEqual([v["chosen"] for v in j.values()], [small, Y.wait_name(.4), Y.calm_name(.3)])
        r["run_new"][small + Y.FAKE] = good(yearly=.118); r["wait_new"][Y.wait_name(.4)]["lose"] = -.09; r["calm_2008"][Y.calm_name(.3)]["drawdown"] = -.27; j = Y.judge(r); self.assertEqual([sum(not v for v in x["checks"].values()) for x in j.values()], [1, 1, 1])


if __name__ == "__main__":
    unittest.main()
