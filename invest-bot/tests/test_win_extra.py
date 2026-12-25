"""第一百二十七輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
if base.D is not None:
    import numpy as np, pandas as pd
    import win_data as D, win_extra as E, win_next as N, win_short as H


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Extra(base.Sample):
    def test_fit_matches_a_regression(self):
        rng = np.random.default_rng(1); m = rng.normal(0, .01, 400); r = np.outer(m, [.5, 1.2, 2.]) + rng.normal(.0004, .02, (400, 3)); r[50:60, 1] = np.nan; b, a, s = E.fit(r, m, 231, 21)
        for i in range(3):
            y = r[400 - 21 - 231:400 - 21, i]; x = m[400 - 21 - 231:400 - 21]; ok = np.isfinite(y); slope, cut = np.polyfit(x[ok], y[ok], 1); e = y[ok] - slope * x[ok]; self.assertAlmostEqual(b[-1, i], slope); self.assertAlmostEqual(a[-1, i], e.mean()); self.assertAlmostEqual(s[-1, i], np.sqrt(((e - cut) ** 2).sum() / (ok.sum() - 2)))
        self.assertTrue(np.isnan(b[:int(.8 * 231) + 20]).all())

    def test_mates_and_friends(self):
        rng = np.random.default_rng(2); T = 320; m = rng.normal(0, .01, T); g = rng.normal(0, .02, (T, 3)); R = np.repeat(g, 5, 1) + m[:, None] + rng.normal(0, .002, (T, 15)); full = np.ones((T, 15), bool); full[:, 14] = False; found = E.mates(R, m, full, back=250, gap=21, k=3); self.assertEqual([t for t, *_ in found], [250, 271, 292, 313]); _, i, j = found[0]; self.assertEqual(i.tolist(), list(range(14)))
        for a, b in zip(i, j):
            self.assertEqual(len(set(b)), 3); self.assertNotIn(a, b); self.assertTrue(all(x // 5 == a // 5 for x in b), (a, b))                                                                      # 同一組走勢相似
        move = rng.random((T, 15)); f = E.friends(move, found, 21); self.assertTrue(np.isnan(f[:250]).all()); self.assertAlmostEqual(f[260, 0], move[260, j[0]].mean()); self.assertAlmostEqual(f[271, 0], move[271, found[1][2][0]].mean()); self.assertTrue(np.isnan(f[260, 14]))

    def test_scores_never_use_later_data(self):
        b = self.b; a = E.scores(b); self.assertEqual(list(a), list(E.NAMES)); cut = 600; c = SimpleNamespace(**vars(b)); f = np.exp(np.random.default_rng(3).normal(0, .03, b.AC[cut:].shape)); c.AC, c.PX = b.AC.copy(), b.PX.copy(); c.AC[cut:] *= f; c.PX[cut:] *= f; z = E.scores(c)
        for n in E.NAMES:
            np.testing.assert_allclose(a[n][:cut], z[n][:cut], err_msg=n)
        for n in E.NAMES[1:]:
            self.assertFalse(np.allclose(a[n][cut:], z[n][cut:], equal_nan=True), n)
        r = pd.DataFrame(b.AC.astype(float)).pct_change(fill_method=None).to_numpy(); t, i = 700, 5; self.assertAlmostEqual(a[E.NAMES[4]][t, i], np.nanmax(r[t - 20:t + 1, i])); x = np.sign(r[t - 251:t - 20, i]); self.assertAlmostEqual(a[E.NAMES[2]][t, i], -np.nanmean(x)); beta = np.cov(r[t - 251:t + 1, i], r[t - 251:t + 1, -1])[0, 1] / r[t - 251:t + 1, -1].var(ddof=1); self.assertAlmostEqual(a[E.NAMES[3]][t, i], beta, places=6)

    def test_dividend_yield(self):
        b = SimpleNamespace(**vars(self.b)); T, n = b.AC.shape; b.PX = b.AC.astype(float).copy(); b.AC = b.AC.astype(float).copy(); b.AC[500:, 3] *= 1.01; b.AC[600:, 3] *= 1.02; a = -E.scores(b)[E.NAMES[0]]; self.assertAlmostEqual(a[620, 3], .03); self.assertAlmostEqual(a[599, 3], .01); self.assertAlmostEqual(a[755, 3], .02); self.assertAlmostEqual(a[620, 4], 0)

    def test_whole_round(self):
        with tempfile.TemporaryDirectory() as path, mock.patch.object(D, "load", lambda _: self.b):
            np.save(f"{path}/short.npy", self.S); p, early, x = E.world("", path)
        spans = {E.EARLY: ("2010-01-01", "2011-02-01"), N.OLD: ("2011-02-01", "2011-10-01"), N.NEW: ("2011-10-01", "2013-01-01")}; one, mixed = E.compare(p, early, x, spans); self.assertEqual(list(one), [E.NOW, *E.NAMES]); self.assertEqual(set(mixed), set(E.NAMES)); self.assertNotIn(E.EARLY, one[E.NOW]["fifth"]); r = E.decide(one); self.assertIn(r["chosen"], E.NAMES)
        can = p.can & np.logical_and.reduce([np.isfinite(v) for v in x.values()]); g = p.group(20, can, x[E.NAMES[3]]); on = (p.b.days >= "2011-02-01") & (p.b.days < "2011-10-01"); self.assertAlmostEqual(one[E.NAMES[3]]["fifth"][N.OLD]["extra"], np.nanmean(g.gap()[on]))

    def test_decide(self):
        def make(t=2.6, win=.6, net=.03, old=2.):
            v = lambda a, b, w, n: dict(fifth={N.OLD: dict(t=a), N.NEW: dict(t=b)}, two={"持有 60 日": {N.NEW: dict(net_win=w, net=n)}}); r = {n: v(0, 0, 0, 0) for n in E.NAMES}; r[E.NOW] = v(1., 1.5, .55, .02); r[E.NAMES[1]] = v(old, t, win, net); return r
        self.assertEqual((E.decide(make())["chosen"], E.decide(make())["result"]), (E.NAMES[1], "有改善，值得用新數據驗證"))
        for k in (dict(t=2.4), dict(win=.5), dict(net=.01)):
            self.assertEqual(E.decide(make(**k))["result"], "保留現有做法")


if __name__ == "__main__":
    unittest.main()
