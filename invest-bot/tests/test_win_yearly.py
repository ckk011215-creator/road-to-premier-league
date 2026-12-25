"""第一百二十八至一百三十輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_highest as G, win_map as M, win_order as X, win_range as C, win_ruler as U, win_yearly as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Yearly(unittest.TestCase):
    market = other.Luck.market

    def test_walk_by_hand(self):
        V = np.array([[1, 1.1, 1.2, 1.3, 1.3, 1.3, 1.3, 1.3], [1, 1.0, 1.1, 1.0, 1.5, 1.4, 1.2, 1.2], [1, .9, 1.0, 1.1, 1.2, 1.5, 3.0, 6.0]]); pts = np.array([0, 2, 4, 6, 7]); path, c = Y.walk(V, pts, 1, 1, .01)
        self.assertEqual(c, [0, 1, 2]); np.testing.assert_allclose(path, [1, 1.3 / 1.2, 1.3 / 1.2, 1.3 / 1.2 * .99 * 1.4 / 1.5, 1.3 / 1.2 * .99 * 1.2 / 1.5, 1.3 / 1.2 * .99 * 1.2 / 1.5 * .99 * 2])                                     # 第 2 日揀第 0 個；第 4 日過去一段是第 1 個最好；第 6 日是第 2 個
        path, c = Y.walk(V, pts, None, 1, 0.); self.assertEqual(c, [0, 1, 2]); W = V.copy(); W[:, 5:] *= np.array([[9.], [1.], [.1]]); self.assertEqual(Y.walk(W, pts, 1, 1)[1][:2], [0, 1])                                     # 第 4 日的決定不受之後的股價影響
        np.testing.assert_allclose(Y.even(V, pts, 1)[:3], [1, np.mean([1.3 / 1.2, 1 / 1.1, 1.1]), np.mean([1.3 / 1.2, 1.5 / 1.1, 1.2])]); c, place = Y.keep(np.exp(np.outer([1, 2, 3.], np.arange(8))), pts, 1); self.assertAlmostEqual(c, 1); self.assertEqual(place, 1)

    def test_points(self):
        days = np.array(["2019-12-30", "2019-12-31", "2020-01-02", "2020-01-31", "2020-02-03", "2020-12-31", "2021-01-04"]); self.assertEqual(Y.points(days, 0, "年", 0).tolist(), [1, 5, 6]); self.assertEqual(Y.points(days, 0, "月", 2).tolist(), [3, 4, 5, 6]); self.assertEqual(Y.points(days, 1, "年", 1).tolist(), [5, 6])

    def test_whole_yearly_round(self):
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); vol = np.random.default_rng(1).random(can.shape); r, ok = Y.styles(pn, can, vol, s); self.assertEqual(list(r)[0], Y.SHORT); self.assertTrue((ok <= can).all()); self.assertAlmostEqual(r["撈底"][400, 3], pn.AC[400, 3] / pn.AC[380, 3]); self.assertAlmostEqual(r["追一年升勢"][400, 3], pn.AC[148, 3] / pn.AC[379, 3])
        with mock.patch.object(U, "STARTS", U.STARTS[::6]):
            names, V = Y.curves(pn, r, ok, 260); out = Y.compare(names, V, np.array([str(x) for x in np.arange(0, 2600, 2).astype("datetime64[D]")]), 260, pn.AC[:, pn.spy].astype(float))
        self.assertEqual((len(names), V.shape), (24, (len(U.STARTS[::6]), 24, 1300))); self.assertTrue((V[0, :, :260] == 1).all()); g, d, c = X.days(X.PICK, 1); np.testing.assert_allclose(V[0, names.index(Y.NOW), 260:], X.account(pn, X.plan(pn, s, ok, 260, g, d, c), 260)); self.assertEqual(out["模型數目"], 24)
        x = out["成績"]; self.assertTrue(set(Y.WALKS) <= set(x)); self.assertGreaterEqual(x[Y.BEST]["yearly"], x[Y.EVEN]["yearly"]); self.assertGreaterEqual(x[Y.BEST]["yearly"], max(x[n]["yearly"] for n in x if n.startswith("現有"))); self.assertEqual(set(out["每年揀中的例子"]), {n for n in Y.WALKS if n.startswith("每年")})

    def test_judge_yearly(self):
        def one(move=.12, fixed=.10, even=.10):
            return dict(成績={n: dict(yearly=move) for n in Y.WALKS} | {f"{n}，但第一次揀了就不再改": dict(yearly=fixed) for n in Y.WALKS} | {Y.EVEN: dict(yearly=even)})
        got = lambda a, b: Y.judge(dict(short=a, long=b))["result"]; self.assertEqual([got(one(), one()), got(one(), one(even=.115)), got(one(fixed=.115), one()), got(one(move=.09), one())], ["有用"] + ["沒有證據有用"] * 3); x = one(); x["成績"]["每月揀過去 12 個月最好的"]["yearly"] = 0; self.assertEqual(got(x, x), "有用"); x["成績"]["每年揀過去 1 年最好的"]["yearly"] = 0; self.assertEqual(got(one(), x), "沒有證據有用")

    def test_range(self):
        v = np.cumprod(1 + np.random.default_rng(3).normal(0, .02, 700)); end, low = C.windows(v, 252, 1); self.assertEqual(len(end), 700 - 252); np.testing.assert_allclose(end, v[252:] / v[:-252]); self.assertAlmostEqual(low[10], v[10:263].min() / v[10]); np.testing.assert_allclose(C.windows(v, 252, 5)[0], end[::5])
        r = C.tell([(np.array([.7, 1.2]), np.array([.6, .95])), (np.array([.95, 1.1]), np.array([.85, 1.]))]); self.assertEqual((r["lose"], r["lose_10"], r["lose_20"], r["dip_10"], r["dip_20"], r["count"], r["worst"]), (.5, .25, .25, .5, .25, 4, .7)); self.assertAlmostEqual(r["end"]["50"], 1.025)
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); m = pn.AC[:, pn.spy].astype(float); fake = lambda *_: (pn, can, 70, m, [(s, np.ones_like(can))] * 3, None)
        with mock.patch.object(X, "load", fake), mock.patch.object(X.U, "STARTS", U.STARTS[::6]):
            r = C.run("", "", "new"); want = []
            for h, _, _, i in X.settings([(s, True)] * 3, can, 70, None):
                g, d, c = X.days(X.PICK, h); v = X.account(pn, X.plan(pn, s, can, i, g, d, c), i)[d // 10 * 9 - 1:]; want.append(v[252:][::5] / v[:-252][::5])
        self.assertEqual(list(r), ["沽空比例最低", "隨便買"]); self.assertAlmostEqual(r["沽空比例最低"][C.FULL]["一年"]["end"]["50"], np.median(np.concatenate(want))); self.assertGreater(r["沽空比例最低"][C.HALF]["一年"]["low"]["1"], r["沽空比例最低"][C.FULL]["一年"]["low"]["1"]); self.assertEqual(r["沽空比例最低"][C.INDEX]["一年"]["count"], r["沽空比例最低"][C.FULL]["一年"]["count"])

    def test_highest(self):
        pn, s, can = self.market(T=1300, n=45); pn.names = list(range(45)); m = pn.AC[:, pn.spy].astype(float); self.assertEqual(G.name(G.NOW), M.name(X.PICK)); self.assertIn("永不認輸", G.name((.01, 60, 2520))); r = {}
        for cap in (60, 2520):
            deals = X.plan(pn, s, can, 70, .01, 60, cap); r[cap] = x = G.tell(pn, deals, 70, 60, cap, m); net = np.array([(1 - X.SIDE) * X.money(pn, e, i, gone, p) / X.W.price(pn, t, i) - 1 for t, e, _, i, gone, p in deals if e < pn.T]); self.assertAlmostEqual(x["net_win"], (net > 0).mean()); self.assertEqual(x["worst"], net.min()); self.assertAlmostEqual(x["big"], (net < -.2).mean()); self.assertEqual(x["left"], sum(e >= pn.T and pn.T - t > 60 for t, e, *_ in deals))
        self.assertGreater(r[2520]["net_win"], r[60]["net_win"]); self.assertGreater(r[2520]["longest"], 60); self.assertLessEqual(r[60]["longest"], 65); self.assertLessEqual(r[2520]["paper"], 0)
        with mock.patch.object(X, "load", lambda *_: (pn, can, 70, m, [(s, np.ones_like(can))] * 3, None)), mock.patch.object(X.U, "STARTS", U.STARTS[::6]):
            a, b = (G.part("", "", "new", k, 2) for k in ("real", "luck"))
        self.assertEqual(len(a), 5); self.assertEqual(a[G.name(G.NOW)]["count"], 18); self.assertNotEqual(a[G.name(G.NOW)]["yearly"], b[G.name(G.NOW)]["yearly"])

    def test_judge_highest(self):
        def make(**k):
            best, now = G.name((.01, 60, 250)), G.name(G.NOW); v = dict(net_win=.96, yearly=.13, drawdown=-.34) | k; r = {f"{s}_{g}": {G.name((G.GOALS[g], 60, c)): dict(net_win=.9, yearly=.14, drawdown=-.34) for c in G.CAPS} for s in ("old_real", "new_real", "fresh_luck") for g in range(3)}
            r["old_real_0"][best] = dict(net_win=.96, yearly=.12, drawdown=-.2); r["new_real_0"][best] = v; r["fresh_luck_0"][best] = dict(net_win=.95, yearly=k.get("early", .135), drawdown=-.5); return r, best
        r, best = make(); j = G.judge(r); self.assertEqual((j["chosen"], j["result"]), (best, "合格"))
        for k in (dict(net_win=.94), dict(yearly=.12), dict(drawdown=-.37), dict(early=.12)):
            self.assertEqual(G.judge(make(**k)[0])["result"], "不合格")
        r, best = make(); r["old_real_0"][best]["net_win"] = .94; self.assertIsNone(G.judge(r)["chosen"])


if __name__ == "__main__":
    unittest.main()
