"""第十二至十六輪改進的測試：不偷看未來、買賣日子及公布時間正確、判斷規則與登記相同。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import gzip, json, os, sys, tempfile, unittest
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
from test_win_rate import D, cut, world
if D is not None:
    import numpy as np
    import pandas as pd
    import win_filings as F
    import win_fresh as V
    import win_next as X
    import win_rate as R
    import win_short as K


class Sample(unittest.TestCase):
    """共用的隨機市況。"""
    @classmethod
    def setUpClass(cls):
        cls.b = D.prepare(world(760, 240, 21)); rng = np.random.default_rng(3); cls.S = np.stack([rng.uniform(1, 5, cls.b.full.shape), np.full(cls.b.full.shape, 10.)])

    def pool(self, b=None, S=None):
        b, S = (self.b if b is None else b), (self.S if S is None else S)
        with tempfile.TemporaryDirectory() as path, mock.patch.object(D, "load", lambda _: b):
            np.save(f"{path}/short.npy", S); return X.Pool("", path)

    def spans(self):
        two = {X.OLD: ("2011-02-01", "2011-10-01"), X.NEW: ("2011-10-01", "2013-01-01")}; return mock.patch.object(X, "TWO", two)


@unittest.skipIf(D is None, "未安裝研究用套件")
class Next(Sample):
    """第十二至十六輪。"""
    def test_same_pool_as_current_version(self):
        """可以選的公司、評分及收費與現有版本相同，只在當日已知的資料之內。"""
        p = self.pool(); b = self.b; vol = D.roll(b.R, 60).std().to_numpy(); q = pd.DataFrame(np.where(b.full, vol, np.nan)).rank(axis=1, pct=True).to_numpy(); s = K.ratio(self.S)
        np.testing.assert_array_equal(p.can, b.full & (q <= .5) & K.moving(b.AC) & np.isfinite(s)); part = self.pool(D.prepare(cut(world(760, 240, 21), 600)), self.S[:, :600]); np.testing.assert_array_equal(part.can, p.can[:600]); np.testing.assert_allclose(part.short, p.short[:600]); self.assertAlmostEqual(X.COST, .0085, places=3)

    def test_windows_use_the_same_firms_and_days(self):
        p = self.pool()
        with self.spans():
            r = X.windows(p)
        days = {n: r[n]["持有 60 日"]["two"][X.NEW]["days"] for n in r if n != "verdict"}; self.assertEqual(len(days), 5); self.assertEqual(len(set(days.values())), 1); s = K.ratio(self.S, 60, 45); a, c = (pd.DataFrame(x).rolling(60, min_periods=45).sum().to_numpy() for x in self.S); np.testing.assert_allclose(s, a / c)
        self.assertGreater(abs(r["5 日"]["持有 60 日"]["two"][X.NEW]["net"] - r["60 日"]["持有 60 日"]["two"][X.NEW]["net"]), 0)

    def test_recheck_only_uses_the_close_of_the_check_day(self):
        """第 20、40 日收市檢查，不合格就在下一個開市賣出；回報與逐宗手算相同，檢查日之後的資料不影響決定。"""
        rng = np.random.default_rng(5); low = rng.random((300, 30)) < .5; t, i = rng.integers(0, 230, 400), rng.integers(0, 30, 400); h = X.leave(low, t, i)
        for a, c, d in zip(t, i, h):
            self.assertEqual(d, 20 if not low[a + 20, c] else 40 if not low[a + 40, c] else 60)
        new = low.copy(); new[t[0] + 21:] = rng.random(new[t[0] + 21:].shape) < .5; self.assertEqual(X.leave(low, t[:1], i[:1])[0] == 20, X.leave(new, t[:1], i[:1])[0] == 20)
        p, b = self.pool(), self.b
        with self.spans():
            r = X.recheck(p)
        g = p.group(60); rank = K.place(-p.short, p.can); wins, held = [], []
        for d in np.flatnonzero((b.days >= "2011-10-01") & (g.can.sum(1) > 30)):
            for j in np.argsort(np.where(g.can[d], p.short[d], np.inf))[:2]:
                n = 20 if not rank[d + 20, j] > .8 else 40 if not rank[d + 40, j] > .8 else 60; o = lambda x: float(b.AO[x, j] if np.isfinite(b.AO[x, j]) else b.AC[x, j]); wins.append(o(d + 1 + n) / o(d + 1) - 1 - X.COST); held.append(n)
        z = r["最低 20% 才續揸"][X.NEW]; wins = np.array(wins); fine = np.isfinite(wins); self.assertEqual(z["trades"], len(wins)); self.assertTrue(fine.all()); self.assertAlmostEqual(z["net"], wins.mean(), places=6); self.assertAlmostEqual(z["net_win"], (wins > 0).mean()); self.assertAlmostEqual(z["days"], np.mean(held))
        self.assertAlmostEqual(sum(z["share"].values()), 1); self.assertLess(z["days"], 60); self.assertEqual(r[X.NOW][X.NEW]["days"], 60); self.assertAlmostEqual(r["揸滿 20 日"][X.NEW]["blind"], r["揸滿 20 日"][X.NEW]["net"])

    def test_dip_buys_the_biggest_fallers_inside_the_low_short_list(self):
        p, b = self.pool(), self.b
        with self.spans():
            r = X.dip(p)
        can = p.can & np.isfinite(p.y[20]); can[len(b.days) - 22:] = False; rank = K.place(-p.short, p.can); back = b.AC.astype(float) / np.vstack([np.full((5, b.AC.shape[1]), np.nan), b.AC[:-5].astype(float)]) - 1; v, w = [], []
        for d in np.flatnonzero(b.days >= "2011-10-01"):
            names = np.flatnonzero(can[d] & (rank[d] > .9) & np.isfinite(back[d]))
            if len(names) > 10:
                j = names[np.argsort(back[d, names])[:2]]; v.append(p.y[20][d, j].mean() - X.COST); w.append(p.y[20][d, names].mean() - X.COST)
        z = r["持有 20 日"]["過去 5 日跌得最多"][X.NEW]; self.assertGreater(z["days"], 100); self.assertEqual(z["days"], len(v)); self.assertAlmostEqual(z["net"], np.mean(v), places=6); self.assertAlmostEqual(z["pool_net"], np.mean(w), places=6)

    def test_market_wide_ratio_only_uses_the_past(self):
        p = self.pool(); z = X.unusual(p); part = X.unusual(self.pool(D.prepare(cut(world(760, 240, 21), 650)), self.S[:, :650])); np.testing.assert_allclose(part, z[:650]); d = 700; m = np.array([np.nanmean(np.where(self.b.full[x], p.short[x], np.nan)) for x in range(d - 249, d + 1)]); self.assertAlmostEqual(z[d], (m[-1] - m.mean()) / m.std(ddof=1), places=6)
        d = self.b.days
        with mock.patch.object(X, "TWO", {X.OLD: (d[510], d[600]), X.NEW: (d[600], "2099-01-01")}):                 # 要先有 250 日的平均，才知道高於還是低於平常
            r = X.crowd(p)
        self.assertEqual(sum(r[n][X.NEW]["days"] for n in ("低於平常才買", "高於平常才買")), r["任何時候"][X.NEW]["days"])

    def test_notices_count_from_the_first_close_after_publication(self):
        """下午四時或之後公布的，下一個交易日才知道；周末公布的當星期一；與業績同一份的不計；只計 20 個交易日；轉了編號就用新編號。"""
        days = pd.bdate_range("2015-01-01", periods=60).strftime("%Y-%m-%d").to_numpy(str); row = lambda when, items, form="8-K": [form, when[:10], when[:10], when, items]
        lists = {1: [row("2015-01-06T14:00:00.000Z", "5.02,9.01"), row("2015-01-14T21:30:00.000Z", "2.05"), row("2015-01-24T15:00:00.000Z", "2.06"), row("2015-01-07T14:00:00.000Z", "2.02,8.01"), row("2015-01-08T14:00:00.000Z", "1.01", "10-Q")], 2: [row("2015-01-12T14:00:00.000Z", "7.01"), row("2015-03-02T14:00:00.000Z", "7.01")], 3: [row("2015-03-02T14:00:00.000Z", "3.02")]}
        with tempfile.TemporaryDirectory() as path, mock.patch.object(F, "companies", lambda: {"A": [(1, "0000-00-00")], "B": [(2, "0000-00-00"), (3, "2015-02-01")]}):
            os.makedirs(f"{path}/lists")
            for c, rows in lists.items():
                with gzip.open(f"{path}/lists/{c}.json.gz", "wt") as f:
                    json.dump(dict(name="", sic="1", rows=rows), f)
            hit, listed = X.recent(np.array(["A", "B", "C"]), days, path)
        at = lambda k, j: list(days[np.flatnonzero(hit[k][:, j])]); self.assertEqual(listed.tolist(), [True, True, False]); self.assertEqual(at("5.02", 0)[0], "2015-01-06"); self.assertEqual(len(at("5.02", 0)), 20); self.assertEqual(at("2.05", 0)[0], "2015-01-15"); self.assertEqual(at("2.06", 0)[0], "2015-01-26")
        self.assertEqual(at("8.01", 0), []); self.assertEqual(at("1.01", 0), []); self.assertEqual(at("7.01", 1)[0], "2015-01-12"); self.assertEqual(len(at("7.01", 1)), 20); self.assertEqual(at("3.02", 1)[0], "2015-03-02"); self.assertFalse(any(hit[k][:, 2].any() for k in hit))

    def test_rules_match_the_registration(self):
        two = lambda w, n: dict(net_win=w, net=n); f = lambda x, t: dict(extra=x, t=t); v = lambda a, b, x, y: {"持有 60 日": dict(fifth={X.OLD: f(.1, a), X.NEW: f(b, 1)}, two={X.NEW: two(x, y)})}
        r = X.steadiest({"20 日": v(2, .1, .6, .03), "40 日": v(3, .2, .61, .031), "60 日": v(2.5, .9, .9, .9)}); self.assertEqual((r["chosen"], r["result"]), ("40 日", "有改善，值得用新數據驗證")); r = X.steadiest({"20 日": v(2, .1, .6, .03), "40 日": v(3, .2, .59, .031)}); self.assertEqual(r["result"], "保留現有做法"); self.assertEqual(X.steadiest({"20 日": v(4, .1, .6, .03), "40 日": v(3, .2, .7, .04)})["result"], "保留現有做法")
        q = lambda w, d, w2, d2: {X.OLD: dict(net_win=w, per_day=d), X.NEW: dict(net_win=w2, per_day=d2)}; base = {X.NOW: q(.7, 5, .62, 4)}; names = list(X.KEEP); r = X.quickest(base | {names[0]: q(.66, 9, .7, 9), names[1]: q(.68, 6, .60, 4), names[2]: q(.69, 5.5, .62, 5)}); self.assertEqual(r["chosen"], names[1]); self.assertEqual(r["result"], "有改善，值得用新數據驗證"); self.assertEqual(X.quickest(base | {n: q(.6, 9, .7, 9) for n in names})["result"], "保留現有做法"); self.assertEqual(X.quickest(base | {n: q(.69, 6, .58, 5) for n in names})["result"], "保留現有做法")
        a, b = X.NOTICES; g = lambda t, u: {"持有 20 日": {a: f(.1, t), b: f(.1, u)}}; r = X.found({"甲": g(2.6, 2.1), "乙": g(-3, 2.5), "丙": g(-2.5, -2), "丁": g(2.4, 5), "戊": {"持有 20 日": {a: None, b: f(.1, 9)}}, "己": g(3, 1.9)}); self.assertEqual(r["chosen"], ["甲", "乙", "丙", "己"]); self.assertEqual(r["passed"], ["甲", "丙"])


@unittest.skipIf(D is None, "未安裝研究用套件")
class Fresh(Sample):
    """第十七至十九輪。"""
    def test_dividend_days_come_from_the_two_price_series(self):
        """除息日：實際股價跌了股息，已調整的股價沒有跌。拆股及沒有派息的日子不計。"""
        T = 600; px = np.full((T, 3), 100.); ac = np.full((T, 3), 100.); pay = [60, 123, 186, 249, 312, 375, 438]
        for d in pay:
            px[d:, 0] *= .99                                                                                          # 派 1%
        px[200:, 1] /= 2                                                                                              # 二拆一：不是派息
        ex = V.paid(type("B", (), dict(AC=ac.astype(np.float32), PX=px.astype(np.float32)))); self.assertEqual(list(np.flatnonzero(ex[:, 0])), pay); self.assertFalse(ex[:, 1:].any())
        soon, pays = V.upcoming(ex)
        for t in range(T):
            back = [d for d in pay if d <= t]; year = any(t - 251 <= d <= t - 232 for d in pay) and t >= 252 or any(max(t - 251, 0) <= d <= t - 232 for d in pay); self.assertEqual(pays[t, 0], any(d > t - 100 for d in back)); self.assertEqual(soon[t, 0], bool(year and pays[t, 0] and not any(d > t - 40 for d in back)), t)
        self.assertTrue(soon[311, 0]); self.assertTrue(soon[292, 0]); self.assertFalse(soon[291, 0]); self.assertFalse(soon[312, 0])                                      # 312 日除息：之前 20 日（292 至 311 日收市）應該已經預計到
        cutoff = 400; part = V.upcoming(ex[:cutoff]); np.testing.assert_array_equal(part[0], soon[:cutoff]); np.testing.assert_array_equal(part[1], pays[:cutoff])

    def test_versus_is_the_difference_of_daily_means(self):
        rng = np.random.default_rng(2); y = rng.normal(0, .05, (80, 60)); a = rng.random(y.shape) < .3; days = np.arange(80).astype(str); d, w = V.versus(y, a, ~a, days, 20); self.assertAlmostEqual(d[10], y[10][a[10]].mean() - y[10][~a[10]].mean()); self.assertAlmostEqual(w[10], (y[10][a[10]] > 0).mean() - (y[10][~a[10]] > 0).mean()); self.assertTrue(np.isnan(d[58:]).all())

    def test_outside_share_uses_real_shares_and_real_prices(self):
        b = self.b; rng = np.random.default_rng(8); times = np.full(b.full.shape, 2.); vol = np.nan_to_num(b.DV) / (b.PX * 2); S = np.stack([vol * .1, vol * rng.uniform(.2, .4, b.full.shape)]); x = V.outside_share(b, S, times); t, i = 500, 7; m = lambda k, n: np.nansum((S[k] * b.PX * 2)[t - n + 1:t + 1, i]) / np.nansum(b.DV[t - n + 1:t + 1, i].astype(float))
        self.assertAlmostEqual(x[V.ITEMS[0]][t, i], m(1, 20), places=5); self.assertAlmostEqual(x[V.ITEMS[1]][t, i], m(1, 5) / m(1, 60), places=5); self.assertAlmostEqual(x[V.ITEMS[2]][t, i], .1, places=5); self.assertTrue(np.isnan(V.outside_share(b, S * 10, times)[V.ITEMS[0]][t, i]))

    def test_fear_gates_only_use_the_past(self):
        rng = np.random.default_rng(4); vix, close = 20 + np.cumsum(rng.normal(0, .3, 900)), 100 * np.cumprod(1 + rng.normal(0, .01, 900)); g, known = V.alarm(vix, close); h, k = V.alarm(vix[:700], close[:700]); self.assertFalse(known[:249].any()); self.assertTrue(known[300:].all())
        for n in g:
            np.testing.assert_array_equal(h[n], g[n][:700])
        t = 650; self.assertEqual(g[V.FEAR][t], vix[t] > np.median(vix[t - 249:t + 1])); real = lambda d: np.std(close[d - 19:d + 1] / close[d - 20:d] - 1, ddof=1) ** 2 * 252; q = [(vix[d] / 100) ** 2 - real(d) for d in range(t - 249, t + 1)]; self.assertEqual(g[V.GAP][t], q[-1] > np.median(q))

    def test_fresh_rules_and_fees(self):
        f = lambda *t: {k: dict(extra=np.sign(x) * .01, t=x) for k, x in zip("甲乙", t)}; self.assertTrue(V.strong(f(2, 2.5))); self.assertFalse(V.strong(f(1.9, 4))); self.assertFalse(V.strong(f(3, -3)))
        a = lambda w, n, q: dict(net_win=w, net=n, pool_net=q); g = lambda before, w, n, q, two: dict(before={V.FIRST: dict(net=before)}, after={V.WHOLE: a(w, n, q)} | dict(zip(X.TWO, (a(z, 0, 0) for z in two)))); base = g(0, .66, .034, .02, (.70, .62)); fine = g(2, .69, .04, .03, (.71, .64)); weak = g(1, .9, .9, .9, (.9, .9)); r = V.scared({"任何時候": base, V.GAP: fine, V.FEAR: weak}); self.assertEqual((r["chosen"], r["result"]), (V.GAP, "有改善，值得用新數據驗證"))
        for bad in (g(2, .67, .04, .03, (.71, .64)), g(2, .69, .03, .03, (.71, .64)), g(2, .69, .04, .01, (.71, .64)), g(2, .69, .04, .03, (.71, .61))):
            self.assertEqual(V.scared({"任何時候": base, V.GAP: bad, V.FEAR: weak})["result"], "保留現有做法")
        c = [R.round_trip(2, *R.costs(x)["ibkr"]) for x in (160, 500, 1000)]; self.assertTrue(c[0] > c[1] > c[2]); self.assertAlmostEqual(c[0], X.COST)


if __name__ == "__main__":
    unittest.main()
