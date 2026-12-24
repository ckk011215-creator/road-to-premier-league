"""第六十六至七十輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_calm as K, win_contests as P, win_data as D, win_flow as F, win_goal as G, win_merge as Y, win_model as M, win_second as Z, win_short as H, win_stop as X
    from test_win_rate import cut, world


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Flow(base.Sample):
    """第六十六、六十七、七十輪。"""
    def setUp(self):
        self.p = self.pool(); self.times = np.ones(self.b.full.shape)

    def test_sides_by_hand(self):
        rng = np.random.default_rng(1); T = 60; one, all_ = rng.uniform(1, 5, (T, 3)), rng.uniform(10, 20, (T, 3)); rel = rng.normal(0, 1, (T, 3)); all_[30:36, 1] = np.nan; rel[41:, 2] = 1.; r = F.sides(np.stack([one, all_]), rel); w = slice(40, 60); lose = rel[w, 0] < 0
        self.assertAlmostEqual(r[F.LOSE][59, 0], one[w, 0][lose].sum() / all_[w, 0][lose].sum()); self.assertAlmostEqual(r[F.WIN][59, 0], one[w, 0][~lose].sum() / all_[w, 0][~lose].sum()); self.assertTrue(np.isnan(r[F.WIN][36:45, 1]).all()); self.assertTrue(np.isnan(r[F.LOSE][59, 2])); self.assertAlmostEqual(r[F.WIN][59, 2], one[w, 2][rel[w, 2] > 0].sum() / all_[w, 2][rel[w, 2] > 0].sum())

    def test_relative_and_rest(self):
        """全部成分股的相對回報平均是 0；沽空比例只跟當日升跌走的時候，扣除之後甚麼都不剩。"""
        b, R = self.b, self.b.R.to_numpy(float); q = F.relative(R, b.full); d = 500; self.assertAlmostEqual(np.nanmean(q[d][b.full[d]]), 0, places=6); rank = H.place(R, b.full & np.isfinite(R)); S = np.stack([np.where(np.isfinite(rank), rank, np.nan), np.ones(R.shape)]); x = F.rest(S, R, b.full); self.assertLess(np.nanmax(np.abs(x[400:])), 1e-9)
        y = F.rest(self.S, R, b.full); part = F.rest(self.S[:, :600], R[:600], b.full[:600]); np.testing.assert_allclose(y[:600], part, atol=1e-9)

    def test_twenty_items_never_look_ahead(self):
        full = F.items(self.b, self.S, H.ratio(self.S), self.times); b = D.prepare(cut(world(760, 240, 21), 620)); part = F.items(b, self.S[:, :620], H.ratio(self.S[:, :620]), self.times[:620]); self.assertEqual(len(full), 20)
        for n in full:
            np.testing.assert_allclose(np.asarray(full[n], float)[:620], np.asarray(part[n], float), rtol=1e-6, atol=1e-9, err_msg=n)
        d, j = 600, int(np.flatnonzero(self.b.full[600])[0]); one, rel = F.daily(self.S), F.relative(self.b.R.to_numpy(float), self.b.full); w = slice(d - 19, d + 1); self.assertAlmostEqual(full["沽空比例與當日升跌的相關"][d, j], np.corrcoef(one[w, j], rel[w, j])[0, 1], places=6)

    def test_line_by_hand(self):
        rng = np.random.default_rng(2); X = rng.random((500, 4)); X[3, 1] = np.nan; y = rng.normal(0, 1, 500); w = F.line(X, y); A = np.nan_to_num(X - .5); more = np.vstack([A, np.sqrt(5.) * np.eye(4)]); np.testing.assert_allclose(w, np.linalg.lstsq(more, np.append(y, np.zeros(4)), rcond=None)[0], atol=1e-9)

    def test_training_only_uses_known_answers_and_learns(self):
        """答案放入人造規律（跌日沽空比例愈低愈好）：兩種模型都學得到。改動預測年份之後的答案，預測不變。"""
        old = M.YEARS, M.ROUNDS, dict(M.PARAMS); M.ROUNDS = 40; M.PARAMS.update(min_data_in_leaf=50)
        try:
            rows = F.Rows(self.b, self.S, self.times); j = rows.names.index("跌日沽空比例"); y = np.where(np.isfinite(rows.X[:, j]), .5 - rows.X[:, j], 0) + np.random.default_rng(0).normal(0, .05, len(rows.t)); rows.y = {h: y.astype(np.float32) for h in F.FAR}; years = [int(rows.year[-1])]
            for h in F.FAR:
                k = rows.rows(M.training_days(rows, years[0], h, 1)); first = int(np.searchsorted(rows.year, years[0])); self.assertLess(rows.t[k].max() + 1 + h, first)
            with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as c:
                F.train(rows, a, 1, years); z = rows.year[rows.t] == years[0]; rows.y = {h: np.where(z, 9., v).astype(np.float32) for h, v in rows.y.items()}; F.train(rows, c, 1, years)
                for n in ("tree_20_1", "line_60_1"):
                    x, w = np.load(f"{a}/{n}.npy"), np.load(f"{c}/{n}.npy"); np.testing.assert_array_equal(x, w); self.assertTrue(np.isnan(x[~z]).all()); self.assertGreater(np.corrcoef(x[z], y[z])[0, 1], .8)
                g = rows.grid(x); d = int(rows.t[z][0]); m = rows.t == d; self.assertEqual(int(np.nanargmin(g[d])), int(rows.i[m][np.argmax(x[m])])); self.assertTrue(np.isnan(g[~rows.base]).all())
        finally:
            M.YEARS, M.ROUNDS = old[:2]; M.PARAMS.update(old[2])

    def test_missing_turnover_is_left_out(self):
        """之後除牌的公司早年沒有成交額：不參與訓練、不排名次，其他公司的資料不會因此改變日子或次序。"""
        from copy import copy
        b = copy(self.b); b.DV = b.DV.copy(); b.DV[300:400, 7] = np.nan; one, two = F.Rows(self.b, self.S, self.times), F.Rows(b, self.S, self.times); self.assertFalse(two.base[300:400, 7].any()); k = one.base.copy(); k[300:400, 7] = False; np.testing.assert_array_equal(k, two.base); self.assertFalse(((two.t >= 300) & (two.t < 400) & (two.i == 7)).any())

    def test_others_by_hand(self):
        s = np.arange(12.)[None] ** 2; can = np.ones((1, 12), bool); can[0, 3] = False; kind = np.array([0] * 6 + [1] * 2 + [2] * 4); r = F.others(s, can, kind); m = [0, 1, 2, 4, 5]; self.assertAlmostEqual(r[0, 1], np.mean([s[0, q] for q in m if q != 1])); self.assertTrue(np.isnan(r[0, [3, 6, 7, 8, 9, 10, 11]]).all())
        np.testing.assert_allclose(F.others(s, can, kind, few=4)[0, 8], s[0, 9:].mean())

    def test_rules_match_the_registration(self):
        f = lambda t, w=.5, n=.01, w20=.5: {"持有 20 日": dict(fifth={F.OLD: dict(t=t[0]), F.NEW: dict(t=t[1])}, two={F.NEW: dict(net_win=w20, net=0)}), "持有 60 日": dict(two={F.NEW: dict(net_win=w, net=n)})}; now = f((9, 2.4)); a, b, c = F.SIDES; go = lambda x: F.sharper({F.NOW: now, a: x, b: f((1, 9)), c: f((0, 9))}, F.SIDES); good = f((3, 2.5), .51, .011); self.assertEqual(go(good)["chosen"], a); self.assertIn("有改善", go(good)["result"])
        for bad in (f((3, 2.49), .51, .011), f((3, 2.6), .5, .011), f((3, 2.6), .51, .01), f((3, 2.6), .51, .011, .49)):
            self.assertIn("保留", go(bad)["result"])
        best = list(F.MODELS)[0]; make = lambda x, w, n: {F.NOW: now, best: x, "一籃": {F.NOW: {F.NEW: dict(net_win=.8, net=.02)}, best: {F.NEW: dict(net_win=w, net=n)}}}; self.assertIn("有改善", F.smarter(make(good, .81, .021), best)["result"])
        for bad in (make(good, .8, .021), make(good, .81, .02), make(f((3, 2.4), .51, .011), .9, .9), make(f((3, 2.6), .51, .01), .9, .9)):
            self.assertIn("保留", F.smarter(bad, best)["result"])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Stop(base.Goal):
    """第六十八、六十九輪。"""
    test_one_basket_is_the_registered_method = test_stop_fading_goal_and_teams_by_hand = test_account_and_yearly_table = test_rules_match_the_registration = None

    def test_once_is_the_registered_basket(self):
        """只投入一次的時候，與第六十五輪相同。"""
        pn, p = self.panel(), self.pool()
        for start in (300, 331):
            for share in (.75, 1.):
                v, used, log = X.steps(pn, p.short, p.can, start, (share,)); w, old = G.crew(pn, p.short, p.can, start, .03, side=X.SIDE); np.testing.assert_allclose(v, K.part(w, old, start, share), rtol=1e-5); self.assertEqual([x[:2] for x in log], [x[:2] for x in old]); np.testing.assert_allclose([x[2] for x in log], [share * x[2] for x in old], atol=1e-5); self.assertLess(used.max(), share + .05)

    def test_adding_by_hand(self):
        """跌 3% 之後再投入：下一個開市買，之後合計升 3% 就賣。"""
        pn, s, can = self.flat(); a = pn.AC[:, 0].copy(); a[12:15] = 96.; a[15:] = 101.; pn.AC = np.repeat(a[:, None], 30, 1); pn.AO = pn.AC.copy(); pn.AO[13] = 95.; pn.AO[16] = 102.; v, used, log = X.steps(pn, s, can, 10, (.5, .5), (-.03,)); f = 1 - X.SIDE; unit = .5 * f / 100 + .5 * f / 95
        self.assertAlmostEqual(v[2], .5 + .5 * f * .96); self.assertAlmostEqual(v[3], unit * 96); self.assertAlmostEqual(v[5], unit * 101); self.assertEqual(log[0][:2], (10, 16)); self.assertAlmostEqual(log[0][2], unit * 102 * f - 1); self.assertAlmostEqual(log[0][3], 1.); self.assertAlmostEqual(used[3], 1.); self.assertAlmostEqual(used[1], .5 * f / (.5 + .5 * f)); self.assertAlmostEqual(v[6], (1 + log[0][2]) * (.5 + .5 * f * 101 / 102)); self.assertEqual(log[1][:2], (16, 76)); self.assertAlmostEqual(log[1][3], .5)
        v, _, log = X.steps(pn, s, can, 10, (.4, .3, .3), (-.03, -.06)); self.assertAlmostEqual(log[0][3], .7); v, _, log = X.steps(pn, s, can, 10, (.5, .5), (.015,)); self.assertEqual(log[0][:2], (10, 70)); self.assertAlmostEqual(log[0][3], .5)
        pn.AC[:] = 100.; pn.AC[20:] = 102.; pn.AC[30:] = 104.6; pn.AO = pn.AC.copy(); v, _, log = X.steps(pn, s, can, 10, (.5, .5), (.015,)); unit = .5 * f / 100 + .5 * f / 102; self.assertEqual(log[0][:2], (10, 31)); self.assertAlmostEqual(log[0][2], unit * 104.6 * f - 1); self.assertAlmostEqual(log[0][3], 1.)

    def test_ahead_by_hand(self):
        v = np.array([1., .9, 1.2, 1.1, .8, 1.3]); m = np.array([1., 1., 1.1, 1.1, 1., 1.]); a, low, gap = X.ahead(v, m, 2); np.testing.assert_allclose(a, [.2, 1.1 / .9 - 1, .8 / 1.2 - 1, 1.3 / 1.1 - 1]); np.testing.assert_allclose(low, [-.1, 0, .8 / 1.2 - 1, .8 / 1.1 - 1]); np.testing.assert_allclose(gap, a - np.array([.1, .1, 1 / 1.1 - 1, 1 / 1.1 - 1]))

    def test_after_uses_the_same_days(self):
        """每條曲線與大市的日子對齊；大市自己與自己相差是 0。"""
        pn, p = self.panel(), self.pool(); c = X.lines(pn, p.short, p.can, pn.days[300], X.LADDERS["每 6 日買 1 隻，共 10 隻，持有 60 日"], 3); self.assertEqual([a for a, _ in c], [300 + j + 53 for j in range(3)]); self.assertTrue(all(len(v) == pn.T - a for a, v in c)); c = X.lines(pn, p.short, p.can, pn.days[300], X.BASKETS["10 隻一籃，升 3% 就賣，最多 60 日"], 2); np.testing.assert_allclose(c[1][1], G.crew(pn, p.short, p.can, 301, .03, side=X.SIDE)[0]); m = pn.AC[:, pn.spy].astype(float); self.assertAlmostEqual(np.abs(X.ahead(m[300:], m[300:], 20)[2]).max(), 0)

    def test_adding_rules_match_the_registration(self):
        f = lambda r, w=.8, g=.9: dict(ratio=r, net_win=w, good_year=g); a, b, c = X.DOWN; old = {X.ONCE: f(9), a: f(.5), b: f(.6), c: f(.4)}; d = lambda x: {X.ONCE: dict(drawdown=-.3), b: dict(drawdown=x)}; go = lambda x, p=-.3099, q=-.3099: X.cheaper(old, {X.ONCE: f(.4), b: x}, [d(p), d(q)]); good = f(.41, .81, .8901); self.assertEqual(go(good)["chosen"], b); self.assertIn("有改善", go(good)["result"])
        for bad in (go(f(.4, .81)), go(f(.41, .8)), go(f(.41, .81, .8899)), go(good, -.3101), go(good, -.3, -.3101)):
            self.assertIn("保留", bad["result"])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Second(base.Sample):
    """第七十二輪。"""
    def test_lowest_daily_and_split_by_hand(self):
        s = np.array([[3., 1, 2, 5], [1, np.nan, 2, 3], [1, 2, np.nan, np.nan]]); can = np.ones((3, 4), bool); can[0, 1] = False; np.testing.assert_array_equal(Z.lowest(s, can, 2), [[True, False, True, False], [True, False, True, False], [True, True, False, False]]); self.assertFalse(Z.lowest(s, can, 3)[2].any())
        y = np.array([[.1, 0, -.1, .3], [.2, .1, .1, np.nan], [np.nan] * 4]); w, a = Z.daily(y, np.array([[True, False, True, False], [True, False, False, True], [True] * 4])); np.testing.assert_allclose(w, [.5, 1, np.nan]); np.testing.assert_allclose(a, [0, .2, np.nan])

    def test_bar_uses_only_earlier_days(self):
        c = np.random.default_rng(0).random((60, 5)); two = np.zeros(c.shape, bool); two[:, :2] = True; r = Z.bar(c, two, 20); self.assertTrue(np.isnan(r[:10]).all()); self.assertAlmostEqual(r[30], np.median(c[10:30, :2])); c[30:] = 9; self.assertAlmostEqual(Z.bar(c, two, 20)[30], r[30])

    def test_learning_never_sees_the_future(self):
        """答案由一項資料決定：學得到。改動預測年份及之後的答案，估計不變。"""
        old = M.ROUNDS, dict(M.PARAMS), M.YEARS; M.ROUNDS = 40; M.PARAMS.update(min_data_in_leaf=50)
        try:
            q = np.random.default_rng(0); year = np.repeat(np.arange(2010, 2014), 250); t = np.repeat(np.arange(1000), 20); X = q.random((len(t), 4)).astype(np.float32); y = np.where(X[:, 2] > .5, .05, -.05) + q.normal(0, .02, len(t)); a = Z.learn(X, t, y, year, 20, 1, [2013]); z = year[t] == 2013; self.assertTrue(np.isnan(a[~z]).all()); self.assertGreater(np.corrcoef(a[z], X[z, 2] > .5)[0, 1], .9); y2 = y.copy(); y2[t >= 750 - 21] = -y2[t >= 750 - 21]; np.testing.assert_array_equal(a[z], Z.learn(X, t, y2, year, 20, 1, [2013])[z])
        finally:
            M.ROUNDS, M.YEARS = old[0], old[2]; M.PARAMS.update(old[1])

    def test_outcome_matches_the_registered_ways(self):
        p = self.pool(); can = p.group(20, p.can).can; y = Z.outcome(p.b, can, 20); t, i = np.nonzero(can); np.testing.assert_allclose(y[t, i], base.E.touch(p.b, t, i, .04, 20)[0] - .001); self.assertTrue(np.isnan(y[~can]).all()); y = Z.outcome(p.b, can, 60); d, j = t[5], i[5]; np.testing.assert_allclose(y[d, j], D.forward(p.b, 60).astype(float)[d, j] - .001)

    def test_rules_match_the_registration(self):
        a, b = Z.WAYS; f = lambda w, n=.01: {F.EARLY: dict(net_win=w[0], net=0), F.NEW: dict(net_win=w[1], net=n)}; g = lambda t: {F.NEW: dict(t=t)}; make = lambda x, t=2.5: {a: {Z.NOW: f((.5, .5)), "挑選": x, "過濾": f((.52, .9)), "差距": g(t)}, b: {Z.NOW: f((.6, .6)), "挑選": f((.61, .9)), "過濾": f((.6, .9)), "差距": g(9)}}; good = f((.53, .51), .011); r = Z.judge(make(good)); self.assertEqual(r["chosen"], f"{a}；挑選"); self.assertIn("有改善", r["result"])
        for bad in (make(good, 2.49), make(f((.53, .5), .011)), make(f((.53, .51), .01))):
            self.assertIn("保留", Z.judge(bad)["result"])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Merge(unittest.TestCase):
    """第七十三輪。"""
    def test_blend_by_hand(self):
        can = np.array([[True, True, True, False]]); a, b, c, d = (np.array([x], float) for x in ([.1, .2, .3, 0], [3, 2, 1, 0], [5, 6, 4, 0], [1, 2, 3, 0])); ok, r = Y.blend({"沽空比例": a, "沽空 AI": b, "看圖 AI": c, "AI 穩守版": d}, can); one, two, three = r; np.testing.assert_array_equal(ok, can); np.testing.assert_allclose(r[one][0, :3], [2 / 3, 2 / 3, 2 / 3]); np.testing.assert_allclose(r[two][0, :3], [(1 / 3 + 2 / 3) / 2, (2 / 3 + 1) / 2, (1 + 1 / 3) / 2]); np.testing.assert_allclose(r[three][0, :3], [(1 + 3 + 2 + 1) / 12, (2 + 2 + 3 + 2) / 12, (3 + 1 + 1 + 3) / 12]); self.assertTrue(np.isnan(r[one][0, 3]))
        c[0, 1] = np.nan; ok, r = Y.blend({"沽空比例": a, "沽空 AI": b, "看圖 AI": c, "AI 穩守版": d}, can); self.assertEqual(ok.sum(), 2); np.testing.assert_allclose(r[one][0, [0, 2]], [.75, .75])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Contest(unittest.TestCase):
    def test_compare_by_hand(self):
        T, n = 30, 40; d = pd.bdate_range("2025-01-01", periods=T).strftime("%Y-%m-%d").to_numpy(str); A = np.ones((T, n)); A[20:] = 1 + np.arange(n) / 100; b = SimpleNamespace(days=d, names=np.array([f"S{j}" for j in range(n - 1)] + ["SPY"]), AC=A, member=np.ones((T, n), bool), spy=n - 1); b.member[:, -1] = False; r = P.compare(b, dict(first=d[10], last=d[25], paper=20., same=["S1", "S3"], returns=(10., 40., 1.5)), times=200)
        x = r["由首日收市起"]; self.assertAlmostEqual(x["index"], .39); self.assertEqual((x["beat_index"], r["beat_paper"], x["beat_same"], r["models"]), (1, 1, 2, 3)); self.assertAlmostEqual(x["same"], .02); self.assertAlmostEqual(x["members"], np.arange(39).mean() / 100); self.assertAlmostEqual(x["best_above"], 1.)
        self.assertEqual([len(c["returns"]) for c in P.CONTESTS.values()], [13, 21, 6]); self.assertEqual(len(P.FIFTEEN), 15)


if __name__ == "__main__":
    unittest.main()
