"""第一百一十三至一百一十五輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_shelter as G, win_map as M, win_order as X


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Shelter(unittest.TestCase):
    market = other.Luck.market

    def flat(self, T=260, n=3):
        pn, _, _ = self.market(T=T, n=n); pn.trade[:] = True; pn.last[:] = T - 1; pn.AO[:] = pn.AC[:] = 10.; pn.PX = pn.AC.copy(); pn.AH = pn.AC.copy(); return pn

    def test_average_line(self):
        v = np.r_[np.ones(4), 0.5, 3., 3., 1.]; self.assertEqual(G.below(v, 4).tolist(), [False] * 4 + [True, False, False, True]); self.assertFalse(G.below(np.arange(5., 0, -1), 9).any())
        x = np.exp(np.cumsum(np.random.default_rng(1).normal(0, .01, 900))); a = np.array([t >= 199 and x[t] < x[t - 199:t + 1].mean() for t in range(900)]); self.assertEqual(G.below(x).tolist(), a.tolist()); y = x.copy(); y[500:] *= 9; self.assertEqual(G.below(y)[:500].tolist(), a[:500].tolist())

    def test_index_by_hand(self):
        """第 5 日：第一隻升 10%，第二隻跌 2%，平均升 4%；第三隻前一日不在名單，不計。"""
        pn = self.flat(); can = np.ones((pn.T, 3), bool); can[4, 2] = False; pn.AC[5:, 0] = 11.; pn.AC[5:, 1] = 9.8; pn.AC[5:, 2] = 99.; v = G.index(pn, can); self.assertAlmostEqual(v[4], 1.); self.assertAlmostEqual(v[5], 1.04); self.assertAlmostEqual(v[-1], 1.04)
        pn.AC[50, 1] = np.nan; self.assertTrue(np.isfinite(G.index(pn, can)).all()); can[:] = False; self.assertTrue((G.index(pn, can) == 1).all())

    def test_index_uses_only_known_facts(self):
        pn, s, can = self.market(T=700, n=40); a = G.index(pn, can); t = 400; pn.AC[t + 1:] *= 3; can[t:] = ~can[t:]; np.testing.assert_allclose(G.index(pn, can)[:t + 1], a[:t + 1])

    def test_stop_by_hand(self):
        pn = self.flat(); go = lambda stop: G.leave(pn, 10, 0, *G.PICK, stop); self.assertEqual(go(np.inf), (130, False)); pn.AC[20, 0] = 9.1; self.assertEqual(go(.08), (21, True)); self.assertEqual(go(.12), (130, False)); pn.AC[15, 0] = 10.5; self.assertEqual(go(.08), (16, False)); pn.AC[15, 0] = 10.; pn.last[0] = 14; self.assertEqual(go(.08), (130, False))

    def test_same_as_before_without_a_stop(self):
        pn, s, can = self.market(T=700, n=40); a = X.plan(pn, s, can, 70, *G.PICK); self.assertEqual(G.plan(pn, s, can, 70, *G.PICK), a); b = G.plan(pn, s, can, 70, *G.PICK, .05); self.assertNotEqual(a, b); x, y = (X.tell(pn, d, 70, 60, 120, pn.AC[:, 0]) for d in (a, b)); self.assertLess(y["net_win"], x["net_win"])
        cut = 0
        for t, e, n, i, gone, _ in b:                                                                                  # 止蝕賣出之後 20 日內不再買同一隻，而且只用賣出日之前的收市價
            if e < pn.T and not gone and G.leave(pn, t, i, *G.PICK, .05)[1]:
                cut += 1; self.assertFalse(any(j == i and e <= u <= e + G.REST for u, _, _, j, *_ in b))
        self.assertGreater(cut, 10); keep = [z[0] for z in b if z[0] < 400]; pn.AC[400:] *= 2; pn.AO[400:] *= 2; self.assertEqual([z[0] for z in G.plan(pn, s, can, 70, *G.PICK, .05) if z[0] < 400], keep)

    def test_rounds_run_and_judge(self):
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); fake = lambda *_: (pn, can, 70, pn.AC[:, 0], [(s, True)], None)
        with mock.patch.object(X, "load", fake), mock.patch.object(G.U, "STARTS", G.U.STARTS[::6]), mock.patch.object(G.S, "under", lambda p: np.arange(p.T) % 300 > 250):
            a, b = G.pool("", "", "new"), G.stops("", "", "new"); w = G.gates(pn, can, pn.AC[:, 0])
        self.assertEqual(len(a), 16); self.assertEqual(len(b), 7); self.assertEqual(a[G.ALWAYS], b[G.NONE]); self.assertTrue((w[G.BOTH] >= w[G.OWN]).all() and (w[G.BOTH] >= w[G.MARKET]).all()); self.assertEqual(a[G.ALWAYS]["net_win"], a[G.part(G.ALWAYS, .5)]["net_win"]); self.assertGreater(a[G.part(G.ALWAYS, .5)]["drawdown"], a[G.ALWAYS]["drawdown"]); self.assertGreaterEqual(a[G.MARKET]["idle"], a[G.BOTH]["idle"])
        good = lambda **k: dict(net_win=.8, yearly=.1, drawdown=-.4) | k; r = {f"pool_{x}": {k: good() for k in a} for x in ("old", "new", "2000", "2008", "long")} | {f"stop_{x}": {k: good() for k in b} for x in ("old", "new", "fresh", "2000", "2008")}; self.assertTrue(all(v["result"] == "不合格" for v in G.judge(r).values()))
        for x in ("2008", "long"):
            for q in (G.OWN, G.BOTH):
                r[f"pool_{x}"] |= {n: good(drawdown=-.3) for n in (q, G.other(q, 150), G.other(q, 250))}
        for x in ("old", "new", "fresh", "2008"):
            r[f"stop_{x}"][G.label(.2)] = good(drawdown=-.3)
        j = G.judge(r); self.assertEqual([v["result"] for v in j.values()], ["合格"] * 3); self.assertEqual(j["第一百一十四輪"]["chosen"], "蝕 20% 就賣"); r["pool_long"][G.other(G.OWN, 250)]["yearly"] = .08; r["stop_fresh"][G.label(.2)]["net_win"] = .7; self.assertEqual([v["result"] for v in G.judge(r).values()], ["不合格", "合格", "不合格"])


if __name__ == "__main__":
    unittest.main()
