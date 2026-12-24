"""第八十三至八十五輪的測試。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import os, sys, unittest
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import test_win_next as base
from test_win_rate import cut, world
if base.D is not None:
    import numpy as np, pandas as pd
    import win_data as D, win_goal as G, win_luck as W, win_short as H, win_steady as Y


@unittest.skipIf(base.D is None, "未安裝研究用套件")
class Luck(base.Sample):
    def market(self, T=420, n=45, seed=8):
        rng = np.random.default_rng(seed); AC = 50 * np.exp(np.cumsum(rng.normal(.0008, .015, (T, n)), 0)); AO = AC * np.exp(rng.normal(0, .003, (T, n))); can = rng.random((T, n)) < .9; can[:, -1] = False
        return SimpleNamespace(T=T, AC=AC, AO=AO, AH=np.maximum(AC, AO) * 1.004, AL=np.minimum(AC, AO) * .996, PX=AC, trade=rng.random((T, n)) < .98, last=np.full(n, T - 1), days=np.arange(T).astype("datetime64[D]"), spy=n - 1), rng.random((T, n)), can

    def test_every_mix_once_and_the_present_setting_is_one_of_them(self):
        for way, n in ((W.TEN, 375), (W.PAIR, 50), (W.QUICK, 75)):
            x = W.mixes(way); self.assertEqual(len(x), n); self.assertEqual(len({repr(q) for q in x}), n); self.assertIn(W.SET[way], x)

    def test_same_as_the_existing_accounts(self):
        """現有設定、同一批開始日子，要與現有程式完全相同。"""
        pn, s, can = self.market(); first = pn.days[70]; a = W.account(pn, s, can, first, W.TEN, W.SET[W.TEN], range(3)); b = G.account(pn, s, can, first, 3, goal=.03, side=W.SIDE); [self.assertAlmostEqual(a[k], b[k]) for k in a]
        a = W.account(pn, s, can, first, W.PAIR, W.SET[W.PAIR], range(3)); b = Y.look(pn, s, can, None, first, 30, False, 3, fee=(W.SIDE, 0.)); [self.assertAlmostEqual(a[k], b[k]) for k in a]
        a = W.account(pn, s, can, first, W.QUICK, W.SET[W.QUICK], range(3)); b = Y.look(pn, s, can, None, first, 10, False, 3, hold=20, take=.04, fee=(W.SIDE, 0.)); [self.assertAlmostEqual(a[k], b[k]) for k in a]

    def test_summary_of_the_mixes(self):
        x = W.mixes(W.PAIR); j = x.index(W.SET[W.PAIR]); real = [dict(yearly=k / 100, drawdown=-.1, net_win=.6) for k in range(50)]; r = W.tell(W.PAIR, real, [dict(yearly=.05, drawdown=-.2, net_win=.5)] * 50); self.assertAlmostEqual(r["above"], j / 50); self.assertAlmostEqual(r["real"]["yearly"]["50"], .245); self.assertAlmostEqual(r["extra"], .195); self.assertAlmostEqual(r["by"]["k"]["2"], np.median([k / 100 for k in range(50) if x[k]["k"] == 2])); self.assertEqual(len(r["all"]), 50)

    def test_night_and_day_by_hand(self):
        T, n = 320, 2; rng = np.random.default_rng(1); on, day = rng.normal(0, .01, (T, n)), rng.normal(0, .01, (T, n)); C, O = np.ones((T, n)), np.ones((T, n))
        for t in range(1, T):
            O[t] = C[t - 1] * (1 + on[t]); C[t] = O[t] * (1 + day[t])
        trade = np.ones((T, n), bool); trade[310, 1] = False; b = SimpleNamespace(AC=C, AO=O, trade=trade); x = W.night(b); up = (on > 0) & (day < 0); self.assertAlmostEqual(x[W.OFTEN][319, 0], up[300:320, 0].mean()); self.assertAlmostEqual(x[W.ODD][319, 0], up[300:320, 0].mean() - up[70:320, 0].mean()); self.assertAlmostEqual(x[W.TUG][319, 0], on[300:320, 0].sum() - day[300:320, 0].sum()); keep = [k for k in range(300, 320) if k != 310]; self.assertAlmostEqual(x[W.OFTEN][319, 1], up[keep, 1].mean())
        part = W.night(SimpleNamespace(AC=C[:300], AO=O[:300], trade=trade[:300])); [np.testing.assert_allclose(part[k], x[k][:300]) for k in x]; O[305:311, 0] = np.nan; self.assertTrue(np.isnan(W.night(b)[W.OFTEN][319, 0]))

    def test_rounds_run_and_judge(self):
        p = self.pool()
        with self.spans():
            r = W.nights(p)
        self.assertEqual(set(r["合併"]), {W.NOW, r["verdict"]["chosen"], W.MIX}); two = lambda w, n: dict(two={W.NEW: dict(net_win=w, net=n)}); good = {"持有 20 日": dict(fifth={W.NEW: dict(t=2.6)})}; both = {W.MIX: {"持有 20 日": dict(fifth={W.NEW: dict(t=3.)}), "持有 60 日": two(.6, .02)}, W.NOW: {"持有 20 日": dict(fifth={W.NEW: dict(t=2.)}), "持有 60 日": two(.55, .01)}}; self.assertNotIn("保留", W.useful("甲", {"甲": good}, both)["result"]); both[W.MIX]["持有 60 日"] = two(.6, .005); self.assertIn("保留", W.useful("甲", {"甲": good}, both)["result"])

    def test_made_up_signal_has_the_wanted_accuracy(self):
        rng = np.random.default_rng(0); y = rng.normal(.002, .05, (400, 200)); can = rng.random(y.shape) < .9; z = W.normal(y, can); wins = []
        for aim in (0., .1, .3, .5):
            f = W.fake(z, aim, np.random.default_rng(3)); r = W.close(-f, y, can, np.arange(400).astype(str), 20, {"全部": ("0", "9999")})["全部"]["real"]; self.assertAlmostEqual(r, aim, delta=.01); wins.append(W.buy(f, y, can, 2)[0])
        self.assertTrue((np.diff(wins) > 0).all()); base = ((1 - W.SIDE) ** 2 * (1 + y[can]) - 1 > 0).mean(); self.assertAlmostEqual(wins[0], base, delta=.05); best = W.buy(np.where(can, y, 0), y, can, 10); self.assertEqual(best[0], 1.); d = 7; top = np.sort(y[d][can[d]])[-10:]; self.assertAlmostEqual(W.buy(y[[d]], y[[d]], can[[d]], 10)[1], (1 - W.SIDE) ** 2 * (1 + top.mean()) - 1)

    def test_accuracy_needed_for_a_win_rate(self):
        self.assertAlmostEqual(W.reach([0, .1, .2], [.5, .6, .8], .7), .15); self.assertIsNone(W.reach([0, .1], [.5, .6], .7)); self.assertEqual(W.reach([0, .1], [.72, .8], .7), 0.)


if __name__ == "__main__":
    unittest.main()
