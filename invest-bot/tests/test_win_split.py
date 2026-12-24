"""第八十六至八十八輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
import test_win_luck as luck
if base.D is not None:
    import numpy as np, pandas as pd
    import win_goal as G, win_short as H, win_split as W, win_steady as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Split(base.Sample):
    market = luck.Luck.market

    def test_portions(self):
        v = np.array([[.01, .02, .04]]); np.testing.assert_allclose(W.portion(W.SAME, v), [[1 / 3] * 3]); np.testing.assert_allclose(W.portion(W.CALM, v), [[4 / 7, 2 / 7, 1 / 7]]); np.testing.assert_allclose(W.portion(W.CALMER, v), [[16 / 21, 4 / 21, 1 / 21]]); np.testing.assert_allclose(W.portion(W.STRONG, v), [[3 / 6, 2 / 6, 1 / 6]])

    def test_equal_money_is_the_same_as_the_existing_program(self):
        pn, s, can = self.market(); vol = W.bumpy(pn); a = W.crew(pn, s, can, 80, W.SAME, vol); b = G.crew(pn, s, can, 80, side=W.SIDE); np.testing.assert_allclose(a[0], b[0], rtol=1e-10); np.testing.assert_allclose(a[1], [x[2] for x in b[1]]); ts, x = W.every(pn, s, can, pn.days[80], (W.SAME, W.CALM), vol); tq, y = G.every(pn, can, {"a": (.03, None)}, pn.days[80], s, draws=0, side=W.SIDE); np.testing.assert_array_equal(ts, tq); np.testing.assert_allclose(x[:, 0], y[:, 0, :, 0])

    def test_weighted_basket_by_hand(self):
        pn, s, can = self.market(); vol = W.bumpy(pn); t = 100; ts, x = W.every(pn, s, can, pn.days[t], (W.SAME, W.CALM), vol); c = np.flatnonzero(can[t] & pn.trade[t + 1]); i = c[np.argsort(s[t, c])[:10]]; r = pd.DataFrame(pn.AC[:t + 1, i]).pct_change().iloc[-60:].std().to_numpy(); w = (1 / r) / (1 / r).sum(); q = pn.AO[t + 1, i]; g = [(pn.AC[t + 1 + k, i] / q) @ w - 1 for k in range(59)]; d = next((k + 1 for k, v in enumerate(g) if v >= .03), 60); self.assertEqual(x[0, 1, 1], d); self.assertAlmostEqual(x[0, 1, 0], (1 - W.SIDE) ** 2 * ((pn.AO[t + 1 + d, i] / q) @ w) - 1)
        later = pn.AC.copy(); later[t + 1:] *= 1.5; np.testing.assert_allclose(W.bumpy(SimpleNamespace(AC=later))[:t + 1], vol[:t + 1])

    def test_recent_success_only_uses_finished_trades(self):
        d = np.random.default_rng(0).normal(0, 1, 500); a = W.lately(d, 60); self.assertAlmostEqual(a[300], d[300 - 21 - 59:300 - 20].mean()); e = d.copy(); e[280:] = 99; np.testing.assert_allclose(W.lately(e, 60)[:301], a[:301]); self.assertNotAlmostEqual(W.lately(e, 60)[301], a[301])

    def test_split_by_hand(self):
        d = np.array([1., 2, 3, 4, 5, 6] * 20); on = np.tile([True, False], 60); ok = np.ones(120, bool); r = W.split(d, on, ok, ok); self.assertAlmostEqual(r["gap"], 3 - 4); self.assertAlmostEqual(r["good"], 3); self.assertAlmostEqual(r["other"], 4); self.assertAlmostEqual(r["share"], .5); self.assertEqual(W.split(d, ok, ok, ok)["gap"], 0)

    def test_rounds_run_and_judge(self):
        p = self.pool()
        with self.spans():
            r = W.recent(p)
        self.assertIn(r["verdict"]["chosen"], W.LENGTHS); a, b, c = (r["每次 2 隻，持有 60 日"][n][W.NEW]["days"] for n in ("每日都買", "只在最近有效的日子買", "其他日子")); self.assertEqual(a, b + c)
        cell = lambda q, w, y, m: dict(per_day=q, net_win=w, yearly=y, drawdown=m); x = {W.SAME: cell(1, .8, .1, -.3), W.CALM: cell(3, .8, .1, -.3), W.CALMER: cell(2, .9, .2, -.2), W.STRONG: cell(1, .9, .2, -.2)}; self.assertEqual(W.fairer({W.OLD: x, W.NEW: x})["chosen"], W.CALM); self.assertNotIn("保留", W.fairer({W.OLD: x, W.NEW: x})["result"]); y = dict(x, **{W.CALM: cell(3, .8, .1, -.31)}); self.assertIn("保留", W.fairer({W.OLD: x, W.NEW: y})["result"])

    def test_ways_of_buying_match_the_existing_programs(self):
        pn, s, can = self.market(); a = W.one(pn, s, can, 80, W.BUYS["兩籃各 5 隻，相隔 30 日"], 60); b, _ = G.crew(pn, s, can, 80, k=5, n=2, gap=30, side=W.SIDE); np.testing.assert_allclose(a, b[30:] / b[30]); a = W.one(pn, s, can, 80, W.BUYS["兩隻，相隔 30 日"], 60); r = Y.look(pn, s, can, None, pn.days[80], 30, False, 1, fee=(W.SIDE, 0.)); self.assertAlmostEqual(W.result(a)[0], r["yearly"]); self.assertAlmostEqual(W.result(a)[1], r["drawdown"]); x = W.wide([(k / 100, -k / 100) for k in range(101)]); self.assertAlmostEqual(x["width"], .8); self.assertAlmostEqual(x["deep"], -.9)


del luck
if __name__ == "__main__":
    unittest.main()
