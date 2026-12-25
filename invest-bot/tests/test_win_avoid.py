"""第一百一十九、一百二十三及一百二十四輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_avoid as A, win_data as D, win_map as M, win_papers as P, win_ranks as R, win_short as H


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Avoid(base.Sample):
    def data(self, module):
        with tempfile.TemporaryDirectory() as path, mock.patch.object(D, "load", lambda _: self.b):
            np.save(f"{path}/short.npy", self.S); return module.world("", path)

    def test_lists_by_hand(self):
        can = np.ones((1, 10), bool); can[0, 9] = False; short = np.array([[1, 2, 3, 4, 5, 6, 7, 8, np.nan, 99.]]); vol = np.array([[9, 8, 7, 6, 5, 4, 3, 2, 1, 99.]]); a, b, c, d = A.lists(can, short, vol).values()
        self.assertEqual([np.flatnonzero(x[0]).tolist() for x in (a, b, c, d)], [[6, 7], [0, 1], [0, 1, 6, 7], [0, 1, 2, 3, 4]])                                                                    # 8 間有沽空數據，名次 7/8、8/8 高於 0.8；沒有數據的不在甲名單

    def test_pick_and_daily_by_hand(self):
        rng = np.random.default_rng(1); y = rng.normal(0, .2, (3, 40)); score = rng.random((3, 40)); can = np.ones((3, 40), bool); can[1, 5:] = False; can[2, :20] = False; w, n, big = A.daily(y, can, score); best = np.argsort(score[0])[:10]
        self.assertAlmostEqual(w[0], (y[0, best] > .001).mean()); self.assertAlmostEqual(n[0], y[0, best].mean() - .001); self.assertAlmostEqual(big[0], (y[0, best] < -.199).mean()); self.assertTrue(np.isnan(n[1])); best = 20 + np.argsort(score[2, 20:])[:10]; self.assertAlmostEqual(n[2], y[2, best].mean() - .001)
        w, n, big = A.daily(y, can); self.assertAlmostEqual(w[0], (y[0] > .001).mean()); self.assertAlmostEqual(n[0], y[0].mean() - .001); self.assertTrue(np.isnan(w[1:]).all())                         # 少過 31 間就不計
        out = np.zeros((3, 40), bool); out[:, :8] = True; g = A.listed(y, can, out); self.assertAlmostEqual(g[0], (y[0, :8] > .001).mean() - (y[0] > .001).mean()); self.assertTrue(np.isnan(g[1:]).all())

    def test_whole_round(self):
        b, y, can, away = self.data(A); spans = {A.N.OLD: ("2011-02-01", "2011-10-01"), A.N.NEW: ("2011-10-01", "2013-01-01")}; ways = A.scores(b); r = {"成績": A.table(b.days, y, can, away, ways, spans), "名單上的公司": A.marks(b.days, y, can, away, "2011-02-01")}
        for s in spans:
            on = (b.days >= spans[s][0]) & (b.days < spans[s][1])
            for w in A.WAYS:
                self.assertEqual(list(r["成績"][s][w]), [A.NONE, *A.LISTS]); self.assertGreater(r["成績"][s][w][A.NONE]["days"], 100)
            x = r["成績"][s][A.ANY][A.LISTS[1]]; keep = can & ~away[A.LISTS[1]]; day = [((y[t][keep[t]] > .001).mean(), y[t][keep[t]].mean() - .001) for t in np.flatnonzero(on & (keep.sum(1) > A.LEAST))]; np.testing.assert_allclose([x["win"], x["net"]], np.mean(day, 0))
        share = {n: v["share"] for n, v in r["名單上的公司"].items()}; self.assertAlmostEqual(share[A.LISTS[0]], .2, delta=.02); self.assertAlmostEqual(share[A.LISTS[3]], .5, delta=.02); self.assertGreater(share[A.LISTS[2]], share[A.LISTS[0]]); self.assertEqual(list(A.decide(r)), list(A.LISTS))

    def test_scores_never_use_later_data(self):
        a = A.scores(self.b); b = SimpleNamespace(**vars(self.b)); cut = 500; b.AC, b.DV = b.AC.copy(), b.DV.copy(); b.AC[cut:] *= 1.7; b.DV[cut:] *= 9; b.C = pd.DataFrame(b.AC); c = A.scores(b)
        for k in a:
            np.testing.assert_array_equal(a[k][:cut], c[k][:cut]); self.assertFalse(np.allclose(a[k][cut:], c[k][cut:], equal_nan=True))
        C = self.b.AC; np.testing.assert_allclose(a["追升"][600], -(C[579] / C[348]), rtol=1e-5); np.testing.assert_allclose(a["撈底"][600], C[600] / C[580], rtol=1e-5)

    def test_decide(self):
        good = lambda **k: dict(win=.6, net=.02) | k; r = {"成績": {s: {w: {A.NONE: good()} | {n: good(win=.61) for n in A.LISTS} for w in A.WAYS} for s in A.N.TWO}, "名單上的公司": {n: dict(t=-2.6) for n in A.LISTS}}; self.assertEqual({v["result"] for v in A.decide(r).values()}, {"合格"}); a, b, c, d = A.LISTS
        r["成績"][A.N.OLD]["追升"][a]["win"] = .6; r["名單上的公司"][b]["t"] = -2.4
        for w in ("追升", "撈底"):
            r["成績"][A.N.NEW][w][c]["net"] = .0189; r["成績"][A.N.NEW][w][d]["net"] = .0191
        x = A.decide(r); self.assertEqual([x[n]["result"] for n in A.LISTS], ["合格", "不合格", "不合格", "合格"]); self.assertEqual([sum(not v for v in x[n]["checks"].values()) for n in A.LISTS], [0, 1, 1, 0])


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Papers(Avoid):
    def test_weights_by_hand(self):
        s = np.array([[3., 1, 2, np.nan, 0], [1, 2, 3, 4, 5]]); can = np.ones((2, 5), bool); can[0, 4] = False; size = np.array([[1., 3, 1, 9, 9], [1, np.nan, 1, 0, 4]]); np.testing.assert_allclose(P.weights(s, can, 2), [[0, .5, .5, 0, 0], [.5, .5, 0, 0, 0]]); np.testing.assert_allclose(P.weights(s, can, 2, size), [[0, .75, .25, 0, 0], [.5, 0, .5, 0, 0]]); np.testing.assert_allclose(P.weights(np.zeros((2, 5)), can, 5), [[.25, .25, .25, .25, 0], [.2] * 5])

    def test_run_by_hand(self):
        w = np.array([[.5, .5, 0], [.5, 0, .5]]); g = np.array([[.1, -.1, 0], [.2, 0, -.1]]); v, turn = P.run(w, g); np.testing.assert_allclose(v, [1, 1.05]); self.assertAlmostEqual(turn, (.05 + .45 + .5) / 2); v, _ = P.run(w, g, .01); np.testing.assert_allclose(v, [.99, .99 * .99 * 1.05 * .99])     # 第二次換股：0.55 減到 0.5、0.45 全部賣出、買入 0.5
        self.assertAlmostEqual(P.fall(np.array([.9, 1.2, .6])), -.5); self.assertAlmostEqual(P.fall(np.array([1.1, 1.2])), 0)

    def test_dates(self):
        d = np.array(pd.bdate_range("2024-08-28", "2024-12-10").strftime("%Y-%m-%d"), str); m = P.every_month(d, "2024-09-01", "2024-11-01"); self.assertEqual(d[m].tolist(), ["2024-09-02", "2024-10-01", "2024-11-01"]); self.assertEqual(d[P.every_month(d, "2024-08-01", "2030-01-01")].tolist(), ["2024-09-02", "2024-10-01", "2024-11-01", "2024-12-02"]); self.assertEqual(d[P.every_day(d, "2024-09-02", "2024-09-05")].tolist(), ["2024-09-02", "2024-09-03", "2024-09-04", "2024-09-05"])

    def test_first_fridays(self):
        d = np.array([x for x in pd.bdate_range("2026-01-02", "2026-06-10").strftime("%Y-%m-%d") if x != "2026-04-03"], str); a = P.after_friday(d, "2026-01-01", "2026-05-01"); self.assertEqual(d[a - 1].tolist(), ["2026-01-02", "2026-02-06", "2026-03-06", "2026-04-02", "2026-05-01"]); self.assertEqual(d[a].tolist()[2:4], ["2026-03-09", "2026-04-06"])
        b, O, can, size, score = self.data(P)
        with mock.patch.object(P, "MONTHS", ("2011-03-01", "2012-06-01")):
            r = P.friday(b, O, can, size, score); self.assertEqual(r["月數"], 15); self.assertLessEqual(r["固定名單公司數"], can.sum(1).max()); self.assertAlmostEqual(r["隨便買，固定名單"]["50"], r["固定名單"][P.EVEN]["each"], places=3)

    def test_table_matches_a_slow_check(self):
        b, O, can, size, score = self.data(P); at = P.every_month(b.days, "2011-03-01", "2012-06-01"); r = P.table(b, O, can, size, score, at, 35, False, score, (P.EVEN, P.ALL)); v, x = 1., score[P.YEAR]
        for a, z in zip(at[:-1], at[1:]):
            i = np.argsort(np.where(can[a - 1] & np.isfinite(x[a - 1]), x[a - 1], np.inf))[:35]; v *= np.mean(O[z, i] / O[a, i])
        self.assertAlmostEqual(r[P.YEAR]["未扣收費"]["total"], v - 1); self.assertGreater(r[P.YEAR]["未扣收費"]["total"], r[P.YEAR]["每邊 0.20%"]["total"]); self.assertLess(r[P.EVEN]["turn"], r[P.MONTH]["turn"]); self.assertTrue(all(q["drawdown"] < 0 for q in r.values())); self.assertAlmostEqual(r[P.INDEX]["total"], O[at[-1], b.spy] / O[at[0], b.spy] - 1)
        t = at[0] - 1; self.assertFalse((np.isfinite(score[P.CALM][t]) & can[t] & (H.place(D.roll(b.R, 60).std().to_numpy(), can)[t] > .5)).any())

    def test_random_controls(self):
        b, O, can, size, score = self.data(P); at = P.every_day(b.days, "2011-06-01", "2011-08-01"); g = P.moves(O, at); a = P.luck(can, size, g, at, 20, 400); w = P.weights(np.zeros(can[at[:-1] - 1].shape), can[at[:-1] - 1], can.shape[1]); self.assertEqual(len(a), 400); self.assertLess(abs(np.median(a) - (P.run(w, g)[0][-1] - 1)), 3 * a.std())
        still = P.luck(can, size, g, at, 20, 50, switch=0.); self.assertGreater(still.std(), 0); m = P.every_month(b.days, "2011-03-01", "2012-06-01"); g = P.moves(O, m); c = P.chance(can, g, m, 35, 2000); even = np.mean([g[n][can[t]].mean() for n, t in enumerate(m[:-1] - 1)]); self.assertAlmostEqual(c.mean(), even, places=3); x = P.spread(c, {"甲": 9., "乙": -9.}); self.assertEqual(x["below"], {"甲": 1., "乙": 0.}); self.assertLess(x["5"], x["95"])

    def test_scores_never_use_later_data(self):
        _, _, _, size, a = self.data(P); C = self.b.AC; np.testing.assert_allclose(a[P.MONTH][600], -(C[600] / C[579]), rtol=1e-5); np.testing.assert_allclose(a[P.YEAR][600], -(C[579] / C[348]), rtol=1e-5); np.testing.assert_allclose(size[600], self.b.DV[581:601].mean(0), rtol=1e-4)


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Ranks(unittest.TestCase):
    def test_rank_and_alike(self):
        x, y = np.random.default_rng(2).integers(0, 9, (2, 35)); np.testing.assert_allclose(R.rank(x), pd.Series(x).rank()); self.assertAlmostEqual(R.alike(x, y), pd.Series(x).corr(pd.Series(y), method="spearman")); self.assertAlmostEqual(R.alike(x, x * 2 + 1), 1)

    def test_parts_cover_every_rule_once(self):
        self.assertEqual(sorted(M.name(q) for n in range(R.PARTS) for q in M.RULES[n::R.PARTS]), sorted(M.name(q) for q in M.RULES))

    def test_judge(self):
        names = [M.name(q) for q in M.RULES]; make = lambda order: {n: dict(net_win=.5 + k / 100, yearly=float(v), drawdown=-.3 - k / 1000) for k, (n, v) in enumerate(zip(names, order))}; up, down = range(35), range(35, 0, -1); r = R.judge(make(up), make(up), make(down)); self.assertEqual(list(r["checks"].values()), [True, True]); self.assertEqual(r["picked"]["name"], names[-1]); self.assertEqual(list(r["picked"]["places"].values()), [1, 1, 35]); self.assertEqual(list(R.judge(make(up), make(up), make(up))["checks"].values()), [True, False])


if __name__ == "__main__":
    unittest.main()
