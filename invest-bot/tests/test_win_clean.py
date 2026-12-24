"""第九十三至九十七輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import gzip, os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
import test_win_luck as luck
if base.D is not None:
    import numpy as np, pandas as pd
    import win_clean as W, win_luck as L, win_ruler as U, win_short as H


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Clean(base.Sample):
    market = luck.Luck.market

    def test_one_file_two_facilities(self):
        """兩種格式的檔案都分得開兩個設施；第三個設施不計；兩個設施加起來，就是合併計法。"""
        rows = [f"20130515|S{k:04d}|1|0|10|Q" for k in range(1100)] + ["20130515|AAPL|100|3|400|Q", "20130515|AAPL|30|0|50|N", "20130515|AAPL|7|0|9|D", "20130515|MSFT|5|0|20|N", "1105"]
        with tempfile.TemporaryDirectory() as d:
            gzip.open(f"{d}/a.gz", "wt").write("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\r\n" + "\r\n".join(rows)); r = W.split_day((f"{d}/a.gz", "2013-05-15", ["AAPL", "MSFT", "ZZZZ"])); both = W.S._short_day((f"{d}/a.gz", "2013-05-15", ["AAPL", "MSFT", "ZZZZ"]))
            gzip.open(f"{d}/b.gz", "wt").write("Date|Symbol|ShortVolume|TotalVolume|Market\r\n" + "\r\n".join(["20090803|AAPL|100|400|Q"] + [f"20090803|S{k:04d}|1|10|N" for k in range(1100)])); old = W.split_day((f"{d}/b.gz", "2009-08-03", ["AAPL"])); gzip.open(f"{d}/c.gz", "wt").write("\r\n".join(rows[-4:])); few = W.split_day((f"{d}/c.gz", "2013-05-15", ["AAPL"]))
        np.testing.assert_array_equal(r[:, :, 0], [[100, 400], [30, 50]]); self.assertTrue(np.isnan(r[0, :, 1]).all()); np.testing.assert_array_equal(r[1, :, 1], [5, 20]); self.assertTrue(np.isnan(r[:, :, 2]).all()); np.testing.assert_array_equal(both[:, 0], r[:, :, 0].sum(0) + [7, 9]); np.testing.assert_array_equal(old[0, :, 0], [100, 400]); self.assertTrue(np.isnan(few).all())

    def test_leftover_by_hand(self):
        rng = np.random.default_rng(2); can = rng.random((6, 80)) < .8; can[2] = False; can[2, :10] = True; X = [rng.random((6, 80)) for _ in range(2)]; y = X[0] + .3 * rng.random((6, 80)); kind = rng.integers(0, 4, 80); e, g = W.leftover(y, X, can), W.leftover(y, X, can, kind); self.assertTrue(np.isnan(e[2]).all()); self.assertTrue((np.isfinite(e) == (can & (can.sum(1) > W.NEED)[:, None])).all())
        for t in (0, 5):
            i = np.flatnonzero(can[t]); q = lambda v: pd.Series(v[t, i]).rank(pct=True).to_numpy(); A = np.c_[np.ones(len(i)), q(X[0]), q(X[1])]; np.testing.assert_allclose(e[t, i], q(y) - A @ np.linalg.solve(A.T @ A, A.T @ q(y))); [self.assertAlmostEqual(np.dot(e[t, i], q(x)), 0) for x in X]
            [self.assertAlmostEqual(g[t, i][kind[i] == k].mean(), 0) for k in range(4)]; np.testing.assert_allclose(g[t, i], e[t, i] - pd.Series(e[t, i]).groupby(kind[i]).transform("mean"))

    def test_beta(self):
        b = self.b; x = W.beta(b); R = b.R.to_numpy(float); t = len(R) - 5; i = int(np.flatnonzero(np.isfinite(R[t - 249:t + 1]).all(0))[3]); a, m = R[t - 249:t + 1, i], R[t - 249:t + 1, b.spy]; self.assertAlmostEqual(x[t, i], (np.mean(a * m) - a.mean() * m.mean()) / m.var(ddof=1), places=6)

    def test_long_run_measures(self):
        S = self.S.copy(); rng = np.random.default_rng(9); S[0] = rng.uniform(1, 9, S[0].shape); can = np.ones(S[0].shape, bool); ok, X = W.steady(S, can); t = 400; one = S[0] / S[1]; w = one[t - 59:t + 1]; np.testing.assert_allclose(X[W.MEDIAN][t], np.median(w, axis=0)); np.testing.assert_allclose(X[W.SURE][t], w.mean(0) + w.std(0, ddof=1) / np.sqrt(60)); q = [pd.Series(one[t - n + 1:t + 1].mean(0)).rank(pct=True) for n in (20, 60, 250)]; np.testing.assert_allclose(X[W.THREE][t], np.mean(q, axis=0))
        part = W.steady(S[:, :401], can[:401]); np.testing.assert_array_equal(part[0][t], ok[t]); [np.testing.assert_allclose(part[1][k][t], v[t]) for k, v in X.items()]

    def test_rounds_run_and_judge(self):
        p = self.pool(); A = np.stack([self.S, self.S[:, :, ::-1]]).astype(float)
        with self.spans():
            old = {base.X.OLD: base.X.TWO[base.X.OLD]}; v, s, l = W.venue(p, A), W.strip(p, np.arange(p.can.shape[1]) % 5), W.long(p)
        self.assertEqual(set(v[W.NASDAQ]["fifth"]), set(old)); self.assertIn(v["verdict"]["chosen"], W.VENUES); self.assertEqual(v["verdict"]["go_on"], v[v["verdict"]["chosen"]]["fifth"][W.OLD]["t"] > v[W.NOW]["fifth"][W.OLD]["t"]); self.assertAlmostEqual(sum(v["volume"].values()), 1, places=5)
        for r, names in ((s, W.STRIPS), (l, W.LONGS)):
            self.assertIn(r["verdict"]["chosen"], names); self.assertEqual(len({r[n]["two"][W.NEW]["days"] for n in (W.NOW, *names)}), 1); self.assertEqual(len({r[n]["fifth"][W.NEW]["days"] for n in (W.NOW, *names)}), 1)

    def test_standard(self):
        x = lambda t, w, n: dict(fifth={W.OLD: dict(t=t), W.NEW: dict(t=t)}, two={W.NEW: dict(net_win=w, net=n)}); r = {W.NOW: x(2., .6, .03), W.THREE: x(2.6, .61, .031), W.MEDIAN: x(1., .7, .05), W.SURE: x(2.5, .5, .01)}; v = W.judge(r, W.LONGS); self.assertEqual(v["chosen"], W.THREE); self.assertTrue(all(v["checks"].values())); r[W.THREE]["two"][W.NEW]["net"] = .02; self.assertFalse(all(W.judge(r, W.LONGS)["checks"].values()))

    def test_sizes_same_as_round_92(self):
        """2 隻及 10 隻的設定與第九十二輪完全相同。"""
        self.assertEqual(U.mixes("2 隻"), U.mixes(U.PAIR)); self.assertEqual(U.mixes("10 隻"), U.mixes(U.TEN)); pn, s, can = self.market(); m = pn.AC[:, -1]; ok = np.ones(can.shape, bool)
        with mock.patch.object(U, "STARTS", (0, 5)):
            a, b = (U.every(pn, [(s, ok)], can, pn.days[70], n, index=m, tell=U.later)[n] for n in (U.TEN, "10 隻")); self.assertEqual(a, b); x = U.middle(U.every(pn, [(s, ok)], can, pn.days[70], "30 隻", index=m, tell=U.later)["30 隻"]); self.assertEqual(x["count"], 6)

    def test_arena(self):
        pn, s, can = self.market(T=420, n=60); pn.ok = np.ones(can.shape, bool); pn.days = np.array([f"d{k:04d}" for k in range(420)])
        with mock.patch.object(W, "PAPER", ("d0300", "d0302")):
            r = W.arena(pn, s, can, draws=50)
        self.assertEqual(r["開始日"], ["d0300", "d0301", "d0302"]); m = pn.AC[:, pn.spy]; self.assertAlmostEqual(r[W.B.MARKET]["gain"], np.mean([m[-1] / m[t - 1] - 1 for t in (300, 301, 302)])); self.assertEqual(r[W.RANDOM]["draws"], 150); v = L.path(pn, s, can, 246, L.PAIR, dict(k=10, hold=60))[0]; self.assertEqual(len(v), 420 - 299); self.assertLessEqual(r[W.RANDOM]["95"], r[W.RANDOM]["best"])
        g = W.held(pn, 300, np.array([1, 2])); self.assertAlmostEqual(g[0], pn.AC[-1, 1] / pn.AO[300, 1] - 1); full = W.E.rotate(pn, W.E.strength(pn.AC, pn.ok), 300, None); self.assertGreaterEqual(r[W.ALL]["high"], full[-1] - 1 - 1e-12)


if __name__ == "__main__":
    unittest.main()
