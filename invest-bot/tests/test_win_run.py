"""第一百四十七輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_order as X, win_run as G


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Run(unittest.TestCase):
    market = other.Luck.market

    def test_one_period_is_the_same_as_a_fixed_hold(self):
        pn, s, can = self.market(T=700, n=40)
        for d in (18, 60):
            self.assertEqual(G.plan(pn, s, can, 60, d, 1, False), X.plan(pn, s, can, 60, None, d, d)); self.assertEqual(G.plan(pn, s, can, 60, d, 1, True), X.plan(pn, s, can, 60, None, d, d))

    def test_leave_by_hand(self):
        pn, _, _ = self.market(T=400, n=5); pn.last[:] = 399; pn.AO[100, 2] = 10.; pn.AC[:, 2] = 10.; go = lambda mark, times=4: G.leave(pn, 100, 2, 20, times, mark, 0.)
        self.assertEqual(go(False), 120); pn.AC[119, 2] = 11; self.assertEqual(go(False), 140); pn.AC[139, 2] = 10.5; self.assertEqual(go(False), 160); self.assertEqual(go(True), 140); pn.AC[159, 2] = 12.; self.assertEqual(go(False), 180); self.assertEqual(go(False, 3), 160)
        self.assertEqual(G.leave(pn, 100, 2, 20, 4, False, .06), 120)                                                                                                                 # 扣除收費後其實虧蝕

    def test_no_look_ahead(self):
        pn, s, can = self.market(T=500, n=30); a = G.plan(pn, s, can, 60, 20, 6, True); cut = 300; b, _, _ = self.market(T=500, n=30); b.AC, b.AO = b.AC.copy(), b.AO.copy(); b.AC[cut:] *= np.random.default_rng(1).uniform(.5, 2, b.AC[cut:].shape); b.AO[cut:] = b.AC[cut:]; c = G.plan(b, s, can, 60, 20, 6, True)
        early = lambda x: [q for q in x if q[1] <= cut]; self.assertEqual(early(a), early(c)); self.assertGreater(len(early(a)), 20)

    def test_winners_stay_longer(self):
        pn, s, can = self.market(T=900, n=40); r = G.plan(pn, s, can, 60, 20, 12, False); done = [(e - t, pn.AC[e - 1, i] / pn.AO[t, i]) for t, e, _, i, _, _ in r if e < 900]; long = [x for d, x in done if d > 20]; self.assertGreater(len(long), 10); self.assertTrue(all(x < 1.002 for d, x in done if d == 20)); self.assertEqual(len(G.RULES), 12)

    def test_judge(self):
        v = lambda y: dict(yearly=y, drawdown=-.3); names = [*G.FIXED, *G.RULES]; pick = list(G.RULES)[4]; r = {s: {n: v(.12) for n in names} for s in ("old", "new", "fresh")}; r["old"][pick] = v(.2)
        for n in G.RULES: r["new"][n] = v(.125)
        r["new"][pick] = v(.14); x = G.judge(r); self.assertEqual((x["name"], x["result"], x["many"]), (pick, "合格", 12)); r["fresh"][pick] = v(.11); self.assertEqual(G.judge(r)["result"], "不合格")


if __name__ == "__main__":
    unittest.main()
