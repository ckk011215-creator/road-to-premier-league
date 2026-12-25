"""第一百五十輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_trend as G


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Trend(unittest.TestCase):
    market = other.Luck.market

    def test_new_highs(self):
        AC = np.full((300, 2), np.nan); AC[:, 0] = np.r_[np.arange(1, 281), np.full(20, 5.)]; AC[100:, 1] = np.arange(200); z = G.highs(AC); self.assertEqual(np.flatnonzero(z[:, 0]).tolist(), list(range(249, 280))); self.assertFalse(z[:, 1].any())

    def test_strongest_first(self):
        AC = np.ones((300, 3)); AC[100:, 1] = 2.; AC[290:, 2] = 9.; s = G.rise(AC, 210); self.assertEqual(int(np.nanargmin(s[295])), 1); self.assertAlmostEqual(s[295, 2], 0.); self.assertTrue(np.isnan(s[209]).all())

    def test_trailing_stop_by_hand(self):
        pn, _, _ = self.market(T=700, n=5); pn.last[:] = 699; c = pn.AC[:, 2]; c[:] = 10.; pn.AO[100, 2] = 10.; c[101:400] = np.linspace(10, 20, 299); c[400:] = 16.1; self.assertEqual(G.leave(pn, 100, 2, .20), 700); c[450:] = 15.9; self.assertEqual(G.leave(pn, 100, 2, .20), 451); self.assertEqual(G.leave(pn, 100, 2, .20, chunk=7), 451)
        c[101:] = 7.; self.assertEqual(G.leave(pn, 100, 2, .20), 102); pn.last[2] = 100; self.assertEqual(G.leave(pn, 100, 2, .20), 700)

    def test_accounts_hold_cash_without_signals_and_never_look_ahead(self):
        pn, s, can = self.market(T=900, n=40); none = np.zeros_like(can); self.assertEqual(G.plan(pn, s, none, 300, .2), []); new = can & G.highs(pn.AC); a = G.plan(pn, s, new, 300, .2); self.assertGreater(len(a), 5); cut = 600; b, _, _ = self.market(T=900, n=40); b.AC, b.AO = b.AC.copy(), b.AO.copy(); b.AC[cut:] *= np.random.default_rng(1).uniform(.5, 2, b.AC[cut:].shape); b.AO[cut:] = b.AC[cut:]; c = G.plan(b, s, can & G.highs(b.AC), 300, .2)
        early = lambda x: [q for q in x if q[1] <= cut]; self.assertEqual(early(a), early(c)); held = np.zeros((900, 40), int)
        for t, e, _, i, _, _ in a: held[t:e, i] += 1
        self.assertEqual(held.max(), 1); self.assertLessEqual(held.sum(1).max(), 10)

    def test_judge(self):
        v = lambda y, e=.02: dict(yearly=y, extra=e, drawdown=-.3, market_low=-.33); pick = list(G.RULES)[4]; r = {k: {n: v(.10) for n in (*G.RULES, *G.ANY.values(), G.FIXED)} for k in ("old", "new", "fresh")}
        for k in r: r[k][pick] = v(.2)
        self.assertEqual((G.judge(r)["name"], G.judge(r)["result"]), (pick, "合格")); r["fresh"][pick] = v(.2, 0.); self.assertEqual(G.judge(r)["result"], "不合格"); self.assertEqual(len(G.RULES), 6)


if __name__ == "__main__":
    unittest.main()
