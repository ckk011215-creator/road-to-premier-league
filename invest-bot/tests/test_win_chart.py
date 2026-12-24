"""第六十一輪「看圖 AI」的測試。沒有 PyTorch 就略過訓練部分。"""
import importlib.util, os, sys, unittest
from types import SimpleNamespace
import numpy as np, pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research"))
import win_chart as W


def market(T=420, n=40, seed=0, start="2001-01-01"):
    """隨機股價。"""
    g = np.random.default_rng(seed); C = 50 * np.exp(np.cumsum(g.normal(0, .02, (T, n)), 0)); O = C * np.exp(g.normal(0, .005, (T, n))); high, low = np.maximum(O, C) * (1 + g.uniform(0, .01, (T, n))), np.minimum(O, C) * (1 - g.uniform(0, .01, (T, n)))
    return SimpleNamespace(AO=O.astype(np.float32), AH=high.astype(np.float32), AL=low.astype(np.float32), AC=C.astype(np.float32), DV=(C * g.uniform(1e6, 5e6, (T, n))).astype(np.float32), full=np.ones((T, n), bool), trade=np.ones((T, n), bool), days=pd.bdate_range(start, periods=T).strftime("%Y-%m-%d").to_numpy(str))


class Picture(unittest.TestCase):
    def test_scale(self):
        """價格乘十倍、成交量乘三倍，圖一樣；數字在 0 至 1 之內。"""
        b = market(); x = W.Charts(b).take([100, 200], [3, 7])
        for k in ("AO", "AH", "AL", "AC"):
            setattr(b, k, getattr(b, k) * 10)
        b.DV = b.DV * 30; y = W.Charts(b).take([100, 200], [3, 7]); np.testing.assert_allclose(x, y, atol=2e-4); self.assertEqual(x.shape, (2, 6, 20)); self.assertAlmostEqual(float(x[:, 2].min()), 0); self.assertAlmostEqual(float(x[:, 1].max()), 1); self.assertAlmostEqual(float(x[:, 5].max()), 1)

    def test_right_cells(self):
        """取出來的正是那間公司、那 20 日。"""
        b = market(); x = W.Charts(b).take([150], [5])[0]; c, low, high = b.AC[131:151, 5], b.AL[131:151, 5].min(), b.AH[131:151, 5].max(); np.testing.assert_allclose(x[3], (c - low) / (high - low), atol=1e-5); m = pd.Series(b.AC[:, 5]).rolling(20).mean().to_numpy()[131:151]; np.testing.assert_allclose(x[4], (m - low) / (high - low), atol=1e-4)

    def test_no_future(self):
        """改動第 200 日之後的數據，第 200 日或之前的圖及可以選的公司都不變。"""
        a, b = market(), market()
        for k in ("AO", "AH", "AL", "AC", "DV"):
            getattr(b, k)[201:] *= 1.7
        b.AO[201:, :5] = np.nan; p, q = W.Charts(a), W.Charts(b); t = np.repeat([60, 120, 200], 40); i = np.tile(np.arange(40), 3); np.testing.assert_array_equal(p.take(t, i), q.take(t, i)); np.testing.assert_array_equal(p.can[:201], q.can[:201])

    def test_missing(self):
        """圖內有一日沒有真實開市價，就不用；20 日之後才再用。"""
        b = market(); b.AO[100, 2] = np.nan; can = W.Charts(b).can; self.assertTrue(can[99, 2]); self.assertFalse(can[100:120, 2].any()); self.assertTrue(can[120, 2]); self.assertFalse(can[:38].any()); self.assertTrue(can[38, 3])

    def test_draw(self):
        x = np.zeros((1, 6, 20), np.float32); x[0, 0], x[0, 1], x[0, 2], x[0, 3], x[0, 4] = .2, 1, 0, .8, 5; x[0, 5] = .5; x[0, 5, 7] = 1; g = W.draw(x)[0]; self.assertEqual(g.shape, (64, 60)); self.assertEqual(set(np.unique(g)), {0., 1.})
        self.assertEqual(np.flatnonzero(g[:51, 0]).tolist(), [40]); self.assertEqual(np.flatnonzero(g[:51, 2]).tolist(), [10]); self.assertEqual(g[:51, 1].sum(), 51); self.assertEqual(g[51].sum(), 0); self.assertEqual(g[52:, 1].sum(), 6); self.assertEqual(g[52:, 22].sum(), 12); self.assertEqual(g[52:, 0].sum(), 0); self.assertEqual(g[63, 1], 1)

    def test_average_line(self):
        x = np.zeros((1, 6, 20), np.float32); x[0, 1] = 1; x[0, 4] = .5; g = W.draw(x)[0]; self.assertTrue((g[25] == 1).all()); x[0, 4] = -.3; self.assertEqual(W.draw(x)[0][:51, 0].sum(), 1)       # 平均線在圖外就不畫


class Answer(unittest.TestCase):
    def test_better(self):
        b = market(); can = np.ones_like(b.full); y = W.better(b, can); r5 = b.AO[156] / b.AO[151] - 1; np.testing.assert_array_equal(y[150, :, 0], (r5 > np.median(r5)).astype(np.float32)); self.assertEqual(y.shape, (420, 40, 2)); self.assertTrue(np.isnan(y[-21:, :, 1]).all()); self.assertTrue(np.isnan(y[-6:, :, 0]).all()); self.assertAlmostEqual(float(np.nanmean(y)), .5, 2)

    def test_split(self):
        """訓練、驗證、預測之間都要留空，否則就偷看到答案。"""
        d = pd.bdate_range("1996-01-01", "2026-12-21").strftime("%Y-%m-%d").to_numpy(str)
        for year in (2009, 2018, 2026):
            for seed in W.SEEDS:
                a, v, z = W.split(d, year, 3, seed); self.assertGreaterEqual(v[0] - a[-1], W.APART); self.assertGreaterEqual(z[0] - v[-1], W.APART); self.assertEqual(d[z[0]][:4], str(year)); self.assertEqual(d[z[-1]][:4], str(year)); self.assertGreaterEqual(d[a[0]], f"{year - 8}-01-01"); self.assertLess(d[a[0]], f"{year - 8}-01-12")
        self.assertGreater(W.APART, max(W.ANSWERS) + 1); a, v, z = W.once(d, 5, 1); self.assertFalse(set(a) & set(v)); self.assertGreaterEqual(z[0] - max(a[-1], v[-1]), W.APART); self.assertGreaterEqual(d[z[0]], "2009-01-01"); self.assertAlmostEqual(len(v) / (len(a) + len(v)), .3, delta=.05)

    def test_miss(self):
        z, y = np.array([[0., 2.], [1., -1.]], np.float32), np.array([[1., 1.], [np.nan, 1.]], np.float32); e, right = W.miss(z, y); self.assertAlmostEqual(e, float(np.mean([np.log(2), np.log1p(np.exp(-2.)), np.log1p(np.exp(1.))])), 5); self.assertEqual(right, [0., .5])

    def test_verdict(self):
        x = lambda t, e=.001, win=.55, net=.004: {k: dict(extra=e, t=t, ten=dict(net_win=win, pool_win=.52, net=net, pool_net=.002)) for k in (W.OLD, W.NEW)}; r = {f"{k}，{h} 日": x(1.) for k in (W.NUMBERS, W.PICTURE) for h in W.ANSWERS} | {f"低沽空版，{h} 日": x(2., net=.003) for h in W.ANSWERS}; r["圖片版，5 日"] = x(2.6)
        v = W.verdict(r); self.assertEqual(v["chosen"], "圖片版，5 日"); self.assertIn("有改善", v["result"]); r["圖片版，5 日"][W.NEW]["t"] = 2.4; self.assertIn("保留", W.verdict(r)["result"])


@unittest.skipUnless(importlib.util.find_spec("torch"), "沒有 PyTorch")
class Learn(unittest.TestCase):
    def test_shapes(self):
        import torch
        c = W.Charts(market()); t, i = np.arange(100, 108), np.arange(8)
        for kind in (W.NUMBERS, W.PICTURE):
            z = W.network(kind)(W.feed(c, kind, t, i)); self.assertEqual(tuple(z.shape), (8, 2)); self.assertTrue(torch.isfinite(z).all())

    def test_learns(self):
        """人造規律：收市價在圖內的位置愈低，之後愈好。模型應該學得到；答案隨機時就學不到。"""
        b = market(700, 60); c = W.Charts(b); low = pd.DataFrame(b.AL).rolling(20).min().to_numpy(); high = pd.DataFrame(b.AH).rolling(20).max().to_numpy(); s = (b.AC - low) / (high - low); y = np.repeat((s < np.nanmedian(s, 1, keepdims=True))[..., None], 2, -1).astype(np.float32); net, log = W.fit(c, y, W.NUMBERS, np.arange(40, 520), np.arange(550, 600), 1, most=3); t, i = W.cells(c.can, np.arange(650, 690)); e, right = W.miss(W.guess(net, c, W.NUMBERS, t, i), y[t, i]); self.assertGreater(min(right), .85)
        g = np.random.default_rng(1); y = (g.random((700, 60, 2)) > .5).astype(np.float32); net, log = W.fit(c, y, W.NUMBERS, np.arange(40, 520), np.arange(550, 600), 1, most=3); e, right = W.miss(W.guess(net, c, W.NUMBERS, t, i), y[t, i]); self.assertLess(max(right), .56)

    def test_best_epoch(self):
        """傳回的是驗證誤差最低一刻的模型。"""
        b = market(500, 30); c = W.Charts(b); y = W.better(b, c.can); net, log = W.fit(c, y, W.NUMBERS, np.arange(40, 300), np.arange(330, 400), 2, most=4); u, j = W.cells(c.can, np.arange(330, 400)); self.assertAlmostEqual(W.miss(W.guess(net, c, W.NUMBERS, u, j), y[u, j])[0], min(x["check"] for x in log["log"]), 5); self.assertAlmostEqual(log["best"], min(x["check"] for x in log["log"]))


if __name__ == "__main__":
    unittest.main()
