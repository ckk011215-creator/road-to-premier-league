"""第一百一十至一百一十二輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_map as M, win_order as W, win_share as P


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Order(unittest.TestCase):
    market = other.Luck.market

    def flat(self, T=200, n=2):
        pn, _, _ = self.market(T=T, n=n); pn.trade[:] = True; pn.last[:] = T - 1; pn.AO[:] = pn.AC[:] = 10.; pn.PX = pn.AC.copy(); pn.AH = pn.AC.copy(); return pn

    def test_same_as_before_without_orders_or_a_gate(self):
        pn, s, can = self.market(T=700, n=40); m = pn.AC[:, 0]
        for q in (W.BASE, W.PICK, W.FAST):
            a, b = W.plan(pn, s, can, 70, *q), M.plan(pn, s, can, 70, *q); self.assertEqual([x[:5] for x in a], b); self.assertTrue(all(x[5] is None for x in a)); self.assertEqual(W.plan(pn, s, can, 70, *q, gate=np.ones(pn.T, bool)), a)
            for part, pooled in ((1., False), (.5, True)):
                np.testing.assert_allclose(W.account(pn, a, 70, part, pooled=pooled), P.account(pn, b, 70, part, 10, W.SIDE, pooled=pooled)); x, y = W.tell(pn, a, 70, *q[1:], m, part, pooled), M.tell(pn, b, 70, *q[1:], m, part, pooled); [self.assertAlmostEqual(x[k], v, msg=k) for k, v in y.items()]

    def test_limit_order_by_hand(self):
        c = (1 - W.SIDE) ** 2; ask, even = 10 / c * 1.03, 10 / c; go = lambda pn, **k: W.order(pn, 10, 0, *W.PICK, **k); pn = self.flat(); self.assertEqual(go(pn), (130, None))
        pn.AH[13, 0] = 10.4; self.assertEqual(go(pn)[0], 13); self.assertAlmostEqual(go(pn)[1], ask); pn.AO[12, 0] = pn.AH[12, 0] = 10.9; self.assertEqual(go(pn), (12, 10.9))              # 開市已經高過限價，用開市價
        pn = self.flat(); pn.AH[10, 0] = 10.4; self.assertEqual(go(pn)[0], 10); pn.AH[10, 0] = ask * 1.0005; self.assertEqual(go(pn)[0], 10); self.assertEqual(go(pn, miss=.001), (130, None)); pn.AH[10, 0] = ask; self.assertEqual(go(pn), (130, None))                      # 剛好等於限價不當作成交
        pn = self.flat(); pn.AH[69, 0] = pn.AH[75, 0] = 10.1; self.assertEqual(go(pn)[0], 75); self.assertAlmostEqual(go(pn)[1], even); self.assertEqual(W.order(pn, 10, 0, *W.FAST), (70, None))                             # 第 60 日收市後，限價才改為不蝕
        pn.trade[75, 0] = False; self.assertEqual(go(pn), (130, None)); pn.last[0] = 40; self.assertEqual(go(pn), (130, None))                                                             # 停牌日不成交；除牌由 plan 處理

    def test_dividends_do_not_move_the_limit(self):
        """期間派 2% 股息：股價升 2% 還未到價，升 3.2% 才成交，股息是額外的回報。"""
        pn = self.flat(); pn.AC[:20] *= .98; pn.AO[:20] *= .98; pn.AH[:20] *= .98; pn.AH[25, 0] = 10.2; self.assertEqual(W.order(pn, 10, 0, *W.PICK), (130, None)); pn.AH[30, 0] = 10.32; e, p = W.order(pn, 10, 0, *W.PICK); self.assertEqual(e, 30)
        self.assertAlmostEqual(p * (1 - W.SIDE) ** 2 / pn.AO[10, 0] - 1, 1.03 / .98 - 1)

    def test_orders_never_use_later_prices(self):
        pn, s, can = self.market(T=700, n=40); deals = W.plan(pn, s, can, 70, *W.PICK, miss=0.); inside = [x for x in deals if x[5] is not None]; self.assertGreater(len(inside), 60); a = W.account(pn, deals, 70)
        for t, e, n, i, gone, p in inside:
            self.assertLessEqual(p, max(pn.AH[e, i], pn.AO[e, i]) + 1e-9); keep = [x[:, i].copy() for x in (pn.AC, pn.AO, pn.AH, pn.PX)]
            for x in (pn.AC, pn.AO, pn.AH):
                x[e + 1:, i] *= 3.
            self.assertEqual(W.order(pn, t, i, *W.PICK), (e, p)); pn.AC[:, i], pn.AO[:, i], pn.AH[:, i], pn.PX[:, i] = keep
            after = [x[0] for x in deals if x[2] == n and x[0] > t]; self.assertTrue(not after or after[0] > e); self.assertFalse(any(x[3] == i and x[0] == e + 1 for x in deals))             # 賣出之後，下一個開市才再買，而且不買同一隻
        cut = 400; pn.AC[cut:], pn.AO[cut:], pn.AH[cut:] = pn.AC[cut:] * 2, pn.AO[cut:] * 2, pn.AH[cut:] * 2; np.testing.assert_allclose(W.account(pn, W.plan(pn, s, can, 70, *W.PICK, miss=0.), 70)[:cut - 70], a[:cut - 70])

    def test_account_by_hand(self):
        """一份資金：第 10 日開市以 10 元買入，第 13 日盤中成交，當日收市已經是現金，第 14 日開市再買第二隻。"""
        pn = self.flat(T=100, n=3); pn.AH[13, 0] = 10.5; pn.AC[13:, 0] = 9.; pn.AC[14:, 1] = 11.; pn.PX = pn.AC.copy(); s = np.tile([0., 1., 2.], (100, 1)); can = np.ones((100, 3), bool); deals = W.plan(pn, s, can, 10, .03, 60, 120, k=1, miss=0.); self.assertEqual([x[:4] for x in deals[:2]], [(10, 13, 0, 0), (14, 134, 0, 1)])
        v = W.account(pn, deals, 10, k=1); c = 1 - W.SIDE; self.assertAlmostEqual(v[0], c); self.assertAlmostEqual(v[3], 1.03); self.assertAlmostEqual(v[4], 1.03 * c * 1.1); self.assertAlmostEqual(v[-1], v[4]); r = W.tell(pn, deals, 10, 60, 120, pn.AC[:, 2], k=1); self.assertLess(r["idle"], .05)

    def test_gate(self):
        pn, s, can = self.market(T=700, n=40); g = np.random.default_rng(2).random(pn.T) < .5; deals = W.plan(pn, s, can, 70, *W.PICK, gate=g); self.assertTrue(all(g[t - 1] for t, *_ in deals)); self.assertGreater(len(deals), 20); g[:] = False; g[:300] = True; deals = W.plan(pn, s, can, 70, *W.PICK, gate=g); self.assertLessEqual(max(t for t, *_ in deals), 300); v = W.account(pn, deals, 70); self.assertEqual(v[-1], v[-150]); self.assertGreater(W.tell(pn, deals, 70, 60, 120, pn.AC[:, 0])["idle"], .3)

    def test_rounds_run_and_judge(self):
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); fake = lambda *_: (pn, can, 70, pn.AC[:, 0], [(s, True)], None)
        with mock.patch.object(W, "load", fake), mock.patch.object(W.U, "STARTS", W.U.STARTS[::6]), mock.patch.object(W.S, "under", lambda p: np.arange(p.T) % 300 > 250):
            a, b, c = W.orders("", "", "new"), W.gates("", "", "new"), W.sizes("", "", "new")
        n = M.name(W.PICK); self.assertEqual(len(a), 8); self.assertEqual(len(b), 6); self.assertEqual(list(c), [f"{k} 隻" for k in W.SIZES]); self.assertEqual(set(c["5 隻"]), {"own", "random"}); self.assertEqual(c["10 隻"]["own"], b[f"{n}；{W.ALWAYS}"]); self.assertEqual(a[f"{n}；{W.CLOSE}"], b[f"{n}；{W.ALWAYS}"]); self.assertGreaterEqual(a[f"{n}；{W.LIMIT}"]["net_win"], a[f"{n}；{W.CLOSE}"]["net_win"] - .02); self.assertGreater(b[f"{n}；{W.STOP}"]["idle"], b[f"{n}；{W.ALWAYS}"]["idle"])
        r = {f"order_{x}": a for x in ("old", "new", "fresh", "2000", "2008")} | {f"gate_{x}": b for x in ("old", "new", "long", "2000", "2008")}; j = W.judge(r); self.assertEqual(len(j), 3); good = lambda **k: dict(net_win=.8, yearly=.1, drawdown=-.3) | k
        for x in ("order_old", "order_new", "order_fresh", "order_2000", "order_2008"):
            r[x] = {k: good() for k in a}
        for x in ("gate_old", "gate_new", "gate_long", "gate_2000", "gate_2008"):
            r[x] = {k: good() for k in b} | {f"{n}；{W.STOP}": good(drawdown=-.2)}
        self.assertTrue(all(v["result"] == "合格" for v in W.judge(r).values())); r["gate_2008"][f"{n}；{W.STOP}"]["drawdown"] = -.25; r["order_new"][f"{n}；{W.HARD}"]["yearly"] = .08; self.assertEqual([v["result"] for v in W.judge(r).values()], ["不合格", "合格", "不合格"])


if __name__ == "__main__":
    unittest.main()
