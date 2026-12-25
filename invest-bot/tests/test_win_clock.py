"""第一百二十、一百二十一、一百二十二及一百二十五輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_clock as C, win_map as M, win_order as X, win_safe as S, win_steps as Q


class Market(unittest.TestCase):
    market = other.Luck.market

    def world(self, T=700, n=40):
        """隨機市況，其中兩間公司中途除牌。"""
        pn, s, can = self.market(T=T, n=n); pn.names = list(range(n))
        for i, e in ((3, T // 2), (7, T // 3)):
            pn.last[i] = e; pn.AC[e + 1:, i] = pn.AC[e, i]; pn.AO[e + 1:, i] = np.nan; pn.trade[e + 1:, i] = can[e + 1:, i] = False; pn.trade[e, i] = True; s[e - 30:e, i] = 0; can[e - 30:e, i] = True
        return pn, s, can

    def flat(self, T=200):
        """只有一隻可以買的股票，價錢一直是 10。"""
        pn, s, can = self.market(T=T, n=2); pn.trade[:] = True; pn.last[:] = T - 1; pn.AO[:] = pn.AC[:] = 10.; pn.PX = pn.AC; can[:] = [True, False]; return pn, s, can

    def spoil(self, pn, s, cut):
        """更改 cut 之後的全部資料。"""
        pn.AC, pn.AO, s = pn.AC.copy(), pn.AO.copy(), s.copy(); s[cut:] = 1 - s[cut:]; pn.AC[cut:] *= 1.4; pn.AO[cut:] *= 1.4; return s


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Clock(Market):
    def test_open_to_open_is_the_same_as_before(self):
        pn, s, can = self.world(); m = pn.AC[:, pn.spy]
        for q in (X.PICK, X.BASE, X.FAST, (.05, 20, 60)):
            a, b = C.plan(pn, s, can, 70, *q), X.plan(pn, s, can, 70, *q); self.assertEqual([(x // 2, y // 2, n, i, g) for x, y, n, i, g in a], [d[:5] for d in b]); self.assertTrue(all(x % 2 == y % 2 == 0 for x, y, *_ in a)); np.testing.assert_allclose(C.account(pn, a, 70), X.account(pn, b, 70), rtol=1e-12)
            self.assertTrue(any(g for *_, g in a)); u, v = C.tell(pn, a, 70, *q[1:], m), X.tell(pn, b, 70, *q[1:], m); [self.assertAlmostEqual(u[k], v[k], places=10) for k in u if k in v]; self.assertGreater(len(set(u) & set(v)), 10)

    def test_by_hand(self):
        pn, s, can = self.flat(); pn.AC[14:, 0] = 10.5; go = lambda buy, sell: [x[:2] for x in C.plan(pn, s, can, 10, .03, 60, 120, buy, sell, k=1)[:2]]
        self.assertEqual(go(0, 0)[0], (20, 30)); self.assertEqual(go(0, 1)[0], (20, 31)); self.assertEqual(go(1, 0)[0], (21, 30)); self.assertEqual(go(1, 1)[0], (21, 31))                               # 第 14 日收市賺夠，第 15 日開市或收市賣
        self.assertEqual([go(*x)[1][0] for x in ((0, 0), (0, 1), (1, 0), (1, 1))], [32, 34, 33, 33])                                                                                            # 剛賣出的一隻，半日之內不可以買回
        pn.AC[10, 0] = 10.3; self.assertEqual(go(0, 0)[0], (20, 30)); pn.AC[10, 0] = 10.4; self.assertEqual(go(0, 0)[0], (20, 22)); self.assertEqual(go(1, 0)[0], (21, 140)); self.assertEqual(go(1, 1)[0], (21, 141))                 # 開市買，當日收市已經賺夠；收市買，買入價較高，要等到第 60 日不蝕才賣

    def test_hold_and_cap(self):
        pn, s, can = self.flat(); go = lambda buy, sell, q=(.03, 60, 120): C.plan(pn, s, can, 10, *q, buy, sell, k=1)[0][:2]; self.assertEqual([go(a, b) for a in (0, 1) for b in (0, 1)], [(20, 260), (20, 261), (21, 260), (21, 261)]); self.assertEqual(go(1, 1, (None, 60, 60)), (21, 141)); pn.AC[80:, 0] = 10.1; self.assertEqual(go(0, 1), (20, 163))     # 一直蝕手續費，最長 120 日；第 80 日收市不蝕，第 81 日收市賣

    def test_money_by_hand(self):
        pn, s, can = self.flat(); pn.AC[10, 0], pn.AC[14, 0], pn.AO[15, 0], pn.AC[15, 0] = 9.8, 10.5, 10.6, 10.7; can[12:] = False; fees = (.001, .0005)
        for buy, sell, a, b in ((0, 0, 10., 10.6), (0, 1, 10., 10.7), (1, 0, 9.8, 10.6), (1, 1, 9.8, 10.7)):
            d = C.plan(pn, s, can, 10, .03, 60, 120, buy, sell, fees, k=1); self.assertEqual(len(d), 1); v = C.account(pn, d, 10, fees, 1); want = (1 - fees[buy]) * (1 - fees[sell]) * b / a; np.testing.assert_allclose(v[5:], want); self.assertAlmostEqual(v[0], (1 - fees[buy]) * 9.8 / a); r = C.tell(pn, d, 10, 60, 120, pn.AC[:, 1], fees, 1); self.assertAlmostEqual(r["net"], want - 1); self.assertAlmostEqual(r["held"], 5 + (sell - buy) / 2); self.assertEqual((r["within_5"], r["within_10"]), (float(sell <= buy), 1.))

    def test_never_uses_later_data(self):
        for way in C.WAYS.values():
            pn, s, can = self.world(); a = C.plan(pn, s, can, 70, *X.PICK, *way); x = self.spoil(pn, s, 400); b = C.plan(pn, x, can, 70, *X.PICK, *way); early = lambda z: [(t, e, n, i) if e < 800 else (t, n, i) for t, e, n, i, _ in z if t < 800]; self.assertEqual(early(a), early(b)); self.assertNotEqual(a, b)

    def test_no_double_holding(self):
        for way in C.WAYS.values():
            pn, s, can = self.world(); d = C.plan(pn, s, can, 70, *X.PICK, *way)
            for i in {x[3] for x in d}:
                z = sorted(x[:2] for x in d if x[3] == i); self.assertTrue(all(b[0] > a[1] + 1 for a, b in zip(z, z[1:])))
            for n in range(10):
                z = sorted(x[:2] for x in d if x[2] == n); self.assertTrue(all(b[0] >= a[1] for a, b in zip(z, z[1:])))

    def test_conditions_by_hand(self):
        m = np.array([10, 11, 12, 11, 12, 13, 10.5, 12, 12, 12.5, 13, 9.]); a, b, c = C.gates(m).values(); self.assertEqual(np.flatnonzero(a).tolist(), [6, 11]); self.assertEqual(np.flatnonzero(b).tolist(), [3, 6, 11]); self.assertEqual(np.flatnonzero(c).tolist(), [11])
        x = C.gates(np.append(m[:-1], 99.)); self.assertTrue(all((x[k][:-1] == v[:-1]).all() for k, v in C.gates(m).items()))

    def test_rounds_run_and_judge(self):
        pn, s, can = self.world(T=1300, n=45); fake = lambda *_: (pn, can, 70, pn.AC[:, pn.spy], [(s, True)] * 2, None)
        with mock.patch.object(X, "load", fake), mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            a, b = C.clocks("", "", "new"), C.dips("", "", "new")
        self.assertEqual(len(a), 16); now = f"{M.name(X.PICK)}；{C.NOW}"; self.assertGreater(a[now]["yearly"], a[now + "；開市每邊 0.10%"]["yearly"]); self.assertLess(a[now]["within_5"], a[now]["within_60"]); self.assertEqual(a[now]["count"], 12); self.assertEqual(list(b), [C.ANY, *C.DIPS]); self.assertAlmostEqual(b[C.ANY]["yearly"], a[now]["yearly"]); self.assertGreater(b[C.DIPS[1]]["idle"], b[C.ANY]["idle"]); self.assertTrue(0 < b[C.DIPS[0]]["open"] < 1)
        good = lambda **k: dict(net_win=.8, yearly=.1, drawdown=-.3) | k; best = f"{M.name(X.PICK)}；收市買，開市賣"; r = {f"clock_{x}": {n: good() for n in a} | {best: good(yearly=.106, net_win=.791, drawdown=-.314)} for x in ("old", "new", "fresh")} | {f"dip_{x}": {n: good() for n in b} | {C.DIPS[2]: good(yearly=.106)} for x in ("old", "new", "fresh")}
        j = C.judge(r); self.assertEqual([(v["chosen"], v["result"]) for v in j.values()], [(best, "合格"), (C.DIPS[2], "合格")]); r["dip_new"][C.DIPS[2]]["net_win"] = .799; r["clock_new"][best]["yearly"] = .104; r["clock_fresh"][best]["yearly"] = .099; j = C.judge(r); self.assertEqual([sum(not v for v in x["checks"].values()) for x in j.values()], [2, 1]); self.assertEqual({v["result"] for v in j.values()}, {"不合格"})


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Steps(Market):
    def test_same_as_before_without_limits(self):
        pn, s, can = self.world(); m = pn.AC[:, pn.spy].copy(); m[300:] *= .7; pn.AC[:, pn.spy] = m
        for q in (X.PICK, X.FAST):
            a = Q.plan(pn, s, can, 70, *q); self.assertEqual(a, X.plan(pn, s, can, 70, *q)); self.assertEqual(Q.plan(pn, s, can, 70, *q, np.full(pn.T, 10)), a); b = Q.plan(pn, s, can, 70, *q, Q.limits(m)[X.STOP]); self.assertEqual(b, X.plan(pn, s, can, 70, *q, gate=~S.under(pn))); self.assertNotEqual(a, b)
            for part, pooled in ((1., False), (.5, True), (.5, False), (.75, True)):
                np.testing.assert_allclose(Q.account(pn, a, 70, part, pooled), X.account(pn, a, 70, part, pooled=pooled), rtol=1e-12)

    def test_limits_by_hand(self):
        m = np.r_[np.linspace(100, 200, 300), np.linspace(199, 120, 200)]; x = Q.limits(m); self.assertIsNone(x[X.ALWAYS]); self.assertEqual(set(x[Q.STEPS]), {0, 3, 5, 8, 10}); self.assertEqual(set(x[Q.HALF]), {5, 10}); self.assertEqual(set(x[X.STOP]), {0, 10}); self.assertTrue((np.diff(x[Q.STEPS][300:]) <= 0).all()); self.assertTrue((x[Q.STEPS][:300] == 10).all())
        t = 400; above = sum(m[t] >= m[t - n + 1:t + 1].mean() for n in Q.LINES); self.assertEqual(x[Q.STEPS][t], Q.MOST[above]); self.assertTrue((Q.limits(np.append(m, 1.))[Q.STEPS][:-1] == x[Q.STEPS]).all())

    def test_never_buys_above_the_limit_and_never_sells_early(self):
        pn, s, can = self.world(); most = np.random.default_rng(4).choice([0, 3, 5, 8, 10], pn.T); d = Q.plan(pn, s, can, 70, *X.PICK, most); self.assertGreater(len(d), 50)
        for t, e, n, i, gone, _ in d:
            earlier = sum(a <= t < b and (a, m) < (t, n) for a, b, m, *_ in d); self.assertLess(earlier, most[t - 1]); self.assertTrue(gone or e >= M.leave(pn, t, i, *X.PICK))
        low = Q.plan(pn, s, can, 70, *X.PICK, np.where(np.arange(pn.T) < 300, 10, 0)); self.assertEqual([x for x in low if x[0] <= 300], [x for x in Q.plan(pn, s, can, 70, *X.PICK) if x[0] <= 300]); self.assertFalse([x for x in low if x[0] > 300])

    def test_interest_by_hand(self):
        days = np.array(["2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"]); G = Q.growth(days, {"2024-01-03": 5., "2024-01-05": float("nan"), "2024-01-08": .3}); np.testing.assert_allclose(G, np.cumprod([1, 1 + .045 / 365, 1 + 3 * .045 / 365, 1.]))                  # 利率低過 0.5% 就沒有利息
        pn, s, can = self.flat(T=60); G = np.cumprod(np.r_[1., np.full(59, 1.001)]); np.testing.assert_allclose(Q.account(pn, [], 10, G=G), G[10:] / G[10]); d = [(12, 20, 0, 0, False, None)]; v = Q.account(pn, d, 10, .5, True, G, k=1); keep = 1 - Q.SIDE; put = .5 * G[2]; free = put
        np.testing.assert_allclose(v[:2], G[:2]); np.testing.assert_allclose(v[2:10], free * G[:8] + put * keep); np.testing.assert_allclose(v[10:], (free * G[8] + put * keep * keep) * G[:40]); np.testing.assert_allclose(Q.account(pn, d, 10, 1., False, G, k=1)[2:10], G[2] * keep)

    def test_half_by_hand(self):
        m = np.r_[100., 110., 121., 121.]; G = np.ones(4); np.testing.assert_allclose(Q.half(m, G, 0, 1), [1, 1.05, 1.05 * 1.05, 1.05 * 1.05]); np.testing.assert_allclose(Q.half(m, G, 0, 2), [1, 1.05, 1.105, 1.105]); np.testing.assert_allclose(Q.half(m, G, 1), [1, 1.05, 1.05]); np.testing.assert_allclose(Q.half(np.ones(50), np.cumprod(np.full(50, 1.01)), 0, 1)[-1], 1.005 ** 49)

    def test_rounds_run_and_judge(self):
        pn, s, can = self.world(T=1300, n=45); m = pn.AC[:, pn.spy]; m[500:700] *= .75; fake = lambda *_: (pn, can, 70, m, [(s, True)] * 2, None); days = pn.days.astype(str)
        with mock.patch.object(X, "load", fake), mock.patch.object(X.U, "STARTS", X.U.STARTS[::6]):
            a, b = Q.steps("", "", "new"), Q.interest("", "", "new", {str(d): 5. for d in days})
        self.assertEqual(len(a), 9); self.assertEqual(len(b), 15); self.assertAlmostEqual(a[X.ALWAYS]["yearly"], b[f"{X.ALWAYS}；不計利息"]["yearly"]); self.assertGreater(a[X.ALWAYS]["monthly"], a[Q.STEPS]["monthly"]); self.assertGreater(a[Q.HALF]["monthly"], a[X.STOP]["monthly"]); self.assertGreater(a[X.STOP]["idle"], a[Q.HALF]["idle"])
        for n in (X.STOP, X.ALWAYS):
            for w in Q.PARTS:
                x, y = (b[f"{Q.part(n, w)}；{k}"]["yearly"] for k in (Q.EARN, Q.FLAT)); self.assertGreater(x, y)
        self.assertNotIn("net_win", b[Q.CASH]); self.assertAlmostEqual(b[Q.CASH]["yearly"], (1 + .045 / 365) ** 252 - 1, places=4); self.assertAlmostEqual(b[Q.CASH]["drawdown"], 0); r = {f"step_{x}": a for x in ("old", "new", "2000", "2008", "long")}; self.assertEqual(len(Q.judge(r)), 2)
        good = lambda **k: dict(net_win=.8, yearly=.1, drawdown=-.3) | k; r = {f"step_{x}": {n: good() for n in a} | {Q.STEPS: good(yearly=.096, drawdown=-.21, net_win=.795), Q.HALF: good(drawdown=-.25)} for x in ("old", "new", "2000", "2008", "long")}; j = list(Q.judge(r).values()); self.assertEqual([v["result"] for v in j], ["合格", "不合格"]); self.assertEqual([sum(not v for v in x["checks"].values()) for x in j], [0, 1])


if __name__ == "__main__":
    unittest.main()
