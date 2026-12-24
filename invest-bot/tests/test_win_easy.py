"""第七十四至七十七輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_again as A, win_easy as W, win_flow as F, win_goal as G, win_short as H, win_steady as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Easy(base.Sample):
    """第七十五至七十七輪。"""
    def test_lowest_five_days(self):
        rng = np.random.default_rng(3); one = rng.random((40, 3)); one[21:27, 1] = np.nan; one[21:26, 2] = np.nan; r = W.lowest(one); w = one[20:40]
        self.assertAlmostEqual(r[39, 0], np.sort(w[:, 0])[:5].mean()); self.assertTrue(np.isnan(r[39, 1])); self.assertAlmostEqual(r[39, 2], np.sort(w[np.isfinite(w[:, 2]), 2])[:5].mean()); self.assertTrue(np.isnan(r[18]).all()); np.testing.assert_allclose(W.lowest(one[:30])[29], r[29])

    def test_blend_needs_every_length(self):
        p = self.pool(); v = W.blend(p.S, p.b.full); d = 500; ranks = [H.place(H.ratio(p.S, n, int(np.ceil(.75 * n))), p.b.full)[d] for n in W.WINDOWS]; ok = np.logical_and.reduce([np.isfinite(x) for x in ranks]); self.assertTrue(ok.any()); np.testing.assert_allclose(v[d][ok], np.mean(ranks, 0)[ok]); self.assertTrue(np.isnan(v[d][~ok]).all())

    def test_strength_by_hand(self):
        T = 80; P = np.ones((T, 3)); P[-1] = [1.1, 1.2, 1.3]; P[T - 1 - 63] = [.5, 1., 1.3]; ok = np.ones((T, 3), bool); s = W.strength(P, ok); np.testing.assert_allclose(s[-1], [(1 / 3 + 1) / 2, (2 / 3 + 2 / 3) / 2, (1 + 1 / 3) / 2]); self.assertTrue(np.isnan(s[62]).all()); ok[-1, 2] = False; self.assertTrue(np.isnan(W.strength(P, ok)[-1, 2]))

    def test_rotate_by_hand(self):
        """每 2 日換一次：先買甲，再換乙。收費按買賣金額計。"""
        AC = np.array([[1, 1], [1, 1], [2, 1], [2, 1], [2, 3.]]); AO = np.array([[1, 1], [1, 1], [1.5, 1], [2, 2.], [2, 2.5]]); pn = SimpleNamespace(T=5, AC=AC, AO=AO, trade=np.ones((5, 2), bool)); s = np.array([[2, 1], [2, 1], [1, 2], [1, 2], [1, 2.]]); c = .01; v = W.rotate(pn, s, 1, k=1, step=2, side=c)
        a = 1 - c; self.assertAlmostEqual(v[0], a); self.assertAlmostEqual(v[1], 2 * a); w = 2 * a * (1 - 2 * c); self.assertAlmostEqual(v[2], w / 2); self.assertAlmostEqual(v[3], w / 2 * 3)
        v = W.rotate(pn, s, 1, k=None, step=2, side=0.); self.assertAlmostEqual(v[1], 1.5); self.assertAlmostEqual(v[3], .5 * 2 + .5 * 3)
        pn.trade[1, 0] = False; self.assertAlmostEqual(W.rotate(pn, s, 1, k=1, step=2, side=0.)[1], 1.)                                                   # 停牌的股票不買，改買下一隻

    def test_paint(self):
        v = np.r_[np.ones(200), np.full(100, 1.5)]; m = np.r_[np.ones(200), np.full(100, 1.1)]; r = W.paint(v, m); n = len(v) - W.LONG; hit = 100 / n if 100 < W.LONG else None; self.assertAlmostEqual(r["win_big"], hit); self.assertEqual(r["lose_big"], 0); self.assertEqual(r["drawdown"], 0); self.assertAlmostEqual(r["good_month"], 20 / 280)

    def test_checking_every_five_days(self):
        x = W.ladder_of(5, .03, 12); self.assertEqual(np.flatnonzero(x < 1).tolist(), [4, 9]); self.assertTrue((W.ladder_of(0) > 1).all()); self.assertTrue((W.ladder_of(1) == .03).all())
        T = 40; AC = np.ones((T, 12)); AC[6:] = 1.05; pn = SimpleNamespace(T=T, AC=AC, AO=AC.copy(), trade=np.ones(AC.shape, bool)); s, can = np.zeros(AC.shape), np.ones(AC.shape, bool)
        for step, sold in ((1, 7), (5, 7), (10, 12), (0, 22)):                                                                                       # 第 2 日買入，第 6 日收市升到 5%
            _, log = G.crew(pn, s, can, 2, goal=W.ladder_of(step, .03, 20), hold=20, side=0.); self.assertEqual(log[0][:2], (2, sold), step)

    def test_closing_sells_at_the_next_open_and_buys_again_at_once(self):
        """第 3 日開市買入，第 5 日收市升 5%，第 6 日開市以 1.03 賣出，同一個開市再買另一隻。"""
        T, n = 60, 3; AC = np.ones((T, n)); AO = np.ones((T, n)); AC[5:, 0] = 1.05; AO[6:, 0] = 1.03; pn = SimpleNamespace(T=T, AC=AC, AO=AO, AH=np.maximum(AC, AO), AL=np.minimum(AC, AO), PX=np.full((T, n), 50.), trade=np.ones((T, n), bool), last=np.full(n, T - 1)); s = np.tile(np.arange(n, dtype=float), (T, 1)); can = np.ones((T, n), bool)
        v, log = Y.ladder(pn, s, can, None, 3, k=1, hold=20, fee=(0., 0.), ways=W.closing(1)); self.assertEqual(log[0][:3], (3, 5, 0)); self.assertAlmostEqual(log[0][3], .03); self.assertEqual((log[1][0], log[1][2]), (6, 1)); self.assertAlmostEqual(v[5 - 3], v[0] * 1.03)
        _, log = Y.ladder(pn, s, can, None, 3, k=1, hold=20, fee=(0., 0.), ways=W.closing(5)); self.assertEqual(log[0][:2], (3, 7))                                  # 第 5 個持有日（第 7 日）收市才檢查


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Again(unittest.TestCase):
    """第七十四輪：獨立程式本身的測試。"""
    def market(self, T=400, n=24, seed=5):
        rng = np.random.default_rng(seed); days = pd.bdate_range("2017-06-01", periods=T); cols = [f"S{j:02d}" for j in range(n)] + ["SPY"]; frame = lambda x: pd.DataFrame(x, index=days, columns=cols); P = np.exp(np.cumsum(rng.normal(0, np.r_[np.linspace(.006, .03, n), .01], (T, n + 1)), 0)); total = rng.uniform(1e5, 2e5, (T, n + 1)); d = tempfile.mkdtemp()
        for name, x in dict(open=P * np.exp(rng.normal(0, .002, P.shape)), price=P, volume=np.full(P.shape, 1e6), real=np.ones(P.shape, bool), inside=np.ones(P.shape, bool), short=total * rng.uniform(.2, .6, P.shape), total=total).items():
            frame(x).to_pickle(f"{d}/{name}.pkl")
        return A.Market(d)

    def test_order_follows_the_written_rules(self):
        m = self.market(); t = 380; r = m.order(t); self.assertLessEqual(len(r), 12); self.assertTrue(r.is_monotonic_increasing); self.assertNotIn("SPY", r.index); a, b = m.short.iloc[t - 19:t + 1], m.total.iloc[t - 19:t + 1]; n = r.index[0]; self.assertAlmostEqual(r.iloc[0], a[n].sum() / b[n].sum()); other = m.bumpy.iloc[t].drop("SPY"); self.assertLessEqual(other[list(r.index)].max(), other.sort_values().iloc[11] + 1e-12)

    def test_trades_and_basket_by_hand(self):
        m = self.market(); x = A.trades(m, {330: ["S01", "S02"]}, hold=20); want = m.open["S01"].iloc[351] / m.open["S01"].iloc[331] - 1 - A.fee(2); self.assertAlmostEqual(x["net"].iloc[0], want); self.assertAlmostEqual(A.fee(2), 2 * (.35 / 102.112 + .0008))
        orders = {t: [f"S{j:02d}" for j in range(12)] for t in range(299, 400)}; r = A.basket(m, orders, 300, goal=9., hold=30, side=0.); names = orders[299][:10]; v = 1.
        for s in (300, 330, 360):
            v *= float((m.open[names].iloc[s + 30] / m.open[names].iloc[s]).mean())
        end = v * float((m.last[names].iloc[399] / m.open[names].iloc[390]).mean()); self.assertAlmostEqual(r["yearly"], end ** (252 / 100) - 1); self.assertEqual(r["baskets"], 3)

    def test_renamed_companies(self):
        table, unsure = A.renames(); self.assertEqual(A.names_on("META", "2022-06-08", table, unsure), ["FB"]); self.assertEqual(A.names_on("META", "2022-06-09", table, unsure), ["META"]); self.assertEqual(A.names_on("ELV", "2020-01-02", table, unsure), ["ANTM"]); self.assertIn("LIN", unsure); self.assertIn("LIN", A.names_on("LIN", "2018-01-02", table, unsure)); self.assertEqual(A.names_on("FOXA-201903", "2015-01-02", table, unsure), ["FOXA"])


if __name__ == "__main__":
    unittest.main()
