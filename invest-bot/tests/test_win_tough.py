"""第一百零九輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_map as M, win_tough as W


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Tough(unittest.TestCase):
    market = other.Luck.market

    def test_looking_every_few_days(self):
        """只在日子可以被 5 整除的收市後看；股價第 13 日收市賺夠，第 15 日收市才看到，第 16 日開市賣出。"""
        pn, _, _ = self.market(T=300, n=4); pn.trade[:] = True; pn.last[:] = 299; pn.AO[:] = pn.AC[:] = 10.; pn.AC[13:, 0] = 10.6; go = lambda *w, **k: M.leave(pn, 10, 0, *w, **k); self.assertEqual(go(.05, 60, 120), 14); self.assertEqual(go(.05, 60, 120, gap=5), 16); self.assertEqual(go(.05, 60, 120, gap=1), 14)
        pn.AC[14:, 0] = 9.; self.assertEqual(go(.05, 60, 120), 14); self.assertEqual(go(.05, 60, 120, gap=5), 131)          # 看的那日已經跌回；第 129 日收市滿 120 日，第 130 日收市才看到
        pn.AC[80:, 0] = 10.2; self.assertEqual(go(.05, 60, 120, gap=5), 81); pn.last[0] = 50; self.assertEqual(go(.05, 60, 120, gap=5), 134)             # 除牌由 plan 處理

    def test_rare_looks_never_use_later_prices(self):
        pn, s, can = self.market(T=700, n=40); deals = [x for x in M.plan(pn, s, can, 70, *W.PICK, gap=5) if x[1] < pn.T]; self.assertGreater(len(deals), 20)
        for t, e, _, i, gone in deals:
            a = M.leave(pn, t, i, *W.PICK, gap=5); self.assertTrue(gone or a == e or not pn.trade[a:e, i].any())                                 # 停牌的話，等到可以買賣的一日
            if not gone:
                self.assertEqual((a - 1) % 5, 0); old = pn.AC[:, i].copy(); pn.AC[a:, i] *= 5.; self.assertEqual(M.leave(pn, t, i, *W.PICK, gap=5), a); pn.AC[:, i] = old

    def test_cost(self):
        """0.05% 的一組與第一百零五輪相同；收費愈高，每年回報愈低。"""
        pn, s, can = self.market(T=1300, n=60); fake = lambda *_: (pn, can, pn.days[70], pn.AC[:, 0], [(s, True)], None)
        with mock.patch.object(W, "load", fake), mock.patch.object(W.U, "STARTS", W.U.STARTS[::4]):
            r, z, w = W.cost("", "", "new"), W.shape("", "", "new"), W.worst("", "", "new"); a = M.every(pn, [(s, True)], can, pn.days[70], pn.AC[:, 0], [W.BASE, W.PICK, W.FAST])
        self.assertEqual(r["每邊 0.05%"], a); self.assertEqual(z["原定"], a[M.name(W.PICK)])
        for n in a:
            y = [x[n]["yearly"] for x in r.values()]; self.assertGreater(y[0], y[-1])
            if n == M.name(W.BASE):
                self.assertEqual(y, sorted(y, reverse=True))                              # 期滿就賣的買賣日不受收費影響；其他賣法的日子會改變，不一定逐級遞減
        self.assertLess(z["目標改為 1%"]["held"], z["目標改為 5%"]["held"]); self.assertGreater(z["每 10 日才看一次"]["held"], z["原定"]["held"]); q = w[M.name(W.PICK)]; self.assertLessEqual(q["worst"], q["one_in_100"]); self.assertLessEqual(q["one_in_100"], q["one_in_20"]); self.assertGreater(q["wins"], q["loses"]); self.assertEqual(W.run([1, 1, 0, 1, 1, 1, 0]), 3)

    def test_calendar_years(self):
        """用固定升幅核對：每年回報等於當年收市價的變化。"""
        n, d = 12, np.arange("2009-09-01", "2027-01-01", dtype="datetime64[D]"); d = d[np.is_busday(d)]; T = len(d); pn, _, _ = self.market(T=T, n=n); pn.days = d; pn.trade[:] = True; pn.last[:] = T - 1; line = 10 * 1.0003 ** np.arange(T); pn.AC = np.tile(line[:, None], (1, n)); pn.AO = np.tile(np.r_[line[0], line[:-1]][:, None], (1, n)); pn.PX = pn.AC; s = np.tile(np.arange(n, dtype=float), (T, 1)); can = np.ones((T, n), bool)
        with mock.patch.object(W, "load", lambda *_: (pn, can, d[70], line, [(s, True)], None)), mock.patch.object(M, "SIDE", 0.):
            r = W.years("", "")
        year = lambda y: line[np.flatnonzero(d < np.datetime64(f"{y + 1}-01-01"))[-1]] / line[np.flatnonzero(d < np.datetime64(f"{y}-01-01"))[-1]] - 1
        for y in (2012, 2020, 2026):
            self.assertAlmostEqual(r["標準普爾 500（連股息）"][str(y)]["middle"], year(y)); self.assertAlmostEqual(r[M.name(W.BASE)][str(y)]["middle"], year(y), places=2)


if __name__ == "__main__":
    unittest.main()
