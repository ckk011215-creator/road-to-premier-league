"""第八十一輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
from test_win_rate import cut, world
if base.D is not None:
    import numpy as np, pandas as pd
    import win_data as D, win_evolve as W, win_short as H


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Evolve(base.Sample):
    def grid(self, days=60, firms=80, kinds=6, seed=4, gone=.1):
        rng = np.random.default_rng(seed); ok = rng.random((days, firms)) > gone; x = {f"資料 {k}": rng.normal(size=(days, firms)) for k in range(kinds)}; y = rng.normal(0, .05, (days, firms)); return x, ok, y, W.Grid(x, ok, np.arange(days), y)

    def test_items_only_use_the_past(self):
        a, part = W.items(self.b, self.S), W.items(D.prepare(cut(world(760, 240, 21), 600)), self.S[:, :600]); self.assertEqual(len(a), 22)
        for n in a:
            np.testing.assert_allclose(a[n][:600], part[n], rtol=1e-5, atol=1e-6, err_msg=n)
        t, i = 500, 7; C = self.b.AC[:, i].astype(float); V = self.b.DV[:, i] / self.b.PX[:, i]; self.assertAlmostEqual(a["第 252 至 21 日前的回報"][t, i], C[t - 21] / C[t - 252] - 1); self.assertAlmostEqual(a["收市價相對 20 日最高位"][t, i], C[t] / C[t - 19:t + 1].max()); self.assertAlmostEqual(a["5 日相對 60 日成交量"][t, i], V[t - 4:t + 1].mean() / V[t - 59:t + 1].mean(), places=4); self.assertAlmostEqual(a["5 日減 60 日沽空比例"][t, i], self.S[0][t - 4:t + 1, i].sum() / 50 - self.S[0][t - 59:t + 1, i].sum() / 600)

    def test_grid_keeps_the_same_firms_and_ranks(self):
        x, ok, y, g = self.grid(); d = 13; n = ok[d].sum(); self.assertEqual(g.n[d], n); self.assertEqual(sorted(g.i[d, :n]), np.flatnonzero(ok[d]).tolist()); r = pd.Series(np.where(ok[d], x["資料 2"][d], np.nan)).rank(pct=True).to_numpy() - .5; np.testing.assert_allclose(g.X[2, d, :n], r[g.i[d, :n]], atol=1e-6); self.assertTrue((g.X[2, d, n:] == 0).all())
        x["資料 1"][d, g.i[d, 0]] = np.nan; h = W.Grid(x, ok, np.arange(60), y); self.assertEqual(h.X[1, d, 0], 0); r = pd.Series(np.where(ok[d], x["資料 1"][d], np.nan)).rank(pct=True).to_numpy() - .5; np.testing.assert_allclose(h.X[1, d, 1:n], r[h.i[d, 1:n]], atol=1e-6)

    def test_score_matches_the_existing_program(self):
        """分數最高五分之一的額外回報，與現有程式（Group.gap）相同。"""
        p = self.pool(); can = p.can & (p.b.DV > 0); x = W.items(p.b, p.S); y = p.y[20]; days = np.arange(320, 700, 5); g = W.Grid(x, can & np.isfinite(y), days, y); k = list(x).index("20 日沽空比例"); old = H.Group(p.b.days, can, y, p.short, p.vol, p.moves, 20).gap(); np.testing.assert_allclose(g.gap(W.value(("相反", k), g)), old[days], atol=1e-6); self.assertAlmostEqual(W.mark(("相反", k), g), H.apart(old[days], 4), places=4)

    def test_formulas_by_hand(self):
        x, ok, y, g = self.grid(); a, b, c = g.X[0], g.X[1], g.X[2]; f = ("如果", ("加", 0, ("乘", 1, 2)), ("較大", 1, ("相反", 2)), ("乘", ("絕對值", 0), 2)); d = a + b * c
        for t in range(3):
            n = g.n[t]; up = pd.Series(d[t, :n]).rank(pct=True).to_numpy() > .5; np.testing.assert_allclose(W.value(f, g)[t, :n], np.where(up, np.maximum(b, -c)[t, :n], (np.abs(a) * c)[t, :n]), atol=1e-6)
        np.testing.assert_allclose(W.value(("名次", ("加", 0, ("乘", 1, 2))), g)[5, :g.n[5]], pd.Series(d[5, :g.n[5]]).rank(pct=True) - .5, atol=1e-5); self.assertEqual(W.parts(f), 14); self.assertEqual(len(W.spots(f)), 14); self.assertEqual(W.at(f, (3, 1)), ("絕對值", 0)); self.assertEqual(W.put(f, (3, 1), 4)[3], ("乘", 4, 2)); self.assertIn("如果 （［甲］ ＋ （［乙］ × ［丙］）） 高於中間", W.text(f, "甲乙丙")); self.assertEqual(W.tree([ "加", 1, ["名次", 2]]), ("加", 1, ("名次", 2)))

    def test_changes_always_make_legal_formulas(self):
        rng = np.random.default_rng(1); _, _, _, g = self.grid(20, 40)
        for _ in range(300):
            a, b = (W.plant(rng, int(rng.integers(2, 5)), 6, rng.random() < .5) for _ in range(2)); before = repr(a)
            for _, w in W.WAYS:
                f = w(rng, a, b, 6); self.assertTrue(all((isinstance(q, int) and 0 <= q < 6) or len(q) == 1 + W.KINDS[q[0]] for q in (W.at(f, s) for s in W.spots(f))))
            self.assertLessEqual(W.parts(W.shrink(rng, a, None, 6)), W.parts(a)); self.assertEqual(repr(a), before); self.assertTrue(np.isfinite(W.value(a, g)).all())

    def test_windows_do_not_overlap(self):
        days = pd.bdate_range("2009-01-01", "2026-12-21").strftime("%Y-%m-%d").to_numpy(str); s = {k: W.sample(days, *z) for k, z in W.SPANS.items()}
        for k, z in W.SPANS.items():
            self.assertGreaterEqual(days[s[k][0]], z[0]); self.assertTrue((np.diff(s[k]) == 5).all()); self.assertLess(s[k][-1] + 21, np.searchsorted(days, z[1])); self.assertGreaterEqual(s[k][-1] + 26, np.searchsorted(days, z[1]))

    def test_mixing_keeps_each_day_but_breaks_the_link(self):
        x, ok, y, g = self.grid(); a = g.y.copy(); m = g.mean.copy(); g.mix(3); np.testing.assert_allclose(np.sort(a, 1), np.sort(g.y, 1)); np.testing.assert_allclose(m, g.mean); self.assertLess(abs(np.corrcoef(a[g.M], g.y[g.M])[0, 1]), .05); b = g.y.copy(); self.grid()[3].mix(3); np.testing.assert_array_equal(b, self.grid()[3].mix(3).y)

    def test_evolution_finds_a_planted_rule_and_nothing_in_noise(self):
        """回報跟隨「第 3 項減第 1 項」時要找得到，新日子一樣有效；沒有規律時，新日子的 t 值應該接近 0。"""
        x, ok, y, _ = self.grid(400, 60); r = lambda k: x[f"資料 {k}"]; good = y + .02 * (r(3) - r(1)); a, b = (W.Grid(x, ok, d, good) for d in (np.arange(200), np.arange(200, 400))); now, story, memo = W.evolve(a, 1, size=60, gens=6); self.assertEqual(len(now), 60); self.assertEqual(len({repr(f) for f in now}), 60); self.assertTrue(all(W.parts(f) <= 15 for f in now)); self.assertTrue((np.diff([s["best"] for s in story]) >= 0).all()); self.assertTrue({3, 1} & {q for q in map(lambda s: W.at(now[0], s), W.spots(now[0])) if isinstance(q, int)}); self.assertGreater(W.mark(now[0], b), 5)
        self.assertEqual([repr(f) for f in W.evolve(a, 1, size=60, gens=6)[0]], [repr(f) for f in now]); a, b = (W.Grid(x, ok, d, y) for d in (np.arange(200), np.arange(200, 400))); f = W.evolve(a, 2, size=60, gens=6)[0][0]; self.assertGreater(W.mark(f, a), 1); self.assertLess(abs(W.mark(f, b)), 2.5)

    def test_packing_changes_nothing(self):
        p = self.pool(); can = p.can & (p.b.DV > 0); x = W.items(p.b, p.S); spans = {W.GROW: ("2011-03-01", "2011-12-01"), W.CHOOSE: ("2011-12-01", "2012-04-01"), W.NEW: ("2012-04-01", "2012-11-01")}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(W, "world", lambda *_: (p, can, x)), mock.patch.object(W, "SPANS", spans):
            W.pack("", "", d); a, b = W.unpack(d), W.grids(p, can, x)[W.GROW]; self.assertEqual(a.names, b.names); f = ("如果", 3, ("加", 1, 20), ("名次", 5)); np.testing.assert_array_equal(a.gap(W.value(f, a)), b.gap(W.value(f, b))); np.testing.assert_array_equal(a.mix(W.mixer(101, W.GROW)).y, W.grids(p, can, x, 101)[W.GROW].y); self.assertEqual(len({W.mixer(s, k) for s in W.MIXED for k in spans}), 9)

    def test_different_formulas(self):
        _, _, _, g = self.grid(); q = W.different([0, ("加", 0, 0), ("名次", 0), 1, ("加", 0, ("乘", 1, ("乘", 1, 1))), ("相反", 0)], g); self.assertEqual(q, [0, 1, ("相反", 0)]); self.assertEqual(len(W.different(list(range(6)), g, top=2)), 2)

    def test_decision(self):
        two = lambda w, n: {f"持有 {h} 日": dict(two={W.NEW: dict(net_win=w, net=n)}) for h in (20, 60)}; r = {"真實": dict(best={W.NEW: 2.6}), "現有": {W.NEW: 2.}, "每次買 2 隻": {W.FOUND: two(.6, .02), W.NOW: two(.55, .01)}}; self.assertNotIn("保留", W.decide(r)["result"]); r["真實"]["best"][W.NEW] = 2.4; self.assertIn("保留", W.decide(r)["result"]); r["真實"]["best"][W.NEW] = 2.6; r["每次買 2 隻"][W.FOUND] = two(.6, .005); self.assertIn("保留", W.decide(r)["result"]); self.assertEqual(W.uses([("加", 0, 1), 1], ["甲", "乙", "丙"]), {"甲": .5, "乙": 1., "丙": 0.})


if __name__ == "__main__":
    unittest.main()
