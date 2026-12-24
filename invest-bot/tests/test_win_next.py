"""第十二至二十九輪改進的測試：不偷看未來、買賣日子及公布時間正確、判斷規則與登記相同。需要 research/requirements.txt 的套件；沒有安裝就略過。"""
import gzip, json, os, sys, tempfile, unittest
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
from test_win_rate import D, cut, world
if D is not None:
    import numpy as np
    import pandas as pd
    import win_entry as E
    import win_filings as F
    import win_fresh as V
    import win_next as X
    import win_rate as R
    import win_short as K
    import win_steady as Y
    import win_timing as W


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


@unittest.skipIf(D is None, "未安裝研究用套件")
class Entry(Sample):
    """第二十至二十五輪。"""
    def later(self):
        """要先有 270 日沽空數據的測試分段。"""
        d = self.b.days; two = {X.OLD: (d[320], d[500]), X.NEW: (d[500], "2099-01-01")}; return mock.patch.object(E, "OWN", two)

    def test_compared_with_its_own_usual_level(self):
        """平常的水平不包括最近 20 日，亦不包括之後的數據。"""
        p = self.pool(); gap, z = E.own(p.S, p.short); d, j = 600, 7; a, c = p.S[0][d - 269:d - 19, j], p.S[1][d - 269:d - 19, j]; self.assertEqual(len(a), 250); self.assertAlmostEqual(gap[d, j], p.S[0][d - 19:d + 1, j].sum() / p.S[1][d - 19:d + 1, j].sum() - a.sum() / c.sum()); past = p.short[d - 269:d - 19, j]; self.assertAlmostEqual(z[d, j], gap[d, j] / past.std(ddof=1))
        part = E.own(p.S[:, :601], p.short[:601]); np.testing.assert_allclose(part[0], gap[:601]); np.testing.assert_allclose(part[1], z[:601]); self.assertFalse(np.isfinite(gap[:200]).any())
        can, x = E.versions(p, p.can); m = np.flatnonzero(can[d]); r = lambda v: pd.Series(v[d, m]).rank().to_numpy(); mix = x[E.OTHERS[2]][d, m]; np.testing.assert_allclose(np.argsort(mix, kind="stable")[:3], np.argsort(r(p.short) + r(gap), kind="stable")[:3]); self.assertTrue(np.isfinite(mix).all())
        with self.later():
            r = E.compared(p)
        self.assertEqual(len({v["持有 20 日"]["two"][X.NEW]["days"] for n, v in r.items() if n != "verdict"}), 1); self.assertIn(r["verdict"]["chosen"], E.OTHERS)

    def test_limit_orders(self):
        """開市已經夠平就用開市價；最低價剛好等於限價不算；停牌不成交；等滿 5 日就在當日收市買。"""
        f = lambda *x: np.array(x, np.float32)[:, None]; close = f(100, 101, 100, 103, 104, 105, 106); b = SimpleNamespace(AC=close, AO=f(100, 100, 98, 102, 103, 104, 105), AL=f(99, 99, 97, 101, 102, 103, 104), trade=np.ones((7, 1), bool)); t = i = np.zeros(1, int); run = lambda below, **k: tuple(float(x[0]) for x in E.limit(SimpleNamespace(**(vars(b) | k)), t, i, below))
        self.assertEqual(run(.005), (99.5, 1.)); self.assertEqual(run(.01), (98., 1.)); self.assertEqual(run(.025), (97.5, 1.)); self.assertEqual(run(.03), (105., 0.)); self.assertEqual(run(.05), (105., 0.)); off = b.trade.copy(); off[2] = False; self.assertEqual(run(.01, trade=off), (105., 0.)); self.assertEqual(run(.005, trade=off), (99.5, 1.)); self.assertEqual(run(.01, AO=f(100, np.nan, np.nan, 102, 103, 104, 105)), (99., 1.))
        b = self.b; rng = np.random.default_rng(2); t, i = rng.integers(100, 700, 500), rng.integers(0, 200, 500); paid, done = E.limit(b, t, i, .01)
        for a, j, x, ok in zip(t, i, paid, done):
            goal = b.AC[a, j] * .99; want = None
            for d in range(a + 1, a + 6):
                if b.trade[d, j] and (b.AO[d, j] <= goal or b.AL[d, j] < goal):
                    want = b.AO[d, j] if b.AO[d, j] <= goal else goal; break
            self.assertEqual(ok, want is not None); self.assertAlmostEqual(float(x), float(b.AC[a + 5, j] if want is None else want), places=4)
        self.assertTrue(0 < done.mean() < 1)

    def test_buying_methods_share_the_same_shares_and_sale_day(self):
        p, b = self.pool(), self.b
        with mock.patch.object(K, "FIRST", str(b.days[280])), self.spans():
            r = E.entries(p); two, crowd = E.picks(p, 60); base = p.buy(60)
        for k in base:                                                                                                # 現有做法的數字，與之前各輪使用的計法相同
            for m in ("net_win", "net", "pool_win", "pool_net", "days"):
                self.assertAlmostEqual(r["持有 60 日"][X.NOW][k][m], base[k][m], places=6)
        t, i = two; v = E.price(b, t + 61, i) / b.AC[t + 1, i] - 1 - X.COST; z = b.days[t] >= "2011-10-01"; self.assertAlmostEqual(r["持有 60 日"][E.CLOSE][X.NEW]["net"], v[z].mean(), places=6); x = r["持有 60 日"]["限價低 1%"][X.NEW]; self.assertAlmostEqual(x["change"], x["net"] - base[X.NEW]["net"], places=6); self.assertTrue(0 < x["filled"] < 1); self.assertEqual(set(np.bincount(t)[np.unique(t)]), {2}); self.assertTrue(p.can[crowd].all())

    def test_quick_profit_matches_the_one_by_one_version(self):
        """一次過計算的止賺，與第十一輪逐宗計算的程式相同，包括停牌及除牌。"""
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, trade=b.trade); rng = np.random.default_rng(4); t, i = rng.integers(100, 730, 800), rng.integers(0, 240, 800)
        for take in (.03, .05, 9.):
            x, held = E.touch(b, t, i, take, 20); y = Y.outcomes(pn, t, i, take if take < 9 else 0, 0, 0., 20); np.testing.assert_allclose(x, y[:, 0], atol=2e-6); np.testing.assert_array_equal(held, y[:, 1])
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            r = E.quick(self.pool())
        a, c = (r["升 3% 就賣"][n][X.NEW] for n in ("IBKR 收費", "免佣券商")); self.assertGreater(c["net"] - a["net"], .004); self.assertLess(c["net"] - a["net"], .005); self.assertLess(a["held"], 20); self.assertEqual(r[E.FULL]["IBKR 收費"][X.NEW]["held"], 20); self.assertGreater(c["net_win"], r[E.FULL]["免佣券商"][X.NEW]["net_win"])

    def test_month_end_buying_days(self):
        days = np.array(["2020-01-30", "2020-01-31", "2020-02-03", "2020-02-04", "2020-02-28"]); np.testing.assert_array_equal(E.from_end(days), [2, 1, 3, 2, 1]); b = self.b; early = {E.FIRST: (b.days[100], b.days[300]), X.OLD: (b.days[300], b.days[500]), X.NEW: (b.days[500], "2099-01-01")}
        with tempfile.TemporaryDirectory() as path, mock.patch.object(D, "load", lambda _: b):
            np.save(f"{path}/short.npy", self.S); p = X.Pool("", path, holds=(20,))
        with mock.patch.object(E, "MONTHS", early), self.spans():
            r = E.month(p)
        left = E.from_end(b.days); y = D.forward(b, 25).astype(float); calm = b.full & (K.place(p.vol, b.full) <= .5) & p.moves; v = []
        for d in range(500, len(b.days) - 27):
            m = calm[d] & np.isfinite(y[d])
            if left[d + 1] == 2 and m.sum() > 30:
                v.append((y[d, m] - X.COST).mean())
        x = r["倒數第 2 個交易日"]["everyone"][X.NEW]; self.assertEqual(x["days"], len(v)); self.assertAlmostEqual(x["net"], np.mean(v), places=6); self.assertGreater(r[E.ANY]["everyone"][X.NEW]["days"], 15 * x["days"]); self.assertGreater(x["days"], 5); self.assertEqual(set(r["days"]), set(early))

    def test_luck_correction(self):
        """全部沒有用的資料，校正之後不會當作可信；真正有用的會找到；計入其他資料之後的機會不會低過單獨看。"""
        rng = np.random.default_rng(8); e = rng.normal(0, .02, (1500, 41)); wave = np.stack([np.convolve(x, np.ones(20) / 20, "valid") for x in e.T], 1); wave[:, 3:6][rng.random((len(wave), 3)) < .2] = np.nan; mean, t, alone, fair = E.shuffle(wave, 800); self.assertGreater(fair.min(), .05); self.assertTrue((fair >= alone - 1e-9).all()); good = wave.copy(); good[:, 7] += .004; r = E.shuffle(good, 800); self.assertLess(r[3][7], .02); self.assertEqual(int(np.argmax(r[1])), 7); np.testing.assert_allclose(r[0], np.nanmean(good, 0)); np.testing.assert_array_equal(E.shuffle(good, 50)[3], E.shuffle(good, 50)[3])
        p, b = self.pool(), self.b; hi, lo = E.two_sides(p.short, p.y[20], b.full); g = K.Group(b.days, b.full, p.y[20], p.short, p.vol, p.moves, 20); d = g.gap(); m = np.isfinite(d); self.assertGreater(m.sum(), 300); np.testing.assert_allclose(lo[m], d[m], atol=1e-9); up = g.gap(0, .2); m = np.isfinite(up); np.testing.assert_allclose(hi[m], up[m], atol=1e-2)
        flag = np.random.default_rng(1).random(b.full.shape) < .1; yes, no = E.two_sides(flag, p.y[20], b.full); d = 500; can = b.full[d] & np.isfinite(p.y[20][d]); y = p.y[20][d]; self.assertAlmostEqual(yes[d], y[can & flag[d]].mean() - y[can].mean()); self.assertAlmostEqual(no[d], y[can & ~flag[d]].mean() - y[can].mean()); self.assertEqual([E.believe(x) for x in (.049, .05, .2, .21)], ["仍然可信", "有跡象，不能排除運氣", "有跡象，不能排除運氣", "不能排除運氣"])

    def test_commission_free_account(self):
        """免佣券商：每邊按 0.20% 計，沒有最低收費；買多幾隻，每宗的收費比例相同。"""
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days); p = self.pool()
        for k, fee, low, high in ((2, "free", .0035, .0045), (10, "free", .0035, .0045), (2, "ibkr", .007, .011), (10, "ibkr", .02, .045)):
            log = Y.ladder(pn, p.short, p.can, None, 300, 4, False, k, hold=20, fee=fee)[1]; gap = np.array([(1 + x[3]) / (1 + x[4]) - 1 for x in log]); self.assertGreater(len(log), 5 * k); self.assertTrue(low < np.median(gap) < high, (k, fee, float(np.median(gap))))
        r = Y.look(pn, p.short, p.can, None, b.days[300], 4, False, 3, 5, hold=20, fee="free"); self.assertTrue(0 <= r["good_month"] <= 1); self.assertGreater(r["trades"], 50)

    def test_rules_match_the_registration(self):
        f = lambda t: {X.OLD: dict(extra=0, t=t[0]), X.NEW: dict(extra=0, t=t[1])}; two = lambda w, n: {X.NEW: dict(net_win=w, net=n)}; v = lambda t, w, n=.03, q=.62: {"持有 20 日": dict(fifth=f(t), two=two(w, .01)), "持有 60 日": dict(fifth=f(t), two=two(q, n))}; a, b, c = E.OTHERS; base = {X.NOW: v((3, 2.4), .53)}
        r = E.unusual(base | {a: v((2, 9), .9), b: v((3.5, 2.6), .551), c: v((1, 9), .9)}); self.assertEqual((r["chosen"], r["result"]), (b, "有改善，值得用新數據驗證")); self.assertEqual([E.unusual(base | {a: v((2, 9), .9), b: x, c: v((1, 9), .9)})["result"] for x in (v((3.5, 2.45), .6), v((3.5, 2.6), .545), v((3.5, 2.6), .6, .029), v((3.5, 2.6), .6, .03, .61))], ["保留現有做法"] * 4)
        g = lambda n1, n2, w, q: {X.OLD: dict(net=n1), X.NEW: dict(net=n2, net_win=w, pool_net=q)}; now = {X.NOW: g(.03, .03, .62, .01)}; r = E.cheapest(now | {"甲": g(.031, .031, .62, .011), "乙": g(.0305, .05, .9, .05)}); self.assertEqual((r["chosen"], r["result"]), ("甲", "有改善，值得用新數據驗證")); self.assertEqual([E.cheapest(now | {"甲": x})["result"] for x in (g(.029, .04, .7, .02), g(.031, .029, .7, .02), g(.031, .031, .61, .02), g(.031, .031, .7, .009))], ["保留現有做法"] * 4)
        q = lambda w, n, pw=.5, pn=0: {k: dict(net_win=w, net=n, pool_win=pw, pool_net=pn) for k in (X.OLD, X.NEW)}; self.assertTrue(E.useful(q(.6, .001))["passed"]); self.assertEqual([E.useful(x)["passed"] for x in (q(.59, .01), q(.7, 0), q(.7, .01, .7), q(.7, .01, .5, .01), q(.7, .01) | {X.OLD: dict(net_win=.59, net=.1, pool_win=0, pool_net=0)})], [False] * 5)
        m = lambda first, n, w, low: dict(everyone={E.FIRST: dict(net=first, net_win=.5)} | {k: dict(net=n, net_win=w) for k in X.TWO}, low={k: dict(net=low) for k in X.TWO}); z = {E.ANY: m(.01, .01, .55, .01)}; names = list(E.TURNS); r = E.turning(z | {names[0]: m(.02, .0121, .571, .011), names[1]: m(.015, .1, .9, .1), names[2]: m(0, .1, .9, .1)}); self.assertEqual((r["chosen"], r["result"]), (names[0], "有改善，值得用新數據驗證")); self.assertEqual([E.turning(z | {n: x for n in names})["result"] for x in (m(.02, .0119, .6, .02), m(.02, .02, .569, .02), m(.02, .02, .6, .01))], ["保留現有做法"] * 3)
        u = lambda d, y, g: dict(drawdown=d, yearly=y, good_year=g); n = list(E.SIZES); every = {x: u(-.33, .1, .9) for x in n}; old = every | {X.NOW: u(-.33, .1, .75), n[1]: u(-.29, .095, .8), n[2]: u(-.25, .08, .95)}; self.assertEqual(E.spread(old)["chosen"], n[1]); r = E.spread(old, {X.NOW: u(-.33, .1, .75), n[1]: u(-.299, .091, .75)}); self.assertEqual(r["result"], "有改善，值得用新數據驗證"); self.assertEqual([E.spread(old, {X.NOW: u(-.33, .1, .75), n[1]: x})["result"] for x in (u(-.31, .1, .8), u(-.2, .1, .74), u(-.2, .08, .8))], ["保留現有做法"] * 3); self.assertIsNone(E.spread(every | {X.NOW: u(-.33, .1, .75)})["chosen"])


@unittest.skipIf(D is None, "未安裝研究用套件")
class Timing(Sample):
    """第二十六至二十九輪。"""
    def test_three_ways_to_measure_the_ratio(self):
        p, b = self.pool(), self.b; rng = np.random.default_rng(9); traits = [np.where(b.full, rng.random(b.full.shape), np.nan) for _ in range(2)]; x = W.measures(p.S, p.short, traits, b.full); d, j = 500, 11; one = p.S[0][d - 19:d + 1, j] / p.S[1][d - 19:d + 1, j]; self.assertAlmostEqual(x["每日相等"][d, j], one.mean()); self.assertAlmostEqual(x["每日中位數"][d, j], np.median(one))
        m = b.full[d] & np.isfinite(x["扣除公司特性"][d]); self.assertGreater(m.sum(), 100); left = x["扣除公司特性"][d, m]; self.assertAlmostEqual(left.mean(), 0); self.assertTrue(all(abs(np.corrcoef(left, t[d, m])[0, 1]) < 1e-8 for t in traits)); biased = p.short + 3 * np.nan_to_num(traits[0]); np.testing.assert_allclose(W.plain(biased, traits, b.full)[d, m], left, atol=1e-9)                       # 加入純粹來自公司特性的部分，結果不變
        part = W.measures(p.S[:, :501], p.short[:501], [t[:501] for t in traits], b.full[:501])
        for n in x:
            np.testing.assert_allclose(part[n], x[n][:501])

    def test_buying_moments_only_use_the_past(self):
        rng = np.random.default_rng(3); days = pd.bdate_range("2014-01-01", periods=900).strftime("%Y-%m-%d").to_numpy(str); close = 100 * np.cumprod(1 + rng.normal(0, .012, 900)); g, known = W.moments(days, close); h, k = W.moments(days[:700], close[:700]); self.assertFalse(known[:249].any()); self.assertTrue(known[249:].all())
        for n in g:
            np.testing.assert_array_equal(h[n][:699], g[n][:699])
        for t in (400, 555, 690):
            self.assertEqual(g["大市跌了 5%"][t], close[t] <= close[t - 249:t + 1].max() * .95); self.assertEqual(g["大市剛回落"][t], close[t] < close[t - 5]); self.assertEqual(g["冬季"][t], days[t + 1][5:7] in ("11", "12", "01"))
        self.assertTrue(all(0 < v[known].mean() < 1 for v in g.values()))

    def test_profit_target_can_follow_each_share(self):
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, trade=b.trade); rng = np.random.default_rng(4); t, i = rng.integers(100, 730, 200), rng.integers(0, 240, 200); take = rng.uniform(.02, .07, 200).astype(np.float32); x, held = E.touch(b, t, i, take, 20)
        for n in range(200):
            y = Y.outcomes(pn, t[n:n + 1], i[n:n + 1], take[n], 0, 0., 20)[0]; self.assertAlmostEqual(x[n], y[0], places=5); self.assertEqual(held[n], y[1])
        with mock.patch.object(K, "FIRST", str(b.days[280])), mock.patch.object(E, "LATE", {}), self.spans():
            p = self.pool(); r = W.stretch(p); q = E.quick(p)
        x, y = r[W.FIXED][X.NEW], q["升 4% 就賣"]["免佣券商"][X.NEW]; self.assertEqual(set(x) - set(y), {"take"}); np.testing.assert_allclose([x[k] for k in y], [y[k] for k in y], rtol=1e-4); self.assertLess(r["每日波幅的 2.5 倍"][X.NEW]["held"], r["每日波幅的 4.5 倍"][X.NEW]["held"])

    def test_idle_cash_shrinks_the_fall(self):
        """只投入一半：總值等於現金加上投入部分，跌幅較細；收費按較小的每注金額計，所以每宗的收費比例較高。"""
        b = self.b; pn = SimpleNamespace(AO=b.AO, AC=b.AC, AH=b.AH, AL=b.AL, PX=b.PX, trade=b.trade, last=b.last, T=len(b.days), days=b.days, spy=b.spy); p = self.pool(); go = lambda **k: Y.look(pn, p.short, p.can, None, b.days[300], 10, False, 1, hold=20, **k); full, half = go(), go(capital=80., idle=80 * R.FX)
        v = Y.ladder(pn, p.short, p.can, None, 300, 10, False, 2, 20, 80.)[0][9:] + 80 * R.FX; v = v / v[0]; self.assertAlmostEqual(half["drawdown"], (v / np.maximum.accumulate(v) - 1).min()); self.assertGreater(half["drawdown"], full["drawdown"]); self.assertLess(half["net"], full["net"]); i = Y.index(pn, b.days[300]); m = b.AC[299:, b.spy]; self.assertAlmostEqual(i["yearly"], float(m[-1] / m[0]) ** (252 / (len(m) - 1)) - 1, places=5)

    def test_rules_match_the_registration(self):
        f = lambda a, c: {X.OLD: dict(t=a), X.NEW: dict(t=c)}; two = lambda w, n: {X.NEW: dict(net_win=w, net=n)}; v = lambda t, w20, w60, n60: {"持有 20 日": dict(fifth=f(*t), two=two(w20, 0)), "持有 60 日": dict(fifth=f(*t), two=two(w60, n60))}; a, b, c = W.MEASURES; base = {X.NOW: v((3, 2.36), .53, .62, .03)}; rest = {b: v((2, 9), .9, .9, .9), c: v((1, 9), .9, .9, .9)}
        r = W.sharper(base | rest | {a: v((3.1, 2.5), .53, .621, .031)}); self.assertEqual((r["chosen"], r["result"]), (a, "有改善，值得用新數據驗證")); self.assertEqual([W.sharper(base | rest | {a: x})["result"] for x in (v((3.1, 2.49), .6, .7, .04), v((3.1, 2.6), .52, .7, .04), v((3.1, 2.6), .6, .62, .04), v((3.1, 2.6), .6, .7, .03))], ["保留現有做法"] * 4)
        q = lambda w1, n1, w2, n2: {X.OLD: dict(net_win=w1, net=n1), X.NEW: dict(net_win=w2, net=n2)}; now = {W.FIXED: q(.67, .009, .66, .005)}; x, y, z = W.STRETCH; r = W.looser(now | {x: q(.75, .008, .9, .9), y: q(.68, .009, .661, .005), z: q(.6, .012, .9, .9)}); self.assertEqual((r["chosen"], r["result"]), (y, "有改善，值得用新數據驗證")); bad = q(.7, .001, .9, .9); self.assertIsNone(W.looser(now | {x: bad, y: bad, z: bad})["chosen"]); self.assertEqual(W.looser(now | {x: bad, y: q(.68, .009, .66, .006), z: bad})["result"], "保留現有做法")
        a = lambda w, n, q: dict(net_win=w, net=n, pool_net=q); g = lambda before, w, n, q, two: dict(before={V.FIRST: dict(net=before)}, after={V.WHOLE: a(w, n, q)} | dict(zip(X.TWO, (a(z, 0, 0) for z in two)))); r = V.scared({"任何時候": g(0, .66, .034, .02, (.70, .62)), W.WHEN[0]: g(1, .9, .9, .9, (.9, .9)), W.WHEN[1]: g(2, .69, .04, .03, (.71, .64)), W.WHEN[2]: g(1.5, .9, .9, .9, (.9, .9))}, W.WHEN); self.assertEqual((r["chosen"], r["result"]), (W.WHEN[1], "有改善，值得用新數據驗證"))


if __name__ == "__main__":
    unittest.main()
