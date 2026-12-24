"""第八十二輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。不需要 tabpfn，用簡單的直線模型代替。"""
import os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_evolve as V, win_flow as F, win_next as N, win_short as H, win_table as W


class Line:
    def fit(self, X, y):
        self.w = np.linalg.lstsq(np.c_[X, np.ones(len(X))], y, rcond=None)[0]; return self

    def predict(self, X):
        return np.c_[X, np.ones(len(X))] @ self.w


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Table(base.Sample):
    def test_half_years(self):
        days = pd.bdate_range("2012-01-02", "2014-03-31").strftime("%Y-%m-%d").to_numpy(str); h = W.halves(days); self.assertEqual([(days[a], days[b - 1]) for a, b in h], [("2013-01-01", "2013-06-28"), ("2013-07-01", "2013-12-31"), ("2014-01-01", "2014-03-31")]); self.assertTrue((np.diff(W.marks(days, h[0][0])) == 5).all()); self.assertEqual(W.marks(days, h[0][0])[0], h[0][0])

    def test_examples_are_finished_before_the_start(self):
        t = np.repeat(np.arange(2000), 5); y = np.zeros(len(t)); y[::7] = np.nan; k = W.examples(t, y, 1500, 1); self.assertEqual(len(np.unique(k)), 3000); self.assertGreaterEqual(t[k].min(), 1500 - 1260); self.assertLess(t[k].max() + 21, 1500); self.assertTrue(np.isfinite(y[k]).all()); self.assertFalse(np.array_equal(k, W.examples(t, y, 1500, 2))); self.assertEqual(len(W.examples(t, y, 100, 1)), np.isfinite(y[(t + 21 < 100)]).sum())

    def test_scores_carry_forward_only(self):
        g = np.full((12, 2), np.nan); g[2], g[7] = [1, 2], [3, np.nan]; r = W.carry(g, np.arange(12), np.array([2, 7])); self.assertTrue(np.isnan(r[:2]).all()); np.testing.assert_array_equal(r[2:7], np.tile([1, 2], (5, 1))); np.testing.assert_array_equal(r[7:, 0], [3] * 5); self.assertTrue(np.isnan(r[7:, 1]).all())

    def test_whole_flow_with_a_simple_model(self):
        """用直線模型走一次：評分只在評分日出現，沒有用到之後的資料，而且比較的程式可以執行。"""
        p = self.pool(); can = p.can & (p.b.DV > 0); x = V.items(p.b, p.S); later = {"甲段": ("2012-01-01", "2012-08-01"), "乙段": ("2012-08-01", "2013-01-01")}; half = lambda days: [(500, 600), (600, len(days))]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(V, "world", lambda *_: (p, can, x)), mock.patch.object(W, "halves", half), mock.patch.object(F, "LATER", later):
            W.pack("", "", d); z = dict(np.load(f"{d}/table.npz")); self.assertEqual(z["X"].shape, (can.sum(), 22)); self.assertLessEqual(np.abs(z["X"]).max(), .5); k = np.flatnonzero((z["t"] == 550))[3]; j = list(z["names"]).index("20 日沽空比例"); self.assertAlmostEqual(z["X"][k, j], H.place(p.short, can)[550, z["i"][k]] - .5, places=5)
            r = {s: W.score(z, Line, s) for s in W.SEEDS}; [np.save(f"{d}/score_{s}.npy", v) for s, v in r.items()]; on = np.isin(z["t"], np.arange(500, 760, 5)); np.testing.assert_array_equal(np.isfinite(r[1]), on); later_y = dict(z, y=np.where(z["t"] + 21 >= 600, 9., z["y"]).astype(np.float32)); np.testing.assert_array_equal(W.score(later_y, Line, 1), r[1]); np.testing.assert_array_equal(W.score(z, Line, 1, keep=d), r[1]); np.testing.assert_array_equal(W.score(z, lambda: self.fail("已經有的部分不應再計"), 1, keep=d), r[1]); q = W.judge("", "", d)
        self.assertEqual(set(q["成績"]), {N.NOW, W.FOUND}); self.assertEqual(len(q["verdict"]["checks"]), 4)

    def test_decision(self):
        two = lambda w, n: {f"持有 {h} 日": dict(two={"乙": dict(net_win=w, net=n)}) for h in (20, 60)}; r = {"每 5 日一次的 t 值": {W.FOUND: {"甲": 2.1, "乙": 2.6}, N.NOW: {"甲": 1., "乙": 2.}}, "成績": {W.FOUND: two(.6, .02), N.NOW: two(.55, .01)}}; self.assertNotIn("保留", W.decide(r, "甲", "乙")["result"]); r["每 5 日一次的 t 值"][W.FOUND]["甲"] = 1.9; self.assertIn("保留", W.decide(r, "甲", "乙")["result"])


if __name__ == "__main__":
    unittest.main()
