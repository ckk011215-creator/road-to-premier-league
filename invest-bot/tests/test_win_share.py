"""第九十八輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_ruler as U, win_share as W, win_steady as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Share(unittest.TestCase):
    market = other.Luck.market

    def test_same_deals_and_value_as_the_existing_ladder(self):
        """各份資金各自滾存、全數投入的時候，要與現有程式完全相同，包括停牌及除牌。"""
        pn, s, can = self.market(n=60); pn.last[:6] = [130, 180, 200, 240, 300, 350]
        for i in range(6):
            pn.trade[pn.last[i] + 1:, i] = False; pn.AC[pn.last[i] + 1:, i] = pn.AC[pn.last[i], i]; can[pn.last[i] + 1:, i] = False; s[:, i] = .001 * i                                       # 評分最低，一定會買
        for start in (70, 71):
            v, log = Y.ladder(pn, s, can, None, start, 6, k=10, hold=60, fee=(W.SIDE, 0.)); d = W.plan(pn, s, can, start, 6, 10, 60); self.assertTrue(any(x[4] for x in d)); self.assertEqual(sorted((t, e, i) for t, e, _, i, _ in d if e < pn.T), sorted(x[:3] for x in log)); a = W.account(pn, d, start, 1., 10, pooled=False); np.testing.assert_allclose(a, v / v[0] * a[0], rtol=1e-9); b = W.account(pn, d, start, .5, 10, pooled=False); np.testing.assert_allclose(b, .5 + .5 * a, rtol=1e-9)

    def test_purchase_is_a_share_of_the_whole_account(self):
        """兩份，投入一半：每次買入用總值的四分之一，賣出的錢先回到現金。"""
        T, n = 40, 8; pn, _, _ = self.market(T=T, n=n); pn.trade[:] = True; pn.AO[:] = pn.AC[:] = 10.; pn.AC[12:, 0] = pn.AO[12:, 0] = 20.; pn.AC[16:, 1] = pn.AO[16:, 1] = 5.; s = np.tile(np.arange(n, dtype=float), (T, 1)); can = np.ones((T, n), bool); d = W.plan(pn, s, can, 10, 5, 2, 10); self.assertEqual([x[:4] for x in d], [(10, 20, 0, 0), (15, 25, 1, 1), (20, 30, 0, 2), (25, 35, 1, 0), (30, 40, 0, 1), (35, 45, 1, 2)])
        v = W.account(pn, d, 10, .5, 2, 0.); self.assertAlmostEqual(v[0], 1.); self.assertAlmostEqual(v[2], 1.25)                                                               # 第一隻升一倍，賺四分之一
        self.assertAlmostEqual(v[6], 1.25 - 1.25 / 4 / 2)                                                                                                                       # 第二隻用 1.25 的四分之一買入，之後跌一半
        w = W.account(pn, d, 10, 1., 2, 0.); self.assertAlmostEqual(w[2], 1.5); self.assertAlmostEqual(w[6], 1.5 - .5 / 2)                                                        # 全數投入：現金只餘 0.5，不夠總值的一半
        c = W.account(pn, d, 10, .5, 2, .01); self.assertAlmostEqual(c[0], 1 - .25 * .01)

    def test_keeps_the_wanted_share_over_time(self):
        pn, s, can = self.market(T=1500, n=60); pn.AC *= np.exp(.001 * np.arange(1500))[:, None]; pn.AO *= np.exp(.001 * np.arange(1500))[:, None]; pn.last[:] = 1499; d = W.plan(pn, s, can, 70, 6, 10, 60); v, w = (W.account(pn, d, 70, .5, 10, 0., pooled=x) for x in (True, False)); worst = lambda x: (x / np.maximum.accumulate(x) - 1).min(); self.assertGreater(w[-1], v[-1]); self.assertGreater(worst(v), worst(w))

    def test_time_until_back_to_the_top(self):
        self.assertEqual(W.under(np.array([1., 2, 1, 1, 2, 3, 2, 2, 2, 2.])), 5); self.assertEqual(W.under(np.array([1., 2, 1, 1, 1, 2, 3])), 4); self.assertEqual(W.under(np.arange(5.)), 1)

    def test_every_result_and_the_verdict(self):
        pn, s, can = self.market(T=700, n=60); r = W.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0]); self.assertEqual({len(x) for v in r.values() for x in v.values()}, {len(W.HOLDS) * len(W.STARTS)}); x = W.tidy(r); self.assertEqual(set(x), {"投入 50%", "投入 75%", "投入 100%"}); a = x["投入 100%"][W.KEPT]
        old = U.every(pn, [(s, True)], can, pn.days[70], U.TEN, index=pn.AC[:, 0], tell=U.later)[U.TEN]; self.assertAlmostEqual(a["yearly"], U.middle(old)["yearly"]); self.assertAlmostEqual(a["net_win"], U.middle(old)["net_win"]); self.assertAlmostEqual(a["beat_12"], U.middle(old)["beat_12"])                    # 與第九十二輪的十隻分開買相同
        q = lambda y, z: dict(yearly=y, drawdown=z); r = {f"real_{k}": {w: {W.TOPPED: q(.09, -.19), W.KEPT: q(.12, -.29)} for w in ("投入 50%", "投入 75%")} for k in ("all", "new")}; self.assertEqual(W.judge(r)["投入 50%"]["result"], "採用"); r["real_all"]["投入 50%"][W.TOPPED] = q(.05, -.19); self.assertEqual(W.judge(r)["投入 50%"]["result"], "不採用"); self.assertEqual(W.judge(r)["投入 75%"]["result"], "採用")


if __name__ == "__main__":
    unittest.main()
