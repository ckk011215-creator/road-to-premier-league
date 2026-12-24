"""第一百零三輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_ruler as U, win_share as P, win_wait as W


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Wait(unittest.TestCase):
    market = other.Luck.market

    def test_no_waiting_is_the_existing_plan(self):
        """最長日數等於期滿日數，就與現有程式完全相同，包括停牌及除牌。"""
        pn, s, can = self.market(n=60); pn.last[:6] = [130, 180, 200, 240, 300, 350]
        for i in range(6):
            pn.trade[pn.last[i] + 1:, i] = False; pn.AC[pn.last[i] + 1:, i] = pn.AC[pn.last[i], i]; can[pn.last[i] + 1:, i] = False; s[:, i] = .001 * i
        for k, hold in ((2, 60), (10, 60), (10, 20)):
            self.assertEqual(W.plan(pn, s, can, 70, hold // k, k, hold, hold), P.plan(pn, s, can, 70, hold // k, k, hold))

    def flat(self, T=80, n=4):
        pn, _, _ = self.market(T=T, n=n); pn.trade[:] = True; pn.last[:] = T - 1; pn.AO[:] = pn.AC[:] = 10.; return pn, np.tile(np.arange(n, dtype=float), (T, 1)), np.ones((T, n), bool)

    def test_when_to_leave(self):
        pn, _, _ = self.flat(); pn.AC[15:40, 0] = 9.; pn.AC[40:, 0] = 10.1
        self.assertEqual(W.leave(pn, 10, 0, 10, 50), 41)                          # 期滿時虧蝕；第 40 日收市返回買入價以上，下一日開市賣出
        self.assertEqual(W.leave(pn, 10, 0, 10, 20), 30)                          # 最長 20 日，到期仍然虧蝕也要賣
        self.assertEqual(W.leave(pn, 10, 0, 10, 10), 20); self.assertEqual(W.leave(pn, 10, 0, 5, 50), 41)
        pn.AC[:, 1] = 10.02; pn.AC[14:, 2] = 10.005; pn.AC[30:, 2] = 10.03
        self.assertEqual(W.leave(pn, 10, 1, 10, 50), 20)                          # 期滿前一日收市已經不蝕，準時賣出
        self.assertEqual(W.leave(pn, 10, 2, 10, 50, .001), 31)                    # 10.005 未夠付兩邊收費，10.03 才足夠
        pn.last[0] = 35; self.assertEqual(W.leave(pn, 10, 0, 10, 50), 60)         # 除牌之後的價錢不可以當作返家鄉

    def test_only_prices_until_yesterday(self):
        """改動賣出日或之後的價錢，不可以改變賣出日；改動評分那日之後的評分，不可以改變之前的買入。"""
        pn, s, can = self.market(T=600, n=40); deals = [x for x in W.plan(pn, s, can, 70, 6, 10, 60, 250) if x[1] < pn.T]; self.assertGreater(len(deals), 20); self.assertTrue(any(e - t > 65 for t, e, *_ in deals))
        for t, e, _, i, gone in deals:
            old = pn.AC[:, i].copy(); a = W.leave(pn, t, i, 60, 250); pn.AC[a:, i] *= np.random.default_rng(t).choice([.2, 5.]); self.assertEqual(W.leave(pn, t, i, 60, 250), a); pn.AC[:, i] = old
        z = s.copy(); z[300:] = np.random.default_rng(1).random(z[300:].shape); early = lambda x: [d for d in W.plan(pn, x, can, 70, 6, 10, 60, 250) if d[0] <= 300]; self.assertEqual(early(s), early(z))

    def test_account_waits_for_the_loser(self):
        """一份資金，買入之後跌一成，第 40 日收市返回買入價：等的做法勝率較高，但資金一直被困。"""
        pn, s, can = self.flat(); pn.AC[11:40, 0] = pn.AO[11:41, 0] = 9.; pn.AC[40:, 0] = pn.AO[41:, 0] = 10.1; d = W.plan(pn, s, can, 10, 10, 1, 10, 60); self.assertEqual(d[0][:4], (10, 41, 0, 0)); e = W.plan(pn, s, can, 10, 10, 1, 10, 10); self.assertEqual(e[0][:4], (10, 20, 0, 0)); x, y = W.path(pn, s, can, 10, 1, 10, 60), W.path(pn, s, can, 10, 1, 10, 10); self.assertGreater(x["held"], y["held"]); self.assertEqual(y["stuck"], 0.); self.assertGreater(x["stuck"], 0.)

    def test_same_as_the_yardstick_and_the_verdict(self):
        pn, s, can = self.market(T=1200, n=60); r = W.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0])
        for way in (W.TEN, W.PAIR):
            old = U.middle(U.every(pn, [(s, True)], can, pn.days[70], way, index=pn.AC[:, 0], tell=U.later)[way]); [self.assertAlmostEqual(r[way][W.NOW][k], old[k]) for k in ("yearly", "drawdown", "net_win", "beat_12")]
        self.assertGreater(r[W.TEN][W.WAIT(250)]["net_win"], r[W.TEN][W.NOW]["net_win"])
        q = lambda y, z, w: dict(yearly=y, drawdown=z, net_win=w); one = lambda y, z, w: {way: {W.NOW: q(.14, -.33, .62)} | {W.WAIT(c): q(y, z, w) for c in v[2]} for way, v in W.WAYS.items()}; good = lambda: {f"real_{k}": dict(own=one(.135, -.34, .75)) for k in ("old", "new")} | {f"crash_{k}": one(.0, -.35, .7) for k in ("2000", "2008")}; r = good(); self.assertTrue(all(v["result"] == "合格" for v in W.judge(r).values()))
        for change in (dict(real_new=dict(own=one(.12, -.34, .75))), dict(real_old=dict(own=one(.14, -.36, .75))), dict(real_new=dict(own=one(.14, -.33, .64))), dict(crash_2008=one(.0, -.37, .7))):
            self.assertTrue(all(v["result"] == "不合格" for v in W.judge(good() | change).values()))


if __name__ == "__main__":
    unittest.main()
