"""第一百零七輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_goal as G, win_patient as W, win_ruler as U


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Patient(unittest.TestCase):
    market = other.Luck.market

    def test_goal_for_every_day(self):
        x = W.ladder(.03, 60, 120); self.assertEqual(len(x), 120); self.assertTrue((x[:59] == .03).all()); np.testing.assert_allclose(x[59:], W.EVEN); self.assertTrue((W.ladder(.03, 60, 60) == .03).all()); self.assertTrue((W.ladder(None, 60, 120)[:59] == 9.).all()); self.assertAlmostEqual((1 + W.EVEN) * (1 - W.SIDE) ** 2, 1.)

    def test_not_waiting_is_the_existing_basket(self):
        """不等的時候，與現有的整籃止賺完全相同。"""
        pn, s, can = self.market(T=1200, n=60); r = W.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0], [W.NOW]); old = [U.later(v, np.array([x[2] for x in log]), pn.AC[:, 0]) for hold in W.HOLDS for j in U.STARTS for v, log in [G.crew(pn, s, can, 70 + j, .03, 10, hold, side=W.SIDE)]]; a, b = r[W.name(W.NOW)], U.middle(old)
        for k in ("yearly", "drawdown", "net_win", "good_12"):
            self.assertAlmostEqual(a[k], b[k])

    def test_waits_until_the_basket_is_whole(self):
        """整籃買入之後跌一成，第 100 日收市返回買入價以上，第 101 日開市賣出；價錢之後怎樣變都不影響。"""
        T, n = 400, 14; pn, _, _ = self.market(T=T, n=n); pn.trade[:] = True; pn.last[:] = T - 1; pn.AO[:] = pn.AC[:] = 10.; pn.AC[11:100] = pn.AO[11:101] = 9.; pn.AC[100:] = pn.AO[101:] = 10.05; s, can = np.tile(np.arange(n, dtype=float), (T, 1)), np.ones((T, n), bool)
        run = lambda cap: G.crew(pn, s, can, 10, W.ladder(.03, 60, cap), 10, cap, side=W.SIDE)[1][0]; self.assertEqual(run(120)[:2], (10, 101)); self.assertGreater(run(120)[2], 0); self.assertEqual(run(60)[:2], (10, 70)); self.assertLess(run(60)[2], -.09); self.assertEqual(run(250)[:2], (10, 101)); pn.AC[101:] = 5.; self.assertEqual(run(120)[:2], (10, 101))
        pn.AC[20:] = pn.AO[21:] = 10.4; self.assertEqual(run(250)[:2], (10, 21))                       # 升夠 3% 就照舊即時賣

    def test_every_rule_and_the_verdict(self):
        pn, s, can = self.market(T=1200, n=60); r = W.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0], [W.NOW, (.03, 250)]); a, b = r.values(); self.assertGreaterEqual(b["net_win"], a["net_win"]); self.assertLessEqual(b["strict"], b["net_win"]); self.assertEqual(len({W.name(x) for x in W.RULES}), 15)
        q = lambda y, z, w: dict(yearly=y, drawdown=z, net_win=w); early = {W.name(x): q(.08, -.18, .99) for x in W.RULES}; early[W.name(W.NOW)] = q(.15, -.18, .85); early[W.name((.03, 120))] = q(.145, -.19, .94); early[W.name((.02, 250))] = q(.145, -.21, .98); c = W.choose(dict(real_old=early)); self.assertEqual(c["rule"], [.03, 120])
        late = {n: q(.12, -.34, .83) for n in early}; late[c["name"]] = q(.115, -.355, .93); fall = {n: q(0., -.48, .6) for n in late}; self.assertEqual(W.judge(dict(chosen=c, real_new=late, crash_2000=fall, crash_2008=fall))["result"], "合格"); late[c["name"]] = q(.105, -.35, .93); self.assertEqual(W.judge(dict(chosen=c, real_new=late, crash_2000=fall, crash_2008=fall))["result"], "不合格")


if __name__ == "__main__":
    unittest.main()
