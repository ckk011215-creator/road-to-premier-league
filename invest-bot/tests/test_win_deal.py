"""第一百四十八輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import gzip, json, os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base, test_win_luck as other
if base.D is not None:
    import numpy as np
    import win_deal as G


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Deal(unittest.TestCase):
    market = other.Luck.market

    def world(self, end=180, broken=None):
        """第 3 間公司在第 100 日公布被收購，升兩成，之後幾乎不動；第 end 日之後停止買賣。broken：該日收購失敗，跌兩成。"""
        pn, _, _ = self.market(T=400, n=12); pn.trade[:] = True; pn.names = [f"N{k}" for k in range(12)]; pn.AC[:, 3] = 50.; pn.AC[100:, 3] = 60. * (1 + .0005 * np.arange(300)); pn.AO[:, 3] = pn.AC[:, 3]; pn.AC[:, pn.spy] = 100.; pn.AO[:, pn.spy] = 100.
        if broken:
            pn.AC[broken:, 3] *= .8; pn.AO[broken:, 3] *= .8
        elif end:
            pn.last[3] = end; pn.trade[end + 1:, 3] = False; pn.AC[end + 1:, 3] = pn.AC[end, 3]
        full = np.ones(pn.AC.shape, bool); full[:, pn.spy] = False; sign = np.zeros(pn.AC.shape, bool); sign[100, 3] = True; return pn, full, sign

    def test_buys_after_five_quiet_days_and_is_paid_when_the_deal_closes(self):
        pn, full, sign = self.world(); w = G.waiting(pn, full, sign, .10, .0075); t = np.flatnonzero(w[:, 3] >= 0); self.assertEqual((t[0], t[-1]), (105, 180)); self.assertTrue((w[105:181, 3] == 100).all()); self.assertTrue((np.delete(w, 3, 1) == -1).all())
        x = G.plan(pn, w, 50); self.assertEqual(x, [(106, 181, 4, 3, True, None)] if x[0][2] == 4 else [(106, 181, x[0][2], 3, True, None)]); r, open_ = G.every(pn, w, 50, np.ones(400)); self.assertEqual((len(r), open_, r[0][3]), (1, 0, "完成")); self.assertAlmostEqual(r[0][4], (1 - G.SIDE) * pn.AC[180, 3] / pn.AO[106, 3] - 1)

    def test_a_failed_deal_is_sold_the_next_day(self):
        pn, full, sign = self.world(broken=150); w = G.waiting(pn, full, sign, .10, .0075); self.assertEqual(np.flatnonzero(w[:, 3] >= 0)[-1], 149); x = G.plan(pn, w, 50); self.assertEqual([(a, b, i, g) for a, b, _, i, g, _ in x], [(106, 151, 3, False)]); r, _ = G.every(pn, w, 50, np.ones(400)); self.assertEqual(r[0][3], "失敗"); self.assertLess(r[0][4], -.15)

    def test_needs_an_agreement_and_quiet_days(self):
        pn, full, sign = self.world(); self.assertTrue((G.waiting(pn, full, sign & False, .10, .0075) == -1).all()); self.assertTrue((G.waiting(pn, full, sign, .25, .0075) == -1).all()); pn.AC[103, 3] *= 1.03; self.assertTrue((G.waiting(pn, full, sign, .10, .0075)[:125] == -1).all())

    def test_no_look_ahead(self):
        pn, full, sign = self.world(end=None); a = G.waiting(pn, full, sign, .10, .0075); pn.AC[140:, 3] *= np.linspace(1, .5, 260); b = G.waiting(pn, full, sign, .10, .0075); self.assertTrue((a[:140] == b[:140]).all())

    def test_long_waits_end_and_the_same_deal_is_not_bought_twice(self):
        pn, full, sign = self.world(end=None); x = G.plan(pn, G.waiting(pn, full, sign, .10, .02), 50); self.assertEqual([(a, b) for a, b, *_ in x], [(106, 356)])

    def test_reading_the_filing_list(self):
        pn, _, _ = self.world(); pn.days = np.datetime64("2020-01-01") + np.arange(400)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(G.F, "companies", lambda: {"N3": [(7, "0000-00-00")]}):
            os.makedirs(f"{d}/lists"); json.dump(dict(rows=[["8-K", str(pn.days[101]), "", "", "1.01,9.01"], ["8-K", str(pn.days[200]), "", "", "2.02,9.01"], ["10-Q", str(pn.days[300]), "", "", ""]]), gzip.open(f"{d}/lists/7.json.gz", "wt")); z = G.signed(pn, d)
        self.assertEqual(np.flatnonzero(z[:, 3]).tolist(), [98, 99, 100, 101, 102]); self.assertEqual(z.sum(), 5)

    def test_statistics_and_judge(self):
        r = G.tell([(10, 60, 1, "完成", .02, .01, .001), (20, 120, 2, "完成", .03, -.01, .002), (30, 60, 3, "失敗", -.1, .02, .001)], 1); self.assertAlmostEqual(r["win"], 2 / 3); self.assertAlmostEqual(r["rate"], -.05 / 180 * 252); self.assertEqual((r["完成"], r["失敗"], r["到期"], r["open"]), (2, 1, 0, 1))
        n = f"跳升 {G.MAIN[0]:.1%}，之後波幅低於 {G.MAIN[1]:.2%}"; one = dict(win=.9, net=.02, rate=.05, bill=.01, count=40, sum=.8, square=.05); two = {"逐宗": {n: one}, "戶口": dict(drawdown=-.1), G.DEAL: dict(yearly=.09, drawdown=-.17), G.CASH: dict(yearly=.07, drawdown=-.17)}; self.assertEqual(G.judge({"old": two, "new": two})["result"], "合格"); self.assertEqual(G.judge({"old": two, "new": two | {"戶口": dict(drawdown=-.2)}})["result"], "不合格")


if __name__ == "__main__":
    unittest.main()
